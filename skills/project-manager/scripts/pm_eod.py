"""
Records end-of-day work log entries to Google Sheets (v2 schema).
Usage: python3 pm.py eod [--start FOLDER] --entries-file FILE
  FILE holds a UTF-8 JSON list of entries:
  [{"date": "2026-04-03", "task_id": "TK-11", "progress": "後端 API 完成", "work_hours": 6.0,
    "task_done": false, "handover": "@Tom 確認 schema", "delay_reason": ""}]
  "member" defaults to the project's `me`; the Epic ID comes from the task's Parent ID.
  One log row per date + member + task: an entry for an existing combination replaces that row.
Prints {"written", "not_written", "error", "entries", "hours", "warnings", "sprint_completed", "next_sprint"}:
the current Sprint when a task_done entry finished its last open task (else None) and the Sprint after it.
"""
import copy
import datetime
import json
from pathlib import Path

from pm_constants import GANTT_SHEET, SPRINT_SHEET, STATUS_DONE, TASK_SHEET, WORK_LOG_HEADERS, WORK_LOG_SHEET
from pm_config import ProjectError, clear_cache, option_value
from pm_gantt_refresh import gantt_steps
from pm_rollup import apply_epic_rollup
from pm_sync import NO_COMPLETION, completion_fields, current_sprint
from pm_write import Step, diff_payload, run_steps
from sheets_api import SheetsClient, make_cell_format_request
from sheet_schema import (
    require_task_headers,
    business_days_overdue,
    cell_range,
    find_row_by_value,
    get_cell,
    get_headers,
    literal_sheet_text,
    quote_sheet,
    required_col,
    row_from_mapping,
    safe_date,
    set_cell,
)

OVERDUE_COLOR = {"red": 0.96, "green": 0.80, "blue": 0.80}


def _is_after(day: str, limit: str) -> bool:
    """True when both are dates and `day` is later than `limit`."""
    day, limit = safe_date(day), safe_date(limit)
    return bool(day and limit and day > limit)


def mark_done(task_rows: list, task_id: str, today_str: str):
    """Set Status = Done and Actual End Date = `today_str` of `task_id` in `task_rows` (in place).
    Returns the overdue-format target {"sheet", "row", "col"} when it is finished after its Due Date, else None."""
    headers = get_headers(task_rows, TASK_SHEET)
    row_num = find_row_by_value(task_rows, headers, "ID", task_id, TASK_SHEET)
    if row_num is None:
        return None
    task_actual_col = required_col(headers, TASK_SHEET, "Actual End Date")
    due = get_cell(task_rows[row_num - 1], headers, "Due Date")
    set_cell(task_rows[row_num - 1], headers, TASK_SHEET, "Status", STATUS_DONE)
    set_cell(task_rows[row_num - 1], headers, TASK_SHEET, "Actual End Date", today_str)
    if _is_after(today_str, due):
        return {"sheet": TASK_SHEET, "row": row_num, "col": task_actual_col}
    return None


def _hours(value) -> float:
    """work_hours as a number >= 0; ProjectError("bad_hours") otherwise."""
    if isinstance(value, bool) or value is None:
        raise ProjectError("bad_hours")
    try:
        hours = float(value)
    except (TypeError, ValueError):
        raise ProjectError("bad_hours") from None
    if not hours >= 0 or hours == float("inf"):
        raise ProjectError("bad_hours")
    return int(hours) if hours.is_integer() else hours


def _load_entries(args: tuple, cfg: dict) -> list:
    """The entries from --entries-file with member/date defaults and checked hours; nothing touches the Sheet yet."""
    path = option_value(list(args), "--entries-file")
    if not path:
        raise ProjectError("bad_input")
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, list) or not all(isinstance(e, dict) and e.get("task_id") for e in raw):
        raise ProjectError("bad_input")
    entries = []
    for e in raw:
        member = e.get("member") or cfg["me"]
        if not member:
            raise ProjectError("me_not_set")
        day = e.get("date") or datetime.date.today().isoformat()
        if safe_date(day) is None:
            raise ProjectError("bad_input")
        entries.append({**e, "member": member, "date": day, "work_hours": _hours(e.get("work_hours"))})
    return entries


def _log_key(date: str, member: str, task_id: str) -> tuple:
    """Match key; the date is parsed because the Sheet may show it as 2026/12/5 or 12/5/2026."""
    return (safe_date(date) or str(date), str(member), str(task_id))


