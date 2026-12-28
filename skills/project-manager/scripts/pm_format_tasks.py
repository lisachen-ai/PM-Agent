# scripts/pm_format_tasks.py
"""Pure functions that build Sheets API formatting requests for 任務列表."""
from datetime import date

from pm_constants import (
    DEFAULT_TASK_TYPE, EPIC_TYPE, HEADER_CHAR_PX_ASCII, HEADER_CHAR_PX_WIDE, HEADER_PADDING_PX, STATUS_DONE,
    STATUS_TODO, TASK_COLUMN_WIDTHS, TASK_FIELD_HEADERS, TASK_SHEET,
)
from sheets_api import make_cell_format_request, make_border_request, make_column_width_request, make_freeze_request
from pm_colors import get_ep_dark, get_ep_light
from sheet_schema import SheetSchemaError, get_cell, get_headers, required_col, row_from_mapping


def header_width(text: str) -> int:
    """Pixels a header needs: padding plus 8 per ASCII char and 14 per wide (CJK) char."""
    return HEADER_PADDING_PX + sum(
        HEADER_CHAR_PX_WIDE if ord(ch) > 0x2E80 else HEADER_CHAR_PX_ASCII for ch in text)


def column_width(header: str) -> int:
    """Configured width for a known header, never narrower than the header text itself."""
    return max(TASK_COLUMN_WIDTHS.get(header, 0), header_width(header))


WHITE = {"red": 1, "green": 1, "blue": 1}
BLACK = {"red": 0, "green": 0, "blue": 0}
HEADER_BG = {"red": 0.2, "green": 0.2, "blue": 0.2}


def task_to_row(task: dict, headers: list) -> list:
    """A new 任務列表 row in the sheet's header order. Keys may be field names (`due_date`) or headers
    (`Due Date`); type, status, points and start date get defaults."""
    defaults = {"type": DEFAULT_TASK_TYPE, "status": STATUS_TODO, "story_points": 0, "start_date": str(date.today())}
    return row_from_mapping(headers, {
        header: task.get(field, task.get(header, defaults.get(field, "")))
        for field, header in TASK_FIELD_HEADERS.items()
    })


def done_cells(status, today: str) -> dict:
    """{header: value} a task row also gets when its status becomes Done: the actual end date."""
    if status == STATUS_DONE and today:
        return {TASK_FIELD_HEADERS["actual_end_date"]: today}
    return {}


def get_ep_row_indices(rows: list) -> list:
    """
    Return list of (row_index, ep_sequence) for all Epic-type rows.
    row_index is 0-based (row 0 = header). Skips header row.
    """
    result = []
    ep_seq = 0
    try:
        headers = get_headers(rows, TASK_SHEET)
        type_col = required_col(headers, TASK_SHEET, "Type") - 1
    except SheetSchemaError:
        return result

    for i, row in enumerate(rows):
        if i == 0:
            continue  # skip header
        if row and len(row) > type_col and row[type_col] == EPIC_TYPE:
            result.append((i, ep_seq))
            ep_seq += 1
    return result


def build_task_list_format_requests(rows: list, sheet_id: int) -> list:
    """Build all batchUpdate requests for 任務列表 formatting."""
    requests = []

    # Freeze header row
    requests.append(make_freeze_request(sheet_id, row_count=1))
    headers = get_headers(rows, TASK_SHEET) if rows else []
    total_cols = len(headers) if headers else len(TASK_COLUMN_WIDTHS)

    # Column widths
    column_headers = headers or list(TASK_COLUMN_WIDTHS)
    for col_idx, header in enumerate(column_headers):
        requests.append(make_column_width_request(sheet_id, col_idx, column_width(header)))

    # Header row (index 0): dark background, white bold text
    requests.append(make_cell_format_request(
        sheet_id, 0, 1, 0, total_cols,
        bg_color=HEADER_BG, bold=True, text_color=WHITE
    ))

    # EP and TK rows
    ep_indices = get_ep_row_indices(rows)
    ep_row_set = {ri for ri, _ in ep_indices}
    ep_seq_map = {ri: seq for ri, seq in ep_indices}

    # Build parent_id → ep_seq map for TK rows
    parent_ep_seq = {}
    for ri, seq in ep_indices:
        ep_id = get_cell(rows[ri], headers, "ID") if headers else ""
        parent_ep_seq[ep_id] = seq

    for i, row in enumerate(rows):
        if i == 0:
            continue
        if i in ep_row_set:
            ep_seq = ep_seq_map[i]
            color = get_ep_dark(ep_seq)
            requests.append(make_cell_format_request(
                sheet_id, i, i + 1, 0, total_cols,
                bg_color=color, bold=True, text_color=WHITE
            ))
            # Thick border above EP row
            if i > 1:
                requests.append(make_border_request(sheet_id, i - 1, i, style="SOLID_MEDIUM"))
        else:
            # TK row: look up parent EP color, gray if parent not found
            parent_id = get_cell(row, headers, "Parent ID") if headers else ""
            if parent_id in parent_ep_seq:
                light_color = get_ep_light(parent_ep_seq[parent_id])
            else:
                light_color = {"red": 0.92, "green": 0.92, "blue": 0.92}  # neutral gray for orphaned tasks
            requests.append(make_cell_format_request(
                sheet_id, i, i + 1, 0, total_cols,
                bg_color=light_color
            ))

    return requests
