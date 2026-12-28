"""Tell the AI where this project's progress records live, plus the facts it needs to write one.

Prints one JSON object (UTF-8). With --create, also makes the progress folder,
but only inside a project that already has .pm-agent/. Exit 2 on a settings error.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "shared"))

try:
    import pm_context as pc  # noqa: E402
    import pm_hub  # noqa: E402
    import pm_lock  # noqa: E402
    import pm_settings as ps  # noqa: E402
except ImportError:
    _missing = {"error": "missing_shared", "message": "找不到 pm-agent 的共用程式，請安裝完整的 pm-agent plugin"}
    sys.stdout.buffer.write((json.dumps(_missing, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.exit(2)

HANDOFF = re.compile(r"handoff_\d{4}-\d{2}-\d{2}\.md")


def _latest_handoff(folder: Path) -> Optional[str]:
    if not folder.is_dir():
        return None
    names = sorted(p.name for p in folder.iterdir() if HANDOFF.fullmatch(p.name))
    return str(folder / names[-1]) if names else None


def _workday(root: Path) -> Optional[Dict[str, Any]]:
    path = ps.workday_state_file(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    workday = {key: data[key] for key in ps.WORKDAY_KEYS if key in data}
    journal = workday.pop("journal_file", None)
    if isinstance(journal, str):
        # work-journal stores it relative to the project; anything outside the journal folder is dropped.
        path = (root.resolve() / journal).resolve()
        folder = ps.journal_dir(root.resolve()).resolve()
        if folder in path.parents:
            workday["journal_file"] = str(path)
    return workday


INDEX_HEADER = (
    "# 中控進度總表\n\n"
    "| 專案代號 | 最新交接 | 狀態 | 最後工作日 | 更新者 | 更新時間 |\n"
    "| --- | --- | --- | --- | --- | --- |\n"
)


def _cell(text: str) -> str:
    """One table cell: no line breaks, no column separator."""
    return " ".join(str(text).replace("|", "／").split()) or "—"


def _collect_hub(identity: Dict[str, Any], create: bool, result: Dict[str, Any]) -> Dict[str, Any]:
    hub = Path(identity["hub_root"])
    folder = pm_hub.progress_dir(hub, identity["code"])
    if create:
        ps.init_project(hub)
        folder.mkdir(parents=True, exist_ok=True)
    result.update(
        project_root=identity["root_path"],
        progress_dir=str(folder),
        project_name=identity["name"],
        project_code=identity["code"],
        index_file=str(pm_hub.index_file(hub)),
        latest_handoff=_latest_handoff(folder),
        git=pc.git_info(Path(identity["work_root"])),
        workday=_workday(hub),
        hub={key: identity[key] for key in ("hub_root", "code", "name", "work_root")},
    )
    return result


def write_index_row(start: Path, status: str, updated_by: str) -> Dict[str, Any]:
    """Replace this project's one row in the hub index; every other row stays byte for byte."""
    identity = pm_hub.resolve(start)
    if identity is None:
        raise pm_hub.HubError("not_hub")
    hub, code = Path(identity["hub_root"]), identity["code"]
    now = pc.now(start, [])[0]
    handoff = _latest_handoff(pm_hub.progress_dir(hub, code))
    shown = Path(handoff).relative_to(ps.progress_dir(hub)).as_posix() if handoff else "—"
    row = "| " + " | ".join(_cell(v) for v in (
        code, shown, status, now.strftime("%Y-%m-%d"), updated_by, now.strftime("%Y-%m-%d %H:%M"))) + " |"
    with pm_lock.held(hub, code, updated_by):  # re-read inside the lock: keep rows others just wrote
        return _replace_index_row(hub, code, row)


def _replace_index_row(hub: Path, code: str, row: str) -> Dict[str, Any]:
    path = pm_hub.index_file(hub)
    text = path.read_text(encoding="utf-8") if path.exists() else INDEX_HEADER
    lines, placed = [], False
    for line in text.splitlines():
        cells = line.strip().strip("|").split("|")
        if line.lstrip().startswith("|") and cells[0].strip().casefold() == code.casefold():
            if not placed:
                lines.append(row)
                placed = True
            continue  # an earlier duplicate of this code's row is dropped: one row per code
        lines.append(line)
    if not placed:
        lines.append(row)
    ps.init_project(hub)
    ps.write_text_atomic(path, "\n".join(lines) + "\n")
    return {"index_file": str(path), "row": row}


def collect(start: Path, create: bool) -> Dict[str, Any]:
    warnings: List[str] = []
    now, zone = pc.now(start, warnings)
    result: Dict[str, Any] = {
        "project_root": None, "progress_dir": None, "project_name": None,
        "now": now.strftime("%Y-%m-%d %H:%M"), "today": now.strftime("%Y-%m-%d"),
        "timezone_used": zone, "latest_handoff": None, "git": None, "workday": None, "hub": None,
        "warnings": warnings,
    }
    identity = pm_hub.resolve(start)
    if identity is not None:
        return _collect_hub(identity, create, result)
    root = ps.find_project_root(start)
    if root is None:
        return result
    folder = ps.progress_dir(root)
    if create:
        ps.init_project(root)  # restores a missing .gitignore, so records stay out of git
        folder.mkdir(parents=True, exist_ok=True)
    result.update(
        project_root=str(root),
        progress_dir=str(folder),
        project_name=pc.setting("project_code", start, warnings) or root.name,
        latest_handoff=_latest_handoff(folder),
        git=pc.git_info(root),
        workday=_workday(root),
    )
    return result


def main(argv) -> int:
    parser = argparse.ArgumentParser(prog="context.py", allow_abbrev=False)
    parser.add_argument("--start", default=".")
    parser.add_argument("--create", action="store_true")
    parser.add_argument("--index-status")
    parser.add_argument("--updated-by")
    args = parser.parse_args(argv)
    if (args.index_status is None) != (args.updated_by is None):
        parser.error("--index-status and --updated-by go together")
    try:
        if args.index_status is not None:
            result, status = write_index_row(Path(args.start), args.index_status, args.updated_by), 0
        else:
            result, status = collect(Path(args.start), args.create), 0
    except (ps.SettingsError, pm_hub.HubError, pm_lock.LockError) as e:
        result, status = {"error": e.code, "message": str(e)}, 2
    except OSError:
        result, status = {"error": "io", "message": ps.MESSAGES["io"]}, 2
    except Exception as e:  # never let a traceback (which shows the install path) reach the user
        result, status = {"error": "unexpected", "message": type(e).__name__}, 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
