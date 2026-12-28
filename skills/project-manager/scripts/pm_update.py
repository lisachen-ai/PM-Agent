"""
Batch-updates tasks in Google Sheets.
Usage: python3 pm.py update [--start FOLDER] '<json_updates>'
  json_updates = '[{"id": "TK-3", "status": "Done", "notes": "finished"}]'
  Status, notes and 甲方 are written cell by cell (only the changed cells of 📋 任務列表, with the Epic rows
  rolled up in the same write). For a task in 📋 任務列表, `due`, `start`, `assignee` and `sprint` go through
  the plan adjustment (pm_adjust); the Gantt chart is rebuilt only when its rows or weeks changed.
Prints {"written", "not_written", "error", "skipped", "sprint_completed", "next_sprint"}: the current Sprint
when this update finished its last open task (else None) and the Sprint after it.
"""
import copy
import datetime
import json

import pm_adjust
from pm_constants import (
    DASHBOARD_SHEET,
    DUE_HEADERS,
    GANTT_SHEET,
    STATUS_DONE,
    STATUS_HEADERS,
    SPRINT_SHEET,
    SUBTASK_SHEET,
    TASK_SHEET,
)
from pm_config import ProjectError, read_cache, write_cache
from pm_format_tasks import done_cells
from pm_gantt_refresh import gantt_steps
from pm_rollup import apply_epic_rollup
from pm_sync import NO_COMPLETION, completion_fields, current_sprint
from pm_write import Step, diff_payload, failed, run_steps
from sheets_api import SheetsClient
from sheet_schema import (
    require_task_headers,
    cell_range,
    find_row_by_value,
    first_present,
    get_headers,
    literal_sheet_text,
    optional_col,
    required_col,
    set_cell,
)


def find_task_row(raw: list, task_id: str):
    headers = get_headers(raw, TASK_SHEET)
    id_header = "Subtask ID" if "Subtask ID" in headers else "ID"
    row_num = find_row_by_value(raw, headers, id_header, task_id, TASK_SHEET)
    return None if row_num is None else row_num - 1


def find_gantt_row(gantt_raw: list, task_id: str):
    """Find row in gantt_raw by the ID header."""
    headers = get_headers(gantt_raw, GANTT_SHEET)
    row_num = find_row_by_value(gantt_raw, headers, "ID", task_id, GANTT_SHEET)
    return None if row_num is None else row_num - 1


def _col(headers: list, names: tuple):
    """1-based column of the first of `names` that is a header, or None."""
    name = first_present(headers, names)
    return None if name is None else headers.index(name) + 1


def _sheet_name_for_headers(headers: list) -> str:
    return SUBTASK_SHEET if "Subtask ID" in headers else TASK_SHEET


def _append_update(payload: list, sheet: str, row_num: int, col_num: int, value: str) -> None:
    payload.append({
        "sheet": sheet,
        "range": cell_range(sheet, row_num, col_num),
        "values": [[literal_sheet_text(value)]],
    })


def build_update_payload(raw: list, updates: list, today: str = None) -> list:
    headers = get_headers(raw, TASK_SHEET)
    sheet_name = _sheet_name_for_headers(headers)
    status_col = _col(headers, STATUS_HEADERS)
    notes_col = optional_col(headers, "Notes")
    jifang_col = optional_col(headers, "甲方")
    actual_col = optional_col(headers, "Actual End Date")
    due_col = _col(headers, DUE_HEADERS)

    payload = []
    for u in updates:
        row_idx = find_task_row(raw, u["id"])
        if row_idx is None:
            continue
        sheet_row = row_idx + 1  # 1-indexed

        if "status" in u and status_col:
            _append_update(payload, sheet_name, sheet_row, status_col, u["status"])
        if "due" in u and due_col:
            _append_update(payload, sheet_name, sheet_row, due_col, u["due"] or "")
        if "notes" in u and u["notes"] and notes_col:
            _append_update(payload, sheet_name, sheet_row, notes_col, u["notes"])
        if "jifang" in u and u["jifang"] and jifang_col:
            _append_update(payload, sheet_name, sheet_row, jifang_col, u["jifang"])
        if u.get("status") == STATUS_DONE and today and actual_col:
            _append_update(payload, sheet_name, sheet_row, actual_col, today)
    return payload


