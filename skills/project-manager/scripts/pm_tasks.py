"""
Read-only: print every non-Epic task with its status as one JSON line.
Usage: python3 pm.py tasks [--start FOLDER] --json [--with-epics]
Output: [{"task_id": "TK-1", "epic_id": "EP-1", "title": "...", "status": "Done", "due": "2026-11-25"}]
With --with-epics: {"project_name", "epics": [{epic_id, title, status, due}], "tasks": [...],
                    "subtasks": [{subtask_id, task_id, epic_id, title, status, due}]}
With --mine: only tasks assigned to the `me` setting, each with "assignee"; output is
{"me", "me_found", "tasks": [...]}, or with --with-epics the same dict plus "me" and "me_found".
With --plan: each task also carries "assignee", "start_date", "sprint", "blocked_by" and
"story_points" (used by the plan adjustment).
Other tools read this output to compare project status with their own records.
"""
import json
from pm_constants import TASK_SHEET, SUBTASK_SHEET
from pm_config import read_cache
from sheets_api import SheetsClient
from sheet_schema import require_task_headers
from task_rows import (PLAN_KEYS, extract_epics, extract_hierarchy, extract_subtasks,  # noqa: F401 - re-exported
                       extract_task_statuses, is_mine, only_mine)


def _task_view(task: dict, mine: bool, plan: bool = False) -> dict:
    """The keys a task shows: assignee with --mine or --plan, the planning keys with --plan only."""
    hidden = set() if plan else set(PLAN_KEYS) | ({"assignee"} if not mine else set())
    return {k: v for k, v in task.items() if k not in hidden}


def _cache_covers(cached: dict, with_epics: bool) -> bool:
    return bool(cached.get("tasks")) and (not with_epics or bool(cached.get("subtasks")))


def cache_is_enough(cfg: dict, flags: tuple) -> bool:
    """True when a fresh cache answers the command, so no secrets or Sheets call is needed."""
    return _cache_covers(read_cache(cfg["project_code"]) or {}, "--with-epics" in flags)


def run(cfg: dict, *flags: str):
    with_epics, mine, plan = "--with-epics" in flags, "--mine" in flags, "--plan" in flags
    me = (cfg.get("me") or "").strip()  # pm.py has already refused --mine without `me`
    cached = read_cache(cfg["project_code"]) or {}
    raw, sub_raw = cached.get("tasks"), cached.get("subtasks")
    need = [name for name, have in ((TASK_SHEET, raw), (SUBTASK_SHEET, sub_raw if with_epics else True)) if not have]
    if need:
        client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
        data = client.batch_read(need)
        raw = raw or data.get(TASK_SHEET, [])
        sub_raw = sub_raw or data.get(SUBTASK_SHEET, [])
    require_task_headers(raw)
    if with_epics:
        out = extract_hierarchy(raw, sub_raw, cfg["project_name"])
        out["tasks"] = [_task_view(t, mine, plan) for t in out["tasks"]]
        if mine:
            out = only_mine(out, me)
            out.update(me=me, me_found=bool(out["tasks"]))
    else:
        tasks = extract_task_statuses(raw)
        if mine:
            tasks = [_task_view(t, True, plan) for t in tasks if is_mine(t, me)]
            out = {"me": me, "me_found": bool(tasks), "tasks": tasks}
        else:
            out = [_task_view(t, False, plan) for t in tasks]
    print(json.dumps(out, ensure_ascii=False))
