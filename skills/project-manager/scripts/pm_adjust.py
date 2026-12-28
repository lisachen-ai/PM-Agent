"""
Batch plan adjustment: validate a confirmed change list, preview it per sheet, write it.
Usage:
  python3 pm.py adjust preview [--start FOLDER] --changes-file FILE
    Prints {"errors": [{"index", "error"}], "preview": {sheet: [lines]}}; an unreadable 🏃 Sprint 計畫 gives
    one error `sprint_format_unknown` with index -1.
  python3 pm.py adjust apply [--start FOLDER] --changes-file FILE
    Prints {"written", "not_written", "error", "changed", "sync_lines"}; exit 2 when `error` is set.
FILE is a UTF-8 JSON list; each item is one of
  {"op": "update", "id": "TK-7", "fields": {"due_date": "2026-12-24", "assignee": "Amy", ...}}
  {"op": "add", "task": {"id", "parent_id", "type", "title", "assignee", "story_points", "sprint",
                         "start_date", "due_date"}}
  {"op": "delete", "id": "TK-9"}   (deletes the task's row; its work-log rows stay)
Write order: the changed cells of 📋 任務列表 (a cell diff, plus the Epic rollup; 🏃 Sprint 計畫 and the dashboard
when the sync step changes them, see pm_sync) in one call; one format call (deleted rows, task-list and Sprint
formatting); then a 📈 甘特圖 rebuild only when its rows or weeks no longer match the task list.
The result also carries "sprint_completed" (the current Sprint when these changes finish its last open task)
and "next_sprint" (the next Sprint number when sprint_completed is set), else None.
"""
import datetime
import json
from pathlib import Path

from pm_config import ProjectError, clear_cache, option_value
from pm_constants import (
    ADJUST_EMPTY_VALUE,
    ADJUST_FIELD_LABELS,
    ADJUST_GANTT_FIELDS,
    ADJUST_LINE_ADD,
    ADJUST_LINE_DELETE,
    ADJUST_LINE_GANTT,
    ADJUST_LINE_SPRINT_ADD,
    ADJUST_LINE_SPRINT_MOVE,
    ADJUST_LINE_SPRINT_REMOVE,
    ADJUST_WARN_BLOCKED,
    ADJUST_WARN_SEPARATOR,
    ADJUST_WARN_SUBTASKS,
    ADJUST_UPDATE_FIELDS,
    DASHBOARD_SHEET,
    EPIC_TYPE,
    GANTT_SHEET,
    SPRINT_SHEET,
    TASK_FIELD_HEADERS,
    SUBTASK_SHEET,
    TASK_SHEET,
    TASK_STATUSES,
)
from pm_format_tasks import build_task_list_format_requests, done_cells, task_to_row
from pm_gantt_refresh import gantt_needs_rebuild, gantt_steps
from pm_rollup import apply_epic_rollup
from pm_sync import NO_COMPLETION, completion_fields, current_sprint, page_kind, plan_sync, sync_format, sync_sheets
from pm_write import Step, diff_payload, failed, run_steps
from sheet_schema import (get_cell, get_headers, quote_sheet, rows_to_dicts, safe_date, set_cell, split_ids,
                          require_task_headers)
from sheets_api import SheetsClient, make_delete_rows_request

OPS = ("update", "add", "delete")
DATE_FIELDS = ("start_date", "due_date")
SPRINT_FIELDS = {"sprint", "title"}  # the fields the Sprint plan page shows


# --- validation -------------------------------------------------------------------------


def _is_date(value) -> bool:
    try:
        return len(str(value)) == 10 and bool(datetime.date.fromisoformat(str(value)))
    except ValueError:
        return False


def _member_names(members: list) -> set:
    return {m["name"] if isinstance(m, dict) else str(m) for m in members}