def _filter_updates_for_raw(raw: list, updates: list) -> list:
    if not raw:
        return []
    return [u for u in updates if find_task_row(raw, u["id"]) is not None]


def _mutate_cached_rows(raw: list, updates: list, today: str = None) -> None:
    if not raw:
        return
    headers = get_headers(raw, TASK_SHEET)
    sheet_name = _sheet_name_for_headers(headers)
    for u in updates:
        row_idx = find_task_row(raw, u["id"])
        if row_idx is None:
            continue
        row = raw[row_idx]
        if "status" in u:
            status_header = first_present(headers, STATUS_HEADERS)
            if status_header:
                set_cell(row, headers, sheet_name, status_header, u["status"])
        due_header = first_present(headers, DUE_HEADERS)
        if "due" in u and due_header:
            set_cell(row, headers, sheet_name, due_header, u["due"] or "")
        if u.get("notes") and "Notes" in headers:
            set_cell(row, headers, sheet_name, "Notes", u["notes"])
        for header, value in done_cells(u.get("status"), today).items():
            if header in headers:
                set_cell(row, headers, sheet_name, header, value)
        if "jifang" in u and u["jifang"] and "甲方" in headers:
            set_cell(row, headers, sheet_name, "甲方", u["jifang"])


def _parse_updates(updates_json: str) -> list:
    """The update list; ProjectError("bad_input") before any API call when it is not a list of {"id": ...}."""
    updates = json.loads(updates_json)
    if not isinstance(updates, list) or not all(isinstance(u, dict) and u.get("id") for u in updates):
        raise ProjectError("bad_input")
    return updates


# update key -> pm_adjust field; these keys of a task-list task are written by the plan adjustment
ADJUST_KEYS = {"due": "due_date", "start": "start_date", "assignee": "assignee", "sprint": "sprint"}


def _adjust_value(key: str, value):
    """A sprint given as text ("3") becomes a number; pm_adjust checks every value."""
    if key == "sprint" and isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return value


def split_updates(updates: list, task_ids: set) -> tuple:
    """(cell updates, adjustment changes). A task-list task's due/start/assignee/sprint become one
    `update` change; its remaining keys stay a cell update. Subtasks keep every key as a cell update."""
    cell_updates, changes = [], []
    for u in updates:
        fields = {ADJUST_KEYS[k]: _adjust_value(k, v) for k, v in u.items() if k in ADJUST_KEYS} if u["id"] in task_ids else {}
        if fields:
            changes.append({"op": "update", "id": u["id"], "fields": fields})
        rest = {k: v for k, v in u.items() if not (fields and k in ADJUST_KEYS)}
        if len(rest) > 1:
            cell_updates.append(rest)
    return cell_updates, changes


def _known_ids(raw: list, updates: list) -> set:
    """The update IDs that have a row in `raw`."""
    return {u["id"] for u in _filter_updates_for_raw(raw, updates)}


def _cell_payload(raw: dict, cell_updates: list, today) -> list:
    """The cell writes for status/notes/甲方 (and every key of a subtask), addressed in fresh rows."""
    payload = []
    for sheet in (TASK_SHEET, SUBTASK_SHEET):
        updates = _filter_updates_for_raw(raw[sheet], cell_updates)
        if updates:
            payload.extend(build_update_payload(raw[sheet], updates, today=today))
    return payload


def _task_cells(raw: dict, cell_updates: list, today) -> tuple:
    """(rows, diff): the fresh task rows with the cell updates applied and the Epic rows rolled up, and the
    writes of the cells that differ from the rows as read."""
    after = copy.deepcopy(raw[TASK_SHEET])
    _mutate_cached_rows(after, _filter_updates_for_raw(after, cell_updates), today=today)
    if after:
        apply_epic_rollup(after[0], after[1:])
    return after, diff_payload(TASK_SHEET, after[0] if after else [], raw[TASK_SHEET], after, literal_text=True)


