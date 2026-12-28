"""Sync operations between a project's notion.json cache and Notion."""

import hashlib
import json

from notion_client import NotionError
from notion_log import upsert_dated_section
from datetime import date

from notion_props import STATUS_TO_NOTION, norm_id, normalize_due, parse_due, project_props, read_project, read_task, task_props
from icons import IDEA_ICON, has_icon, icon_of, pick_icon
from sync_state import (epic_key, find_in_project, find_sub, find_task, pm_src, project_page_ids, resolve_project, tag_src,
                        unique_key)
from ordering import cache_conflicts, order_init


# Properties read_task needs during pull; asking only for these keeps responses small.
PULL_PROPERTIES = ["任務名稱", "狀態", "上層項目", "截止日", "優先級", "順序", "所屬專案"]
ORDER_FIELD = "順序"
# Notion rejects a compound filter with more than 100 conditions (measured 2026-11-26).
OR_BATCH = 50


def _pull_conditions(state):
    conds = [{"property": "所屬專案", "relation": {"contains": pid}} for pid in project_page_ids(state)]
    conds += [{"property": "上層項目", "relation": {"contains": t["page_id"]}} for t in state.get("tasks", [])]
    return conds


def _query_current(client, cfg, state):
    """Pages of every batch. A batch whose 順序 read is rejected falls back for that batch only (spec B1)."""
    read, blind = {}, {}   # page_id -> task read with / without 順序
    with_order = fallback = 0  # batches read with 順序 / retried without it
    conds = _pull_conditions(state)
    for i in range(0, len(conds), OR_BATCH):
        flt = {"or": conds[i:i + OR_BATCH]}
        try:
            pages, into = client.query_data_source(cfg["tasks_ds_id"], flt, properties=PULL_PROPERTIES), read
            with_order += 1
        except NotionError as e:
            if e.status != 400 or e.code != "validation_error":
                raise
            # 順序 rejected (e.g. not created yet): retry this batch without it; later batches still ask for it.
            pages, into = client.query_data_source(cfg["tasks_ds_id"], flt, properties=_NO_ORDER), blind
            fallback += 1
        for p in pages:
            t = read_task(p)
            into[t["page_id"]] = t
    # The field is missing only when no batch could read it.
    state["order_field"] = bool(with_order) or not fallback
    current = dict(blind, **read)
    if state["order_field"]:
        cached = {norm_id(t["page_id"]): t.get("order") for t in state.get("tasks", [])}
        cached.update({norm_id(e["page_id"]): e.get("order")
                       for t in state.get("tasks", []) for e in t.get("subitems") or []})
        for pid in blind.keys() - read.keys():  # number unknown for this pull: keep the cached one
            current[pid]["order"] = cached.get(pid)
            current[pid]["order_unknown"] = True  # never initialized or reported from this read
    return current


_NO_ORDER = [p for p in PULL_PROPERTIES if p != ORDER_FIELD]


def _ord(state, op):
    """The op's order, or None when the 順序 property does not exist (writing it would be rejected)."""
    return op.get("order") if state.get("order_field", True) is not False else None


def ensure_order_field(client, cfg, check=False):
    """Report (check=True) or create the 順序 number property: one GET, at most one PATCH."""
    exists = ORDER_FIELD in (client.get_data_source(cfg["tasks_ds_id"]).get("properties") or {})
    if check:
        return {"exists": exists}
    if exists:
        return {"exists": True, "created": False}
    client.update_data_source(cfg["tasks_ds_id"], {ORDER_FIELD: {"number": {}}})
    return {"exists": True, "created": True}


def _suffixed(task):
    """The cache key is not the journal's name: another project had the name first (unique_key)."""
    return bool(task.get("name")) and task["name"] != task["key"]


def _rebuild_subitems(state, current, order_changed=None):
    """Make each parent's sub-item cache match Notion; report status edits and manual additions.

    Existing entries keep their cached status (so a Notion edit is reported until
    reconciled); membership, name, due, and priority follow Notion.
    """
    sub_changed, sub_new = [], []
    # Previous entries across every parent, so a sub-item moved in Notion keeps its links.
    old = {norm_id(e["page_id"]): e for t in state.get("tasks", []) for e in t.get("subitems") or []}
    for task in state.get("tasks", []):
        parent = norm_id(task["page_id"])
        children = [t for t in current.values() if parent in t["parent_ids"]]
        had_cache = "subitems" in task
        rebuilt = []
        for c in children:
            prev = old.get(c["page_id"])
            entry = {"name": c["name"], "page_id": c["page_id"], "status": c["status"],
                     "due": c["due"], "priority": c["priority"]}
            if c.get("order") is not None:
                entry["order"] = c["order"]
            if c.get("order_unknown") and c.get("order") is None:
                entry["order_unknown"] = True  # 順序 not read this pull: no init, adopt silently next time
            if prev is not None:
                quiet = c.get("order_unknown") or prev.get("order_unknown")
                if order_changed is not None and not quiet and prev.get("order") != c.get("order") \
                        and not prev.get("pm_subtask_id"):
                    change = {"parent_key": task["key"], "name": c["name"],
                              "cached": prev.get("order"), "current": c.get("order")}
                    order_changed.append(dict(change, parent=task["name"], project=task.get("project"))
                                         if _suffixed(task) else change)
                entry["status"] = prev.get("status")
                for k in ("pm_subtask_id", "last_log_date"):
                    if prev.get(k) is not None:
                        entry[k] = prev[k]
                aliases = list(prev.get("aliases") or [])
                if prev.get("name") and prev["name"] != c["name"] and prev["name"] not in aliases:
                    aliases.append(prev["name"])  # renamed in Notion: the journal may still use the old name
                if aliases:
                    entry["aliases"] = aliases
                if c["status"] != prev.get("status"):
                    sub_changed.append({"parent_key": task["key"], "name": c["name"], "page_id": c["page_id"],
                                        "cached": prev.get("status"), "current": c["status"]})
            elif had_cache:
                sub_new.append({"parent_key": task["key"], "name": c["name"], "page_id": c["page_id"],
                                "status": c["status"], "due": c["due"]})
            rebuilt.append(entry)
        task["subitems"] = rebuilt
    return sub_changed, sub_new


