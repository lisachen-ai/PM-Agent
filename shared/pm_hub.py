"""The hub: one folder that keeps every registered project's journal and progress.

Layout under the hub folder (spec 261211 §2.1):
  .pm-agent/hub/projects.json      registry of projects (static identity and location only)
  .pm-agent/journal/               one cross-project journal per day + workday state
  .pm-agent/progress/<code>/       each project's handoffs and decision log
  .pm-agent/progress/index.md      one row per project code

The hub is in use only when the global setting `hub_root` exists. Without it, every
skill keeps the old single-project behaviour. Prints one JSON object (UTF-8) as a CLI.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pm_context as pc  # noqa: E402
import pm_secrets  # noqa: E402
import pm_settings as ps  # noqa: E402

HUB_CODE = "hub"
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
SCHEMA_VERSION = 1
OWNER = "work-journal"
FIELDS = {
    "project_code": str, "name": str, "root_path": str, "git_root": (str, type(None)),
    "worktrees": list, "pm_enabled": bool, "notion_enabled": bool, "enabled": bool,
}

MESSAGES = {
    "hub_missing": "找不到中控資料夾或它的專案登錄檔，已停止，沒有另建中控",
    "hub_already_set": "這台電腦已經設定了另一個中控資料夾，沒有更動",
    "registry_corrupt": "專案登錄檔格式壞了，已停止，原檔沒有更動",
    "unregistered": "這個資料夾還沒登錄到中控",
    "ambiguous": "這個資料夾同時對到多個專案代號，請先整理登錄檔",
    "duplicate_code": "登錄檔裡有重複的專案代號，請先整理登錄檔",
    "bad_code": "專案代號不能用（只能用英數字、底線、連字號，且不能是 hub）",
    "invalid_root": "登錄的專案資料夾不存在，沒有自動改位置",
    "code_mismatch": "指定的專案代號和目前資料夾不符",
    "disabled": "這個專案在中控是停用狀態，沒有寫入",
    "code_taken": "這個專案代號已經有人用了",
    "root_taken": "這個資料夾已經登錄成別的專案",
    "root_is_hub": "中控資料夾不能和專案資料夾是同一個",
    "not_hub": "這個專案沒有使用中控",
    "codes_corrupt": "Epic 代號對照表格式壞了，已停止，原檔沒有更動",
    "bad_input": "輸入格式不對，沒有寫入",
    "not_ready": "這個工具本身還沒設定好（詳細表要先在該專案設定；Notion 要先在中控綁定），開關沒有打開",
}


class HubError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(MESSAGES[code])


def _norm(path: Any) -> Path:
    return Path(os.path.normcase(str(Path(path).expanduser().resolve())))


def _within(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def registry_file(hub: Path) -> Path:
    return Path(hub) / ps.DIR_NAME / "hub" / "projects.json"


def progress_dir(hub: Path, code: str) -> Path:
    return ps.progress_dir(hub) / code


def index_file(hub: Path) -> Path:
    return ps.progress_dir(hub) / "index.md"


def configured_hub() -> Optional[Path]:
    value = ps.get("hub_root", ps.global_dir())
    return Path(value) if isinstance(value, str) and value else None


def valid_code(code: Any) -> bool:
    return pm_secrets.valid_project_code(code) and code.casefold() != HUB_CODE


def load(hub: Path) -> List[Dict[str, Any]]:
    path = registry_file(hub)
    if not path.is_file():
        raise HubError("hub_missing")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise HubError("registry_corrupt") from None
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION \
            or not isinstance(data.get("projects"), list):
        raise HubError("registry_corrupt")
    for rec in data["projects"]:
        if not isinstance(rec, dict) or any(not isinstance(rec.get(k), t) for k, t in FIELDS.items()) \
                or any(not isinstance(w, str) for w in rec["worktrees"]):
            raise HubError("registry_corrupt")
    return data["projects"]


def _save(hub: Path, projects: List[Dict[str, Any]]) -> None:
    text = json.dumps({"schema_version": SCHEMA_VERSION, "projects": projects}, ensure_ascii=False, indent=2)
    ps.write_text_atomic(registry_file(hub), text + "\n")


def _identity(hub: Path, rec: Optional[Dict[str, Any]], work_root: Path) -> Dict[str, Any]:
    if rec is None:
        return {"hub_root": str(hub), "code": HUB_CODE, "name": hub.name, "root_path": str(hub),
                "work_root": str(hub), "git_root": None, "pm_enabled": False, "notion_enabled": _notion_bound(hub)}
    return {"hub_root": str(hub), "code": rec["project_code"], "name": rec["name"],
            "root_path": str(Path(rec["root_path"]).resolve()), "work_root": str(work_root),
            "git_root": rec["git_root"], "pm_enabled": rec["pm_enabled"], "notion_enabled": rec["notion_enabled"]}


def offer(start: Path) -> bool:
    """True for an old single-project folder that may be asked, once, to move to a hub."""
    return configured_hub() is None and ps.find_project_root(start) is not None and not _opted_out(start)


def _opted_out(start: Path) -> bool:
    try:
        return ps.get("hub_opt_out", start) is True
    except ps.SettingsError:
        return False


def resolve(start: Path, code: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Who is working in `start`: a registered project, the hub itself, or None (no hub in use).

    Raises HubError instead of guessing when the folder cannot be matched to exactly one code.
    """
    hub = configured_hub()
    if hub is None:
        return None
    projects = load(hub)
    hub = hub.resolve()
    here = _norm(start)
    if here == _norm(hub):
        if code and code.casefold() != HUB_CODE:
            raise HubError("code_mismatch")
        return _identity(hub, None, hub)
    matches = []  # (depth, place, record)
    for rec in projects:
        for place in [rec["root_path"], *rec["worktrees"]]:
            folder = _norm(place)
            if _within(here, folder):
                matches.append((len(folder.parts), Path(place).resolve(), rec))
    if not matches:
        if _opted_out(start):
            return None
        raise HubError("unregistered")
    depth = max(m[0] for m in matches)
    best = [m for m in matches if m[0] == depth]
    if len({m[2]["project_code"].casefold() for m in best}) > 1 or len({id(m[2]) for m in best}) > 1:
        raise HubError("ambiguous")
    _, work_root, rec = best[0]
    if not valid_code(rec["project_code"]):
        raise HubError("bad_code")
    if sum(r["project_code"].casefold() == rec["project_code"].casefold() for r in projects) > 1:
        raise HubError("duplicate_code")
    if code and code.casefold() != rec["project_code"].casefold():
        raise HubError("code_mismatch")
    if not rec["enabled"]:
        raise HubError("disabled")
    if not Path(rec["root_path"]).is_dir():
        raise HubError("invalid_root")
    return _identity(hub, rec, work_root)


