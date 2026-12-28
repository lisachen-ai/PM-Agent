"""Bridge between project-manager's commands and the Notion sync core (no I/O, no PM private files).

- normalize_hierarchy: the output of `pm.py tasks --json --with-epics` -> the `pm` shape the planners use,
  or pm_incomplete when a task has no known Epic or a list is missing (PM-dependent sync then waits).
- subtask_requests: the plan's `pm_writes.subtasks_new` -> PM `subtasks preview|apply` items; a child PM
  already has (one same-title row under the same task) is linked instead of recreated.
- link_ops: PM's completed request IDs -> one batch of `set_pm_link` ops.
"""
import hashlib
import json

LISTS = ("epics", "tasks", "subtasks")


def _key(title):
    return " ".join(str(title or "").split()).casefold()


def normalize_hierarchy(payload):
    """{"status": "ok", "pm": {project_name, epics, tasks, subtasks}} or {"status": "pm_incomplete", "problems"}."""
    if not isinstance(payload, dict) or payload.get("ok") is False:
        return {"status": "pm_incomplete", "problems": ["pm_unavailable"]}
    problems = [f"missing_{k}" for k in LISTS
                if not isinstance(payload.get(k), list) or not all(isinstance(x, dict) for x in payload[k])]
    if problems:
        return {"status": "pm_incomplete", "problems": problems}
    epic_ids = {e.get("epic_id") for e in payload["epics"] if e.get("epic_id")}
    problems = [f"task_without_epic:{t.get('task_id') or '?'}" for t in payload["tasks"]
                if not t.get("task_id") or t.get("epic_id") not in epic_ids]
    if problems:
        return {"status": "pm_incomplete", "problems": problems}
    pm = {"project_name": payload.get("project_name") or ""}
    pm.update({k: [dict(x) for x in payload[k]] for k in LISTS})
    pm["subtasks"] = [s for s in pm["subtasks"] if s.get("subtask_id")]
    return {"status": "ok", "pm": pm}


def request_id(parent_key, title):
    """Stable across retries of the same journal child, so PM can prove an earlier append."""
    digest = hashlib.sha256(json.dumps([parent_key, title], ensure_ascii=False).encode("utf-8")).hexdigest()
    return "nr-" + digest[:16]


def _link(item, subtask_id):
    return {"op": "set_pm_link", "parent_key": item["parent_key"], "name": item["title"],
            "pm_subtask_id": subtask_id}


def subtask_requests(pm_new, pm):
    """{"create": PM items, "links": set_pm_link ops, "ambiguous": [...]} for the plan's new PM children."""
    subtasks = (pm or {}).get("subtasks") or []
    create, links, ambiguous = [], [], []
    for item in pm_new or []:
        same = [s["subtask_id"] for s in subtasks
                if s.get("task_id") == item["task_id"] and _key(s.get("title")) == _key(item["title"])]
        if len(same) == 1:
            links.append(_link(item, same[0]))
        elif same:
            ambiguous.append({"parent_key": item["parent_key"], "title": item["title"], "subtask_ids": same})
        else:
            create.append({"request_id": request_id(item["parent_key"], item["title"]), "task_id": item["task_id"],
                           "epic_id": item.get("epic_id") or "", "title": item["title"],
                           "status": item.get("status") or "", "due": item.get("due_date") or "", "assignee": ""})
    return {"create": create, "links": links, "ambiguous": ambiguous}


def subtask_requests_multi(pm_new, pms):
    """Several PM sources (design §4 多 PM 來源): each new child is matched only inside its own source's PM
    (`pm_source`, which a multi-source plan always sets); every create item keeps `pm_source` so the caller
    writes it to that project's PM. An item naming no listed source is held back as ambiguous.
    pms: {source code: normalized pm}."""
    out = {"create": [], "links": [], "ambiguous": []}
    out["ambiguous"] = [{"parent_key": i["parent_key"], "title": i["title"], "pm_source": i.get("pm_source"),
                         "reason": "unknown_pm_source"} for i in pm_new or [] if i.get("pm_source") not in pms]
    for src, pm in pms.items():
        mine = [i for i in pm_new or [] if i.get("pm_source") == src]
        part = subtask_requests(mine, pm)
        for item in part["create"]:
            item["pm_source"] = src
        for k in out:
            out[k] += part[k]
    return out


def link_ops(pm_new, result):
    """One set_pm_link op per new child PM reports completed (created now or proven from an earlier run)."""
    done = {c.get("request_id"): c.get("subtask_id") for c in (result or {}).get("completed") or []}
    ops = []
    for item in pm_new or []:
        subtask_id = done.get(request_id(item["parent_key"], item["title"]))
        if subtask_id:
            ops.append(_link(item, subtask_id))
    return ops