def _check_writable(raw: dict, updates: list, cell_updates: list, changes: list, today) -> None:
    """Refuse the whole request before any write: unknown_id when no ID is known, bad_input when a
    known ID has nothing this command can write."""
    known = _known_ids(raw[TASK_SHEET], updates) | _known_ids(raw[SUBTASK_SHEET], updates)
    if not known:
        raise ProjectError("unknown_id")
    adjusted = {c["id"] for c in changes}
    for task_id in known - adjusted:
        mine = [u for u in cell_updates if u["id"] == task_id]
        if not _cell_payload(raw, mine, today):
            raise ProjectError("bad_input")


def _save_cache(code: str, raw: dict, tasks: list, cell_updates: list, today) -> None:
    """Keep the local cache in step with the fresh rows after a cell-only write."""
    _mutate_cached_rows(raw[SUBTASK_SHEET], _filter_updates_for_raw(raw[SUBTASK_SHEET], cell_updates), today=today)
    cached = read_cache(code) or {}
    cached.update(tasks=tasks, subtasks=raw[SUBTASK_SHEET], gantt=raw[GANTT_SHEET])
    write_cache(code, cached)


def _with_adjustment(client, cfg: dict, raw: dict, cell_updates: list, changes: list, today, before: list) -> dict:
    """Task-list cell values are folded into the fresh rows, so the adjustment's cell diff (against
    `before`) carries them; subtask cells are written after it."""
    task_updates = _filter_updates_for_raw(raw[TASK_SHEET], cell_updates)
    _mutate_cached_rows(raw[TASK_SHEET], task_updates, today=today)
    subtask_payload = _cell_payload({**raw, TASK_SHEET: []}, cell_updates, today)
    result = pm_adjust.apply(client, cfg, changes, data=raw, before=before, sync_new_only=True)
    result.pop("sync_lines", None)  # update shows no confirmation screen; its output keys stay as documented
    if not subtask_payload:
        return result
    if result["error"]:
        return {**result, "not_written": result["not_written"] + [SUBTASK_SHEET]}
    after = run_steps([Step([SUBTASK_SHEET], lambda: client.multi_sheet_write(subtask_payload))])
    kept = {k: result[k] for k in ("changed", *NO_COMPLETION)}
    return {**after, "written": result["written"] + after["written"], **kept}


def run(cfg: dict, updates_json: str) -> dict:
    updates = _parse_updates(updates_json)
    today = datetime.date.today().isoformat() if any(u.get("status") == STATUS_DONE for u in updates) else None

    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    # one fresh read: row numbers from an older cache could point at another task after a delete
    raw = client.batch_read([TASK_SHEET, SUBTASK_SHEET, GANTT_SHEET, SPRINT_SHEET, DASHBOARD_SHEET])
    require_task_headers(raw[TASK_SHEET])
    before = copy.deepcopy(raw[TASK_SHEET])  # the cache and adjustment steps fold edits into `raw` in place
    cell_updates, changes = split_updates(updates, _known_ids(raw[TASK_SHEET], updates))
    _check_writable(raw, updates, cell_updates, changes, today)
    known = _known_ids(raw[TASK_SHEET], updates) | _known_ids(raw[SUBTASK_SHEET], updates)
    skipped = [u["id"] for u in updates if u["id"] not in known]

    if changes:
        errors = pm_adjust.validate(raw[TASK_SHEET], changes, cfg["members"])
        if errors:
            return {**failed(errors[0]["error"], [], pm_adjust.affected_sheets(changes)), "skipped": skipped, **NO_COMPLETION}
        return {**_with_adjustment(client, cfg, raw, cell_updates, changes, today, before), "skipped": skipped}

    after, task_diff = _task_cells(raw, cell_updates, today)
    payload = task_diff + _cell_payload({**raw, TASK_SHEET: []}, cell_updates, today)
    sheets = list(dict.fromkeys(p["sheet"] for p in payload))
    steps = [
        Step(sheets, lambda: client.multi_sheet_write(payload)),
        Step([], lambda: _save_cache(cfg["project_code"], raw, after, cell_updates, today)),
    ]
    steps += gantt_steps(client, cfg, after, raw[GANTT_SHEET])  # a live chart follows the task list by formula
    result = run_steps(steps)
    done = completion_fields(before, after, current_sprint(raw[SPRINT_SHEET], cfg["current_sprint"]),
                            raw[SPRINT_SHEET]) \
        if result["written"] else NO_COMPLETION
    return {**result, "skipped": skipped, **done}
