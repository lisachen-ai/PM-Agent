# scripts/pm_format_sprint.py
"""Build the 🏃 Sprint 計畫 page: Sprint rows and their EP rows, driven by formulas over the task list and B1."""
from pm_constants import (
    DATE_NUMBER_FORMAT, EPIC_TYPE, SPRINT_ACTIVE, SPRINT_ACTIVE_BG, SPRINT_CANCELLED, SPRINT_COLUMNS,
    SPRINT_COLUMN_WIDTHS, SPRINT_COMPLETED, SPRINT_CURRENT_LABEL, SPRINT_EP_INDENT, SPRINT_PLANNING, SPRINT_GOAL_SEPARATOR, SPRINT_HEADER_BG, SPRINT_HEADER_ROW,
    SPRINT_HEADER_TEXT, SPRINT_HEADERS, SPRINT_PERCENT_FORMAT, SPRINT_ROW_BG, SPRINT_ROW_LABEL,
    SPRINT_STATUS_COLORS, SPRINT_STATUSES, STATUS_DONE,
    TASK_FIELD_HEADERS, TASK_SHEET,
)
from pm_formulas import completion_pct, current_sprint_ref, task_col, task_lookup
from sheet_schema import a1_col, quote_sheet, require_task_headers
from sheets_api import (
    make_all_borders_request, make_cell_format_request, make_clear_format_request,
    make_clear_validation_request, make_column_width_request, make_conditional_rule_request, make_delete_conditional_rules_requests,
    make_list_validation_request, make_number_format_request,
)

_FIRST_DATA_ROW = SPRINT_HEADER_ROW  # 0-based index of the first data row (header is row 3, 1-based)
_STATUS_COL = SPRINT_HEADERS.index("狀態")
_PERCENT_COL = SPRINT_HEADERS.index("完成率")
_START_COL, _END_COL = 1, 2


def sprint_number(value):
    """Sprint value (text or number) as an int >= 1, else None."""
    if isinstance(value, bool):
        return None
    try:
        text = str(value).strip()
        n = int(float(text)) if text and float(text) == int(float(text)) else None
    except (ValueError, OverflowError):
        return None
    return n if n is not None and n >= 1 else None


def sprint_structure(tasks: list) -> list:
    """[(sprint, [(ep_id, ep_title), ...])] ascending; EPs in first-appearance order of their non-Epic tasks."""
    h = TASK_FIELD_HEADERS
    titles = {t.get(h["id"], ""): t.get(h["title"], "") for t in tasks if t.get(h["type"], "") == EPIC_TYPE}
    found = {}
    for t in tasks:
        if t.get(h["type"], "") == EPIC_TYPE:
            continue
        n = sprint_number(t.get(h["sprint"], ""))
        if n is None:
            continue
        ep_id = t.get(h["parent_id"], "")
        eps = found.setdefault(n, {})
        if ep_id:
            eps.setdefault(ep_id, titles.get(ep_id, ""))
    return [(n, list(eps.items())) for n, eps in sorted(found.items())]


def _cols(task_headers: list) -> dict:
    ref = {}
    require_task_headers([task_headers])
    for key in ("type", "parent_id", "status", "story_points", "sprint", "start_date", "due_date"):
        letter = a1_col(task_headers.index(TASK_FIELD_HEADERS[key]) + 1)
        ref[key] = f"{quote_sheet(TASK_SHEET)}!{letter}:{letter}"
    return ref


def _sprint_row(n: int, c: dict, keep: dict) -> list:
    s, t, st, sp = c["sprint"], c["type"], c["status"], c["story_points"]
    ne = f'{t},"<>{EPIC_TYPE}"'
    crit = f"{s},{n},{ne}"
    mn = f'MINIFS({c["start_date"]},{s},{n},{ne})'
    mx = f'MAXIFS({c["due_date"]},{s},{n},{ne})'
    start = f'=IF({mn}=0,"",{mn})'  # no dated task: MINIFS gives 0, which would show as 1899
    end = f'=IF({mx}=0,"",{mx})'
    status = (f'=IF({n}={current_sprint_ref()},"{SPRINT_ACTIVE}",IF(AND(COUNTIFS({crit})>0,'
              f'COUNTIFS({crit},{st},"<>{STATUS_DONE}")=0),"{SPRINT_COMPLETED}","{SPRINT_PLANNING}"))')
    k = keep.get((n, ""), {})
    if k.get("cancelled"):
        status = SPRINT_CANCELLED
    return [SPRINT_ROW_LABEL.format(n=n), start, end, "", status, "=" + completion_pct(crit), k.get("note", "")]