def pull(client, cfg, state):
    """Report external changes and rebuild the sub-item cache in `state` (caller saves it)."""
    current = _query_current(client, cfg, state)

    changed, missing, order_changed = [], [], []
    cached_ids = set()
    for task in state.get("tasks", []):
        pid = norm_id(task["page_id"])
        cached_ids.add(pid)
        if pid in current:
            now = current[pid]["status"]
            if now != task.get("status"):
                changed.append({"key": task["key"], "page_id": pid, "cached": task.get("status"), "current": now})
            cur = current[pid]
            if not state["order_field"]:
                pass
            elif cur.get("order_unknown"):
                if task.get("order") is None:
                    task["order_unknown"] = True  # keeps it out of order_init until a pull reads it
            elif task.pop("order_unknown", None):
                task["order"] = cur.get("order")  # first real read: adopt silently, nothing changed in Notion
            elif cur.get("order") != task.get("order"):
                if not task.get("pm_task_id"):  # PM numbers are reverted by pm-diff, never mirrored to the journal
                    entry = {"parent_key": None, "name": task.get("name") or task["key"], "cached": task.get("order"),
                             "current": current[pid].get("order")}
                    order_changed.append(dict(entry, project=task.get("project")) if _suffixed(task) else entry)
                task["order"] = current[pid].get("order")
        elif _is_missing(client, task["page_id"], project_page_ids(state)):
            missing.append({"key": task["key"], "page_id": task["page_id"]})

    ignored = {norm_id(i) for i in state.get("ignored_pages", [])}
    subs = {norm_id(e["project_page_id"]): key for key, e in (state.get("sub_projects") or {}).items()
            if e.get("project_page_id")}
    new = [
        dict({"page_id": pid, "name": t["name"], "status": t["status"]},
             **_owner(state, subs, t),
             **({"order": t["order"]} if t.get("order") is not None else {}),  # track / rebind copy it (B4)
             **({"order_unknown": True} if t.get("order_unknown") else {}))
        for pid, t in current.items()
        if pid not in cached_ids and pid not in ignored and not t["parent_ids"]
    ]

    by_key = {t["key"]: t for t in state.get("tasks", [])}
    unresolved = []
    for key in state.get("unresolved", []):
        task = by_key.get(key)
        if task and norm_id(task["page_id"]) in current:
            unresolved.append({"key": key, "current": current[norm_id(task["page_id"])]["status"]})

    sub_changed, sub_new = _rebuild_subitems(state, current, order_changed if state["order_field"] else None)
    result = {"changed": changed, "new": new, "missing": missing, "unresolved": unresolved,
              "sub_changed": sub_changed, "sub_new": sub_new, "order_field_missing": not state["order_field"]}
    if state["order_field"]:
        result["order_changed"] = order_changed
        created = {pid: t.get("created") for pid, t in current.items()}
        result["order_conflicts"] = cache_conflicts(state, created)
        init = order_init(state, created)
        if init["ops"]:
            result["order_init"] = init
    _refresh_names(client, cfg, state)
    return result


def _owner(state, subs, task):
    """{"project": sub-project key} of a task read from Notion; {} for the bound project's own (and Epic) tasks."""
    if norm_id(state["project_page_id"]) in task["project_ids"]:
        return {}
    key = next((subs[p] for p in task["project_ids"] if p in subs), None)
    return {"project": key} if key is not None else {}


def _refresh_names(client, cfg, state):
    """Cache the Notion names of the bound project and sub-projects (one query); any failure keeps the cache."""
    try:
        subs = state.get("sub_projects") or {}
        codes = [c for c in [state.get("project_code")] + [e.get("code") for e in subs.values()] if c]
        if not codes:
            return
        flt = {"or": [{"property": "專案代號", "rich_text": {"equals": c}} for c in codes]}
        names = {}
        statuses = {}
        for page in client.query_data_source(cfg["projects_ds_id"], filter=flt,
                                             properties=["專案名稱", "專案代號", "專案狀態"]):
            p = read_project(page)
            if p["code"] and p["name"]:
                names[p["code"]] = p["name"]
            if p["code"] and p["project_status"]:
                statuses[p["code"]] = p["project_status"]
        if names.get(state.get("project_code")):
            state["project_name"] = names[state["project_code"]]
        if statuses.get(state.get("project_code")):
            state["project_status"] = statuses[state["project_code"]]
        for e in subs.values():
            if names.get(e.get("code")):
                e["name"] = names[e["code"]]
            if statuses.get(e.get("code")):
                e["project_status"] = statuses[e["code"]]
    except Exception:  # names are a convenience: pull must never fail because of them
        return


def _is_missing(client, page_id, project_ids):
    try:
        t = read_task(client.get_page(page_id))
    except NotionError as e:
        if e.status == 404:
            return True
        raise
    return t["in_trash"] or not any(norm_id(p) in t["project_ids"] for p in project_ids)


class _UnknownTask(Exception):
    pass


def _task(state, key):
    t = find_task(state, key)
    if t is None:
        raise _UnknownTask(key)
    return t


def _new_entry(key, page_id, status, pm_task_id=None, due=None):
    return {"key": key, "aliases": [], "page_id": page_id, "pm_task_id": pm_task_id,
            "due": due, "status": status, "last_log_date": None}


def _check_status(status):
    if status not in STATUS_TO_NOTION:
        raise KeyError(f"invalid status {status!r}")


def _plan_set_status(state, op, workday, planned):
    _check_status(op["status"])
    t = _task(state, op["key"])
    props = task_props(status=op["status"])
    if op["status"] == "done" and planned.get(id(t), t.get("status")) != "done":
        props.update(task_props(done_date=workday))
    if op["status"] == "blocked" and op.get("blocker_note"):
        props.update(task_props(note=op["blocker_note"]))
    planned[id(t)] = op["status"]
    return t["page_id"], props, lambda: t.__setitem__("status", op["status"])


def _project_page(state, op):
    """Notion project page for an op: Epic, sub-project, or the bound project."""
    if op.get("epic_id"):
        return _epic(state, op)["project_page_id"]
    if op.get("sub_project") or op.get("project"):
        return _sub_project(state, op.get("sub_project") or op.get("project"))["project_page_id"]
    return state["project_page_id"]


def _sub_project(state, key):
    e = (state.get("sub_projects") or {}).get(key)
    if e is None:
        raise _UnknownTask(key)
    return e