# --- registry changes (run only after the user confirmed them) ---------------------


def init(hub: Path, start: Optional[Path]) -> Dict[str, Any]:
    """Create the hub folder files and save `hub_root` once; an existing registry is kept."""
    hub = Path(hub).expanduser().resolve()
    if start is not None and _norm(_folder_of(start)) == _norm(hub):  # spec §2.2: never a project root
        raise HubError("root_is_hub")
    current = configured_hub()
    if current is not None and _norm(current) != _norm(hub):
        raise HubError("hub_already_set")
    hub.mkdir(parents=True, exist_ok=True)
    ps.init_project(hub)  # refuses the home folder; writes .pm-agent/.gitignore
    created = not registry_file(hub).exists()
    if created:
        _save(hub, [])
    else:
        load(hub)
    if current is None:
        ps.put(OWNER, ps.GLOBAL, "hub_root", str(hub), ps.global_dir())
    return {"hub_root": str(hub), "created": created}


def _folder_of(start: Path) -> Path:
    root = ps.find_project_root(start)
    return (root or Path(start)).resolve()


def _conflicts(projects: List[Dict[str, Any]], code: Optional[str], folder: Path, hub: Path) -> List[str]:
    found = []
    if code is not None and not valid_code(code):
        found.append("bad_code")
    if code and any(r["project_code"].casefold() == code.casefold() for r in projects):
        found.append("code_taken")
    if any(_norm(p) == _norm(folder) for r in projects for p in [r["root_path"], *r["worktrees"]]):
        found.append("root_taken")
    if _norm(folder) == _norm(hub):
        found.append("root_is_hub")
    return found


def _hub_or_fail() -> Path:
    hub = configured_hub()
    if hub is None:
        raise HubError("hub_missing")
    return hub.resolve()


