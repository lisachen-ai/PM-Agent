"""Dates, times, work hours and the workday state file, so the AI never computes them itself.

Prints one JSON object (UTF-8). On failure prints {"error", "message"} and exits 2.
"""

import argparse
import contextlib
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "shared"))
sys.path.insert(0, str(HERE))

try:
    import pm_context as pc  # noqa: E402
    import pm_hub  # noqa: E402
    import pm_lock  # noqa: E402
    import pm_settings as ps  # noqa: E402
except ImportError:
    _missing = {"error": "missing_shared", "message": "找不到 pm-agent 的共用程式，請安裝完整的 pm-agent plugin"}
    sys.stdout.buffer.write((json.dumps(_missing, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.exit(2)

import journal_times as jt  # noqa: E402

TEMPLATE = HERE.parent / "templates" / "journal.md"
DATED = re.compile(r"(\d{4}-\d{2}-\d{2})\.md")
HANDOFF = re.compile(r"handoff_\d{4}-\d{2}-\d{2}\.md")

MESSAGES = {
    "no_project": "這個資料夾還沒有 pm-agent 專案設定，請先確認專案資料夾",
    "stale": "上一個工作日還沒收工，請先收掉那天",
    "state_corrupt": "開工狀態檔格式壞了，已停止，原檔沒有更動",
    "not_started": "今天還沒開工，請先說「開工」",
    "ended": "今天已經收工了",
    "not_ended": "這一天還沒收工，不能更新收工時間",
    "no_open_break": "找不到還沒結束的中離紀錄",
    "break_open": "上一段中離還沒結束，請先說「回來了」",
    "bad_break": "日誌裡有中離紀錄看不懂（時間格式或段落被改過），請先修正那段再算工時",
    "no_journal": "找不到那天的日誌",
    "no_start": "日誌裡找不到開始時間",
    "bad_time": "時間格式不對，請用 24 小時制 HH:MM",
    "bad_date": "日期格式不對，請用 YYYY-MM-DD",
    "bad_hours": "工時要是數字，例如 1.5",
    "io": "日誌或狀態檔無法讀寫，請檢查資料夾權限",
    "bad_input": "參數不對：--mode 只能是 start 或 end，--result 只能是 done 或 failed",
    "not_owner": "這一輪同步不是由這個視窗認領的，沒有更動",
    "missing_tools": "找不到 pm-agent 的其他工具，無法整理今天的待辦，請安裝完整的 pm-agent plugin",
}


class WorkdayError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(MESSAGES[code])


# --- shared pieces ------------------------------------------------------------


def _time(value: str) -> str:
    if not jt.valid_time(value):
        raise WorkdayError("bad_time")
    return value


def _date(value: str) -> str:
    if not DATED.fullmatch(f"{value}.md"):
        raise WorkdayError("bad_date")
    return value


def _root(start: Path) -> Path:
    """Folder that holds the journal and workday state: the hub when one is in use, else the project."""
    identity = pm_hub.resolve(start)
    if identity is not None:
        return Path(identity["hub_root"])
    root = ps.find_project_root(start)
    if root is None:
        raise WorkdayError("no_project")
    return root


def _hub_view(identity: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("hub_root", "code", "name", "work_root", "pm_enabled", "notion_enabled")
    return {key: identity[key] for key in keys}


def _ensure_ignored(root: Path) -> None:
    """Put back a deleted .pm-agent/.gitignore, so journals and progress never reach git."""
    ps.init_project(root)


def _read_state(root: Path) -> Optional[Dict[str, Any]]:
    """None when there is no state yet; WorkdayError when the file is damaged."""
    path = ps.workday_state_file(root)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise WorkdayError("state_corrupt") from None
    if not isinstance(data, dict):
        raise WorkdayError("state_corrupt")
    if not DATED.fullmatch(f"{data.get('date')}.md") or data.get("status") not in ("active", "ended"):
        raise WorkdayError("state_corrupt")
    return data


def _write_state(root: Path, state: Dict[str, Any]) -> None:
    ps.write_text_atomic(ps.workday_state_file(root), json.dumps(state, ensure_ascii=False, indent=2) + "\n")


def _is_stale(state: Optional[Dict[str, Any]], today: str) -> bool:
    return bool(state) and state.get("status") == "active" and str(state.get("date", "")) < today


def _journal(root: Path, day: str) -> Path:
    return ps.journal_dir(root) / f"{day}.md"


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _project_name(root: Path, start: Path, warnings: List[str]) -> str:
    return pc.setting("project_code", start, warnings) or root.name


def _today(start: Path) -> str:
    return pc.now(start, [])[0].strftime("%Y-%m-%d")


def _latest(folder: Path, pattern: "re.Pattern[str]", before: Optional[str] = None) -> Optional[str]:
    if not folder.is_dir():
        return None
    names = sorted(p.name for p in folder.iterdir() if pattern.fullmatch(p.name))
    if before is not None:
        names = [n for n in names if n < f"{before}.md"]
    return str(folder.resolve() / names[-1]) if names else None


def _last_save(handoff: Optional[str], moment: datetime) -> Dict[str, Any]:
    """When the newest handoff was written: its file time, shown in the same zone as now."""
    if handoff is None:
        return {"last_progress_save": None, "minutes_since_progress_save": None}
    stamp = Path(handoff).stat().st_mtime
    shown = datetime.fromtimestamp(stamp, moment.tzinfo) if moment.tzinfo else datetime.fromtimestamp(stamp)
    return {
        "last_progress_save": shown.strftime("%H:%M"),
        "minutes_since_progress_save": max(int((time.time() - stamp) // 60), 0),
    }


# --- commands -----------------------------------------------------------------


def cmd_status(args: argparse.Namespace) -> Dict[str, Any]:
    start = Path(args.start)
    warnings: List[str] = []
    moment, zone = pc.now(start, warnings)
    today = moment.strftime("%Y-%m-%d")
    result: Dict[str, Any] = {
        "project_root": None, "journal_dir": None, "progress_dir": None, "project_name": None,
        "now": moment.strftime("%Y-%m-%d %H:%M"), "today": today, "timezone_used": zone,
        "state": None, "stale": False, "today_journal": None, "latest_journal": None,
        "latest_handoff": None, "last_progress_save": None, "minutes_since_progress_save": None,
        "daily_log": None, "detail_sheet": None, "git_log": None, "hub": None,
        "hub_offer": pm_hub.offer(start), "warnings": warnings,
    }
    identity = pm_hub.resolve(start)
    if identity is not None:
        # Hub: journal and state in the hub, progress in the project's own sub-folder there,
        # PM settings at the project root, git from the folder this session works in.
        root = Path(identity["hub_root"])
        project_root, progress = Path(identity["root_path"]), pm_hub.progress_dir(root, identity["code"])
        name, git_root = identity["name"], Path(identity["work_root"])
        sheet = pc.setting("detail_sheet", project_root, warnings) if identity["pm_enabled"] else None
        result["hub"] = _hub_view(identity)
    else:
        root = ps.find_project_root(start)
        if root is None:
            return result
        project_root, progress, git_root = root, ps.progress_dir(root), root
        name = _project_name(root, start, warnings)
        sheet = pc.setting("detail_sheet", start, warnings)
    try:
        state = _read_state(root)
    except WorkdayError as e:
        state = None
        warnings.append(e.code)
    folder = ps.journal_dir(root)
    today_file = _journal(root, today)
    daily_log = progress / "daily_log.md"
    since = _date(args.git_since) if args.git_since else None
    handoff = _latest(progress, HANDOFF)
    result.update(
        project_root=str(project_root),
        journal_dir=str(folder),
        progress_dir=str(progress),
        project_name=name,
        state=state,
        stale=_is_stale(state, today),
        today_journal=str(today_file.resolve()) if today_file.exists() else None,
        latest_journal=_latest(folder, DATED, before=today),
        latest_handoff=handoff,
        **_last_save(handoff, moment),
        daily_log=str(daily_log.resolve()) if daily_log.exists() else None,
        detail_sheet=sheet,
        git_log=pc.git_log(git_root, since, 20 if since else 10),
    )
    return result


def _create_journal(root: Path, start: Path, day: str, at: str) -> bool:
    """Write the day's journal from the template; never touch an existing one."""
    path = _journal(root, day)
    if path.exists():
        return False
    # A hub journal spans every project, so it is titled with the hub folder's name.
    name = root.name if pm_hub.registry_file(root).exists() else _project_name(root, start, [])
    text = TEMPLATE.read_text(encoding="utf-8").format(date=day, project_name=name, start=at)
    ps.write_text_atomic(path, text)
    return True


def cmd_create_journal(args: argparse.Namespace) -> Dict[str, Any]:
    """Rebuild a missing journal, e.g. for a day closed late; the state file is left alone."""
    day, at = _date(args.date), _time(args.at)
    start = Path(args.start)
    root = _root(start)
    _ensure_ignored(root)
    created = _create_journal(root, start, day, at)
    return {"journal_file": _relative(root, _journal(root, day)), "created": created}


def cmd_start(args: argparse.Namespace) -> Dict[str, Any]:
    at = _time(args.at)
    start = Path(args.start)
    root = _root(start)
    _ensure_ignored(root)
    state = _read_state(root)
    today = _today(start)
    if _is_stale(state, today):
        raise WorkdayError("stale")
    path = _journal(root, today)
    created = _create_journal(root, start, today, at)
    text = path.read_text(encoding="utf-8")
    reopened = bool(state) and state.get("date") == today and state.get("status") == "ended"
    if reopened:
        ended = str(state.get("ended_at", ""))[-5:]
        if jt.valid_time(ended):
            text, _ = jt.close_break(jt.add_break(text, ended), at)
            ps.write_text_atomic(path, text)
        _reopen_close_round(args)
    started_at = jt.parse_start(text) or at
    _write_state(root, {
        "date": today, "status": "active", "started_at": started_at,
        "journal_file": _relative(root, path), "ended_at": "", "ended_late": False,
    })
    return {"started_at": started_at, "journal_file": _relative(root, path), "created": created, "reopened": reopened}


def _open_today(root: Path, start: Path) -> Path:
    """Today's journal, only while today's workday is open."""
    state = _read_state(root)
    today = _today(start)
    if _is_stale(state, today):
        raise WorkdayError("stale")
    if not state or state.get("date") != today:
        raise WorkdayError("not_started")
    if state.get("status") != "active":
        raise WorkdayError("ended")
    path = _journal(root, today)
    if not path.exists():
        raise WorkdayError("no_journal")
    return path


def cmd_break(args: argparse.Namespace) -> Dict[str, Any]:
    at = _time(args.at)
    root = _root(Path(args.start))
    _ensure_ignored(root)
    path = _open_today(root, Path(args.start))
    text = path.read_text(encoding="utf-8")
    if jt.has_open_break(text):
        raise WorkdayError("break_open")
    ps.write_text_atomic(path, jt.add_break(text, at))
    return {"left_at": at}


def cmd_return(args: argparse.Namespace) -> Dict[str, Any]:
    at = _time(args.at)
    root = _root(Path(args.start))
    _ensure_ignored(root)
    path = _open_today(root, Path(args.start))
    try:
        text, left = jt.close_break(path.read_text(encoding="utf-8"), at)
    except ValueError:
        raise WorkdayError("no_open_break") from None
    ps.write_text_atomic(path, text)
    return {"left_at": left, "back_at": at, "minutes": jt.work_minutes(left, at, [])[0]}


def cmd_hours(args: argparse.Namespace) -> Dict[str, Any]:
    day = _date(args.date)
    path = _journal(_root(Path(args.start)), day)
    if not path.exists():
        raise WorkdayError("no_journal")
    text = path.read_text(encoding="utf-8")
    begin = jt.parse_start(text)
    if begin is None:
        raise WorkdayError("no_start")
    if not jt.breaks_readable(text):
        raise WorkdayError("bad_break")
    if args.unknown:
        return {"start": begin, "end": None, "break_minutes": None, "closed_open_break": False,
                "text": "未估", "hours": None}
    end = _time(args.end or "")
    worked, breaks, closed = jt.work_minutes(begin, end, jt.parse_breaks(text))
    label, hours = jt.format_hours(worked)
    return {"start": begin, "end": end, "break_minutes": breaks, "closed_open_break": closed,
            "text": label, "hours": hours}


def _number(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise WorkdayError("bad_hours") from None
    if number < 0 or number != number:
        raise WorkdayError("bad_hours")
    return number


def cmd_check_task_hours(args: argparse.Namespace) -> Dict[str, Any]:
    total = round(sum(_number(v.strip()) for v in args.hours.split(",")), 2)
    limit = _number(args.total) if args.total is not None else None
    return {"sum": total, "total": limit, "ok": None if limit is None else total <= limit + 0.05}


def cmd_end(args: argparse.Namespace) -> Dict[str, Any]:
    day, end = _date(args.date), _time(args.end)
    start = Path(args.start)
    root = _root(start)
    _ensure_ignored(root)
    state = _read_state(root)
    if not state or state.get("date") != day:
        raise WorkdayError("not_started")
    if args.update:
        # Closing again after more work: only the end time moves.
        if state.get("status") != "ended":
            raise WorkdayError("not_ended")
    elif state.get("status") != "active":
        raise WorkdayError("ended")
    # A late close is stamped with the real moment it was done; a normal close with its end time.
    ended_at = pc.now(start, [])[0].strftime("%Y-%m-%d %H:%M") if args.late else f"{day} {end}"
    path = _journal(root, day)
    if path.exists():
        # A break still open at close ends at the close, so a later reopen cannot stretch it.
        text = path.read_text(encoding="utf-8")
        while jt.has_open_break(text):
            text, _ = jt.close_break(text, end)
        ps.write_text_atomic(path, text)
    late = bool(args.late) or (args.update and bool(state.get("ended_late")))
    state.update(status="ended", ended_at=ended_at, ended_late=late)
    result = {"date": day, "ended_at": ended_at, "ended_late": late}
    if pm_hub.resolve(start) is not None:  # spec §5.4 step 7, §11 C3: the next start reminds these projects
        state["handoff_missing"] = result["handoff_missing"] = pm_hub.handoff_missing(day, start)
    _write_state(root, state)
    return result


# --- one Notion round per day and mode in a hub (spec §4.3, §8.3 I2) -------------
# The claim is a short write under the shared lock; the remote sync itself runs outside the lock.

MODES, RESULTS, KEEP_DAYS = ("start", "end"), ("done", "failed"), 7


def _sync_file(root: Path) -> Path:
    return ps.journal_dir(root) / "sync.json"


def _hub_rounds(args: argparse.Namespace):
    identity = pm_hub.resolve(Path(args.start))
    if identity is None:
        raise pm_hub.HubError("not_hub")
    if getattr(args, "mode", MODES[0]) not in MODES:
        raise WorkdayError("bad_input")
    root = Path(identity["hub_root"])
    path = _sync_file(root)
    rounds: Dict[str, Any] = {}
    if path.exists():
        try:
            rounds = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError:
            raise WorkdayError("state_corrupt") from None
        if not isinstance(rounds, dict):
            raise WorkdayError("state_corrupt")
    day = _date(args.date) if getattr(args, "date", None) else _today(Path(args.start))
    return path, rounds, day


def _save_rounds(path: Path, rounds: Dict[str, Any]) -> None:
    kept = {d: rounds[d] for d in sorted(rounds)[-KEEP_DAYS:]}
    ps.write_text_atomic(path, json.dumps(kept, ensure_ascii=False, indent=2) + "\n")


def _reopen_close_round(args: argparse.Namespace) -> None:
    """After a same-day restart the next close syncs again; a close round still running is left alone."""
    try:
        path, rounds, day = _hub_rounds(args)
    except (pm_hub.HubError, WorkdayError):
        return  # no hub, or a damaged record that sync-claim reports itself
    if (rounds.get(day) or {}).get("end", {}).get("status") in RESULTS:
        del rounds[day]["end"]
        _save_rounds(path, rounds)


def cmd_sync_claim(args: argparse.Namespace) -> Dict[str, Any]:
    """Claim the day's start or close round; another session gets the round already taken."""
    path, rounds, day = _hub_rounds(args)
    entry = (rounds.get(day) or {}).get(args.mode)
    if entry:
        running = entry.get("status") == "running"
        resume = running and entry.get("by") == args.session
        if not resume and not (args.again and not running):
            return dict(entry, claimed=False, date=day)
    entry = {"status": "running", "by": args.session, "at": pc.now(Path(args.start), [])[0].strftime("%Y-%m-%d %H:%M")}
    rounds.setdefault(day, {})[args.mode] = entry
    _save_rounds(path, rounds)
    return dict(entry, claimed=True, date=day)


def cmd_sync_finish(args: argparse.Namespace) -> Dict[str, Any]:
    path, rounds, day = _hub_rounds(args)
    if args.result not in RESULTS:
        raise WorkdayError("bad_input")
    entry = (rounds.get(day) or {}).get(args.mode)
    if not entry or entry.get("status") != "running" or entry.get("by") != args.session:
        raise WorkdayError("not_owner")
    entry["status"] = args.result
    _save_rounds(path, rounds)
    return dict(entry, date=day)


# --- detail sheets the start flow read today (spec §5.1 step 2, F4) ----------------
# Kept beside the day's sync rounds; a same-day start skips these sheets. Close never uses it: it always reads again.


def cmd_pm_read(args: argparse.Namespace) -> Dict[str, Any]:
    _, rounds, day = _hub_rounds(args)
    return {"date": day, "read": (rounds.get(day) or {}).get("pm_read", [])}


def cmd_pm_read_mark(args: argparse.Namespace) -> Dict[str, Any]:
    """Record one project whose sheet the start flow just read in full; a failed read is never marked."""
    path, rounds, day = _hub_rounds(args)
    rec = pm_hub.record(pm_hub.load(pm_hub.configured_hub()), args.code)  # _hub_rounds checked the hub
    entry = rounds.setdefault(day, {})
    entry["pm_read"] = sorted(set(entry.get("pm_read", [])) | {rec["project_code"]})
    _save_rounds(path, rounds)
    return {"date": day, "read": entry["pm_read"]}


# --- start and close data, read only (spec 2026-12-19 §8) ---------------------------


def cmd_briefing(args: argparse.Namespace) -> Dict[str, Any]:
    if args.mode not in (None, "start", "end"):
        raise WorkdayError("bad_input")
    try:
        import briefing  # loaded here: the other commands work without the sibling skills
    except ImportError:
        raise WorkdayError("missing_tools") from None
    start = Path(args.start)
    day = _date(args.date) if args.date else None
    root, moment = _root(start), pc.now(start, [])[0]
    failed = [c.strip() for c in (args.sheet_failed or "").split(",") if c.strip()]
    ctx = briefing.Context(root, start, moment, failed)
    if args.rows:
        return briefing.rows(ctx, day)
    if args.mode == "end":
        return briefing.end(ctx, day)
    last = _read_state(root) or {}
    missing = last.get("handoff_missing") or []
    if missing and str(last.get("date", "")) < ctx.today:
        ctx.note("handoff_missing", f"交接未齊：{'、'.join(missing)}，請在各專案資料夾補存進度")
    return briefing.start(ctx)


REQUIRED, OPTIONAL, FLAG = "required", "optional", "flag"

COMMANDS = {
    "status": (cmd_status, {"--git-since": OPTIONAL}),
    "start": (cmd_start, {"--at": REQUIRED}),
    "create-journal": (cmd_create_journal, {"--date": REQUIRED, "--at": REQUIRED}),
    "break": (cmd_break, {"--at": REQUIRED}),
    "return": (cmd_return, {"--at": REQUIRED}),
    "hours": (cmd_hours, {"--date": REQUIRED, "--end": OPTIONAL, "--unknown": FLAG}),
    "check-task-hours": (cmd_check_task_hours, {"--hours": REQUIRED, "--total": OPTIONAL}),
    "end": (cmd_end, {"--date": REQUIRED, "--end": REQUIRED, "--late": FLAG, "--update": FLAG}),
    "sync-claim": (cmd_sync_claim, {"--mode": REQUIRED, "--session": REQUIRED, "--date": OPTIONAL, "--again": FLAG}),
    "sync-finish": (cmd_sync_finish, {"--mode": REQUIRED, "--session": REQUIRED, "--result": REQUIRED,
                                      "--date": OPTIONAL}),
    "pm-read": (cmd_pm_read, {}),
    "pm-read-mark": (cmd_pm_read_mark, {"--code": REQUIRED}),
    "briefing": (cmd_briefing, {"--mode": OPTIONAL, "--rows": FLAG, "--date": OPTIONAL, "--sheet-failed": OPTIONAL}),
}


# Commands that change the journal or the workday state; in hub mode they hold the shared write lock.
WRITERS = {"start", "create-journal", "break", "return", "end", "sync-claim", "sync-finish", "pm-read-mark"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="workday.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, options) in COMMANDS.items():
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--start", default=".")
        for option, kind in options.items():
            if kind == FLAG:
                command.add_argument(option, action="store_true")
            else:
                command.add_argument(option, required=kind == REQUIRED)
    return parser


def main(argv: List[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        guard = pm_lock.hub_lock(Path(args.start), f"workday.py {args.command}") \
            if args.command in WRITERS else contextlib.nullcontext()
        with guard:  # the command re-reads every shared file inside the lock
            result, status = COMMANDS[args.command][0](args), 0
    except WorkdayError as e:
        result, status = {"error": e.code, "message": str(e)}, 2
    except (ps.SettingsError, pm_hub.HubError, pm_lock.LockError) as e:
        result, status = {"error": e.code, "message": str(e)}, 2
    except OSError:
        result, status = {"error": "io", "message": MESSAGES["io"]}, 2
    except Exception as e:  # never let a traceback (which shows the install path) reach the user
        result, status = {"error": "unexpected", "message": type(e).__name__}, 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