def _ep_row(n: int, ep_id: str, title: str, c: dict, keep: dict) -> list:
    # D6: an EP row shows the whole Epic as the task list has it, not only this Sprint's tasks
    id_literal = '"' + ep_id.replace('"', '""') + '"'
    status = "=" + task_lookup("Status", id_literal)
    pct = "=" + completion_pct(f'{task_col("Parent ID")},{id_literal}')
    k = keep.get((n, ep_id), {})
    return [SPRINT_EP_INDENT + ep_id, "", "", title, status, pct, k.get("note", "")]


def sprint_rows(structure: list, task_headers: list, keep: dict) -> list:
    """Data rows from row 4: each Sprint row followed by its EP rows."""
    c = _cols(task_headers)
    rows = []
    for n, eps in structure:
        row = _sprint_row(n, c, keep)
        row[3] = SPRINT_GOAL_SEPARATOR.join(title for _, title in eps if title)
        rows.append(row)
        rows.extend(_ep_row(n, ep_id, title, c, keep) for ep_id, title in eps)
    return rows


def page_values(current: int, rows: list) -> list:
    # full-width rows, so a rewrite overwrites the old page's header text and its old row 2
    return [[SPRINT_CURRENT_LABEL, current] + [""] * (SPRINT_COLUMNS - 2), [""] * SPRINT_COLUMNS,
            list(SPRINT_HEADERS)] + rows


def sprint_format_requests(sheet_id: int, structure: list, old_row_count: int, sprint_numbers: list,
                           old_rule_count: int, col_count: int = 0) -> list:
    """Reset rows 1.. then format the new layout (all row indexes 0-based).

    col_count is the sheet's column count (cached metadata); rows 1-3 are reset across all of it.
    """
    first = _FIRST_DATA_ROW
    full_width = max(col_count, SPRINT_COLUMNS)
    sprint_idx, i = [], first
    for _, eps in structure:
        sprint_idx.append(i)
        i += 1 + len(eps)
    new_count = i - first
    last = first + new_count  # exclusive end row of the table
    reset_end = first + max(old_row_count, new_count)
    reqs = make_delete_conditional_rules_requests(sheet_id, old_rule_count)
    reqs.append(make_clear_format_request(sheet_id, 0, first, full_width))
    reqs.append(make_clear_format_request(sheet_id, first, reset_end, SPRINT_COLUMNS))
    reqs.extend(make_column_width_request(sheet_id, i, SPRINT_COLUMN_WIDTHS[h]) for i, h in enumerate(SPRINT_HEADERS))
    reqs.append(make_clear_validation_request(sheet_id, first, _STATUS_COL))
    reqs.append(make_cell_format_request(sheet_id, first - 1, first, 0, SPRINT_COLUMNS,
                                         bg_color=SPRINT_HEADER_BG, bold=True, text_color=SPRINT_HEADER_TEXT))
    reqs.extend(make_cell_format_request(sheet_id, r, r + 1, 0, SPRINT_COLUMNS, bg_color=SPRINT_ROW_BG, bold=True)
                for r in sprint_idx)
    reqs.append(make_all_borders_request(sheet_id, first - 1, last, 0, SPRINT_COLUMNS))
    reqs.append(make_number_format_request(sheet_id, first, None, _PERCENT_COL, _PERCENT_COL + 1,
                                           "PERCENT", SPRINT_PERCENT_FORMAT))
    reqs.append(make_number_format_request(sheet_id, first, None, _START_COL, _END_COL + 1,
                                           "DATE", DATE_NUMBER_FORMAT))
    reqs.extend(make_list_validation_request(sheet_id, r, r + 1, _STATUS_COL, _STATUS_COL + 1,
                                             SPRINT_STATUSES, strict=False) for r in sprint_idx)
    if sprint_numbers:
        reqs.append(make_list_validation_request(sheet_id, 0, 1, 1, 2, sprint_numbers, strict=False))
    reqs.append(make_conditional_rule_request(
        sheet_id, first, None, 0, SPRINT_COLUMNS, "CUSTOM_FORMULA",
        f'=$E{first + 1}="{SPRINT_ACTIVE}"', SPRINT_ACTIVE_BG, bold=True, index=0))
    for idx, status in enumerate(SPRINT_STATUSES, start=1):
        reqs.append(make_conditional_rule_request(
            sheet_id, first, None, _STATUS_COL, _STATUS_COL + 1, "TEXT_EQ", status,
            SPRINT_STATUS_COLORS[status], index=idx))
    return reqs