def _create_task(client, cfg, state, op, workday, created):
    if any(t["key"].strip().casefold() == op["key"].strip().casefold() for t in state.get("tasks", [])):
        return
    _check_status(op["status"])
    props = task_props(name=op.get("name") or op["key"], project_page_id=_project_page(state, op), status=op["status"],
                       due=op.get("due"), source=op.get("source"), pm_task_id=op.get("pm_task_id"),
                       note=op.get("note") or None, priority=op.get("priority"), order=_ord(state, op))
    page = client.create_page(cfg["tasks_ds_id"], props)
    pid = page["id"]
    entry = _new_entry(op["key"], pid, op["status"], op.get("pm_task_id"), op.get("due"))
    entry["subitems"] = []
    if op.get("priority"):
        entry["priority"] = op["priority"]
    if _ord(state, op) is not None:
        entry["order"] = _ord(state, op)
    entry["project"] = op.get("project")
    tag_src(entry, state, op.get("pm_source"))
    if op.get("name") and op["name"] != op["key"]:
        entry["name"] = op["name"]
    state["tasks"].append(entry)
    created[op["key"]] = pid
    _create_subitems(client, cfg, pid, op.get("subitems", []), op.get("source"), workday, entry["subitems"])


def _create_subitems(client, cfg, parent_id, subitems, source, workday, cache):
    """Create sub-items not yet in `cache`, appending each one to it as soon as it exists in Notion."""
    seen = {e["name"].strip().casefold() for e in cache}
    for raw in subitems:
        name, due = parse_due(raw, date.fromisoformat(workday))
        if name.strip().casefold() in seen:
            continue
        page = client.create_page(cfg["tasks_ds_id"], task_props(name=name, parent_page_id=parent_id,
                                                                 status="todo", due=due, source=source))
        cache.append({"name": name, "page_id": page["id"]})
        seen.add(name.strip().casefold())


def _add_subitems(client, cfg, state, op, workday):
    t = _task(state, op["key"])
    if "subitems" not in t:  # tracked before sub-items were cached: read them from Notion once
        children = client.query_data_source(cfg["tasks_ds_id"],
                                            {"property": "上層項目", "relation": {"contains": t["page_id"]}},
                                            properties=["任務名稱"])
        t["subitems"] = [{"name": c["name"], "page_id": c["page_id"]} for c in map(read_task, children)]
    _create_subitems(client, cfg, t["page_id"], op.get("subitems", []), op.get("source"), workday, t["subitems"])


def _plan_set_due(state, op, workday, planned):
    t = _task(state, op["key"])
    return t["page_id"], task_props(due=op["due"]), lambda: t.__setitem__("due", op["due"])


def _task_log(client, cfg, state, op, workday, verify):
    t = _task(state, op["key"])
    known_absent = not verify and t.get("last_log_date") != workday
    upsert_dated_section(client, t["page_id"], workday, op["lines"], known_absent=known_absent)
    t["last_log_date"] = workday


def _project_log(client, cfg, state, op, workday, verify):
    """Dated summary on the bound project page, or on an Epic's project when `epic_id` is given."""
    if op.get("epic_id") or op.get("sub_project"):
        holder = _epic(state, op) if op.get("epic_id") else _sub_project(state, op["sub_project"])
        known_absent = not verify and holder.get("log_date") != workday
        upsert_dated_section(client, holder["project_page_id"], workday, op["lines"], known_absent=known_absent)
        holder["log_date"] = workday
        return
    known_absent = not verify and state.get("project_log_date") != workday
    upsert_dated_section(client, state["project_page_id"], workday, op["lines"], known_absent=known_absent)
    state["project_log_date"] = workday


def _plan_set_latest(state, op, workday, planned):
    page = _project_page(state, op)
    return page, project_props(latest=op["text"]), lambda: _record_daily(state, op, workday)


def _trash_task(client, cfg, state, op, workday):
    t = _task(state, op["key"])
    client.update_page(t["page_id"], in_trash=True)
    _forget(state, t)


def _forget(state, task):
    state["tasks"] = [x for x in state["tasks"] if x is not task]
    state["unresolved"] = [k for k in state.get("unresolved", []) if k != task["key"]]


def _cache_only(state, op):
    kind = op["op"]
    if kind == "track":
        project = op.get("project")
        if project:
            _sub_project(state, project)  # an unknown project is refused, never filed under the bound one
        tracked = {norm_id(t["page_id"]) for t in state["tasks"]}
        if norm_id(op["page_id"]) not in tracked and find_in_project(state, op["key"], project) is None:
            key = unique_key(state, op["key"], project)
            entry = _new_entry(key, op["page_id"], op.get("status"), op.get("pm_task_id"))
            if project:
                entry["project"] = project
            if key != op["key"]:
                entry["name"] = op["key"]
            if op.get("order") is not None:  # the page's current 順序, so the next pull reports no change
                entry["order"] = op["order"]
            if op.get("order_unknown"):
                entry["order_unknown"] = True
            state["tasks"].append(entry)
    elif kind == "ignore":
        if op["page_id"] not in state["ignored_pages"]:
            state["ignored_pages"].append(op["page_id"])
    elif kind == "untrack":
        _forget(state, _task(state, op["key"]))
    elif kind == "rebind":
        t = _task(state, op["key"])
        if op.get("project"):
            _sub_project(state, op["project"])  # an unknown project is refused before anything changes
        t["page_id"] = op["page_id"]
        t["project"] = op.get("project")  # the new page's own project; none = the bound project
        t.pop("order", None)  # the old page's number never carries over; the new page's 順序 does (B4)
        t.pop("order_unknown", None)
        if op.get("order") is not None:
            t["order"] = op["order"]
        if op.get("order_unknown"):
            t["order_unknown"] = True
    elif kind == "add_alias":
        t = _task(state, op["key"])
        if op["alias"] not in t["aliases"]:
            t["aliases"].append(op["alias"])
    elif kind == "unresolve":
        if op["key"] not in state["unresolved"]:
            state["unresolved"].append(op["key"])
    elif kind == "alias_project":
        _alias_project(state, op)
    elif kind == "adopt_project":  # use an existing Notion project for a journal 專案 name
        if resolve_project(state, op["name"]) is None:
            state.setdefault("sub_projects", {})[op["name"]] = {
                "project_page_id": op["project_page_id"], "code": op.get("code"), "icon": op.get("icon"), "aliases": [],
                "name": op["name"]}
    elif kind == "mark_seeded":
        if op.get("pm_source"):
            state.setdefault("pm_sources_seeded", {})[op["pm_source"]] = op.get("workday")
        else:
            state["pm_seeded_at"] = op.get("workday")
    elif kind == "set_pm_link":
        _set_pm_link(state, op)
    elif kind == "resolve":
        state["unresolved"] = [k for k in state["unresolved"] if k != op["key"]]