def detect(start: Path) -> Dict[str, Any]:
    """What registering this folder would record; writes nothing."""
    hub = _hub_or_fail()
    projects = load(hub)
    folder = _folder_of(start)
    try:
        code = ps.get("project_code", folder) if ps.find_project_root(folder) else None
    except ps.SettingsError:
        code = None
    code = code if valid_code(code) else (folder.name if valid_code(folder.name) else None)
    top, main = pc.git_roots(folder)
    worktree_of = None
    if top and main and _norm(top) != _norm(main):
        worktree_of = next((r["project_code"] for r in projects
                            if r["git_root"] and _norm(r["git_root"]) == _norm(main)), None)
    return {"project_code": code, "name": folder.name, "root_path": str(folder), "git_root": top,
            "worktree_of": worktree_of, "own_settings": ps.find_project_root(start) is not None,
            "conflicts": _conflicts(projects, code, folder, hub)}


def register(code: str, name: str, root: Path, pm: bool, notion: bool) -> Dict[str, Any]:
    hub = _hub_or_fail()
    projects = load(hub)
    folder = Path(root).expanduser().resolve()
    problems = _conflicts(projects, code, folder, hub)
    if problems:
        raise HubError(problems[0])
    if not folder.is_dir():
        raise HubError("invalid_root")
    if not name.strip():
        name = folder.name
    rec = {"project_code": code, "name": name.strip(), "root_path": str(folder),
           "git_root": pc.git_roots(folder)[0], "worktrees": [],
           "pm_enabled": pm, "notion_enabled": notion, "enabled": True}
    _save(hub, projects + [rec])
    return {"registered": code}


def record(projects: List[Dict[str, Any]], code: str) -> Dict[str, Any]:
    """The registered project with this code (case ignored); raises `unregistered` when there is none."""
    wanted = str(code).casefold()
    rec = next((r for r in projects if r["project_code"].casefold() == wanted), None)
    if rec is None:
        raise HubError("unregistered")
    return rec


# --- Epic codes and today's sources (spec §2.2, §5.1, §5.4; user 2026-12-11) ------
# A journal row with a PM Epic shows the code `{project_code}-{epic_id}`. The hub records each one
# whenever it reads that project's PM, so a row is traced back by exact lookup, never by cutting at "-".


def codes_file(hub: Path) -> Path:
    return registry_file(hub).parent / "codes.json"


def _load_codes(hub: Path) -> Dict[str, str]:
    path = codes_file(hub)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise HubError("codes_corrupt") from None
    codes = data.get("codes") if isinstance(data, dict) else None
    if not isinstance(codes, dict) or any(not isinstance(v, str) for v in codes.values()):
        raise HubError("codes_corrupt")
    return codes


def learn_codes(code: str, pm: Any) -> Dict[str, Any]:
    """Record the Epic codes of one project's `pm.py tasks --json --with-epics` result."""
    import pm_lock  # pm_lock imports this module

    hub = _hub_or_fail()
    rec = record(load(hub), code)
    pm = pm if isinstance(pm, dict) else {}
    ids = {e.get("epic_id") for key in ("epics", "tasks") for e in pm.get(key) or [] if isinstance(e, dict)}
    own = rec["project_code"]
    with pm_lock.held(hub, own, "pm_hub.py learn-codes"):
        codes = _load_codes(hub)
        added = sorted(f"{own}-{i}" for i in ids if isinstance(i, str) and i.strip() and codes.get(f"{own}-{i}") != own)
        if added:
            codes.update({key: own for key in added})
            text = json.dumps({"schema_version": SCHEMA_VERSION, "codes": codes}, ensure_ascii=False, indent=2)
            ps.write_text_atomic(codes_file(hub), text + "\n")
    return {"code": own, "added": added}


def _trace(projects: List[Dict[str, Any]], epic_codes: Dict[str, str], row_codes: Any):
    """Each journal code -> its project code (or `hub`) by whole-code match; codes matching none or several
    are unresolved. Never cut at "-" to guess a source."""
    rows: Dict[str, str] = {}
    unresolved: List[str] = []
    for code in row_codes if isinstance(row_codes, list) else []:
        if not isinstance(code, str) or not code.strip() or code in rows or code in unresolved:
            continue
        found = {r["project_code"] for r in projects if r["project_code"].casefold() == code.casefold()}
        if code.casefold() == HUB_CODE:
            found.add(HUB_CODE)
        if code in epic_codes:
            found.add(epic_codes[code])
        if len(found) == 1:
            rows[code] = found.pop()
        else:
            unresolved.append(code)
    return rows, unresolved


def _entry(r: Dict[str, Any]) -> Dict[str, Any]:
    return {"project_code": r["project_code"], "name": r["name"], "root_path": str(Path(r["root_path"]).resolve()),
            "pm": r["pm_enabled"], "notion": r["notion_enabled"]}


