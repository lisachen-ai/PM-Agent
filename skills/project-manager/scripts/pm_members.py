"""
Team members and who "me" is: parse, preview, save and write them to the Sheet.
Usage:
  python3 pm.py members preview [--start FOLDER] --text-file FILE
    Prints {"added": [...], "role_changed": [...], "removed": [...]} against the saved members.
  python3 pm.py members apply [--start FOLDER] --text-file FILE --me NAME
    Writes the members sheet and the assignee dropdowns, then saves the members and `me`.
    Prints {"written", "not_written", "error"}.
FILE holds one member per line as `姓名 - 角色` (UTF-8). Renaming is refused: tasks reference names.
"""
import json
import re
from pathlib import Path

import pm_settings
from pm_constants import GANTT_SHEET, MEMBER_SHEET, TASK_SHEET
from pm_config import ProjectError, option_value
from pm_format_members import build_member_rows, member_format_requests
from pm_init import build_assignee_validation_request
from pm_write import Step, run_steps
from sheets_api import SheetsClient

OWNER = "project-manager"
DASH = re.compile(r"[-－—]")
MEMBER_COLUMNS = 10
DROPDOWN_SHEETS = [TASK_SHEET, GANTT_SHEET]


def parse_members(text: str) -> list:
    """One member per non-empty line, split on the first dash. ValueError("bad_line" | "duplicate")."""
    members = []
    for line in text.splitlines():
        if not line.strip():
            continue
        dash = DASH.search(line)
        name, role = (line[:dash.start()], line[dash.end():]) if dash else (line, "")
        name, role = name.strip(), role.strip()
        if not name:
            raise ValueError("bad_line")
        if any(m["name"] == name for m in members):
            raise ValueError("duplicate")
        members.append({"name": name, "role": role})
    return members


def save_members(root: Path, members: list, me: str) -> None:
    """Save members and `me` in the project settings; `me` must be one of the members."""
    if me not in [m["name"] for m in members]:
        raise ValueError("me_not_member")
    pm_settings.put(OWNER, "project", "members", members, root)
    pm_settings.put(OWNER, "project", "me", me, root)


def members_preview(old: list, new: list) -> dict:
    """What changes between two member lists. ValueError("name_overlap") when a name holds another's; ValueError("rename_not_supported") when people are both added and removed."""
    lowered = [m["name"].lower() for m in new]
    if any(a != b and a in b for a in lowered for b in lowered):
        raise ValueError("name_overlap")
    old_roles = {m["name"]: m.get("role", "") for m in old}
    new_roles = {m["name"]: m.get("role", "") for m in new}
    added = [m for m in new if m["name"] not in old_roles]
    removed = [m for m in old if m["name"] not in new_roles]
    if added and removed:
        raise ValueError("rename_not_supported")
    role_changed = [
        {"name": n, "old": old_roles[n], "new": r}
        for n, r in new_roles.items()
        if n in old_roles and old_roles[n] != r
    ]
    return {"added": added, "role_changed": role_changed, "removed": removed}


def apply_members(client, cfg: dict, new: list) -> dict:
    """
    Rewrite the members sheet (blank rows pad out removed members) and both assignee dropdowns.
    Returns {"written": [sheet names], "not_written": [sheet names], "error": code or None}; stops at the first error.
    """
    members_preview(cfg["members"], new)  # refuses a rename before anything is written
    sheet_ids = client.sheet_ids()
    if MEMBER_SHEET not in sheet_ids:
        return {"written": [], "not_written": [], "error": None}  # the sheet is built later from the saved members
    blanks = [[""] * MEMBER_COLUMNS for _ in range(max(0, len(cfg["members"]) - len(new)))]
    rows = build_member_rows(new) + blanks
    names = [m["name"] for m in new]
    return run_steps([
        Step([MEMBER_SHEET], lambda: client.multi_sheet_write([{"range": f"'{MEMBER_SHEET}'!A2", "values": rows}])),
        Step(DROPDOWN_SHEETS, lambda: client.batch_format(
            [build_assignee_validation_request(sheet_ids[s], names) for s in DROPDOWN_SHEETS]
            + member_format_requests(sheet_ids[MEMBER_SHEET])  # the rewritten D and I cells keep their percent format
        )),
    ])


def _read_members_file(args: list) -> list:
    path = option_value(args, "--text-file")
    if not path:
        raise ProjectError("bad_input")
    return parse_members(Path(path).read_text(encoding="utf-8-sig"))


def run(cfg: dict, action: str = "preview", *args):
    args = list(args)
    new = _read_members_file(args)
    if action == "preview":
        print(json.dumps(members_preview(cfg["members"], new), ensure_ascii=False))
    elif action == "apply":
        me = option_value(args, "--me") or ""
        if me not in [m["name"] for m in new]:
            raise ValueError("me_not_member")
        client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
        result = apply_members(client, cfg, new)
        if not result["error"]:
            save_members(Path(cfg["project_root"]), new, me)
        return result
    else:
        raise ProjectError("bad_input")