# --- two-level hierarchy ops (spec PM_dev/2026-11-26-notion-sync-hierarchy-design.md) ---

def _sub(state, parent_key, name):
    """Return (parent task, sub-item cache entry) or raise _UnknownTask."""
    parent = _task(state, parent_key)
    entry = find_sub(parent, name)
    if entry is None:
        raise _UnknownTask(f"{parent_key}/{name}")
    return parent, entry


def _done_date(op, workday):
    """完成日 for a newly created Done item: an op's own `done_date` (PM's, possibly None = leave empty) or today."""
    return op["done_date"] if "done_date" in op else workday


def _status_props(status, previous, workday, blocker_note=None):
    """`workday` is the 完成日 stamped when an item newly becomes done (callers may pass PM's date, or None)."""
    _check_status(status)
    props = task_props(status=status)
    if status == "done" and previous != "done" and workday:
        props.update(task_props(done_date=workday))
    if status == "blocked" and blocker_note:
        props.update(task_props(note=blocker_note))
    return props


def _create_parent(client, cfg, state, op, workday, created):
    if op.get("pm_task_id") and any(t.get("pm_task_id") == op["pm_task_id"] and pm_src(t, state) == pm_src(op, state)
                                    for t in state.get("tasks", [])):
        return
    if any(t["key"].strip().casefold() == op["key"].strip().casefold() for t in state.get("tasks", [])):
        return
    _check_status(op["status"])
    project = _project_page(state, op)
    props = task_props(name=op.get("name") or op["key"], project_page_id=project, status=op["status"], due=op.get("due"),
                       priority=op.get("priority"), pm_task_id=op.get("pm_task_id"),
                       source="PM" if op.get("pm_task_id") else "journal", order=_ord(state, op))
    if op["status"] == "done" and _done_date(op, workday):
        props.update(task_props(done_date=_done_date(op, workday)))
    pid = client.create_page(cfg["tasks_ds_id"], props)["id"]
    entry = _new_entry(op["key"], pid, op["status"], op.get("pm_task_id"), op.get("due"))
    entry.update({"epic_id": op.get("epic_id"), "priority": op.get("priority"), "subitems": [],
                  "project": op.get("project")})
    if op.get("pm_task_id"):
        tag_src(entry, state, op.get("pm_source"))
    if _ord(state, op) is not None:
        entry["order"] = _ord(state, op)
    if op.get("name") and op["name"] != op["key"]:
        entry["name"] = op["name"]
    state["tasks"].append(entry)
    created[op["key"]] = pid


def _plan_set_parent(state, op, workday, planned):
    t = _task(state, op["key"])
    props = {}
    if op.get("status"):
        props.update(_status_props(op["status"], planned.get(id(t), t.get("status")), workday))
        planned[id(t)] = op["status"]
    order = _ord(state, op)
    props.update(task_props(name=op.get("name"), due=op.get("due"), priority=op.get("priority"),
                            clear_due=bool(op.get("clear_due")), order=order))

    def commit():
        for field in ("status", "due", "priority"):
            if op.get(field):
                t[field] = op[field]
        if order is not None:
            t["order"] = order
        if op.get("clear_due"):
            t["due"] = None
        if op.get("name") and op["name"] != t["key"]:
            t["aliases"] = [a for a in dict.fromkeys(t["aliases"] + [t["key"]]) if a != op["name"]]
            t["key"] = unique_key(state, op["name"], t.get("project"))
            t.pop("name", None)
            if t["key"] != op["name"]:  # another project has a task of that name
                t["name"] = op["name"]
    return t["page_id"], props, commit


def _create_sub(client, cfg, state, op, workday):
    parent = _task(state, op["parent_key"])
    cache = parent.setdefault("subitems", [])
    wanted = op["name"].strip().casefold()
    if any(e["name"].strip().casefold() == wanted for e in cache):
        return
    props = _status_props(op["status"], None, _done_date(op, workday),
                          op.get("note") if op["status"] == "blocked" else None)
    props.update(task_props(name=op["name"], parent_page_id=parent["page_id"], due=op.get("due"),
                            priority=op.get("priority"), source=op.get("source") or "journal",
                            note=op.get("note") or None, order=_ord(state, op)))
    pid = client.create_page(cfg["tasks_ds_id"], props)["id"]
    entry = {"name": op["name"], "page_id": pid, "status": op["status"], "due": op.get("due"),
             "priority": op.get("priority")}
    if _ord(state, op) is not None:
        entry["order"] = _ord(state, op)
    if op.get("pm_subtask_id"):
        entry["pm_subtask_id"] = op["pm_subtask_id"]
    cache.append(entry)


def _plan_set_sub(state, op, workday, planned):
    _, entry = _sub(state, op["parent_key"], op["name"])
    props = {}
    if op.get("status"):
        props.update(_status_props(op["status"], planned.get(id(entry), entry.get("status")), workday,
                                   op.get("blocker_note")))
        planned[id(entry)] = op["status"]
    order = _ord(state, op)
    props.update(task_props(name=op.get("new_name"), due=op.get("due"), clear_due=bool(op.get("clear_due")),
                            priority=op.get("priority"), order=order))

    def commit():
        new = op.get("new_name")
        if new and new != entry["name"]:  # the old name stays as an alias: tomorrow's journal may still use it
            entry["aliases"] = [a for a in dict.fromkeys((entry.get("aliases") or []) + [entry["name"]]) if a != new]
            entry["name"] = new
        for field in ("status", "due", "priority"):
            if op.get(field):
                entry[field] = op[field]
        if order is not None:
            entry["order"] = order
        if op.get("clear_due"):
            entry["due"] = None
    return entry["page_id"], props, commit


def _move_sub(client, cfg, state, op, workday):
    src, entry = _sub(state, op["from_key"], op["name"])
    dst = _task(state, op["to_key"])
    props = {"上層項目": {"relation": [{"id": dst["page_id"]}]}}
    order = _ord(state, op)
    props.update(task_props(order=order))
    client.update_page(entry["page_id"], properties=props)
    if order is not None:
        entry["order"] = order
    src["subitems"] = [e for e in src["subitems"] if e is not entry]
    dst.setdefault("subitems", []).append(entry)