def _field_error(fields: dict, names: set):
    """The first problem in a set of task fields, or None."""
    for key, value in fields.items():
        if key == "assignee" and value and any(n.strip() not in names for n in str(value).split(",")):
            return "not_member"
        if key in DATE_FIELDS and value and not _is_date(value):
            return "bad_date"
        if key == "sprint" and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
            return "bad_field"
        if key == "status" and value not in TASK_STATUSES:
            return "bad_field"
        if key == "story_points" and value != "" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return "bad_field"
    return None


def _dates_reversed(task: dict, fields: dict) -> bool:
    start = safe_date(fields.get("start_date", task.get(TASK_FIELD_HEADERS["start_date"], "")))
    due = safe_date(fields.get("due_date", task.get(TASK_FIELD_HEADERS["due_date"], "")))
    return bool(start and due and due < start)


def _change_error(change, tasks: dict, names: set):
    """The error code of one change against the task state so far (tasks: {id: row dict}), or None.
    A valid change is applied to `tasks` so later changes see it."""
    if not isinstance(change, dict) or change.get("op") not in OPS:
        return "bad_field"
    op = change["op"]
    if op == "add":
        task = change.get("task")
        if not isinstance(task, dict) or not task.get("id") or not task.get("title"):
            return "bad_field"
        if task["id"] in tasks:
            return "id_exists"
        fields = {k: v for k, v in task.items() if k in ADJUST_UPDATE_FIELDS}
        error = _field_error(fields, names) or ("due_before_start" if _dates_reversed({}, fields) else None)
        if not error:
            tasks[task["id"]] = {TASK_FIELD_HEADERS[k]: v for k, v in task.items() if k in TASK_FIELD_HEADERS}
        return error
    if change.get("id") not in tasks:
        return "unknown_id"
    if op == "delete":
        del tasks[change["id"]]
        return None
    fields = change.get("fields")
    if not isinstance(fields, dict) or not fields or any(k not in ADJUST_UPDATE_FIELDS for k in fields):
        return "bad_field"
    task = tasks[change["id"]]
    error = _field_error(fields, names) or ("due_before_start" if _dates_reversed(task, fields) else None)
    if not error:
        task.update({TASK_FIELD_HEADERS[k]: v for k, v in fields.items()})
    return error


def validate(tasks_raw: list, changes: list, members: list) -> list:
    """[{"index", "error"}] for every change that cannot be applied; [] when the whole list is valid."""
    if not isinstance(changes, list):
        return [{"index": 0, "error": "bad_field"}]
    tasks = {t.get("ID", ""): dict(t) for t in rows_to_dicts(tasks_raw)}
    epics = {i for i, t in tasks.items() if t.get("Type") == EPIC_TYPE}
    names = _member_names(members)
    errors = []
    for index, change in enumerate(changes):
        error = _change_error(change, tasks, names)
        if error:
            errors.append({"index": index, "error": error})
    deleted = [i for i, c in enumerate(changes) if isinstance(c, dict) and c.get("op") == "delete"]
    for index in deleted:
        epic = changes[index].get("id")
        if epic in epics and any(t.get("Parent ID") == epic for t in tasks.values()):
            errors.append({"index": index, "error": "epic_has_tasks"})
    return sorted(errors, key=lambda e: e["index"])


# --- preview ----------------------------------------------------------------------------


def affected_sheets(changes: list, tasks_raw: list = None, gantt_raw: list = None) -> list:
    """The sheets a valid change list writes, in write order. The Sprint plan only when a task is added or
    deleted or a sprint or title changes (its other cells are formulas). The Gantt chart only when it needs a
    rebuild for the rows after the changes; without `tasks_raw` and `gantt_raw` to check, only when a task is
    added or deleted."""
    structural = any(c["op"] in ("add", "delete") for c in changes)
    touched = {k for c in changes if c["op"] == "update" for k in c["fields"]}
    sheets = [TASK_SHEET] + ([SPRINT_SHEET] if structural or touched & SPRINT_FIELDS else [])
    if tasks_raw and gantt_raw is not None:
        rebuild = gantt_needs_rebuild([tasks_raw[0]] + apply_changes(tasks_raw, changes), gantt_raw)
    else:
        rebuild = structural
    return sheets + ([GANTT_SHEET] if rebuild else [])