def build_log_writes(log_rows: list, entries: list, headers: list) -> tuple:
    """
    (updates, appends) for the work log. An entry whose (日期, 成員, Task ID) already has a row
    replaces that row (updates: [{"sheet", "range", "values"}]); every other entry is appended
    (appends: list of rows). A repeated key inside `entries` keeps the last entry.
    """
    existing = {}
    for row_num, row in enumerate(log_rows[1:], start=2):
        existing[_log_key(get_cell(row, headers, "日期"), get_cell(row, headers, "成員"), get_cell(row, headers, "Task ID"))] = row_num
    updates, appended = {}, {}
    for e in entries:
        key = _log_key(e["date"], e["member"], e["task_id"])
        row = row_from_mapping(headers, {
            "日期": e["date"],
            "成員": e["member"],
            "Epic ID": e["epic_id"],
            "Task ID": e["task_id"],
            "進度說明": e.get("progress", ""),
            "工時": e["work_hours"],
            "交代事項": e.get("handover", ""),
            "Delay 說明": e.get("delay_reason", ""),
        })
        row = [literal_sheet_text(value) for value in row]
        if key in existing:
            updates[existing[key]] = row
        else:
            appended[key] = row
    update_list = [
        {"sheet": WORK_LOG_SHEET, "range": f"{quote_sheet(WORK_LOG_SHEET)}!A{row_num}", "values": [row]}
        for row_num, row in updates.items()
    ]
    return update_list, list(appended.values())


def _epic_ids_by_task(task_rows: list, entries: list) -> dict:
    """{task_id: Parent ID} for every entry; ProjectError("unknown_id") when a task is not in the task list."""
    headers = get_headers(task_rows, TASK_SHEET)
    parents = {}
    for e in entries:
        row_num = find_row_by_value(task_rows, headers, "ID", e["task_id"], TASK_SHEET)
        if row_num is None:
            raise ProjectError("unknown_id")
        parents[e["task_id"]] = get_cell(task_rows[row_num - 1], headers, "Parent ID")
    return parents


def _overdue_warnings(task_rows: list, entries: list) -> list:
    headers = get_headers(task_rows, TASK_SHEET)
    warnings = []
    for e in entries:
        if e.get("task_done"):
            continue
        row_num = find_row_by_value(task_rows, headers, "ID", e["task_id"], TASK_SHEET)
        due = get_cell(task_rows[row_num - 1], headers, "Due Date")
        overdue = business_days_overdue(due, safe_date(e["date"]))
        if overdue > 0:
            warnings.append(f"⚠️  Delay 警告：{e['task_id']} 已逾期 {overdue} 個工作日（Due: {due}）")
    return warnings


def run(cfg: dict, *args) -> dict:
    entries = _load_entries(args, cfg)
    done_ids = list(dict.fromkeys(e["task_id"] for e in entries if e.get("task_done")))

    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    data = client.batch_read([WORK_LOG_SHEET, TASK_SHEET] + ([SPRINT_SHEET, GANTT_SHEET] if done_ids else []))
    task_rows, log_rows = data[TASK_SHEET], data[WORK_LOG_SHEET]
    require_task_headers(task_rows)

    parents = _epic_ids_by_task(task_rows, entries)
    for e in entries:
        e["epic_id"] = parents[e["task_id"]]
    warnings = _overdue_warnings(task_rows, entries)

    headers = get_headers(log_rows, WORK_LOG_SHEET) if log_rows else WORK_LOG_HEADERS
    writes, new_rows = build_log_writes(log_rows, entries, headers)
    if new_rows:
        if not log_rows:
            new_rows = [headers] + new_rows
        writes.append({"sheet": WORK_LOG_SHEET, "range": f"{quote_sheet(WORK_LOG_SHEET)}!A{len(log_rows) + 1}", "values": new_rows})

    format_targets = []
    day_by_task = {e["task_id"]: e["date"] for e in entries if e.get("task_done")}
    after = copy.deepcopy(task_rows)
    for task_id in done_ids:  # a task finished in two entries is marked Done once
        target = mark_done(after, task_id, day_by_task[task_id])
        format_targets += [target] if target else []
    if done_ids:
        apply_epic_rollup(after[0], after[1:])
        writes += diff_payload(TASK_SHEET, after[0], task_rows, after)

    steps = [Step([], lambda: clear_cache(cfg["project_code"]))] if done_ids else []  # first: no stale cache on a later failure
    steps.append(Step([WORK_LOG_SHEET] + ([TASK_SHEET] if done_ids else []),
                  lambda: client.multi_sheet_write(writes)))
    if format_targets:
        steps.append(Step([], lambda: client.batch_format(_overdue_format_requests(client, format_targets)),
                          error="format_failed"))
    if done_ids:  # a live chart follows the task list by formula
        steps += gantt_steps(client, cfg, after, data[GANTT_SHEET])
    result = run_steps(steps)
    hours = sum(e["work_hours"] for e in entries)
    done = completion_fields(task_rows, after, current_sprint(data[SPRINT_SHEET], cfg["current_sprint"]),
                            data[SPRINT_SHEET]) \
        if done_ids and result["written"] else NO_COMPLETION
    return {**result, "entries": len(entries), "hours": hours, "warnings": warnings, **done}


def _overdue_format_requests(client, targets: list) -> list:
    sheet_ids = client.sheet_ids()
    return [
        make_cell_format_request(
            sheet_id=sheet_ids[t["sheet"]],
            start_row=t["row"] - 1, end_row=t["row"],
            start_col=t["col"] - 1, end_col=t["col"],
            bg_color=OVERDUE_COLOR,
        )
        for t in targets
    ]