def _sub_log(client, cfg, state, op, workday, verify):
    _, entry = _sub(state, op["parent_key"], op["name"])
    known_absent = not verify and entry.get("last_log_date") != workday
    upsert_dated_section(client, entry["page_id"], workday, op["lines"], known_absent=known_absent)
    entry["last_log_date"] = workday


def _epic(state, op):
    """The cached Epic project an op names by `epic_id` (+ `pm_source` for another PM source)."""
    key = epic_key(state, op.get("pm_source"), op["epic_id"])
    e = (state.get("pm_epics") or {}).get(key)
    if e is None:
        raise _UnknownTask(key)
    return e


def _epic_code(state, op):
    return f'{pm_src(op, state)}-{op["epic_id"]}'


def _create_epic_project(client, cfg, state, op, workday):
    epics = state.setdefault("pm_epics", {})
    key = epic_key(state, op.get("pm_source"), op["epic_id"])
    if key in epics:
        return
    if not state.get("domain"):
        state["domain"] = read_project(client.get_page(state["project_page_id"]))["domain"]
    props = project_props(name=op["name"], code=_epic_code(state, op),
                          domain=state.get("domain"), project_status="進行中", due=op.get("due"))
    run = cfg.setdefault("_run", {})
    if "used_icons" not in run:  # one projects query per apply, shared by every Epic created in it
        run["used_icons"] = used_icons(client, cfg)
    icon = pick_icon(state.get("domain"), run["used_icons"])
    if icon:
        run["used_icons"].add(icon)
        pid = client.create_page(cfg["projects_ds_id"], props, icon=icon)["id"]
    else:
        pid = client.create_page(cfg["projects_ds_id"], props)["id"]
    epics[key] = {"project_page_id": pid, "name": op["name"], "due": op.get("due"),
                            "project_status": "進行中"}


def _plan_set_project(state, op, workday, planned):
    """An Epic project (epic_id), a sub-project (sub_project key), or the bound project (neither: status only)."""
    if op.get("epic_id") or op.get("sub_project"):
        e = _epic(state, op) if op.get("epic_id") else _sub_project(state, op["sub_project"])
        page, fields = e["project_page_id"], ("name", "due", "project_status")
    else:
        e, page, fields = state, state["project_page_id"], ("project_status",)
    props = project_props(name=op.get("name") if "name" in fields else None,
                          due=op.get("due") if "due" in fields else None,
                          project_status=op.get("project_status"),
                          clear_due=bool(op.get("clear_due")) and "due" in fields)

    def commit():
        for field in fields:
            if op.get(field):
                e[field] = op[field]
        if op.get("clear_due") and "due" in fields:
            e["due"] = None
    return page, props, commit


def _link_parent(client, cfg, state, op, workday):
    """Attach an existing same-name parent to a PM Task instead of creating a duplicate."""
    t = _task(state, op["key"])
    project = _epic(state, op)["project_page_id"] if op.get("epic_id") else state["project_page_id"]
    client.update_page(t["page_id"], properties=task_props(project_page_id=project, pm_task_id=op["pm_task_id"]))
    t["pm_task_id"], t["epic_id"] = op["pm_task_id"], op.get("epic_id")
    tag_src(t, state, op.get("pm_source"))


def _create_sub_project(client, cfg, state, op, workday):
    """A Notion project for a journal 專案 name (non-PM repos); emoji auto-picked.

    A given `code` must be well formed and unused in Notion; without one the code is `{project_code}-{n}`.
    """
    if resolve_project(state, op["name"]) is not None:
        return
    given = op.get("code")
    if given is not None:
        from ideas import CODE_RE  # local: ideas imports sync_ops lazily, never the other way at load time
        if not isinstance(given, str) or not CODE_RE.fullmatch(given):
            raise BindError("invalid_code")
    run = cfg.setdefault("_run", {})
    if "used_icons" not in run or (given is not None and "codes" not in run):
        projects = list_projects(client, cfg)
        run["used_icons"] = run.get("used_icons", _used(projects))
        run["codes"] = {p["code"] for p in projects if p["code"]}
    if given is not None and given in run["codes"]:
        raise BindError("code_exists")
    subs = state.setdefault("sub_projects", {})
    if not state.get("domain"):
        state["domain"] = read_project(client.get_page(state["project_page_id"]))["domain"]
    code = given if given is not None else f'{state["project_code"]}-{len(subs) + 2}'
    icon = pick_icon(state.get("domain"), run["used_icons"])
    props = project_props(name=op["name"], code=code, domain=state.get("domain"), project_status="進行中")
    if icon:
        run["used_icons"].add(icon)
        pid = client.create_page(cfg["projects_ds_id"], props, icon=icon)["id"]
    else:
        pid = client.create_page(cfg["projects_ds_id"], props)["id"]
    subs[op["name"]] = {"project_page_id": pid, "code": code, "icon": icon, "aliases": [], "name": op["name"]}
    run.setdefault("codes", set()).add(code)


def _alias_project(state, op):
    if op.get("target"):
        aliases = _sub_project(state, op["target"]).setdefault("aliases", [])
    else:
        aliases = state.setdefault("project_aliases", [])
    if op["name"] not in aliases:
        aliases.append(op["name"])


def _set_icon(client, cfg, state, op, workday):
    """Backfill an icon; never replace one the project already has."""
    if icon_of(client.get_page(op["project_page_id"])) is None:
        client.update_page(op["project_page_id"], icon=op["emoji"])


def _set_pm_link(state, op):
    _, entry = _sub(state, op["parent_key"], op["name"])
    entry["pm_subtask_id"] = op["pm_subtask_id"]


# Property writes are planned, merged per page, and sent as one PATCH per page.
_PROP_OPS = {
    "set_status": _plan_set_status,
    "set_due": _plan_set_due,
    "set_latest": _plan_set_latest,
    "set_parent": _plan_set_parent,
    "set_sub": _plan_set_sub,
    "set_project": _plan_set_project,
}
# Writes to other endpoints (page body, child pages) do not conflict with a pending property PATCH.
_BODY_OPS = {"task_log": _task_log, "project_log": _project_log, "sub_log": _sub_log}
_DAILY_TEXT = set(_BODY_OPS) | {"set_latest"}  # the day's text: the same content again changes nothing


