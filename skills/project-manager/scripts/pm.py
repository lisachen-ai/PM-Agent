"""Single entry point for every project-manager command.

Usage: python3 pm.py <subcommand> [--start FOLDER] [args...]
Prints UTF-8 text or JSON. Exit status: 0 done, 1 unknown subcommand or missing arguments,
2 any failure: a setup problem or a failed run (JSON {"ok": false, "error", "message"}).
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "shared"))
sys.path.insert(0, str(HERE))

from pm_constants import PROJECT_MESSAGES, TASK_SHEET  # noqa: E402


def _print_json(payload: dict) -> None:
    sys.stdout.buffer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))


def _exit_missing(code: str) -> None:
    _print_json({"ok": False, "error": code, "message": PROJECT_MESSAGES[code]})
    sys.exit(2)


try:
    import pm_settings  # noqa: E402,F401
except ImportError:
    _exit_missing("missing_shared")

try:
    from pm_write import error_code  # noqa: E402
    from sheets_api import SheetsClient  # noqa: E402
except ImportError:
    _exit_missing("missing_dependency")

from pm_config import (  # noqa: E402
    ProjectError,
    create_secret_template,
    load_project,
    open_in_editor,
    option_value,
    secrets_ready,
)
import pm_tasks  # noqa: E402

SUBCOMMAND_MAP = {
    "init": "pm_init",
    "standup": "pm_standup",
    "update": "pm_update",
    "plan": "pm_plan",
    "eod": "pm_eod",
    "client-sheet": "pm_client_sheet",
    "calendar": "pm_calendar",
    "tag-client": "pm_tag_client",
    "gantt-refresh": "pm_gantt_refresh",
    "tasks": "pm_tasks",
    "subtasks": "pm_subtasks",
    "members": "pm_members",
    "adjust": "pm_adjust",
    "sync": "pm_sync",
    "current-sprint": "pm_sync",
}
SETUP_COMMANDS = ("status", "secret-file", "check")


def run_module(module_name: str, cfg: dict, args: list) -> None:
    """Import a module and call its run(cfg, *args). Error details never reach the output.

    A write command returns {"written", "not_written", "error", ...}: it is printed as JSON
    and the exit status is 2 when `error` is set.
    """
    try:
        result = __import__(module_name).run(cfg, *args)
    except ProjectError:
        raise
    except Exception as e:  # noqa: BLE001 - mapped to a fixed code by its class
        raise ProjectError(error_code(e)) from None
    if isinstance(result, dict) and "written" in result:
        _print_json({"ok": not result["error"], **result})
        if result["error"]:
            sys.exit(2)


def _status(start: str) -> dict:
    try:
        cfg = load_project(Path(start), need_sheet=False)
    except ProjectError:
        return {"set_up": False, "connected": False}
    return {"set_up": True, "connected": secrets_ready(cfg["project_code"])}


def _check(start: str, sheet_name: str) -> dict:
    cfg = load_project(Path(start))
    try:
        client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
        rows = client.batch_read([sheet_name])[sheet_name]
    except OSError as e:
        raise ProjectError(error_code(e)) from None
    except Exception:
        raise ProjectError("sheet_error") from None
    return {"ok": True, "count": max(0, len(rows) - 1)}


def _needs_sheet(subcommand: str, extra_args: list) -> bool:
    """Only the members preview and the calendar work without the Google Sheet."""
    return subcommand != "calendar" and not (subcommand == "members" and extra_args[:1] == ["preview"])


def _load_for_command(subcommand: str, start: str, extra_args: list) -> dict:
    """Load the project; secrets are read only when the command needs the Sheet."""
    if subcommand == "tasks":
        cfg = load_project(Path(start), need_sheet=False)
        if "--mine" in extra_args and not (cfg.get("me") or "").strip():
            raise ProjectError("no_me")  # fail before any secrets are needed
        if pm_tasks.cache_is_enough(cfg, tuple(extra_args)):
            return cfg
    return load_project(Path(start), need_sheet=_needs_sheet(subcommand, extra_args))


def dispatch(subcommand: str, start: str, extra_args: list) -> None:
    if subcommand not in SUBCOMMAND_MAP and subcommand not in SETUP_COMMANDS:
        print(f"❌ Unknown subcommand: '{subcommand}'", file=sys.stderr)
        sys.exit(1)
    try:
        if subcommand == "status":
            _print_json(_status(start))
        elif subcommand == "secret-file":
            cfg = load_project(Path(start), need_sheet=False)
            path = create_secret_template(cfg["project_code"])
            if "--print" in extra_args:  # for the user's own terminal only
                print(path)
            elif open_in_editor(path):
                _print_json({"ok": True, "opened": True})
            else:
                message = PROJECT_MESSAGES["cannot_open"].format(
                    python="py" if sys.platform == "win32" else "python3",
                    script=Path(__file__).resolve(), start=Path(start).resolve())
                _print_json({"ok": False, "error": "cannot_open", "message": message})
                sys.exit(2)
        elif subcommand == "check":
            _print_json(_check(start, extra_args[0] if extra_args else TASK_SHEET))
        else:
            cfg = _load_for_command(subcommand, start, extra_args)
            if subcommand == "standup":
                user = option_value(extra_args, "--user")
                extra_args = [user] if user else []
            if subcommand == "current-sprint":
                extra_args = ["current-sprint"] + list(extra_args)
            run_module(SUBCOMMAND_MAP[subcommand], cfg, extra_args)
    except ProjectError as e:
        _print_json({"ok": False, "error": e.code, "message": str(e)})
        sys.exit(2)
    except OSError:
        _exit_missing("file_error")


def split_start(argv: list) -> tuple:
    """(start folder, remaining args) with `--start FOLDER` taken out of argv."""
    start, rest, i = ".", [], 0
    while i < len(argv):
        if argv[i] == "--start" and i + 1 < len(argv):
            start, i = argv[i + 1], i + 2
        else:
            rest.append(argv[i])
            i += 1
    return start, rest


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 pm.py <subcommand> [--start FOLDER] [args...]")
        sys.exit(1)
    start_folder, rest_args = split_start(sys.argv[2:])
    dispatch(sys.argv[1], start_folder, rest_args)
