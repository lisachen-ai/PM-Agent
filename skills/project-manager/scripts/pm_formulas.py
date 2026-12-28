# scripts/pm_formulas.py
"""One builder per cross-sheet formula concept (column lookups, non-Epic filter, completion %, member SP).

Every function returns formula text without the leading "=".
"""
from pm_constants import (
    EPIC_TYPE, SPRINT_SHEET, STATUS_DONE, TASK_LOOKUP_LAST_COL, TASK_SHEET, WORK_LOG_SHEET,
)


def _col(sheet: str, header: str) -> str:
    return f"INDEX('{sheet}'!A:{TASK_LOOKUP_LAST_COL},,MATCH(\"{header}\",'{sheet}'!1:1,0))"


def task_col(header: str) -> str:
    """The whole column of 📋 任務列表 whose header row says `header`."""
    return _col(TASK_SHEET, header)


def log_col(header: str) -> str:
    """The whole column of 📝 工作日誌 whose header row says `header`."""
    return _col(WORK_LOG_SHEET, header)


def task_lookup(header: str, id_ref: str) -> str:
    """The task-list value of `header` for the task whose ID is `id_ref`, or blank."""
    return f'IFERROR(INDEX({task_col(header)},MATCH({id_ref},{task_col("ID")},0)),"")'


NOT_EPIC = f'{task_col("Type")},"<>{EPIC_TYPE}"'  # COUNTIFS/SUMIFS criteria pair


TASK_ROWS = f'{task_col("ID")},"<>",{task_col("ID")},"<>ID"'  # real task rows only: no blank rows, no header


def _with_not_epic(criteria: str) -> str:
    return criteria if f'"<>{EPIC_TYPE}"' in criteria else f"{criteria},{NOT_EPIC}"


def completion_pct(criteria: str) -> str:
    """Done share (0-1) of the non-Epic tasks matching `criteria` (COUNTIFS pairs): by Story Points, by count when no points."""
    c = f"{_with_not_epic(criteria)},{TASK_ROWS}"
    sp, status = task_col("Story Points"), task_col("Status")
    return (f'IFERROR(IF(SUMIFS({sp},{c})>0,SUMIFS({sp},{c},{status},"{STATUS_DONE}")/SUMIFS({sp},{c}),'
            f'COUNTIFS({c},{status},"{STATUS_DONE}")/COUNTIFS({c})),0)')


def _member_done(func: str, name_ref: str) -> str:
    sp = f'{task_col("Story Points")},' if func == "SUMIFS" else ""
    return (f'{func}({sp}{task_col("Assignee")},"*"&{name_ref}&"*",'
            f'{task_col("Status")},"{STATUS_DONE}",{NOT_EPIC})')


def member_done_sp(name_ref: str) -> str:
    """Done Story Points of the member named by `name_ref` (wildcard on the assignee cell)."""
    return _member_done("SUMIFS", name_ref)


def member_done_count(name_ref: str) -> str:
    """Done non-Epic task count of the member named by `name_ref`."""
    return _member_done("COUNTIFS", name_ref)


def current_sprint_ref() -> str:
    """The Sprint number in 🏃 Sprint 計畫 B1; 0 when B1 is not a number."""
    return f"IFERROR(VALUE('{SPRINT_SHEET}'!$B$1),0)"