def _daily_record(op, workday):
    """(target, [day, content hash]) of a daily-text op."""
    target = json.dumps([op.get(k) for k in ("op", "key", "parent_key", "name", "sub_project", "pm_source", "epic_id")],
                        ensure_ascii=False)
    content = json.dumps(op.get("lines") or op.get("text"), ensure_ascii=False)
    return target, [workday, hashlib.sha256(content.encode()).hexdigest()]


def _record_daily(state, op, workday):
    """Remember the last text written per target; records of other days are dropped."""
    target, record = _daily_record(op, workday)
    kept = {k: v for k, v in state.get("daily_text", {}).items() if v[0] == workday}
    state["daily_text"] = dict(kept, **{target: record})


def unwritten(state, ops, workday):
    """The ops that would change Notion: all but daily text already written that day with the same content."""
    written = state.get("daily_text", {})

    def is_written(op):
        if op.get("op") not in _DAILY_TEXT:
            return False
        target, record = _daily_record(op, workday)
        return written.get(target) == record
    return [op for op in ops if not is_written(op)]


_WRITE_OPS = {"trash_task": _trash_task, "add_subitems": _add_subitems, "create_sub": _create_sub,
              "move_sub": _move_sub, "create_epic_project": _create_epic_project, "link_parent": _link_parent,
              "set_icon": _set_icon, "create_sub_project": _create_sub_project}
_CACHE_OPS = {"track", "ignore", "untrack", "rebind", "add_alias", "unresolve", "resolve", "set_pm_link",
              "mark_seeded", "alias_project", "adopt_project"}


_NONIDEMPOTENT = {"create_task", "create_parent", "create_sub", "add_subitems",
                  "create_epic_project", "create_sub_project"}


def _binding_context(cfg, state):
    return {"project_page_id": state.get("project_page_id"),
            "project_code": state.get("project_code"),
            "projects_ds_id": cfg.get("projects_ds_id"),
            "tasks_ds_id": cfg.get("tasks_ds_id")}


def _binding_fingerprint(cfg, state):
    return hashlib.sha256(json.dumps(_binding_context(cfg, state), sort_keys=True).encode()).hexdigest()


def _pending_op(op, day, cfg, state):
    """Queued op plus its approval scope: state revision, op date and destination binding fingerprint."""
    return dict(op, workday=day, _binding=_binding_context(cfg, state),
                _approval={"revision": state.get("revision", 0), "workday": day,
                           "binding": _binding_fingerprint(cfg, state)})


def _stale_approval(op, cfg, state):
    """True when the approved destination changed. The recorded revision is audit only: pull and reconcile
    run (and save state) before replay by design, so a revision delta is not staleness."""
    scope = op.get("_approval")
    if scope is None:  # queued before scopes were recorded
        return False
    return scope["binding"] != _binding_fingerprint(cfg, state)


def apply(client, cfg, state, ops, workday, verify_logs=False):
    """Run ops in order. verify_logs=True always reads a page body before writing a log section."""
    cfg = dict(cfg, _run={})  # per-run scratch (e.g. icons already used), never persisted
    result = {"done": 0, "failed": 0, "created": {}}
    errors, warnings = [], []
    held = set()  # (parent_key, name) of sub-items whose move_sub is queued for replay
    batches = {}  # page_id -> {"props": {...}, "items": [(op, day, commit)]}
    planned = {}

    def fail(op, kind, day, err):
        queued = False
        if isinstance(err, NotionError):
            if kind in _NONIDEMPOTENT and (err.status == 0 or err.status >= 500):
                item = {"op": dict(op), "workday": day, "binding": _binding_context(cfg, state),
                        "error": err.code, "next_action": "review_remote_before_retry"}
                state.setdefault("uncertain", []).append(item)
            elif _retryable(err):
                state["pending"].append(_pending_op(op, day, cfg, state))
                queued = True
            else:
                errors.append({"op": kind, "key": op.get("key"), "error": err.code})
        elif isinstance(err, _UnknownTask):
            errors.append({"op": kind, "key": op.get("key") or str(err), "error": "unknown_task"})
        elif isinstance(err, BindError):  # e.g. create_sub_project with an invalid or taken code
            errors.append({"op": kind, "key": op.get("key"), "name": op.get("name"), "error": err.code})
        elif isinstance(err, ValueError):
            errors.append({"op": kind, "error": "unknown_op"})
        else:  # a malformed op must not abort the batch or lose earlier writes
            errors.append({"op": kind, "key": op.get("key"), "error": type(err).__name__})
        result["failed"] += 1
        return queued

    def flush():
        for page_id, batch in batches.items():
            try:
                client.update_page(page_id, properties=batch["props"])
            except Exception as e:
                for op, day, _ in batch["items"]:
                    fail(op, op.get("op"), day, e)
                continue
            for _, _, commit in batch["items"]:
                commit()
                result["done"] += 1
        batches.clear()
        planned.clear()

    for op in ops:
        kind = op.get("op")
        if kind in _NONIDEMPOTENT and state.get("uncertain"):
            # Freeze creates until remote identity is reviewed; changed optional fields
            # must not bypass unresolved writes. Independent idempotent ops can proceed.
            result["failed"] += 1
            errors.append({"op": kind, "error": "uncertainty_pending"})
            if "_approval" in op:  # a queued op must stay queued until the uncertainty is resolved
                state["pending"].append(op)
            continue
        day = op.get("workday") or workday
        held_key = (op.get("parent_key"), _fold(op.get("name")))
        if kind in _SUB_FOLLOWUPS and held_key in held:
            # A move_sub for this sub-item is queued: the cache still has it under the old parent, so run this after it.
            state["pending"].append(_pending_op(op, day, cfg, state))
            result["failed"] += 1
            continue
        op = _clean_due(op, day, warnings)
        if op is None:
            result["done"] += 1
            continue
        try:
            if kind in _PROP_OPS:
                page_id, props, commit = _PROP_OPS[kind](state, op, day, planned)
                if not props:  # nothing to write (e.g. only an order while 順序 is missing)
                    commit()
                    result["done"] += 1
                    continue
                batch = batches.setdefault(page_id, {"props": {}, "items": []})
                batch["props"].update(props)
                batch["items"].append((op, day, commit))
                continue
            if kind in _BODY_OPS:
                _BODY_OPS[kind](client, cfg, state, op, day, verify_logs)
                _record_daily(state, op, day)
            else:
                flush()
                if kind == "create_task":
                    _create_task(client, cfg, state, op, day, result["created"])
                elif kind == "create_parent":
                    _create_parent(client, cfg, state, op, day, result["created"])
                elif kind in _WRITE_OPS:
                    _WRITE_OPS[kind](client, cfg, state, op, day)
                elif kind in _CACHE_OPS:
                    _cache_only(state, dict(op, workday=day))
                else:
                    raise ValueError(kind)
            result["done"] += 1
        except Exception as e:
            if fail(op, kind, day, e) and kind == "move_sub":
                held.update({(op["from_key"], _fold(op["name"])), (op["to_key"], _fold(op["name"]))})
    flush()
    if errors:
        result["errors"] = errors
    if warnings:
        result["warnings"] = warnings
    if state.get("uncertain"):
        result["uncertain"] = list(state["uncertain"])
    return result


