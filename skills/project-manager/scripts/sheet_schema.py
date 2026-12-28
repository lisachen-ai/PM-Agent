"""Header-based helpers for reading and addressing sheet rows."""
from __future__ import annotations

import datetime
import re
from typing import Optional

from pm_constants import EPIC_ID_PREFIX, EPIC_TYPE


class SheetSchemaError(RuntimeError):
    pass


def is_epic_row(item_id: str, item_type: str) -> bool:
    """A sheet row is an Epic when its Type says so or its ID is numbered EP-<n>."""
    return item_type == EPIC_TYPE or item_id.startswith(EPIC_ID_PREFIX)


def split_ids(value) -> list:
    """The IDs listed in one Blocked By value, split on commas, 、, semicolons or spaces."""
    return [i for i in re.split(r"[,、;\s]+", str(value or "")) if i]


def literal_sheet_text(value):
    """Encode untrusted text once, at a USER_ENTERED write boundary; readbacks are plain text.

    Quote formula-like prefixes and leading apostrophes (which Sheets would otherwise consume).
    Leave numeric values and ISO dates unchanged; never pass generated formulas here.
    """
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "'")):
        return "'" + value
    return value


def get_headers(rows: list, sheet_name: str) -> list:
    if not rows:
        raise SheetSchemaError(f"{sheet_name} has no header row")
    return [str(h).strip() for h in rows[0]]


def required_col(headers: list, sheet_name: str, header_name: str) -> int:
    try:
        return headers.index(header_name) + 1
    except ValueError as exc:
        raise SheetSchemaError(f"{sheet_name} missing required header: {header_name}") from exc


def optional_col(headers: list, header_name: str) -> int | None:
    try:
        return headers.index(header_name) + 1
    except ValueError:
        return None


def required_cols(headers: list, sheet_name: str, header_names: list[str]) -> dict[str, int]:
    missing = [h for h in header_names if h not in headers]
    if missing:
        raise SheetSchemaError(
            f"{sheet_name} missing required headers: {', '.join(missing)}"
        )
    return {h: headers.index(h) + 1 for h in header_names}


def a1_col(col_index: int) -> str:
    if col_index < 1:
        raise ValueError("col_index must be 1-based")
    result = ""
    n = col_index
    while n:
        n, rem = divmod(n - 1, 26)
        result = chr(ord("A") + rem) + result
    return result


def quote_sheet(sheet_name: str) -> str:
    return "'" + sheet_name.replace("'", "''") + "'"


def cell_range(sheet_name: str, row_index: int, col_index: int) -> str:
    return f"{quote_sheet(sheet_name)}!{a1_col(col_index)}{row_index}"


def find_row_by_value(
    rows: list,
    headers: list,
    id_header: str,
    value: str,
    sheet_name: str,
) -> int | None:
    id_col = required_col(headers, sheet_name, id_header)
    idx = id_col - 1
    for row_idx, row in enumerate(rows[1:], start=2):
        if len(row) > idx and row[idx] == value:
            return row_idx
    return None


def get_cell(row: list, headers: list, header_name: str, default: str = "") -> str:
    idx = optional_col(headers, header_name)
    if idx is None or len(row) < idx:
        return default
    return row[idx - 1]


def set_cell(row: list, headers: list, sheet_name: str, header_name: str, value: str) -> None:
    idx = required_col(headers, sheet_name, header_name)
    while len(row) < idx:
        row.append("")
    row[idx - 1] = value


def row_from_mapping(headers: list, values: dict) -> list:
    """Build an append row in the live header order."""
    return [values.get(header, "") for header in headers]


def first_present(headers: list, names: tuple) -> Optional[str]:
    """The first of `names` that is a header, or None."""
    return next((n for n in names if n in headers), None)


def rows_to_dicts(rows: list) -> list:
    """Data rows as {header: value} dicts; blank rows are skipped."""
    if not rows or len(rows) < 2:
        return []
    headers = rows[0]
    return [dict(zip(headers, row)) for row in rows[1:] if any(row)]


def group_by_epic(items: list, get_field) -> tuple:
    """(Epic/children pairs, unmatched tasks), preserving order and original items.

    `get_field(item, key)` reads type, id or parent_id for either dicts or sheet rows.
    """
    epics, tasks, children = [], [], {}
    for item in items:
        if get_field(item, "type") == EPIC_TYPE:
            epics.append(item)
        else:
            tasks.append(item)
            children.setdefault(get_field(item, "parent_id"), []).append(item)
    epic_ids = {get_field(epic, "id") for epic in epics}
    return ([(epic, children.get(get_field(epic, "id"), [])) for epic in epics],
            [task for task in tasks if get_field(task, "parent_id") not in epic_ids])


def safe_date(value) -> Optional[datetime.date]:
    """The date in `value`, or None. Reads YYYY-MM-DD (first 10 characters), YYYY/M/D and M/D/YYYY,
    the forms Google Sheets may show for a date typed with USER_ENTERED."""
    text = str(value).strip()
    try:
        return datetime.date.fromisoformat(text[:10])
    except ValueError:
        pass
    for pattern, order in ((r"(\d{4})/(\d{1,2})/(\d{1,2})", (0, 1, 2)), (r"(\d{1,2})/(\d{1,2})/(\d{4})", (2, 0, 1))):
        match = re.fullmatch(pattern, text)
        if match:
            year, month, day = (int(match.group(i + 1)) for i in order)
            try:
                return datetime.date(year, month, day)
            except ValueError:
                return None
    return None


def business_days_overdue(due_date_str: str, today: datetime.date) -> int:
    """Working days (Mon-Fri) from the day after the due date through today; 0 if not overdue or invalid."""
    due = safe_date(due_date_str)
    if due is None or due >= today:
        return 0
    days = (due + datetime.timedelta(days=n) for n in range(1, (today - due).days + 1))
    return sum(1 for d in days if d.weekday() < 5)


def missing_task_headers(raw: list) -> list:
    """Required 📋 任務列表 headers absent from the header row; [] for an empty sheet."""
    from pm_constants import STATUS_HEADERS, TASK_REQUIRED_HEADERS

    if not raw:
        return []
    headers = [str(h).strip() for h in raw[0]]
    return [h for h in TASK_REQUIRED_HEADERS
            if not any(a in headers for a in (STATUS_HEADERS if h == "Status" else (h,)))]


def require_task_headers(raw: list) -> list:
    """The task-list headers; ProjectError("bad_headers") when a required one is missing.

    An empty sheet is not an error here (callers keep their own no_tasks check)."""
    from pm_config import ProjectError
    from pm_constants import PROJECT_MESSAGES

    missing = missing_task_headers(raw)
    if missing:
        raise ProjectError("bad_headers", PROJECT_MESSAGES["bad_headers"].format(missing="、".join(missing)))
    return [str(h).strip() for h in raw[0]] if raw else []
