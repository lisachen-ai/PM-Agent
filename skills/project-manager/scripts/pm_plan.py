"""
Batch-inserts planned tasks (Epics and tasks of any number of sprints) from the AI's planning output.
Usage: python3 pm.py plan [--start FOLDER] '<tasks_json>'
Each non-Epic item carries its own "sprint" (a whole number >= 1). Writes 📋 任務列表 and, when it changes,
the 🏃 Sprint 計畫 page (and the Dashboard's Sprint cells of an old Sheet) in one call, formats the task list,
then rebuilds 📈 甘特圖.
Refuses with ProjectError("bad_ids"), before any write, when an ID is missing, malformed, repeated or already used,
or a parent Epic or Blocked By ID exists neither in the plan nor on the Sheet.
Prints {"written", "not_written", "error", "sync_lines"}.
"""
import copy
import json
import re

from pm_constants import (DASHBOARD_SHEET, EPIC_ID_PREFIX, GANTT_SHEET, PROJECT_MESSAGES, SPRINT_SHEET,
                          TASK_FIELD_HEADERS, TASK_ID_PREFIX, TASK_SHEET)
from pm_config import ProjectError, clear_cache
from pm_format_sprint import sprint_number
from pm_format_tasks import build_task_list_format_requests, task_to_row
from pm_gantt_refresh import gantt_steps
from pm_rollup import apply_epic_rollup
from pm_sync import plan_sync, sync_format, sync_sheets
from pm_write import Step, diff_payload, run_steps
from sheets_api import SheetsClient
from sheet_schema import (get_cell, get_headers, group_by_epic, is_epic_row, require_task_headers, rows_to_dicts,
                          split_ids)


def _is_epic(task: dict) -> bool:
    return str(task.get("type", "")).strip().lower() == "epic"


def _sprint_of(task: dict) -> str:
    """The task's own sprint as text ("" for an Epic without one); ProjectError("bad_input") when unusable."""
    raw = task.get("sprint")
    if _is_epic(task) and (raw is None or str(raw).strip() == ""):
        return ""
    n = sprint_number(raw)
    if n is None:
        raise ProjectError("bad_input")
    return str(n)


def tasks_to_rows(tasks: list, headers: list) -> list:
    return [task_to_row({**t, "sprint": _sprint_of(t)}, headers) for t in tasks]


def _parse_tasks(tasks_json: str) -> list:
    """The task list; ProjectError("bad_input") before any API call when the input is not usable."""
    tasks = json.loads(tasks_json)
    if not isinstance(tasks, list) or not all(isinstance(t, dict) for t in tasks):
        raise ProjectError("bad_input")
    for t in tasks:
        _sprint_of(t)
    return tasks


def _check_ids(tasks: list, sheet_rows: list) -> None:
    """ProjectError("bad_ids") naming every item to fix; nothing is written then.

    Each item needs its own new ID (EP-<n> for an Epic, TK-<n> otherwise), a non-Epic needs a parent Epic from
    this plan or the Sheet, and every Blocked By ID must exist in either."""
    header = lambda key: TASK_FIELD_HEADERS[key]
    on_sheet = {str(r.get(header("id"), "")).strip(): r for r in sheet_rows}
    on_sheet.pop("", None)
    ids = [str(t.get("id") or "").strip() for t in tasks]
    epics = {i for i, r in on_sheet.items() if is_epic_row(i, r.get(header("type"), ""))}
    epics |= {i for i, t in zip(ids, tasks) if i and _is_epic(t)}
    known = set(on_sheet) | set(ids)
    problems = []
    for n, (task_id, task) in enumerate(zip(ids, tasks), 1):
        name = task_id or f"第 {n} 項「{task.get('title', '')}」"
        prefix = EPIC_ID_PREFIX if _is_epic(task) else TASK_ID_PREFIX
        if not task_id:
            problems.append(f"{name} 缺編號")
        elif not re.fullmatch(re.escape(prefix) + r"[1-9]\d*", task_id):
            problems.append(f"{name} 的編號要寫成 {prefix}數字")
        elif ids.count(task_id) > 1:
            problems.append(f"{name} 在這次計畫裡重複")
        elif task_id in on_sheet:
            problems.append(f"{name} 表上已有")
        parent = str(task.get("parent_id") or "").strip()
        if not _is_epic(task) and parent not in epics:
            problems.append(f"{name} 的大項目「{parent}」不存在" if parent else f"{name} 沒有所屬大項目")
        unknown = [b for b in split_ids(task.get("blocked_by")) if b not in known]
        if unknown:
            problems.append(f"{name} 的前置任務 {'、'.join(unknown)} 不存在")
    if problems:
        detail = "；".join(dict.fromkeys(problems))  # a repeated ID is named once
        raise ProjectError("bad_ids", PROJECT_MESSAGES["bad_ids"].format(problems=detail))


def run(cfg: dict, tasks_json: str) -> dict:
    tasks = _parse_tasks(tasks_json)

    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    data = client.batch_read([TASK_SHEET, SPRINT_SHEET, GANTT_SHEET, DASHBOARD_SHEET])
    task_values = data[TASK_SHEET]
    require_task_headers(task_values)
    _check_ids(tasks, rows_to_dicts(task_values))
    sheet_ids = client.sheet_ids()
    rows = tasks_to_rows(tasks, get_headers(task_values, TASK_SHEET))
    all_task_rows = copy.deepcopy(task_values) + rows
    apply_epic_rollup(all_task_rows[0], all_task_rows[1:])  # Epic cells (existing and new) follow their children
    sync = plan_sync(all_task_rows, data[SPRINT_SHEET], data[DASHBOARD_SHEET], cfg["current_sprint"])

    # Group only new rows, after Sprint planning so its existing ordering stays unchanged.
    groups, orphans = group_by_epic(rows, lambda row, key: get_cell(row, all_task_rows[0], TASK_FIELD_HEADERS[key]))
    ordered_rows, seen = [], set()
    for row in [row for epic, children in groups for row in [epic, *children]] + orphans:
        # Repeated Epic IDs may share children; emit each original row instance once.
        # Distinct input rows with identical IDs or values must still be preserved.
        if id(row) not in seen:
            ordered_rows.append(row)
            seen.add(id(row))
    all_task_rows[len(task_values):] = ordered_rows

    updates = diff_payload(TASK_SHEET, all_task_rows[0], task_values, all_task_rows, literal_text=True)
    updates += sync.updates
    sheets = [TASK_SHEET] + sync_sheets(sync)

    def task_and_sync_format() -> list:
        return build_task_list_format_requests(all_task_rows, sheet_ids[TASK_SHEET]) + sync_format(client, sync)

    steps = [
        Step([], lambda: clear_cache(cfg["project_code"])),  # first, so a later failure leaves no stale cache
        Step(sheets, lambda: client.multi_sheet_write(updates)),
        Step([], lambda: client.batch_format(task_and_sync_format()), error="format_failed"),
    ]
    steps += gantt_steps(client, cfg, all_task_rows, data[GANTT_SHEET])
    result = run_steps(steps)
    return {**result, "sync_lines": sync.lines}