_SUB_FOLLOWUPS = {"set_sub", "sub_log", "set_pm_link", "move_sub"}


def _fold(name):
    return (name or "").strip().casefold()


def _clean_due(op, day, warnings):
    """Normalize an op's due to ISO. Unparseable: drop it with a warning (None = a whole set_due op has nothing left)."""
    raw = op.get("due")
    if not raw:
        return op
    iso = normalize_due(raw, day)
    if iso == raw:
        return op
    if iso is None:
        warnings.append({"kind": "bad_due", "op": op.get("op"), "key": op.get("key") or op.get("name"), "value": raw})
        return None if op.get("op") == "set_due" else dict(op, due=None)
    return dict(op, due=iso)


def _retryable(err):
    return err.status in (0, 429) or err.status >= 500


def replay(client, cfg, state, workday):
    queued = state.get("pending", [])
    deferred = [p for p in queued if "deferred_end_input" in p]
    ops = [p for p in queued if "deferred_end_input" not in p]
    blocked = [op for op in ops if op.get("_binding") is not None
               and op["_binding"] != _binding_context(cfg, state)]
    if blocked:
        return {"done": 0, "failed": len(blocked), "created": {},
                "errors": [{"error": "binding_mismatch"}]}
    if any(_stale_approval(op, cfg, state) for op in ops):
        return {"done": 0, "failed": len(ops), "created": {},
                "errors": [{"error": "stale_approval", "action": "replan"}]}
    state["pending"] = deferred
    adopted = reconcile_uncertain(client, cfg, state, workday)
    result = apply(client, cfg, state, ops, workday, verify_logs=True)
    if adopted:
        result["adopted"] = adopted
        for item in adopted:
            if item["created"]:
                result["created"][item["key"]] = item["page_id"]
    if state.get("uncertain"):
        result["uncertain"] = list(state["uncertain"])
    return result


class _Adopt:
    """Client view whose next create_page calls return pages that already exist remotely (no create request)."""

    def __init__(self, client, page_ids):
        self._client, self._ids = client, list(page_ids)

    def create_page(self, ds_id, properties, icon=None):
        if self._ids:
            return {"id": self._ids.pop(0)}
        return self._client.create_page(ds_id, properties, **({"icon": icon} if icon else {}))

    def __getattr__(self, name):
        return getattr(self._client, name)


_TASK_LOOKUP = ["任務名稱", "所屬專案", "上層項目", "PM 任務 ID"]


def _task_matches(client, cfg, name, link_prop, link_id, pm_task_id=None):
    """Ids of live tasks with this exact name, project/parent link and PM linkage (server filter + exact re-check)."""
    conds = [{"property": "任務名稱", "title": {"equals": name}},
             {"property": link_prop, "relation": {"contains": link_id}}]
    if pm_task_id:
        conds.append({"property": "PM 任務 ID", "rich_text": {"equals": pm_task_id}})
    out = []
    for page in client.query_data_source(cfg["tasks_ds_id"], filter={"and": conds}, properties=_TASK_LOOKUP):
        t = read_task(page)
        linked = t["project_ids"] if link_prop == "所屬專案" else t["parent_ids"]
        if (_fold(t["name"]) == _fold(name) and norm_id(link_id) in linked and not t["in_trash"]
                and (not pm_task_id or t["pm_task_id"] == pm_task_id)):
            out.append(t["page_id"])
    return out


def _remote_matches(client, cfg, state, op, day):
    """One list of candidate page ids per write the lost request could have made."""
    kind = op["op"]
    if kind in ("create_task", "create_parent"):
        return [_task_matches(client, cfg, op.get("name") or op["key"], "所屬專案",
                              _project_page(state, op), op.get("pm_task_id"))]
    if kind == "create_sub":
        return [_task_matches(client, cfg, op["name"], "上層項目", _task(state, op["parent_key"])["page_id"])]
    if kind == "add_subitems":
        task = _task(state, op["key"])
        seen = {e["name"].strip().casefold() for e in task.get("subitems") or []}
        names = [parse_due(raw, date.fromisoformat(day))[0] for raw in op.get("subitems", [])]
        return [_task_matches(client, cfg, n, "上層項目", task["page_id"]) for n in names
                if n.strip().casefold() not in seen]
    if kind == "create_epic_project":
        code = _epic_code(state, op)
    else:
        code = op.get("code") or f'{state["project_code"]}-{len(state.get("sub_projects") or {}) + 2}'
    return [[p["page_id"] for p in list_projects(client, cfg)
             if p["code"] == code and _fold(p["name"]) == _fold(op["name"])]]


def _adopt(client, cfg, state, op, day, page_ids):
    """Run the original op's cache logic against already-existing remote pages; returns created {key: id}."""
    view, created, kind = _Adopt(client, page_ids), {}, op["op"]
    if kind == "create_task":
        _create_task(view, cfg, state, op, day, created)
    elif kind == "create_parent":
        _create_parent(view, cfg, state, op, day, created)
    elif kind == "add_subitems":
        _add_subitems(view, cfg, state, op, day)
    else:
        _WRITE_OPS[kind](view, cfg, state, op, day)
    return created