def _show(field: str, value) -> str:
    if value in ("", None):
        return ADJUST_EMPTY_VALUE
    day = safe_date(value) if field in DATE_FIELDS else None
    if day:
        return f"{day.month}/{day.day}"
    return str(value)


def _update_line(task: dict, change: dict) -> str:
    parts = []
    for field, new in change["fields"].items():
        old = task.get(TASK_FIELD_HEADERS[field], "")
        parts.append(f"{ADJUST_FIELD_LABELS[field]} {_show(field, old)} → {_show(field, new)}")
    return f"{change['id']} {task.get('Title', '')}：{'、'.join(parts)}"


def _sprint_line(task: dict, change: dict):
    old = str(task.get("Sprint", "")).strip()
    if change["op"] == "add":
        new = change["task"].get("sprint")
        return ADJUST_LINE_SPRINT_ADD.format(id=change["task"]["id"], new=new) if new else None
    if change["op"] == "delete":
        return ADJUST_LINE_SPRINT_REMOVE.format(id=change["id"], old=old) if old else None
    if "sprint" in change["fields"] and str(change["fields"]["sprint"]) != old:
        return ADJUST_LINE_SPRINT_MOVE.format(id=change["id"], old=old or ADJUST_EMPTY_VALUE, new=change["fields"]["sprint"])
    return None


def _gantt_id(change: dict):
    if change["op"] == "add":
        return change["task"]["id"]
    if change["op"] == "delete" or set(change["fields"]) & set(ADJUST_GANTT_FIELDS):
        return change["id"]
    return None


def _leftover_warnings(task_id: str, tasks: dict, subtasks_raw: list, deleted: set) -> list:
    """Warning lines for what a deleted task leaves behind: its subtasks and the tasks blocked by it."""
    lines = []
    subtask_ids = [s.get("Subtask ID", "") for s in rows_to_dicts(subtasks_raw) if s.get("Task ID") == task_id]
    if subtask_ids:
        lines.append(ADJUST_WARN_SUBTASKS.format(id=task_id, ids=ADJUST_WARN_SEPARATOR.join(subtask_ids)))
    blockers = [i for i, t in tasks.items() if i not in deleted and task_id in split_ids(t.get("Blocked By"))]
    if blockers:
        lines.append(ADJUST_WARN_BLOCKED.format(id=task_id, ids=ADJUST_WARN_SEPARATOR.join(blockers)))
    return lines


def preview(tasks_raw: list, changes: list, subtasks_raw: list = None, sprint_raw: list = None,
            dashboard_raw: list = None, fallback_current: int = 1, gantt_raw: list = None) -> dict:
    """{sheet: [zh-TW lines]} for each sheet that changes. Expects a list that passed `validate`.
    `subtasks_raw` (🔧 子任務清單 rows) lets a delete warn about the subtasks it leaves behind.
    `sprint_raw` (🏃 Sprint 計畫 rows) adds the sync's own lines under that sheet; an unknown page
    format raises ProjectError("sprint_format_unknown"). `gantt_raw` (📈 甘特圖 rows) lets the preview list the
    chart only when it needs a rebuild. A sheet without a line is left out."""
    tasks = {t.get("ID", ""): t for t in rows_to_dicts(tasks_raw)}
    deleted = {c["id"] for c in changes if c["op"] == "delete"}
    sheets = affected_sheets(changes, tasks_raw, gantt_raw)
    lines = {sheet: [] for sheet in sheets}
    for change in changes:
        task = tasks.get(change.get("id"), {})
        if change["op"] == "add":
            lines[TASK_SHEET].append(ADJUST_LINE_ADD.format(id=change["task"]["id"], title=change["task"]["title"]))
        elif change["op"] == "delete":
            lines[TASK_SHEET].append(ADJUST_LINE_DELETE.format(id=change["id"], title=task.get("Title", "")))
            lines[TASK_SHEET].extend(_leftover_warnings(change["id"], tasks, subtasks_raw or [], deleted))
        else:
            lines[TASK_SHEET].append(_update_line(task, change))
        sprint_line = _sprint_line(task, change)
        if sprint_line and SPRINT_SHEET in lines:
            lines[SPRINT_SHEET].append(sprint_line)
    if sprint_raw is not None and SPRINT_SHEET in lines:
        sync = plan_sync([tasks_raw[0]] + apply_changes(tasks_raw, changes), sprint_raw, dashboard_raw or [],
                         fallback_current)
        lines[SPRINT_SHEET].extend(sync.lines)
    if GANTT_SHEET in lines:
        ids = list(dict.fromkeys(i for i in map(_gantt_id, changes) if i))
        lines[GANTT_SHEET].append(ADJUST_LINE_GANTT.format(ids="、".join(ids)))
    return {sheet: sheet_lines for sheet, sheet_lines in lines.items() if sheet_lines}


