"""Epic rows of 📋 任務列表 follow their children (decision D5).

An Epic row cannot hold a formula over its own columns (circular reference), so every task-list write
computes these cells here: Status, Story Points, Start Date, Due Date and Assignee.
"""
from pm_constants import (
    DUE_HEADERS, EPIC_TYPE, STATUS_BLOCKED, STATUS_DONE, STATUS_HEADERS, STATUS_IN_PROGRESS, STATUS_TODO,
    TASK_FIELD_HEADERS,
)
from sheet_schema import first_present, safe_date

_H = TASK_FIELD_HEADERS


def _index(headers: list, names) -> "int | None":
    name = first_present(headers, names if isinstance(names, tuple) else (names,))
    return None if name is None else headers.index(name)


def _get(row: list, i: "int | None") -> str:
    return "" if i is None or i >= len(row) or row[i] is None else str(row[i]).strip()


def _put(row: list, i: int, value: str) -> None:
    while len(row) <= i:
        row.append("")
    row[i] = value


def _is_epic(row: list, type_i: "int | None") -> bool:
    return _get(row, type_i).lower() == EPIC_TYPE.lower()


def _status(statuses: list) -> str:
    if all(s == STATUS_DONE for s in statuses):
        return STATUS_DONE
    if all(s in (STATUS_DONE, STATUS_BLOCKED) for s in statuses):
        return STATUS_BLOCKED  # every open task is blocked; one open task not blocked keeps the Epic moving
    if all(s in ("", STATUS_TODO) for s in statuses):
        return STATUS_TODO
    return STATUS_IN_PROGRESS


def _points(rows: list, sp_i: "int | None") -> str:
    total = 0.0
    for row in rows:
        try:
            total += float(_get(row, sp_i))
        except ValueError:
            pass
    return str(int(total)) if total.is_integer() else str(total)


def _extreme(rows: list, i: "int | None", pick) -> str:
    """The cell text of the earliest/latest parseable date, or "" when no child has one."""
    dated = [(safe_date(_get(r, i)), _get(r, i)) for r in rows]
    dated = [d for d in dated if d[0] is not None]
    return pick(dated, key=lambda d: d[0])[1] if dated else ""


def apply_epic_rollup(headers: list, rows: list) -> None:
    """Set the computed cells of every Epic in `rows` (data rows, no header row), in place.
    Children are the non-Epic rows whose Parent ID is the Epic's ID; an Epic without children keeps its cells."""
    id_i, parent_i, type_i = (_index(headers, _H[k]) for k in ("id", "parent_id", "type"))
    status_i, sp_i = _index(headers, STATUS_HEADERS), _index(headers, _H["story_points"])
    start_i, due_i = _index(headers, _H["start_date"]), _index(headers, DUE_HEADERS)
    assignee_i = _index(headers, _H["assignee"])
    if id_i is None or parent_i is None:
        return
    children = {}
    for row in rows:
        if not _is_epic(row, type_i):
            children.setdefault(_get(row, parent_i), []).append(row)
    for row in rows:
        kids = children.get(_get(row, id_i)) if _is_epic(row, type_i) else None
        if not kids:
            continue
        cells = {
            status_i: _status([_get(k, status_i) for k in kids]) if status_i is not None else None,
            sp_i: _points(kids, sp_i) if sp_i is not None else None,
            start_i: _extreme(kids, start_i, min) if start_i is not None else None,
            due_i: _extreme(kids, due_i, max) if due_i is not None else None,
            assignee_i: "" if assignee_i is not None else None,
        }
        for i, value in cells.items():
            if i is not None and value is not None and not (value == "" and i in (start_i, due_i)):
                _put(row, i, value)