def reconcile_uncertain(client, cfg, state, workday):
    """Resolve lost-response creates against Notion without ever creating.

    Exactly one exact match per write: adopt it and clear the entry. Several or none: keep it in
    state["uncertain"] with reason ambiguous / no_match for the user to decide. Returns the adopted list.
    """
    cfg, adopted, kept = dict(cfg, _run={}), [], []
    for item in state.get("uncertain") or []:
        op, day = item["op"], item.get("workday") or workday
        if item.get("binding") != _binding_context(cfg, state):
            kept.append(dict(item, reason="binding_mismatch"))
            continue
        try:
            groups = _remote_matches(client, cfg, state, op, day)
            if any(len(g) > 1 for g in groups):
                kept.append(dict(item, reason="ambiguous", candidates=[i for g in groups for i in g]))
                continue
            if any(not g for g in groups):
                kept.append(dict(item, reason="no_match"))
                continue
            ids = [g[0] for g in groups]
            created = _adopt(client, cfg, state, op, day, ids)
        except Exception:
            kept.append(dict(item, reason="lookup_failed"))
            continue
        adopted.append({"op": op["op"], "key": op.get("key") or op.get("name"),
                        "page_id": ids[0] if ids else None, "created": bool(created)})
    state["uncertain"] = kept
    return adopted


class BindError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def list_projects(client, cfg, *, with_icon_presence=False):
    """`with_icon_presence` adds `has_icon` (any icon type, not only emoji) for write decisions."""
    out = []
    for page in client.query_data_source(cfg["projects_ds_id"]):
        p = read_project(page)
        row = {"page_id": p["page_id"], "code": p["code"], "name": p["name"],
               "domain": p["domain"], "project_status": p["project_status"], "icon": p["icon"]}
        if with_icon_presence:
            row["has_icon"] = has_icon(page)
        out.append(row)
    return out


def _used(projects):
    return {p["icon"] for p in projects if p["icon"] and p["icon"] != IDEA_ICON}


def used_icons(client, cfg):
    return _used(list_projects(client, cfg))


def suggest_icon(client, cfg, domain):
    """Read-only: first unused emoji of the domain's pool (never the reserved idea icon)."""
    return pick_icon(domain, used_icons(client, cfg))


def missing_icons(client, cfg):
    """Read-only: projects without an icon, each with a suggestion unique among all of them."""
    projects = list_projects(client, cfg)
    used = _used(projects)
    missing = []
    for p in projects:
        stale = p["icon"] == IDEA_ICON and p["project_status"] != "構想中"
        if p["icon"] and not stale:
            continue
        if p["project_status"] == "構想中":
            missing.append({"page_id": p["page_id"], "name": p["name"], "domain": p["domain"], "suggested": IDEA_ICON})
            continue
        suggested = pick_icon(p["domain"], used)
        if suggested:
            used.add(suggested)
        row = {"page_id": p["page_id"], "name": p["name"], "domain": p["domain"], "suggested": suggested}
        if stale:
            row["stale_idea_icon"] = True  # 💡 left on a non-idea page; bind replaces it
        missing.append(row)
    return {"missing": missing, "used": sorted(_used(projects))}


def overview(client, cfg):
    rows = []
    for page in client.query_data_source(cfg["projects_ds_id"]):
        p = read_project(page)
        if p["project_status"] in ("結案", "構想中"):
            continue
        rows.append({"icon": p["icon"], "domain": p["domain"], "name": p["name"], "project_status": p["project_status"],
                     "progress": p["progress"], "blocked": p["blocked"], "latest": p["latest"]})
    return sorted(rows, key=lambda r: (r["domain"] or "", r["name"]))


def find_project_id(client, cfg, code):
    matches = [p for p in list_projects(client, cfg) if p["code"] == code]
    if len(matches) != 1:
        raise BindError("code_not_unique")
    return matches[0]["page_id"]


def _choose_icon(projects, domain, icon):
    used = _used(projects)
    if icon == IDEA_ICON:
        raise BindError("icon_reserved")
    if icon:
        if icon in used:
            raise BindError("icon_taken")
        return icon
    return pick_icon(domain, used)


def bind_existing(client, cfg, code, icon=None, *, activating=False):
    """Return (page_id, icon); give the project an icon only when it has none.

    A 構想中 idea keeps the fixed 💡 on bind; activation picks its unique icon.
    """
    return bind_existing_named(client, cfg, code, icon, activating=activating)[:2]


def bind_existing_named(client, cfg, code, icon=None, *, activating=False):
    """bind_existing plus the project's Notion name: (page_id, icon, name)."""
    pid, chosen, p = _bind_existing(client, cfg, code, icon, activating=activating)
    return pid, chosen, p["name"] or None


def _bind_existing(client, cfg, code, icon, *, activating):
    if icon == IDEA_ICON:
        raise BindError("icon_reserved")
    projects = list_projects(client, cfg, with_icon_presence=True)
    matches = [p for p in projects if p["code"] == code]
    if len(matches) != 1:
        raise BindError("code_not_unique")
    p = matches[0]
    if p["project_status"] == "構想中":
        if icon and not activating:
            raise BindError("idea_icon_fixed")
        # Check the activation icon now, before 💡 or notion.json is written.
        if icon and icon in _used([q for q in projects if q["page_id"] != p["page_id"]]):
            raise BindError("icon_taken")
        if not p["has_icon"]:
            client.update_page(p["page_id"], icon=IDEA_ICON)
            return p["page_id"], IDEA_ICON, p
        return p["page_id"], p["icon"], p
    if p["icon"] and p["icon"] != IDEA_ICON:
        return p["page_id"], p["icon"], p
    if p["icon"] is None and p["has_icon"]:
        return p["page_id"], None, p  # uploaded/custom icon: keep it
    chosen = _choose_icon(projects, p["domain"], icon)
    if chosen:
        client.update_page(p["page_id"], icon=chosen)
    return p["page_id"], chosen, p


def create_project(client, cfg, code, name, domain, icon=None):
    """Return (page_id, icon) of a new project with a unique emoji icon."""
    projects = list_projects(client, cfg)
    if any(p["code"] == code for p in projects):
        raise BindError("code_exists")
    chosen = _choose_icon(projects, domain, icon)
    props = project_props(name=name, code=code, domain=domain, project_status="進行中")
    if chosen:
        return client.create_page(cfg["projects_ds_id"], props, icon=chosen)["id"], chosen
    return client.create_page(cfg["projects_ds_id"], props)["id"], None