# --- apply ------------------------------------------------------------------------------


def _cell_value(field: str, value) -> str:
    return str(value) if field == "sprint" else value


def _changed_rows(tasks_raw: list, changes: list, today: str = "") -> tuple:
    """(rows, deleted): the data rows with the changes applied in place and added rows at the end; the rows of
    deleted tasks stay where they were and their indexes are in `deleted`."""
    today = today or datetime.date.today().isoformat()
    headers = get_headers(tasks_raw, TASK_SHEET)
    rows = [list(r) for r in tasks_raw[1:]]
    deleted = set()
    for change in changes:
        if change["op"] == "add":
            task = dict(change["task"])
            if "sprint" in task:
                task["sprint"] = str(task["sprint"])
            rows.append(task_to_row(task, headers))
            continue
        index = next(i for i, r in enumerate(rows) if i not in deleted and get_cell(r, headers, "ID") == change["id"])
        if change["op"] == "delete":
            deleted.add(index)
            continue
        for field, value in change["fields"].items():
            set_cell(rows[index], headers, TASK_SHEET, TASK_FIELD_HEADERS[field], _cell_value(field, value))
        for header, value in done_cells(change["fields"].get("status"), today).items():
            if header in headers:
                set_cell(rows[index], headers, TASK_SHEET, header, value)
    apply_epic_rollup(headers, [r for i, r in enumerate(rows) if i not in deleted])
    return rows, deleted


def apply_changes(tasks_raw: list, changes: list, today: str = "") -> list:
    """The task list's data rows after the changes: edited in place, added at the end, deleted dropped, Epic
    rows rolled up. A status that becomes Done also sets the actual end date to `today` (default: the real today)."""
    rows, deleted = _changed_rows(tasks_raw, changes, today)
    return [r for i, r in enumerate(rows) if i not in deleted]


