"""Detail-sheet rows → plain data. No Google package is imported here, so local commands (the start briefing)
can read the cached sheet without it; pm_tasks.py adds the live read."""
from pm_constants import TASK_FIELD_HEADERS, TASK_SHEET, SUBTASK_SHEET, STATUS_HEADERS
from sheet_schema import first_present, get_cell, get_headers, is_epic_row


PLAN_KEYS = ("start_date", "sprint", "blocked_by", "story_points")


def extract_task_statuses(raw: list) -> list:
    if len(raw) < 2:
        return []
    headers = get_headers(raw, TASK_SHEET)
    status_header = _status_header(headers)
    tasks = []
    for row in raw[1:]:
        task_id = get_cell(row, headers, "ID").strip()
        if not task_id:
            continue
        if is_epic_row(task_id, get_cell(row, headers, "Type")):
            continue
        tasks.append({
            "task_id": task_id,
            "epic_id": get_cell(row, headers, "Parent ID"),
            "title": get_cell(row, headers, "Title"),
            "status": get_cell(row, headers, status_header),
            "due": get_cell(row, headers, "Due Date"),
            "actual_end_date": get_cell(row, headers, "Actual End Date"),
            "assignee": get_cell(row, headers, "Assignee").strip(),
            **{key: get_cell(row, headers, TASK_FIELD_HEADERS[key]) for key in PLAN_KEYS},
        })
    return tasks


def _status_header(headers: list) -> str:
    return first_present(headers, STATUS_HEADERS) or STATUS_HEADERS[0]


def extract_epics(raw: list) -> list:
    if len(raw) < 2:
        return []
    headers = get_headers(raw, TASK_SHEET)
    epics = []
    for row in raw[1:]:
        epic_id = get_cell(row, headers, "ID").strip()
        if epic_id and is_epic_row(epic_id, get_cell(row, headers, "Type")):
            epics.append({"epic_id": epic_id, "title": get_cell(row, headers, "Title"),
                          "status": get_cell(row, headers, _status_header(headers)),
                          "due": get_cell(row, headers, "Due Date")})
    return epics


def extract_subtasks(raw: list) -> list:
    if not raw or len(raw) < 2:
        return []
    headers = get_headers(raw, SUBTASK_SHEET)
    out = []
    for row in raw[1:]:
        sub_id = get_cell(row, headers, "Subtask ID").strip()
        if not sub_id:
            continue
        out.append({"subtask_id": sub_id, "task_id": get_cell(row, headers, "Task ID"),
                    "epic_id": get_cell(row, headers, "Epic ID"), "title": get_cell(row, headers, "子任務名稱"),
                    "status": get_cell(row, headers, "狀態"), "due": get_cell(row, headers, "截止日期")})
    return out


def extract_hierarchy(tasks_raw: list, subtasks_raw: list, project_name: str) -> dict:
    return {"project_name": project_name, "epics": extract_epics(tasks_raw),
            "tasks": extract_task_statuses(tasks_raw), "subtasks": extract_subtasks(subtasks_raw)}


def is_mine(task: dict, me: str) -> bool:
    """True when `me` is the assignee or one of several comma-separated co-assignees."""
    return me in (a.strip() for a in task["assignee"].split(","))


def only_mine(hierarchy: dict, me: str) -> dict:
    mine = [t for t in hierarchy["tasks"] if is_mine(t, me)]
    epic_ids = {t["epic_id"] for t in mine}
    task_ids = {t["task_id"] for t in mine}
    hierarchy["tasks"] = mine
    hierarchy["epics"] = [e for e in hierarchy["epics"] if e["epic_id"] in epic_ids]
    hierarchy["subtasks"] = [s for s in hierarchy["subtasks"] if s["task_id"] in task_ids]
    return hierarchy