def sources(day: str, row_codes: Any) -> Dict[str, Any]:
    """Which registered projects the journal codes of `day` involve, and what each of them gets.

    rows: code -> project code (or `hub`); unresolved: codes matching no project or more than one.
    sources: involved, enabled projects in registry order, each with `pm` and `notion` flags and its root.
    not_to_notion: codes whose rows must stay local (Notion off, or project disabled).
    read_first: enabled PM projects whose `{code}-` starts an unresolved code — an Epic added today
    (spec §2.2 F7). Read their sheets, learn their codes, then run `sources` again; only a whole match counts.
    sheet_only: enabled PM projects that own no row, e.g. a new one; the start reads their sheets too.
    """
    hub = _hub_or_fail()
    projects = load(hub)
    rows, unresolved = _trace(projects, _load_codes(hub), row_codes)
    involved = set(rows.values())
    picked = [r for r in projects if r["project_code"] in involved]
    out = [_entry(r) for r in picked if r["enabled"]]
    disabled = [r["project_code"] for r in picked if not r["enabled"]]
    local = {r["project_code"] for r in picked if not (r["enabled"] and r["notion_enabled"])}
    read_first = [_entry(r) for r in projects if r["enabled"] and r["pm_enabled"] and any(
        c.casefold().startswith(r["project_code"].casefold() + "-") for c in unresolved)]
    return {"rows": rows, "unresolved": unresolved, "sources": out, "disabled": disabled,
            "not_to_notion": [c for c, p in rows.items() if p in local], "read_first": read_first,
            "sheet_only": [_entry(r) for r in projects
                           if r["enabled"] and r["pm_enabled"] and r["project_code"] not in involved]}


WORK_HEADING = "## 今日工作項目"


def _worked_codes(text: str) -> List[str]:
    """The 專案代號 cells, as written, of the 今日工作項目 rows somebody worked on that day: 狀態 is set, and so is
    更新時間 when the table has it (an item carried as ⛔ has none). Blank and 「—」 codes left out."""
    codes: List[str] = []
    headers: Optional[List[str]] = None
    inside = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("## "):
            inside, headers = line == WORK_HEADING, None
            continue
        if not inside or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line[1:].rstrip("|").split("|")]
        if headers is None:
            headers = cells
            continue
        row = dict(zip(headers, cells))
        code = row.get("專案代號", "")
        if code not in ("", "—") and not set(code) <= set("-: ") and row.get("狀態") and row.get("更新時間", "x"):
            codes.append(code)
    return codes


def handoff_missing(day: str, start: Path) -> List[str]:
    """Projects (hub included) with a worked-on 今日工作項目 row in `day`'s journal and no handoff saved that day
    (spec §5.4 step 7, F6). The one count both the close screen and `workday.py end` use. Disabled projects and
    unresolved codes never count; nor does the closing window's own project, which this close saves."""
    hub = _hub_or_fail()
    own = resolve(start)
    projects = load(hub)
    path = ps.journal_dir(hub) / f"{day}.md"
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    rows, _ = _trace(projects, _load_codes(hub), _worked_codes(text))
    involved = set(rows.values())
    order = [HUB_CODE] * (HUB_CODE in involved) + [r["project_code"] for r in projects
                                                   if r["project_code"] in involved and r["enabled"]]
    return [c for c in order if c != (own or {}).get("code")
            and not (progress_dir(hub, c) / f"handoff_{day}.md").exists()]


# --- tool switches (user 2026-12-11): a switch is on only when its tool is ready to use --------------
# Detail sheet ready = the project's own settings have detail_sheet true. Notion ready = the hub is bound.
# The user asking for a tool is the confirmation; only the user turns a tool off.


def _sheet_on(root: Path) -> bool:
    root = Path(root)
    found = ps.find_project_root(root)
    if found is None or _norm(found) != _norm(root):  # never read a parent folder's settings
        return False
    try:
        return ps.get("detail_sheet", root) is True
    except ps.SettingsError:
        return False


def _notion_bound(hub: Path) -> bool:
    try:
        value = ps.get("notion_project_id", hub)
    except ps.SettingsError:
        return False
    return isinstance(value, str) and bool(value.strip())