def apply(client, cfg: dict, changes: list, data: dict = None, before: list = None,
          sync_new_only: bool = False) -> dict:
    """Re-read (unless the caller passes rows it has just read), re-validate, then write in order;
    see the module docstring. `before` is the task rows as they were before the caller folded an edit into
    `data`'s task rows (default: the rows in `data`); it is also the baseline of the cell diff, so the folded edit is written. The sync runs only
    when the Sprint page is affected; an unknown page format then stops the command before any write.
    `sync_new_only=True` (the `update` command, which shows no confirmation screen) skips the sync when the page
    is not new-format. The result carries `sync_lines`: what the sync changed on the Sprint page ([] when it
    did not run)."""
    data = data or client.batch_read([TASK_SHEET, SPRINT_SHEET, GANTT_SHEET, DASHBOARD_SHEET])
    tasks_raw = data[TASK_SHEET]
    require_task_headers(tasks_raw)
    if not tasks_raw:
        return {**failed("no_tasks", [], [TASK_SHEET]), "changed": 0, "sync_lines": [], **NO_COMPLETION}
    errors = validate(tasks_raw, changes, cfg["members"])
    if errors:
        malformed = any(e["error"] == "bad_field" for e in errors)
        sheets = [TASK_SHEET] if malformed else affected_sheets(changes)
        return {**failed(errors[0]["error"], [], sheets), "changed": 0, "sync_lines": [], **NO_COMPLETION}

    headers = get_headers(tasks_raw, TASK_SHEET)
    changed_rows, deleted = _changed_rows(tasks_raw, changes)  # deleted rows stay in place: indexes are pre-delete
    rows = [r for i, r in enumerate(changed_rows) if i not in deleted]
    task_values = [headers] + rows
    run_sync = SPRINT_SHEET in affected_sheets(changes) and not (sync_new_only and page_kind(data[SPRINT_SHEET]) != "new")
    sync = plan_sync(task_values, data[SPRINT_SHEET], data[DASHBOARD_SHEET], cfg["current_sprint"]) \
        if run_sync else None  # else the page is not touched, whatever its format
    current = sync.current if sync else current_sprint(data[SPRINT_SHEET], cfg["current_sprint"])
    sheets = [TASK_SHEET] + (sync_sheets(sync) if sync else [])
    sheet_ids = client.sheet_ids()

    updates = diff_payload(TASK_SHEET, headers, before or tasks_raw, [headers] + changed_rows,
                           literal_text=True) + (sync.updates if sync else [])
    task_id = sheet_ids[TASK_SHEET]
    delete_rows = [make_delete_rows_request(task_id, i + 1, i + 2) for i in sorted(deleted, reverse=True)]
    task_format = delete_rows + build_task_list_format_requests(task_values, task_id)

    steps = [
        Step([], lambda: clear_cache(cfg["project_code"])),  # first, so a later failure leaves no stale cache
        Step(sheets, lambda: client.multi_sheet_write(updates)),
        Step([], lambda: client.batch_format(task_format + (sync_format(client, sync) if sync else [])),
             error="delete_failed" if delete_rows else "format_failed"),
    ]
    steps += gantt_steps(client, cfg, task_values, data[GANTT_SHEET])
    result = run_steps(steps)
    if result["written"] == []:
        return {**result, "changed": 0, "sync_lines": [], **NO_COMPLETION}
    return {**result, "changed": len(changes), "sync_lines": sync.lines if sync else [], **completion_fields(before or tasks_raw, task_values, current, data[SPRINT_SHEET])}


# --- CLI --------------------------------------------------------------------------------


def _read_changes(args: list) -> list:
    path = option_value(args, "--changes-file")
    if not path:
        raise ProjectError("bad_input")
    changes = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(changes, list) or not changes:
        raise ProjectError("bad_input")
    return changes


def run(cfg: dict, action: str = "", *args):
    changes = _read_changes(list(args))
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    if action == "apply":
        return apply(client, cfg, changes)
    if action != "preview":
        raise ProjectError("bad_input")
    data = client.batch_read([TASK_SHEET, SUBTASK_SHEET, SPRINT_SHEET, DASHBOARD_SHEET, GANTT_SHEET])
    tasks_raw = data[TASK_SHEET]
    require_task_headers(tasks_raw)
    errors = validate(tasks_raw, changes, cfg["members"])
    shown = {}
    if not errors:
        try:
            shown = preview(tasks_raw, changes, data[SUBTASK_SHEET], data[SPRINT_SHEET], data[DASHBOARD_SHEET],
                            cfg["current_sprint"], data[GANTT_SHEET])
        except ProjectError as e:  # an unreadable Sprint page is reported like a validation error, index -1
            errors = [{"index": -1, "error": e.code}]
    result = {"errors": errors, "preview": shown}
    print(json.dumps(result, ensure_ascii=False))
    return None
