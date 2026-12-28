"""Read and write pm-agent settings, shared by every skill in this plugin.

Two layers of plain JSON. The project layer wins when both hold a key:
  global   {global_dir}/settings.json          for every project on this computer
  project  {project root}/.pm-agent/settings.json
Keys and tokens never go here; see pm_secrets.py.
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

DIR_NAME = ".pm-agent"
FILE_NAME = "settings.json"
PROGRESS_DIR = "progress"
JOURNAL_DIR = "journal"
# The only workday state keys other skills may read; anything else stays out of AI context.
WORKDAY_KEYS = ("date", "status", "started_at", "journal_file")
HOME_ENV = "PM_AGENT_HOME"
GLOBAL = "global"
PROJECT = "project"

# key -> (layers it may live in, skills that may write it)
RULES = {
    "default_skills.prototype": ((GLOBAL,), ("requirement",)),
    "default_skills.development": ((GLOBAL,), ("requirement",)),
    "timezone": ((PROJECT, GLOBAL), ("notion-projects",)),
    "notion.home_page_id": ((GLOBAL,), ("notion-projects",)),
    "notion.projects_ds_id": ((GLOBAL,), ("notion-projects",)),
    "notion.tasks_ds_id": ((GLOBAL,), ("notion-projects",)),
    "notion.template_version": ((GLOBAL,), ("notion-projects",)),
    "notion.domains": ((GLOBAL,), ("notion-projects",)),
    "project_code": ((PROJECT,), ("notion-projects", "project-manager")),
    "detail_sheet": ((PROJECT,), ("project-manager", "work-journal")),
    "members": ((PROJECT,), ("project-manager",)),
    "me": ((PROJECT,), ("project-manager",)),
    "project_name": ((PROJECT,), ("project-manager",)),
    "current_sprint": ((PROJECT,), ("project-manager",)),
    "story_point_scale": ((PROJECT,), ("project-manager",)),
    "work_calendar": ((PROJECT,), ("project-manager",)),
    "notion_project_id": ((PROJECT,), ("notion-projects",)),
    # The hub folder that keeps every registered project's journal and progress (see pm_hub.py).
    "hub_root": ((GLOBAL,), ("work-journal",)),
    # True when the user chose to keep this project's records in the project, outside the hub.
    "hub_opt_out": ((PROJECT,), ("work-journal",)),
}

# Keys not listed here hold text.
TYPES = {
    "detail_sheet": bool,
    "members": list,
    "notion.template_version": int,
    "notion.domains": list,
    "current_sprint": int,
    "story_point_scale": list,
    "work_calendar": dict,
    "hub_opt_out": bool,
}

RESERVED_DOMAIN = "未分類"  # kept for capture; never a configured domain

MESSAGES = {
    "unknown_key": "沒有這個設定項目",
    "wrong_scope": "這個項目不能存在這一層設定",
    "not_owner": "這個 skill 不負責寫這個項目",
    "corrupt": "設定檔格式壞了，已停止，原檔沒有更動",
    "no_project": "找不到專案設定，請先確認專案根目錄",
    "home_not_project": "這個資料夾放的是全域設定，不能當作專案根目錄",
    "bad_value": "設定值的格式不對，沒有儲存",
    "io": "設定檔無法讀寫，請檢查資料夾權限",
}


class SettingsError(Exception):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(message or MESSAGES.get(code, code))


def global_dir() -> Path:
    custom = os.environ.get(HOME_ENV)
    return Path(custom).expanduser() if custom else Path.home() / DIR_NAME


def _same(a: Path, b: Path) -> bool:
    """Same place on disk, also when the two paths differ in letter case."""
    if a.exists() and b.exists():
        return a.samefile(b)
    return a.resolve() == b.resolve()


def _holds_global_dir(folder: Path) -> bool:
    return _same(folder, Path.home()) or _same(folder / DIR_NAME, global_dir())


def progress_dir(root: Path) -> Path:
    """Where progress-tracker keeps handoffs, the index and the decision log."""
    return Path(root) / DIR_NAME / PROGRESS_DIR


def journal_dir(root: Path) -> Path:
    """Where work-journal keeps one journal per day and the workday state file."""
    return Path(root) / DIR_NAME / JOURNAL_DIR


def workday_state_file(root: Path) -> Path:
    """Written by work-journal when a workday starts; read by other skills.

    JSON keys other skills rely on: date (YYYY-MM-DD), status ("active" while open),
    started_at (HH:MM), journal_file (path of today's journal).
    """
    return journal_dir(root) / "state.json"


def find_project_root(start: Path) -> Optional[Path]:
    here = Path(start).resolve()
    for folder in (here, *here.parents):
        if (folder / DIR_NAME).is_dir() and not _holds_global_dir(folder):
            return folder
    return None


def init_project(root: Path) -> Path:
    root = Path(root).resolve()
    if _holds_global_dir(root):
        raise SettingsError("home_not_project")
    folder = root / DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        write_text_atomic(ignore, "*\n")
    return folder


def write_text_atomic(path: Path, text: str, private: bool = False) -> None:
    """Replace path in one step, so a failure half-way leaves the old file intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp creates the file readable by this user only (mode 600 on POSIX).
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if not private and os.name == "posix":
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass  # report the first error, not the failed clean-up
        raise


def _file(scope: str, start: Path) -> Optional[Path]:
    if scope == GLOBAL:
        return global_dir() / FILE_NAME
    root = find_project_root(start)
    return root / DIR_NAME / FILE_NAME if root else None


def _load(path: Optional[Path]) -> Dict[str, Any]:
    if path is None or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise SettingsError("corrupt") from None
    if not isinstance(data, dict):
        raise SettingsError("corrupt")
    return data


def _rule(key: str):
    if key not in RULES:
        raise SettingsError("unknown_key")
    return RULES[key]


def _parent(data: Dict[str, Any], key: str, create: bool = False) -> Dict[str, Any]:
    """The dict that directly holds the last part of a dotted key."""
    for part in key.split(".")[:-1]:
        data = data.setdefault(part, {}) if create else data.get(part, {})
        if not isinstance(data, dict):
            raise SettingsError("corrupt")
    return data


def get(key: str, start: Path) -> Any:
    scopes, _ = _rule(key)
    for scope in (PROJECT, GLOBAL):
        if scope in scopes:
            value = _parent(_load(_file(scope, start)), key).get(key.split(".")[-1])
            if value is not None:
                return value
    return None


def _check(owner: str, scope: str, key: str, value: Any) -> None:
    scopes, owners = _rule(key)
    if scope not in scopes:
        raise SettingsError("wrong_scope")
    if owner not in owners:
        raise SettingsError("not_owner")
    if type(value) is not TYPES.get(key, str):
        raise SettingsError("bad_value")
    if key == "hub_root" and not Path(value).is_absolute():
        raise SettingsError("bad_value")
    if key == "notion.domains" and (
        not value
        or any(type(d) is not str or not d.strip() or d != d.strip() or d == RESERVED_DOMAIN for d in value)
        or len(set(value)) != len(value)
    ):
        raise SettingsError("bad_value")


def put_many(owner: str, scope: str, values: Dict[str, Any], start: Path) -> None:
    """Validate every pair first, then save them in one atomic write; siblings stay."""
    for key, value in values.items():
        _check(owner, scope, key, value)
    path = _file(scope, start)
    if path is None:
        raise SettingsError("no_project")
    data = _load(path)
    for key, value in values.items():
        _parent(data, key, create=True)[key.split(".")[-1]] = value
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def put(owner: str, scope: str, key: str, value: Any, start: Path) -> None:
    _check(owner, scope, key, value)
    path = _file(scope, start)
    if path is None:
        raise SettingsError("no_project")
    data = _load(path)
    _parent(data, key, create=True)[key.split(".")[-1]] = value
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pm_settings.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, options in {
        "paths": (),
        "init-project": (),
        "get": ("--key",),
        "put": ("--owner", "--scope", "--key", "--value-json"),
    }.items():
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--start", default=".")
        for option in options:
            command.add_argument(option, required=True)
    return parser


def _run(args: argparse.Namespace) -> Dict[str, Any]:
    start = Path(args.start)
    if args.command == "paths":
        root = find_project_root(start)
        return {
            "global_dir": str(global_dir()),
            "project_root": str(root) if root else None,
            "progress_dir": str(progress_dir(root)) if root else None,
            "journal_dir": str(journal_dir(root)) if root else None,
        }
    if args.command == "init-project":
        return {"created": str(init_project(start))}
    if args.command == "get":
        return {"key": args.key, "value": get(args.key, start)}
    try:
        value = json.loads(args.value_json)
    except ValueError:
        raise SettingsError("bad_value") from None
    put(args.owner, args.scope, args.key, value, start)
    return {"saved": args.key}


def main(argv: List[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        result, status = _run(args), 0
    except SettingsError as e:
        result, status = {"error": e.code, "message": str(e)}, 2
    except OSError:
        result, status = {"error": "io", "message": MESSAGES["io"]}, 2
    except Exception as e:  # never let a traceback (which shows the install path) reach the user
        result, status = {"error": "unexpected", "message": type(e).__name__}, 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