def set_tools(code: str, pm: Optional[bool], notion: Optional[bool]) -> Dict[str, Any]:
    import pm_lock  # pm_lock imports this module

    if pm is None and notion is None:
        raise HubError("bad_input")
    hub = _hub_or_fail()
    with pm_lock.held(hub, HUB_CODE, "pm_hub.py set-tools"):
        projects = load(hub)
        rec = record(projects, code)
        if (pm and not _sheet_on(rec["root_path"])) or (notion and not _notion_bound(hub)):
            raise HubError("not_ready")
        if pm is not None:
            rec["pm_enabled"] = pm
        if notion is not None:
            rec["notion_enabled"] = notion
        _save(hub, projects)
    return {"code": rec["project_code"], "pm_enabled": rec["pm_enabled"], "notion_enabled": rec["notion_enabled"]}


def sync_tools() -> Dict[str, Any]:
    """Turn on the detail sheet of each enabled project whose own folder already set it up."""
    import pm_lock

    hub = _hub_or_fail()
    with pm_lock.held(hub, HUB_CODE, "pm_hub.py sync-tools"):
        projects = load(hub)
        turned = [r for r in projects if r["enabled"] and not r["pm_enabled"] and _sheet_on(r["root_path"])]
        for rec in turned:
            rec["pm_enabled"] = True
        if turned:
            _save(hub, projects)
    return {"turned_on": [{"project_code": r["project_code"], "name": r["name"], "tool": "pm"} for r in turned]}


def add_worktree(code: str, path: Path) -> Dict[str, Any]:
    hub = _hub_or_fail()
    projects = load(hub)
    folder = Path(path).expanduser().resolve()
    rec = record(projects, code)
    problems = _conflicts(projects, None, folder, hub)
    if problems:
        raise HubError(problems[0])
    if not folder.is_dir():
        raise HubError("invalid_root")
    rec["worktrees"].append(str(folder))
    _save(hub, projects)
    return {"worktree_added": str(folder), "project_code": rec["project_code"]}


# --- CLI -------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pm_hub.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    specs = {
        "resolve": {"--code": False},
        "init": {"--hub": True},
        "detect": {},
        "register": {"--code": True, "--name": True, "--root": True},
        "add-worktree": {"--code": True, "--path": True},
        "learn-codes": {"--code": True},  # stdin: pm.py tasks --json --with-epics
        "sources": {"--date": True},  # stdin: JSON list of the day's 專案代號 cells
        "handoff-missing": {"--date": True},
        "set-tools": {"--code": True, "--pm": False, "--notion": False},  # on | off
        "sync-tools": {},
    }
    for name, options in specs.items():
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--start", default=None if name == "init" else ".")
        for option, required in options.items():
            command.add_argument(option, required=required)
        if name == "register":
            command.add_argument("--pm-enabled", action="store_true")
            command.add_argument("--notion-enabled", action="store_true")
    return parser


def _run(args: argparse.Namespace) -> Dict[str, Any]:
    if args.command == "resolve":
        return {"identity": resolve(Path(args.start), args.code)}
    if args.command == "init":
        return init(Path(args.hub), Path(args.start) if args.start else None)
    if args.command == "detect":
        return detect(Path(args.start))
    if args.command == "register":
        return register(args.code, args.name, Path(args.root), args.pm_enabled, args.notion_enabled)
    if args.command == "set-tools":
        switch = {"on": True, "off": False, None: None}
        if args.pm not in switch or args.notion not in switch:
            raise HubError("bad_input")
        return set_tools(args.code, switch[args.pm], switch[args.notion])
    if args.command == "sync-tools":
        return sync_tools()
    if args.command == "handoff-missing":
        if not DAY.fullmatch(args.date):
            raise HubError("bad_input")
        return {"date": args.date, "handoff_missing": handoff_missing(args.date, Path(args.start))}
    if args.command in ("learn-codes", "sources"):
        try:
            data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        except ValueError:
            raise HubError("bad_input") from None
        if args.command == "learn-codes":
            return learn_codes(args.code, data)
        if not isinstance(data, list) or not DAY.fullmatch(args.date):
            raise HubError("bad_input")
        return sources(args.date, data)
    return add_worktree(args.code, Path(args.path))


def main(argv: List[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        result, status = _run(args), 0
    except (HubError, ps.SettingsError) as e:
        result, status = {"error": e.code, "message": str(e)}, 2
    except OSError:
        result, status = {"error": "io", "message": ps.MESSAGES["io"]}, 2
    except Exception as e:  # never let a traceback (which shows the install path) reach the user
        if type(e).__name__ == "LockError":  # pm_lock is imported late (it imports this module)
            result, status = {"error": e.code, "message": str(e)}, 2
        else:
            result, status = {"error": "unexpected", "message": type(e).__name__}, 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
