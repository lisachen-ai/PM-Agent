"""
Rebuild 📈 甘特圖 in full from 📋 任務列表: every row, the week columns, formatting and row groups.
Leftover rows and columns from the old chart are blanked (columns past the new width in the format call). This is also the 「重畫甘特圖」 recovery.
`ensure_gantt` is the cheap path every task-list write ends with: the chart is formulas, so it is rebuilt only
when its rows or week span changed (or it is a legacy static chart).
Usage: python3 pm.py gantt-refresh [--start FOLDER]
"""
from __future__ import annotations

from pm_config import ProjectError
from pm_constants import GANTT_FIXED_HEADERS, GANTT_LIVE_HEADER, GANTT_PROTECT_NOTE, GANTT_SHEET, TASK_SHEET
from pm_format_gantt import (
    build_gantt_format_requests,
    build_gantt_group_requests,
    build_gantt_rows,
    gantt_span,
)
from pm_write import Step, run_steps
from sheet_schema import literal_sheet_text, quote_sheet, rows_to_dicts, require_task_headers
from sheets_api import (
    SheetsClient,
    make_clear_columns_request,
    make_clear_format_request,
    make_delete_conditional_rules_requests,
    make_delete_group_requests,
    make_delete_protected_range_requests,
    make_protect_warning_request,
)


def _pad(row: list, width: int) -> list:
    return list(row) + [""] * (width - len(row))


def build_gantt_values(tasks: list, old_rows: list) -> tuple:
    """(values from A1, data rows, ep_row_map, num_weeks); values cover the old chart's rows."""
    start, num_weeks = gantt_span(tasks)
    rows, week_headers, ep_row_map = build_gantt_rows(tasks, start, num_weeks)
    header = GANTT_FIXED_HEADERS + week_headers
    width = len(header)
    height = max(len(rows) + 1, len(old_rows))
    values = [_pad(r, width) for r in [header] + rows]
    values += [[""] * width for _ in range(height - len(values))]
    return values, rows, ep_row_map, num_weeks


_ID_COL, _TYPE_COL = GANTT_FIXED_HEADERS.index("ID"), GANTT_FIXED_HEADERS.index("Type")


def _cell(row: list, i: int) -> str:
    return str(row[i]).strip() if i < len(row) and row[i] is not None else ""


def gantt_needs_rebuild(task_values: list, gantt_raw: list) -> bool:
    """True when the chart is a legacy one (H header is not GANTT_LIVE_HEADER), its ID (C) or Type (F) columns differ from the
    rows a rebuild would write, or its week headers differ from the span of `task_values`. Reads nothing."""
    tasks = rows_to_dicts(task_values)
    start, num_weeks = gantt_span(tasks)
    rows, week_headers, _ = build_gantt_rows(tasks, start, num_weeks)
    header = gantt_raw[0] if gantt_raw else []
    if _cell(header, GANTT_FIXED_HEADERS.index(GANTT_LIVE_HEADER)) != GANTT_LIVE_HEADER:
        return True
    fixed = len(GANTT_FIXED_HEADERS)
    if [h for h in (_cell(header, i) for i in range(fixed, len(header))) if h] != week_headers:
        return True
    shown = [(_cell(r, _ID_COL), _cell(r, _TYPE_COL)) for r in gantt_raw[1:] if _cell(r, _ID_COL)]
    return shown != [(r[_ID_COL], r[_TYPE_COL]) for r in rows]  # the static ID and Type columns


def gantt_steps(client, cfg: dict, task_values: list, gantt_raw: list) -> list:
    """[the Step that redraws the chart] when `gantt_needs_rebuild`, else []; the cheap tail of every task-list write."""
    if not gantt_needs_rebuild(task_values, gantt_raw):
        return []
    return [Step([GANTT_SHEET], lambda: rebuild_gantt(client, cfg, task_values, gantt_raw))]


def ensure_gantt(client, cfg: dict, task_values: list, gantt_raw: list) -> None:
    """Rebuild the chart when `gantt_needs_rebuild`; otherwise do nothing (no API call)."""
    for step in gantt_steps(client, cfg, task_values, gantt_raw):
        step.run()


def rebuild_gantt(client, cfg: dict, tasks_rows: list | None = None, gantt_rows: list | None = None) -> None:
    """Rewrite the whole Gantt chart from the task list: one value write, then one format call that
    deletes the old row groups (deepest first), conditional rules and warning protection, blanks every column
    past the new width, then formats, adds the new groups and the warning-only protection over B:end.
    Rows not given are read in one call."""
    missing = [name for name, rows in ((TASK_SHEET, tasks_rows), (GANTT_SHEET, gantt_rows)) if rows is None]
    if missing:
        data = client.batch_read(missing)
        tasks_rows = data.get(TASK_SHEET, tasks_rows)
        gantt_rows = data.get(GANTT_SHEET, gantt_rows)

    values, rows, ep_row_map, num_weeks = build_gantt_values(rows_to_dicts(tasks_rows), gantt_rows)
    # Encode only static data columns in the outbound copy; formatting/comparison rows stay logical.
    for row in values[1:]:
        for col in (0, 2, 5):
            row[col] = literal_sheet_text(row[col])
    client.multi_sheet_write([{"range": f"{quote_sheet(GANTT_SHEET)}!A1", "values": values}])

    gantt_id = client.sheet_ids()[GANTT_SHEET]
    width, grid_columns = len(values[0]), client.column_count(GANTT_SHEET)
    clear_columns = [make_clear_columns_request(gantt_id, width, grid_columns)] if grid_columns > width else []
    client.batch_format(
        make_delete_group_requests(client.row_groups(GANTT_SHEET))
        + make_delete_conditional_rules_requests(gantt_id, client.conditional_rule_count(GANTT_SHEET))
        + make_delete_protected_range_requests(client.protected_range_ids(GANTT_SHEET, GANTT_PROTECT_NOTE))
        + clear_columns
        + [make_clear_format_request(gantt_id, 0, len(values), width)]
        + build_gantt_format_requests(rows, cfg["members"], gantt_id, num_weeks)
        + build_gantt_group_requests(ep_row_map, gantt_id)
        + [make_protect_warning_request(gantt_id, 1, len(values), 1, width, GANTT_PROTECT_NOTE)]
    )


def run(cfg: dict) -> dict:
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    data = client.batch_read([TASK_SHEET, GANTT_SHEET])
    require_task_headers(data[TASK_SHEET])
    if not rows_to_dicts(data[TASK_SHEET]):
        raise ProjectError("no_tasks")
    return run_steps([
        Step([GANTT_SHEET], lambda: rebuild_gantt(client, cfg, data[TASK_SHEET], data[GANTT_SHEET])),
    ])
