"""Pure rules for the two-level task hierarchy (spec: PM_dev/2026-11-26-notion-sync-hierarchy-design.md).

No Notion or PM calls live here; every function takes plain data and returns plain data.
"""

import re
from datetime import date

from notion_props import normalize_due, parse_due
from sync_state import (epic_key, find_in_project, find_sub as _find_sub, is_foreign, pm_seeded, pm_src, resolve_project,
                        tag_src, unique_key)
from ordering import assign_level, format_order, parse_order, pm_num

_NO_ID = 10 ** 9
_ID_NUM = re.compile(r"(\d+)\s*$")


def derive_parent_status(statuses):
    """Parent status from its sub-items (spec §5.3). None when there is nothing to derive from."""
    known = [s for s in statuses if s in ("todo", "doing", "blocked", "done")]
    if not known:
        return None
    if all(s == "done" for s in known):
        return "done"
    if all(s in ("done", "blocked") for s in known):
        return "blocked"  # every open child is blocked; one open child not blocked keeps the parent moving
    if all(s == "todo" for s in known):
        return "todo"
    return "doing"


def pm_order(epic_id, task_id, row_index):
    """Sort key for PM items: Epic number, Task number, then journal row order."""
    return (_id_num(epic_id), _id_num(task_id), row_index)


def _id_num(value):
    m = _ID_NUM.search(value or "")
    return int(m.group(1)) if m else _NO_ID


def sort_items(items):
    """Earlier due first, items without due last; ties broken by `order`."""
    return sorted(items, key=lambda i: (i.get("due") is None, i.get("due") or "", i.get("order", ())))


HIGH_DAYS = 1  # overdue, the base day, or the day after
MID_DAYS = 7
_LEVELS = ("low", "mid", "high")


def rank_priorities(items, base):
    """Map each open item id to high / mid / low by days from `base` (spec 2026-12-19 §4). The only place that
    ranks; the table is in references/status-map.md.

    Item: {id, due, status, parent?}. Only the date counts: no due date is low, also when listed for tomorrow.
    An item named as `parent` takes the highest level among itself and its open children. Done items are skipped.
    """
    day = date.fromisoformat(base)
    result = {}
    for i in items:
        if i.get("status") == "done":
            continue
        if i.get("due"):
            days = (date.fromisoformat(i["due"]) - day).days
            result[i["id"]] = "high" if days <= HIGH_DAYS else "mid" if days <= MID_DAYS else "low"
        else:
            result[i["id"]] = "low"
    for i in items:
        if i["id"] in result and i.get("parent") in result:
            result[i["parent"]] = max(result[i["parent"]], result[i["id"]], key=_LEVELS.index)
    return result


def _new_level(level, old):
    """The level to write, or None when it did not change. A blank level counts as low."""
    return level if level and level != (old or "low") else None


# --- plan: confirmed journal rows → ops (spec §5.1, §5.3, §5.7–5.10) ---

PM_STATUS = {"todo": "Todo", "doing": "In Progress", "blocked": "Blocked", "done": "Done"}
PM_TO_KEY = {"Todo": "todo", "In Progress": "doing", "Review": "doing", "Blocked": "blocked", "Done": "done"}


def _cf(text):
    return (text or "").strip().casefold()


def _find_task(state, name):
    wanted = _cf(name)
    for t in state.get("tasks", []):
        if any(_cf(n) == wanted for n in [t.get("key", "")] + list(t.get("aliases", []))):
            return t
    return None


_MMDD = re.compile(r"^\s*\d{1,2}/\d{1,2}\s*$")


def _norm_due(due, workday):
    """Journal 到期日 cell → ISO date; MM/DD uses the existing year-rollover rule."""
    if not due:
        return None
    if _MMDD.match(due):
        return parse_due(f"x @{due.strip()}", date.fromisoformat(workday))[1]
    return due.strip()


JOURNAL_ICON_TO_KEY = {"✅": "done", "🔄": "doing", "⛔": "blocked"}  # status-map.md: icons → keys on input


def _norm_status(status):
    """Journal icon (optionally with text, e.g. 「✅ 完成」) to its key; keys and blanks pass through."""
    text = (status or "").replace("\ufe0f", "").strip()  # drop the emoji variation selector (⛔️ → ⛔)
    for icon, key in JOURNAL_ICON_TO_KEY.items():
        if text.startswith(icon):
            return key
    return status


def _norm_row(row, workday):
    """Normalize a journal row: status icon to key; due cell to ISO; a trailing @due in the name is stripped
    (the cell wins if both)."""
    name, name_due = parse_due(row["name"], date.fromisoformat(workday))
    return dict(row, name=name, status=_norm_status(row.get("status")),
                due=_norm_due(row.get("due"), workday) or name_due)


def _pm_lookup(state, pm, name, src=None):
    """(cached parent, PM task) for a journal 母項目 under PM source `src` (None = the binding's own):
    cache key/alias first, then a unique PM title. Identity is (source, PM ID)."""
    src = src or state.get("project_code")
    tasks = [t for t in (pm or {}).get("tasks", []) if pm_src(t, state) == src]
    by_id = {t["task_id"]: t for t in tasks}
    task = _find_task(state, name)
    if task is not None and task.get("pm_task_id") in by_id and pm_src(task, state) == src:
        return task, by_id[task["pm_task_id"]]
    titled = [t for t in tasks if _cf(t["title"]) == _cf(name)]
    if len(titled) == 1:
        cached = next((t for t in state.get("tasks", []) if t.get("pm_task_id") == titled[0]["task_id"]
                       and pm_src(t, state) == src), None)
        return cached, titled[0]
    return None, None


def _rkey(row):
    """Journal row identity in one plan: parent + name, plus the PM source or Notion project it was routed to."""
    return (_cf(row.get("parent")), _cf(row["name"]), row.get("_pm_src"), row.get("_project"))


def _with_src(fill, row):
    """A 序 fill names its row's PM source when several sources feed the plan (the caller finds the row by it)."""
    if row.get("_pm_src"):
        fill["pm_source"] = row["_pm_src"]
    return fill


def _source_codes(state, sources):
    """Whole 專案代號 -> owners, for every code that exists in this binding: the binding itself, each
    sub-project, each PM source, and each source's Epic already created. Owner = a PM source code, or None for a
    project without PM. A code is never split at '-' to guess its source (design §4 多 PM 來源)."""
    owners = {}
    add = lambda code, owner: owners.setdefault(code, set()).add(owner) if code else None  # noqa: E731
    root = state.get("project_code")
    add(root, root if root in sources else None)
    for e in (state.get("sub_projects") or {}).values():
        add(e.get("code"), None)
    for src in sources:
        add(src, src)
    for key in state.get("pm_epics") or {}:
        src, _, epic = key.rpartition("/")
        src = src or root
        if src in sources:
            add(f"{src}-{epic}", src)
    return owners


def _route_notion(state, row, held):
    """Row routed to its Notion project as without PM (`_project` set), or None when held back: an unknown code
    or project name is counted in `held` for the end-sync question; a cached-name mismatch is flagged."""
    code = _real_code(row.get("project_code"))
    hit = resolve_project(state, row.get("project"), code)
    if hit is None and code:
        _hold_code(held, code, row)
        return None
    if hit is None:
        held["names"][row["project"]] = held["names"].get(row["project"], 0) + 1
        return None
    if code and code not in held["mismatched"]:
        note = _name_mismatch(state, hit[0], code, row.get("project"))
        if note is not None:
            held["mismatched"][code] = note
    return dict(row, _project=hit[0])


def _hold_code(held, code, row):
    entry = held["codes"].setdefault(code, {"kind": "unknown_code", "code": code, "name": row.get("project"),
                                            "rows": 0})
    entry["rows"] += 1


def _route_source(state, row, owners, held, notices):
    """Hub mode (design §4 日誌列歸屬): ① a PM source code → the row with `_pm_src`; ② the binding itself or a
    sub-project without PM → routed as without PM; ③ no match or several → held as unknown_code (None). A code
    that is both a PM source and a sub-project goes to the PM source (spec §4.1, 2026-12-12)."""
    code = _real_code(row.get("project_code"))
    hit = owners.get(code or "", set())
    if hit == {None}:
        return _route_notion(state, row, held)
    pm_hit = hit - {None}
    if len(pm_hit) == 1:
        return dict(row, _pm_src=next(iter(pm_hit)))
    if code:
        _hold_code(held, code, row)
        return None
    note = {"kind": "pm_source_unknown", "name": row["name"], "code": None}  # no code to match or ask about
    if note not in notices:
        notices.append(note)
    return None


class _Plan:
    def __init__(self, state, inp, workday):
        self.state = state
        self.workday = workday
        self.base = inp.get("priority_base") or workday  # a late close ranks from the real closing day
        self.skip_codes = inp.get("skip_codes") or []  # projects switched off in the hub: never re-ranked
        self.pm = inp.get("pm")
        self.sources = None  # set of source codes when several PM sources feed this plan
        if inp.get("pm_sources") is not None:
            self.sources = [s["project_code"] for s in inp["pm_sources"]]
            self.pm = {k: [tag_src(dict(x), state, s["project_code"]) for s in inp["pm_sources"]
                           for x in s["pm"].get(k, [])] for k in ("epics", "tasks", "subtasks")}
        self.ops, self.notices = [], []
        self.parents = {}      # parent name -> node
        self.new_tops = {}     # (project, PM source, name) -> key of a standalone item this plan creates
        self.order = []        # parent names in first-seen order
        self.standalone = []
        self.pm_new, self.pm_update = [], []
        self.refs = []          # one per processed row, for numbering (order plan Task 3)

    def is_pm(self, row):
        """Row follows PM: always with one PM source; in hub mode only rows routed to a source (`_pm_src`)."""
        return self.pm is not None and (self.sources is None or "_pm_src" in row)

    # -- parent resolution --
    def resolve_parent(self, row):
        """Return the parent node for a row, or None for a standalone row."""
        name = row.get("parent")
        if not name:
            return None
        if self.is_pm(row):
            task, pm_task = _pm_lookup(self.state, self.pm, name, row.get("_pm_src"))
            if task is None:
                self.notices.append({"kind": "no_pm_task", "name": row["name"], "parent": name})
                return None
            return self._node(task["key"], task, pm_task)
        # Identity = project + parent name: another project's same-named parent is a different parent (4.6).
        project = row.get("_project")
        task = find_in_project(self.state, name, project)
        if task is not None:
            return self._node(task["key"], task, None)
        node = next((n for n in self.parents.values()
                     if n["is_new"] and n.get("project") == project and _cf(n.get("display")) == _cf(name)), None)
        if node is not None:
            return node
        return self._node(self._new_key(name, project), None, None, project=project, display=name)

    def _new_key(self, name, project, src=None):
        """Cache keys are unique across projects; a name repeated in the cache or in this plan gets the project
        (or PM source) as a suffix. The same item written twice in one plan keeps its one key."""
        same = self.new_tops.get((project, src, _cf(name)))
        if same is not None:
            return same
        return unique_key(self.state, name, src or project, list(self.parents) + list(self.new_tops.values()))

    def _node(self, key, task, pm_task, project=None, display=None):
        if key not in self.parents:
            self.parents[key] = {"key": key, "task": task, "pm": pm_task, "is_new": task is None,
                                 "children": [], "final": {}, "parent_row": None, "own": {},
                                 "project": task.get("project") if task else project,
                                 "display": (task.get("name") or task["key"]) if task else (display or key)}
            self.order.append(key)
            if task is not None:
                for e in task.get("subitems") or []:
                    self.parents[key]["final"][_cf(e["name"])] = e.get("status")
        return self.parents[key]

    # -- rows --
    def level(self, due, status):
        """This item's own level; None when it is done."""
        return rank_priorities([{"id": 0, "due": due, "status": status}], self.base).get(0)

    def add_row(self, row, status):
        node = self.resolve_parent(row)
        if node is None:
            self.add_standalone(row, status)
            return
        if node["task"] is not None and "subitems" not in node["task"]:
            # Sub-items were never read from Notion: matching or deriving now would guess. `pull` fills it.
            if not node.get("stale"):
                node["stale"] = True
                self.notices.append({"kind": "cache_stale", "parent": node["key"]})
            return
        if _cf(row["name"]) in (_cf(node["key"]), _cf(node["display"]), _cf(row.get("parent"))):
            self.add_parent_row(node, row, status)
            return
        # Identity = project + parent + name: a same-named sub-item under another parent is a different item.
        # Never move or copy it; moving between parents is done in Notion (4.6).
        entry = _find_sub(node["task"], row["name"]) if node["task"] is not None else None
        if entry is None:
            self._create_sub(node, row, status)
            return
        self._update_sub(node, entry, row, status, {})

    def _create_sub(self, node, row, status):
        status = status or "todo"  # a blank journal status means not started
        priority = self.level(row.get("due"), status)
        if node["is_new"] and not any(o["op"] == "create_parent" and o["key"] == node["key"] for o in self.ops):
            op = {"op": "create_parent", "key": node["key"], "status": "todo"}
            if node["display"] != node["key"]:
                op["name"] = node["display"]
            if node.get("project"):
                op["project"] = node["project"]
            self.ops.append(op)
            node["create_op"] = op
        op = {"op": "create_sub", "parent_key": node["key"], "name": row["name"], "status": status,
              "due": row.get("due"), "note": row.get("note") or None, "source": "journal"}
        if priority:
            op["priority"] = priority
        self.ops.append(op)
        node["final"][_cf(row["name"])] = status
        child = {"name": row["name"], "is_new": True, "status": status, "due": row.get("due"),
                 "priority": priority, "change": {}}
        node["children"].append(child)
        self.refs.append({"row": row, "kind": "sub", "node": node, "existing": None, "op": op, "child": child})
        if node["pm"] is not None:
            self.pm_new.append(self._src_tag({"parent_key": node["key"], "task_id": node["pm"]["task_id"],
                                "epic_id": node["pm"]["epic_id"], "title": row["name"], "status": PM_STATUS[status],
                                "due_date": row.get("due") or ""}, node))

    def _update_sub(self, node, entry, row, status, change):
        op = {"op": "set_sub", "parent_key": node["key"], "name": entry["name"]}
        if row.get("_new_name"):
            op["new_name"] = row["_new_name"]
            change["name"] = [entry["name"], row["_new_name"]]
        if status and status != entry.get("status"):
            op["status"] = status
            change["status"] = [entry.get("status"), status]
            if status == "blocked" and row.get("note"):
                op["blocker_note"] = row["note"]
        due = row.get("due")
        if due and due != entry.get("due"):
            op["due"] = due
            change["due"] = [entry.get("due"), due]
        elif not due and entry.get("due") and row.get("clear_due"):  # only when the user asked (2026-12-19)
            op["clear_due"] = True
            change["due"] = [entry.get("due"), None]
        final = op.get("status", entry.get("status"))
        due = None if op.get("clear_due") else op.get("due", entry.get("due"))
        priority = _new_level(self.level(due, final), entry.get("priority"))
        if priority:
            op["priority"] = priority
            change["priority"] = [entry.get("priority"), priority]
        if len(op) > 3:  # more than op/parent_key/name
            self.ops.append(op)
        if row.get("note"):
            self.ops.append({"op": "sub_log", "parent_key": node["key"], "name": entry["name"],
                             "lines": [row["note"]]})
        node["final"][_cf(entry["name"])] = final
        child = {"name": entry["name"], "is_new": False, "status": final, "due": due,
                 "priority": op.get("priority", entry.get("priority")), "change": change}
        node["children"].append(child)
        self.refs.append({"row": row, "kind": "sub", "node": node, "existing": entry, "child": child})
        if node["pm"] is not None:
            upd = {}
            if "status" in op:
                upd["status"] = PM_STATUS[op["status"]]
            if "due" in op or op.get("clear_due"):
                upd["due"] = op.get("due") or ""
            if entry.get("pm_subtask_id"):
                if upd:  # shape of `pm.py update` items
                    self.pm_update.append(self._src_tag(dict({"id": entry["pm_subtask_id"]}, **upd), node))
            else:
                child["pm_label"] = "會新增到 PM"  # in Notion, unknown to PM: shown on the confirmation screen
                self.pm_new.append(self._src_tag({"parent_key": node["key"], "task_id": node["pm"]["task_id"],
                                    "epic_id": node["pm"]["epic_id"], "title": op.get("new_name") or entry["name"],
                                    "status": PM_STATUS[final], "due_date": op.get("due", entry.get("due")) or ""},
                                                 node))

    def _src_tag(self, item, node):
        """PM write-back routing: the source project a PM write belongs to (absent = the binding's own)."""
        src = pm_src(node["pm"], self.state)
        if self.sources is not None:  # several sources: always name it, the caller routes every PM write by it
            item["pm_source"] = src
            return item
        return tag_src(item, self.state, src)

    def add_parent_row(self, node, row, status):
        node["parent_row"] = status
        self.refs.append({"row": row, "kind": "parent_row", "node": node})
        if row.get("note"):
            self.ops.append({"op": "task_log", "key": node["key"], "lines": [row["note"]]})
        task, due = node["task"], row.get("due")
        if node["pm"] is not None:
            pm_due = node["pm"].get("due")
            if due and due != pm_due:
                self.notices.append({"kind": "pm_due_conflict", "parent": node["key"], "journal_due": due,
                                     "pm_due": pm_due})
            elif due and task is not None and due != task.get("due"):  # the sheet was changed first at this close
                node["own"]["due"] = due
            return
        # The task's own row carries what the user changed on the task itself (PRD 5.2.7).
        if due and due != (task or {}).get("due"):
            node["own"]["due"] = due
        elif task is not None and not due and task.get("due") and row.get("clear_due"):
            node["own"]["clear_due"] = True
        if task is not None and row.get("_new_task_name"):
            node["own"]["name"] = row["_new_task_name"]

    def find_standalone(self, row):
        src = row.get("_pm_src")  # set only when several PM sources feed this plan
        if self.is_pm(row) and src is None:
            return _find_task(self.state, row["name"])
        return find_in_project(self.state, row["name"], row.get("_project"), src)

    def add_standalone(self, row, status):
        project = row.get("_project")
        src = row.get("_pm_src")
        single_pm = self.is_pm(row) and src is None
        task = self.find_standalone(row)
        if task is None:
            status = status or "todo"  # a blank journal status means not started
            key = row["name"] if single_pm else self._new_key(row["name"], project, src)
            self.new_tops[(project, src, _cf(row["name"]))] = key
            op = {"op": "create_task", "key": key, "status": status, "due": row.get("due"),
                  "note": row.get("note") or None, "source": "journal", "subitems": []}
            priority = self.level(row.get("due"), status)
            if priority:
                op["priority"] = priority
            if key != row["name"]:
                op["name"] = row["name"]
            if project:
                op["project"] = project
            tag_src(op, self.state, src)
            self.ops.append(op)
            child = {"name": row["name"], "is_new": True, "status": status, "change": {}, "project": project}
            self.standalone.append(child)
            self.refs.append({"row": row, "kind": "top", "existing": None, "op": op, "project": project,
                              "child": child})
            return
        change = {}
        if status and status != task.get("status"):
            op = {"op": "set_status", "key": task["key"], "status": status}
            if status == "blocked" and row.get("note"):
                op["blocker_note"] = row["note"]
            self.ops.append(op)
            change["status"] = [task.get("status"), status]
        if row.get("due") and row["due"] != task.get("due"):
            self.ops.append({"op": "set_due", "key": task["key"], "due": row["due"]})
            change["due"] = [task.get("due"), row["due"]]
        extra = {}
        if not row.get("due") and task.get("due") and row.get("clear_due"):
            extra["clear_due"] = True
            change["due"] = [task.get("due"), None]
        if (status or task.get("status")) != "done":
            due = None if "clear_due" in extra else row.get("due") or task.get("due")
            priority = _new_level(self.parent_priority(task, due), task.get("priority"))
            if priority:
                extra["priority"] = priority
                change["priority"] = [task.get("priority"), priority]
        if row.get("_new_task_name"):
            extra["name"] = row["_new_task_name"]
            change["name"] = [task.get("name") or task["key"], row["_new_task_name"]]
        if extra:
            self.ops.append(dict({"op": "set_parent", "key": task["key"]}, **extra))
        if row.get("note"):
            self.ops.append({"op": "task_log", "key": task["key"], "lines": [row["note"]]})
        child = {"name": task["key"], "is_new": False, "status": status or task.get("status"),
                 "change": change, "project": task.get("project")}
        self.standalone.append(child)
        self.refs.append({"row": row, "kind": "top", "existing": task, "project": task.get("project"),
                          "child": child})

    def parent_priority(self, task, due, children=()):
        """A task's level from its own date and its open sub-items: the cached ones, then this plan's."""
        subs = {_cf(e["name"]): e for e in (task or {}).get("subitems") or []}
        subs.update({_cf(c["name"]): c for c in children})
        items = [{"id": "", "due": due, "status": "todo"}]
        items += [{"id": n, "parent": "", "due": e.get("due"), "status": e.get("status")} for n, e in subs.items()]
        return rank_priorities(items, self.base)[""]

    def re_rank(self):
        """Levels of every open cached item without a row in this plan: a deadline gets nearer without anyone
        touching the item (PRD 5.2.5). Returns the changed ones for the confirmation screen."""
        off = {_cf(c) for c in self.skip_codes}
        homes, epics = self.state.get("sub_projects") or {}, self.state.get("pm_epics") or {}
        seen = {id(r["existing"]) for r in self.refs if r.get("existing") is not None}
        seen |= {id(n["task"]) for n in self.parents.values() if n.get("in_tree")}
        changes = []

        def put(op, task, entry, parent, level):
            new = _new_level(level, entry.get("priority"))
            if not new:
                return
            self.ops.append(dict(op, priority=new))
            top, own = task.get("order"), entry.get("order") if parent else None
            changes.append({"project": task.get("project"), "parent": parent,
                            "order": format_order(top, own) if top else None,
                            "name": entry.get("name") or entry["key"], "due": entry.get("due"),
                            "priority": [entry.get("priority"), new]})

        for t in self.state.get("tasks", []):
            home = homes.get(t.get("project")) or {}
            epic = epics.get(epic_key(self.state, t.get("pm_source"), t.get("epic_id"))) or {}
            code = t.get("pm_source") or home.get("code") or self.state.get("project_code")
            closed = "結案" in (home.get("project_status"), epic.get("project_status"))
            if "subitems" not in t or closed or _cf(code) in off:
                continue
            for e in t["subitems"]:
                if id(e) not in seen and e.get("status") != "done":
                    put({"op": "set_sub", "parent_key": t["key"], "name": e["name"]}, t, e,
                        t.get("name") or t["key"], self.level(e.get("due"), e.get("status")))
            if id(t) not in seen and t.get("status") != "done":
                put({"op": "set_parent", "key": t["key"]}, t, t, None, self.parent_priority(t, t.get("due")))
        return changes

    # -- parent status and priority --
    def finish_parents(self):
        tree = []
        for key in self.order:
            node = self.parents[key]
            if not node["children"] and node["parent_row"] is None and not node.get("touched") and not node["own"]:
                continue
            node["in_tree"] = True
            statuses = [s for s in node["final"].values()]
            derived = derive_parent_status(statuses) if statuses else node["parent_row"]
            task = node["task"]
            current = task.get("status") if task else None
            op, own = {"op": "set_parent", "key": key}, node["own"]
            rank, old_rank = None, (task or {}).get("priority")
            if derived != "done":
                due = None if own.get("clear_due") else own.get("due") or (node["pm"] or task or {}).get("due") or None
                rank = self.parent_priority(task, due, node["children"])
                rank = rank if task is None else _new_level(rank, old_rank)
            if node["pm"] is not None:
                pm_status = PM_TO_KEY.get(node["pm"].get("status"))
                if derived == "done" and pm_status != "done":
                    self.notices.append({"kind": "pm_status_hint", "task_id": node["pm"]["task_id"],
                                         "parent": key, "derived": derived})
                shown = pm_status or current
            else:
                shown = derived or current
                if node.get("create_op") is not None and derived:
                    node["create_op"]["status"] = derived
                elif task is not None and derived and derived != current:
                    hint = _all_done_hint("parent_close", statuses, current == "done", parent=key,
                                          project=node.get("project"), op=dict(op, status=derived))
                    if hint is None:
                        op["status"] = derived
                    else:  # an existing parent is closed only after the user says y at the close (2026-12-18)
                        self.notices.append(hint)
                        shown = current
            entry = {"parent": key, "parent_status": shown, "is_new": node["is_new"],
                     "project": node.get("project"), "children": node["children"], "order": node.get("order_str")}
            target = op if task is not None else node.get("create_op") or {}
            target.update(own)
            if "due" in own or "clear_due" in own:
                entry["parent_due"] = [(task or {}).get("due"), own.get("due")]
            if "name" in own:
                entry["parent_rename"] = [node["display"], own["name"]]
            if rank:
                entry["parent_priority"] = [old_rank, rank]
                target["priority"] = rank
            if len(op) > 2:  # one write per parent: status and priority together
                self.ops.append(op)
            tree.append(entry)
        return tree


_NO_CODE = ("", "—", "-")


def _real_code(code):
    """A 專案代號 cell value, or None for empty / dash."""
    c = (code or "").strip()
    return None if c in _NO_CODE else c


def _name_mismatch(state, sub_key, code, journal_name):
    """project_name_mismatch notice when the journal name is not the cached Notion name (or an alias)."""
    name = (journal_name or "").strip()
    if name in _NO_CODE:
        return None
    if sub_key is None:
        notion_name = state.get("project_name")
        aliases = state.get("project_aliases") or []
    else:
        entry = state["sub_projects"][sub_key]
        notion_name = entry.get("name") or sub_key
        aliases = entry.get("aliases") or []
    if not notion_name or _cf(name) in {_cf(n) for n in [notion_name] + list(aliases)}:
        return None
    return {"kind": "project_name_mismatch", "code": code, "journal_name": name, "notion_name": notion_name}


def _pm_code_check(state, pm, row):
    """pm_code_mismatch notice when a PM row's code is not its Epic project's code; routing is not affected."""
    code = _real_code(row.get("project_code"))
    if code is None:
        return None
    expected = row.get("_pm_src") or state.get("project_code")
    if row.get("parent"):
        _task, pm_task = _pm_lookup(state, pm, row["parent"], row.get("_pm_src"))
        if pm_task is not None and pm_task.get("epic_id"):
            expected = f'{expected}-{pm_task["epic_id"]}'
    if _cf(code) == _cf(expected):
        return None
    return {"kind": "pm_code_mismatch", "name": row["name"], "code": code, "expected": expected}


def build_plan(state, inp, workday):
    """Turn confirmed journal rows into apply ops, a tree for the confirmation screen, and PM writes."""
    p = _Plan(state, inp, workday)
    norm = lambda r: _norm_row(r, workday)  # noqa: E731
    today = [norm(r) for r in inp.get("today") or []]
    tomorrow_all = [norm(r) for r in inp.get("tomorrow") or []]
    held = {"codes": {}, "names": {}, "mismatched": {}}  # Notion-only rows held back / flagged
    if p.pm is None:  # non-PM repos: route each row to its project; hold back unknown codes / project names
        today, tomorrow_all = ([x for x in (_route_notion(state, r, held) for r in rows) if x is not None]
                               for rows in (today, tomorrow_all))
    else:  # PM folders: PM Task -> Epic routes; the code column is only checked
        if p.sources is not None:  # several PM sources: the whole code picks the row's source (design §4)
            owners = _source_codes(state, p.sources)
            today, tomorrow_all = ([x for x in (_route_source(state, r, owners, held, p.notices) for r in rows)
                                    if x is not None] for rows in (today, tomorrow_all))
        for r in today + tomorrow_all:
            if not p.is_pm(r):
                continue
            note = _pm_code_check(state, p.pm, r)
            if note is not None and note not in p.notices:
                p.notices.append(note)
    p.notices += list(held["codes"].values())
    p.notices += [{"kind": "new_project", "name": n, "rows": c} for n, c in held["names"].items()]
    p.notices += list(held["mismatched"].values())
    today, tomorrow_all = _match_renames(p, today, tomorrow_all)
    today, tomorrow_all = _one_date(today, tomorrow_all)
    priorities, order = _tomorrow_priorities(p, tomorrow_all)
    seen = set()
    for r in today:
        seen.add(_rkey(r))
        p.add_row(r, r.get("status"))
    for r in tomorrow_all:
        if _rkey(r) not in seen:
            p.add_row(r, _tomorrow_status(p, r))
    numbering = _number_rows(p, inp.get("order_choice"))
    tree = p.finish_parents()
    p.notices += _idle_parent_close(state, {t["parent"] for t in tree})
    _sort_by_order(tree, p.standalone)
    today_in = {_rkey(r): r.get("order") for r in today}
    for f in numbering["fills"]:  # rows of both sections were numbered from their 今日 copy
        f["section"] = "today" if f.pop("_key") in seen else "tomorrow"
    seqs = [_tomorrow_seq(p, r, today_in, numbering) for r in tomorrow_all]
    for r, text in zip(tomorrow_all, seqs):
        key = _rkey(r)
        a, b, _ = parse_order(r.get("order"))
        if key in seen and text is not None and format_order(a, b) != text:
            numbering["fills"].append(_with_src({"project": r.get("project"), "parent": r.get("parent"),
                                                 "name": _journal_name(r), "order": text, "section": "tomorrow"}, r))
    tomorrow_order = [_with_src({"rank": n + 1, "parent": tomorrow_all[i]["parent"],
                                 "name": _journal_name(tomorrow_all[i]),
                                 "priority": priorities.get(i), "order": seqs[i]}, tomorrow_all[i])
                      for n, i in enumerate(order)]
    labels = [(_cf(t["parent"]), _cf(t["name"])) for t in tomorrow_order]
    for t, label, i in zip(tomorrow_order, labels, order):
        if labels.count(label) > 1:  # same label in several projects: name the project so the caller finds the row
            t["project_code"] = tomorrow_all[i].get("project_code")
    if p.pm is None or p.sources is not None:  # hub mode: only its Notion-only rows can close a project
        notion_only = lambda rows: [r for r in rows if not p.is_pm(r)]  # noqa: E731
        p.notices += _close_hints(state, tree, p.standalone, notion_only(today), notion_only(tomorrow_all))
    changes = [] if numbering["conflicts"] else p.re_rank()
    if numbering["conflicts"]:
        p.ops = []  # stop-and-ask gate: nothing is written until the user picks renumber / edit / keep
    return {"ops": p.ops, "tree": tree, "standalone": p.standalone, "notices": p.notices,
            "priority_changes": changes, "tomorrow_order": tomorrow_order, "order_fills": numbering["fills"],
            "order_conflicts": numbering["conflicts"], "order_shifts": numbering["shifts"],
            "pm_writes": {"subtasks_new": p.pm_new, "subtasks_update": p.pm_update, "tasks_update": []}}


def _all_done_hint(kind, statuses, already_done, **fields):
    """Shared yes/no close notice: every status is done and the item is not closed yet. None otherwise.
    Only a hint: end-sync adds its op only after the user answers y."""
    statuses = list(statuses)
    if statuses and all(v == "done" for v in statuses) and not already_done:
        return dict({"kind": kind}, **fields)
    return None


def _idle_parent_close(state, in_plan):
    """parent_close for open Notion parents (no PM) outside today's plan whose cached sub-items are all done,
    e.g. finished in Notion or answered n at an earlier close: asked again at every close while they stay so."""
    hints = []
    for t in state.get("tasks", []):
        if t["key"] in in_plan or t.get("pm_task_id") or is_foreign(t, state):
            continue
        hint = _all_done_hint("parent_close", [e.get("status") for e in t.get("subitems") or []],
                              t.get("status") == "done", parent=t["key"], project=t.get("project"),
                              op={"op": "set_parent", "key": t["key"], "status": "done"})
        if hint is not None:
            hints.append(hint)
    return hints


def _close_hints(state, tree, standalone, today, tomorrow):
    """project_close notices (non-PM): a project touched today whose tasks all end done and that has no
    to-do tomorrow. Only a hint: end-sync asks the user before any set_project op."""
    later = {r.get("_project") for r in tomorrow}
    hints = []
    for project in dict.fromkeys(r.get("_project") for r in today):
        if project in later:
            continue
        final = {t["key"]: t.get("status") for t in state.get("tasks", []) if t.get("project") == project}
        final.update({t["parent"]: t["parent_status"] for t in tree if t.get("project") == project})
        final.update({c["name"]: c["status"] for c in standalone if c.get("project") == project})
        if project is None:
            entry, name = state, state.get("project_name")
        else:
            entry = (state.get("sub_projects") or {}).get(project) or {}
            name = entry.get("name") or project
        hint = _all_done_hint("project_close", final.values(), entry.get("project_status") == "結案",
                              project=project, name=name)
        if hint is not None:
            hints.append(hint)
    return hints


def _tomorrow_seq(p, row, today_in, numbering):
    """序 shown for a 明日 row. A row also in 今日 was numbered from its 今日 copy (B5): a 明日 序 that is blank or
    equals the 今日 input is that copy and follows the final number; only a different one is the user's own value
    and is kept. With PM, PM IDs decide every number."""
    key = _rkey(row)
    a, b, ok = parse_order(row.get("order"))
    if key in today_in and not p.is_pm(row) and ok and a is not None:
        ta, tb, _ = parse_order(today_in[key])
        if format_order(a, b) != format_order(ta, tb):
            return format_order(a, b)
    return numbering["final"].get(key)


def _order_key(text):
    a, b, _ = parse_order(text)
    return (a is None, a or 0, b or 0)


def _sort_by_order(tree, standalone):
    """Show each level in 序 order; items without a number keep their place at the end."""
    tree.sort(key=lambda t: _order_key(t.get("order")))
    for t in tree:
        t["children"].sort(key=lambda c: _order_key(c.get("order")))
    standalone.sort(key=lambda c: _order_key(c.get("order")))


def _number_rows(p, choice):
    """Give every processed row its 序 (spec §4.3–4.5); appends order ops in place. PM rows: _number_pm_rows."""
    out = {"fills": [], "conflicts": [], "shifts": [], "final": {}}
    if p.state.get("order_field", True) is False:
        return out
    pm_refs = [ref for ref in p.refs if p.is_pm(ref["row"])]
    if pm_refs:
        _number_pm_rows(p, out, pm_refs)
    refs = [ref for ref in p.refs if not p.is_pm(ref["row"])]  # hub mode numbers both kinds in one plan
    if not refs:
        return out
    parsed = {}
    for ref in refs:
        row = ref["row"]
        a, b, ok = parse_order(row.get("order"))
        if not ok:
            p.notices.append({"kind": "bad_order", "name": row["name"], "text": row.get("order")})
        parsed[id(ref)] = (a, b)

    def level(members, lvl, kind):
        """members: [{"name", "current", "wanted", "insert", "row", "set"(callable), "cache_only"}]"""
        final, dups, gap = assign_level(members, choice)
        if dups and choice != "keep":
            out["conflicts"].append({"level": lvl, "items": [
                {"name": members[i]["name"], "order": final[i], "source": "cache" if members[i]["cache_only"] else "journal"}
                for g in dups for i in g]})
        if gap:
            p.notices.append({"kind": "order_gap", "level": lvl})
        for m, f in zip(members, final):
            m["final"] = f
            if f != m["current"]:
                m["set"](f)
                if m["current"] is not None:  # every existing item whose number changes is shown old → new
                    out["shifts"].append({"project": lvl["project"], "parent": lvl["parent_key"],
                                          "name": m["name"], "from": m["current"], "to": f})
        return final

    # -- top level: parents and standalone items, per project --
    tops = {}   # project -> list of members (identity by cached task id or new op id)
    def top_member(project, ident, **m):
        lst = tops.setdefault(project, [])
        for x in lst:
            if x["ident"] == ident:
                return x
        x = dict(m, ident=ident)
        lst.append(x)
        return x

    def set_cached_top(task):
        return lambda f: _place_order(p, {"op": "set_parent", "key": task["key"], "order": f},
                                      lambda o: o.get("key") == task["key"] and o["op"] in _TOP_PROP_OPS)

    def set_new(op):
        return lambda f: op.__setitem__("order", f)

    touched = {ref.get("project") if ref["kind"] == "top" else ref["node"].get("project") for ref in refs}
    for t in p.state.get("tasks", []):
        if t.get("pm_task_id") or t.get("project") not in touched or t.get("order") is None:
            continue
        top_member(t.get("project"), id(t), name=t["key"], current=t.get("order"), wanted=None, insert=False,
                   cache_only=True, set=set_cached_top(t))
    node_member = {}
    for ref in refs:
        a, _ = parsed[id(ref)]
        if ref["kind"] == "top":
            task, op = ref["existing"], ref.get("op")
            ident = id(task) if task is not None else id(op)
            m = top_member(ref["project"], ident, name=ref["row"]["name"],
                           current=task.get("order") if task else None, wanted=None, insert=False, cache_only=False,
                           set=set_cached_top(task) if task is not None else set_new(op))
            m["cache_only"] = False
        else:
            node = ref["node"]
            task = node["task"]
            if task is None and node.get("create_op") is None:
                continue
            ident = id(task) if task is not None else id(node)
            m = top_member(node.get("project"), ident, name=node["key"],
                           current=task.get("order") if task else None, wanted=None, insert=False, cache_only=False,
                           set=set_cached_top(task) if task is not None else set_new(node["create_op"]))
            m["cache_only"] = False
            node_member[id(node)] = m
        if m["wanted"] is None and a is not None:
            m["wanted"] = a
        if ref["row"].get("insert") and (ref["kind"] != "sub" or ref["node"]["task"] is None):
            m["insert"] = True  # a new 母項目's first row may also place the parent before existing ones
        ref["top"] = m
    for project, members in tops.items():
        level(members, {"project": project, "parent_key": None}, "parent")

    # -- sub level: per parent node --
    subs = {}
    for ref in refs:
        if ref["kind"] != "sub":
            continue
        node = ref["node"]
        if id(node) not in subs:
            members = []
            task = node["task"]
            claimed = {id(r["existing"]) for r in refs
                       if r["kind"] == "sub" and r["existing"] and r["node"] is node}
            for e in (task.get("subitems") or []) if task else []:
                if e.get("pm_subtask_id") or e.get("order") is None or id(e) in claimed:
                    continue
                members.append({"name": e["name"], "current": e["order"], "wanted": None, "insert": False,
                                "cache_only": True, "set": _set_sub(p, node, e)})
            subs[id(node)] = (node, members)
        node, members = subs[id(node)]
        _, b = parsed[id(ref)]
        e = ref["existing"]
        if e is not None:
            current = e.get("order")
            setter = _set_sub(p, node, e)
        else:
            current, setter = None, set_new(ref["op"])
        members.append({"name": ref["row"]["name"] if e is None else e["name"], "current": current, "wanted": b,
                        "insert": bool(ref["row"].get("insert")), "cache_only": False, "set": setter,
                        "ref": ref})
    for node, members in subs.values():
        level(members, {"project": node.get("project"), "parent_key": node["key"]}, "sub")
        for m in members:
            if m.get("ref") is not None:
                m["ref"]["sub_final"] = m["final"]

    # -- tree labels and journal fills --
    for node in p.parents.values():
        if node["pm"] is not None:  # a PM Task: numbered by _number_pm_rows
            continue
        m = node_member.get(id(node))
        node["order_str"] = format_order(m["final"], None) if m and "final" in m else None
    for ref in refs:
        top = ref.get("top")
        if top is None or "final" not in top:
            continue
        sub_final = ref.get("sub_final") if ref["kind"] == "sub" else None
        text = format_order(top["final"], sub_final)
        if "child" in ref:
            ref["child"]["order"] = text
        _record_order(out, ref["row"], text, *parsed[id(ref)])
    return out


def _record_order(out, row, text, a, b):
    """Record a journal row's final 序; when the row shows another number (a, b), add a fill for it."""
    out["final"][_rkey(row)] = text
    if format_order(a, b) != text:
        out["fills"].append(_with_src({"project": row.get("project"), "parent": row.get("parent"),
                                       "name": _journal_name(row), "order": text, "_key": _rkey(row)}, row))


def _number_pm_rows(p, out, refs):
    """PM decides: parent = Task ID number, linked sub = Subtask ID suffix, unlinked new sub = next. Never asks.

    Standalone items (no PM Task) keep their number or take the next one after every number in their level,
    PM Task numbers included — the same baseline order_init uses (spec B3).
    """
    used = {}
    for ref in refs:
        if ref["kind"] == "top":
            _number_pm_standalone(p, ref, used, out)
            continue
        if ref["kind"] != "sub" or ref["node"]["pm"] is None:
            continue
        node = ref["node"]
        top = _pm_num(node["pm"]["task_id"])
        if id(node) not in used:
            task = node["task"] or {}
            used[id(node)] = {e.get("order") for e in task.get("subitems") or [] if e.get("order") is not None}
            used[id(node)] |= {_pm_num(e["pm_subtask_id"]) for e in task.get("subitems") or [] if e.get("pm_subtask_id")}
        e = ref["existing"]
        sub = _pm_num(e["pm_subtask_id"]) if e is not None and e.get("pm_subtask_id") else (e or {}).get("order")
        if sub is None:
            sub = max([n for n in used[id(node)] if n is not None], default=0) + 1
            if e is None:
                ref["op"]["order"] = sub
            else:
                p.ops.append({"op": "set_sub", "parent_key": node["key"], "name": e["name"], "order": sub})
        used[id(node)].add(sub)
        text = format_order(top, sub)
        ref["child"]["order"] = text
        node["order_str"] = format_order(top, None)
        _record_order(out, ref["row"], text, *parse_order(ref["row"].get("order"))[:2])
    return out


def _number_pm_standalone(p, ref, used, out):
    task, project = ref["existing"], ref.get("project")
    if ("top", project) not in used:
        used[("top", project)] = {t["order"] for t in p.state.get("tasks", []) if t.get("order") is not None
                                  and t.get("project") == project and not t.get("epic_id")}
        if project is None:  # PM Tasks without an Epic live here, numbered or not yet created in Notion
            used[("top", project)] |= {pm_num(t["task_id"]) for t in p.pm.get("tasks", [])
                                       if not t.get("epic_id") and pm_num(t["task_id"]) is not None}
    num = task.get("order") if task is not None else None
    if task is not None and task.get("pm_task_id"):  # a PM Task written as a standalone row: PM's number
        num = _pm_num(task["pm_task_id"]) or num
    if num is None:
        num = max(used[("top", project)], default=0) + 1
        if task is None:
            ref["op"]["order"] = num
        else:
            _place_order(p, {"op": "set_parent", "key": task["key"], "order": num},
                         lambda o: o.get("key") == task["key"] and o["op"] in _TOP_PROP_OPS)
    used[("top", project)].add(num)
    text = format_order(num, None)
    ref["child"]["order"] = text
    _record_order(out, ref["row"], text, *parse_order(ref["row"].get("order"))[:2])


_TOP_PROP_OPS = {"set_parent", "set_status", "set_due"}


def _place_order(p, op, same_page):
    """Put an order op right after the last property op of the same page, so apply merges them into one PATCH."""
    for i in range(len(p.ops) - 1, -1, -1):
        if same_page(p.ops[i]):
            p.ops.insert(i + 1, op)
            return
    p.ops.append(op)


def _set_sub(p, node, entry):
    def setter(f):
        for o in p.ops:
            if o["op"] == "set_sub" and o["parent_key"] == node["key"] and o["name"] == entry["name"]:
                o["order"] = f
                return
        p.ops.append({"op": "set_sub", "parent_key": node["key"], "name": entry["name"], "order": f})
    return setter


def _row_parent(p, row):
    """(cached parent, PM task) for a row's 母項目, without notices."""
    if not row.get("parent"):
        return None, None
    if p.is_pm(row):
        return _pm_lookup(p.state, p.pm, row["parent"], row.get("_pm_src"))
    project = row.get("_project")
    return find_in_project(p.state, row["parent"], project), None


def _journal_name(row):
    """The name written in the journal; `name` holds the cached one while a renamed row is being matched."""
    return row.get("_journal_name") or row["name"]


def _match_renames(p, today, tomorrow):
    """Point rows with `rename_from` at the item under its old name (spec 2026-12-19 §6). A sub-item also gets
    `_new_name`, on its rows in both tables. A Notion-only task gets `_new_task_name`; the sheet owns the
    names of its tasks, so those are matched only."""
    tables = (today, tomorrow)
    task_names = {}  # id(row) -> new name of a Notion-only task
    renames, taken, own = {}, {}, {}  # id(entry) -> new name; (parent, new name) -> entry; id(row) -> matched name
    for r in (r for rows in tables for r in rows if r.get("rename_from")):
        old, new = r["rename_from"], r["name"]
        parent, _ = _row_parent(p, r)
        if not r.get("parent"):
            task = p.find_standalone(dict(r, name=old))
            if task is not None and p.find_standalone(r) is None:
                own[id(r)] = task.get("name") or task["key"]
                if not task.get("pm_task_id"):
                    task_names[id(r)] = new
            continue
        if parent is None:
            continue
        if _cf(old) in {_cf(n) for n in (r["parent"], parent["key"], parent.get("name"))}:
            own[id(r)] = r["parent"]  # the row is the task itself
            other = find_in_project(p.state, new, r.get("_project"))
            if not parent.get("pm_task_id") and not p.is_pm(r) and other is None:
                task_names[id(r)] = new
            elif other is not None and other is not parent:
                p.notices.append({"kind": "rename_conflict", "parent": parent["key"], "old": old, "new": new})
            continue
        entry = _find_sub(parent, old)
        if entry is None or entry["name"] == new:  # nothing to rename, or renamed by an earlier run
            continue
        own[id(r)] = entry["name"]
        slot = (id(parent), _cf(new))
        others = [e for e in parent.get("subitems") or [] if e is not entry and _cf(e["name"]) == _cf(new)]
        if others or taken.get(slot, entry) is not entry:
            note = {"kind": "rename_conflict", "parent": parent["key"], "old": entry["name"], "new": new}
            if note not in p.notices:
                p.notices.append(note)
            continue
        taken[slot] = entry
        renames[id(entry)] = new
    if not own:
        return tables

    def matched(r):
        name, parent = own.get(id(r)), _row_parent(p, r)[0]
        if name is None and parent is not None:
            entry = taken.get((id(parent), _cf(r["name"])))
            name = entry["name"] if entry is not None else None
        out = dict(r, name=name, _journal_name=r["name"]) if name is not None else r
        if id(r) in task_names:
            out["_new_task_name"] = task_names[id(r)]
        entry = _find_sub(parent, out["name"]) if parent is not None else None
        new = renames.get(id(entry))
        return dict(out, _new_name=new) if new else out
    return tuple([matched(r) for r in rows] for rows in tables)


def _one_date(today, tomorrow):
    """An item in both tables is one item with one date. 明日待辦 is what the user confirmed last, so its date
    wins; a blank there keeps 今日's, unless the user asked to remove the date (`clear_due`)."""
    later, dates = {_rkey(r): r for r in tomorrow}, {}
    for r in today:
        t = later.get(_rkey(r))
        if t is not None:
            clear = bool(t.get("clear_due") or r.get("clear_due"))
            due = t.get("due") or (None if clear else r.get("due"))
            dates[_rkey(r)] = {"due": due, "clear_due": clear and not due}
    return tuple([dict(r, **dates.get(_rkey(r), {})) for r in rows] for rows in (today, tomorrow))


def _tomorrow_status(p, row):
    """A to-do never downgrades the sub-item on its own path (project + parent + name) already in progress,
    blocked, or done. Same-named items on other paths are different items (4.6)."""
    parent, _ = _row_parent(p, row)
    entry = _find_sub(parent, row["name"]) if parent is not None else None
    if entry is not None and entry.get("status") in ("doing", "blocked", "done"):
        return entry["status"]
    return "todo"


def _own_due(p, row, parent, pm_task):
    """The item's own date: the journal cell, else the one Notion or PM already holds."""
    if row.get("clear_due") and not row.get("due"):
        return None
    if not row.get("parent"):
        return row.get("due") or (p.find_standalone(row) or {}).get("due")
    task = parent or {}
    if _cf(row["name"]) in {_cf(n) for n in (row["parent"], task.get("key"), task.get("name"))}:
        return (pm_task or task).get("due") or None  # the row is the task itself
    return row.get("due") or (_find_sub(task, row["name"]) or {}).get("due")


def _tomorrow_priorities(p, rows):
    """Priority per row index and the display order (spec 2026-12-19 §4). With PM the order follows dates; a row
    without its own date sorts by its task's."""
    items = []
    for i, r in enumerate(rows):
        parent, pm_task = _row_parent(p, r)
        rank = r.get("priority_rank") or i + 1
        if pm_task is not None:
            order = pm_order(pm_task.get("epic_id"), pm_task.get("task_id"), rank)
        else:
            order = pm_order("", "", rank) if p.pm is not None else (rank,)
        items.append({"id": i, "due": _own_due(p, r, parent, pm_task), "status": "todo", "order": order,
                      "task_due": (pm_task or parent or {}).get("due") or None})
    ranked = rank_priorities(items, p.base)
    if p.pm is not None:
        ordered = sort_items([dict(i, due=i["due"] or i["task_due"]) for i in items])
    else:
        ordered = sorted(items, key=lambda x: x["order"])
    return ranked, [i["id"] for i in ordered]


# --- PM → Notion (spec §5.4–5.6, §5.10) ---

def _clean_pm(pm, workday):
    """Copy of the PM read with every date as ISO. An unparseable due is dropped and reported in `notices`."""
    notices = []

    def fix(item, label, field="due"):
        raw = item.get(field)
        if not raw:
            return item
        iso = normalize_due(raw, workday)
        if iso is None and field == "due":
            notices.append({"kind": "pm_due_unparsed", "name": label, "value": raw})
        return dict(item, **{field: iso})

    out = dict(pm)
    out["epics"] = [fix(e, e["title"]) for e in pm.get("epics", [])]
    for kind, label in (("tasks", "title"), ("subtasks", "title")):
        items = []
        for it in pm.get(kind, []):
            it = fix(it, it[label])
            if it.get("actual_end_date"):  # PM's own completion date; only honoured for Done items
                it = dict(it, done_date=normalize_due(it["actual_end_date"], workday))
            items.append(it)
        out[kind] = items
    return out, notices


def _pm_key(status):
    return PM_TO_KEY.get(status or "", "todo")


def _epic_name(pm, epic):
    return f'{pm.get("project_name") or ""}｜{epic["title"]}'


def _task_priorities(pm, workday):
    items = [{"id": t["task_id"], "due": t.get("due") or None, "status": _pm_key(t.get("status"))}
             for t in pm.get("tasks", [])]
    items += [{"id": ("sub", st["subtask_id"]), "parent": st.get("task_id"), "due": st.get("due") or None,
               "status": _pm_key(st.get("status"))} for st in pm.get("subtasks", [])]
    return rank_priorities(items, workday)


def _pm_keys(state, pm, src=None, used=None):
    """Cache key per PM task id: {"key", "mode": cached|link|create, "desired"}.

    PM parents are identified by pm_task_id. A title repeated across PM tasks, or one already
    used by a parent of another PM task, gets the key "{title}（{task_id}）". A same-name parent
    without a pm_task_id is linked instead of duplicated.
    """
    src = src or state.get("project_code")
    mine = lambda c, tid: c.get("pm_task_id") == tid and pm_src(c, state) == src  # noqa: E731
    out, used = {}, set() if used is None else used  # `used` is shared across sources planned in one round
    for t in pm.get("tasks", []):
        title, tid = t["title"], t["task_id"]
        clash = _cf(title) in used or any(
            _cf(c["key"]) == _cf(title) and c.get("pm_task_id") and not mine(c, tid) for c in state.get("tasks", []))
        label = tid if src == state.get("project_code") else f"{src}-{tid}"
        desired = f"{title}（{label}）" if clash else title
        used.add(_cf(desired))
        cached = next((c for c in state.get("tasks", []) if mine(c, tid)), None)
        if cached is not None:
            out[tid] = {"key": cached["key"], "mode": "cached", "desired": desired}
            continue
        same = _find_task(state, desired)
        if same is not None and not same.get("pm_task_id"):
            out[tid] = {"key": same["key"], "mode": "link", "desired": desired}
        else:
            out[tid] = {"key": desired, "mode": "create", "desired": desired}
    return out


def _parent_op(t, priorities, key=None):
    op = {"op": "create_parent", "key": key or t["title"], "status": _pm_key(t.get("status")),
          "epic_id": t.get("epic_id"), "pm_task_id": t["task_id"], "due": t.get("due") or None}
    if op["status"] == "done":  # never "today": a task already Done in PM keeps PM's date or none
        op["done_date"] = t.get("done_date")
    if t["task_id"] in priorities:
        op["priority"] = priorities[t["task_id"]]
    if _pm_num(t["task_id"]) is not None:
        op["order"] = _pm_num(t["task_id"])
    return op


_pm_num = pm_num


def _sub_op(parent_key, st):
    return {"op": "create_sub", "parent_key": parent_key, "name": st["title"], "status": _pm_key(st.get("status")),
            "due": st.get("due") or None, "pm_subtask_id": st["subtask_id"], "source": "PM",
            **({"done_date": st.get("done_date")} if _pm_key(st.get("status")) == "done" else {}),
            **({"order": _pm_num(st["subtask_id"])} if _pm_num(st["subtask_id"]) is not None else {})}


def build_pm_seed(state, pm, workday, src=None, used=None):
    """First PM-enabled start: every Epic, Task (including Done), and existing Subtask.
    `src` names another PM source (design §4 多 PM 來源); None = the binding's own."""
    pm, notices = _clean_pm(pm, workday)
    tag = lambda op: tag_src(op, state, src)  # noqa: E731
    ops, projects, parents = [], [], []
    epic_title = {e["epic_id"]: e["title"] for e in pm.get("epics", [])}
    for e in pm.get("epics", []):
        name = _epic_name(pm, e)
        ops.append(tag({"op": "create_epic_project", "epic_id": e["epic_id"], "name": name,
                        "due": e.get("due") or None}))
        projects.append({"epic_id": e["epic_id"], "name": name, "due": e.get("due") or None})
    for e in pm.get("epics", []):
        if _pm_key(e.get("status")) == "done":
            ops.append(tag({"op": "set_project", "epic_id": e["epic_id"], "project_status": "結案"}))
    priorities = _task_priorities(pm, workday)
    keys = _pm_keys(state, pm, src, used)
    by_id = {}
    for t in pm.get("tasks", []):
        k = keys[t["task_id"]]
        by_id[t["task_id"]] = k["key"]
        if k["mode"] == "cached":
            continue
        op = tag(_parent_op(t, priorities, k["key"]))
        if k["mode"] == "link":
            ops.append(tag({"op": "link_parent", "key": k["key"], "pm_task_id": t["task_id"],
                            "epic_id": t.get("epic_id")}))
        else:
            ops.append(op)
        parents.append({"epic": epic_title.get(t.get("epic_id")), "name": k["key"], "status": op["status"],
                        "due": op["due"], "priority": op.get("priority")})
    subs = [st for st in pm.get("subtasks", []) if st.get("task_id") in by_id]
    ops += [_sub_op(by_id[st["task_id"]], st) for st in subs]
    ops.append(tag({"op": "mark_seeded"}))
    return {"ops": ops, "screen": {"projects": projects, "parents": parents, "subs": len(subs)}, "notices": notices}


def build_pm_diff(state, pm, workday, src=None, used=None):
    """Daily start: PM additions and changes since the cache (PM wins for Epic/Task).
    `src` names another PM source (design §4 多 PM 來源); None = the binding's own."""
    pm, notices = _clean_pm(pm, workday)
    tag = lambda op: tag_src(op, state, src)  # noqa: E731
    src = src or state.get("project_code")
    ops = []
    screen = {"new": [], "changed": [], "epic_done": [], "sub_new": []}
    sub_changed_pm = []
    with_order = state.get("order_field", True) is not False
    epics = state.get("pm_epics") or {}
    for e in pm.get("epics", []):
        name = _epic_name(pm, e)
        cached = epics.get(epic_key(state, src, e["epic_id"]))
        if cached is None:
            ops.append(tag({"op": "create_epic_project", "epic_id": e["epic_id"], "name": name,
                            "due": e.get("due") or None}))
            screen["new"].append({"kind": "project", "name": name, "due": e.get("due") or None})
            continue
        change = {}
        if name != cached.get("name"):
            change["name"] = name
        if (e.get("due") or None) != cached.get("due"):
            if e.get("due"):
                change["due"] = e["due"]
            else:
                change["clear_due"] = True
        if change:
            ops.append(tag(dict({"op": "set_project", "epic_id": e["epic_id"]}, **change)))
            screen["changed"].append({"kind": "project", "name": name, "change": change})
        if _pm_key(e.get("status")) == "done" and cached.get("project_status") != "結案":
            screen["epic_done"].append({"epic_id": e["epic_id"], "name": name,
                                        "op": tag({"op": "set_project", "epic_id": e["epic_id"],
                                                   "project_status": "結案"})})
    priorities = _task_priorities(pm, workday)
    own = [t for t in state.get("tasks", []) if pm_src(t, state) == src]  # this source's cached parents only
    by_task = {t.get("pm_task_id"): t for t in own if t.get("pm_task_id")}
    parent_key = {}
    keys = _pm_keys(state, pm, src, used)
    for t in pm.get("tasks", []):
        k = keys[t["task_id"]]
        cached = by_task.get(t["task_id"])
        parent_key[t["task_id"]] = k["key"]
        if cached is None:
            op = tag(_parent_op(t, priorities, k["key"]))
            if k["mode"] == "link":
                op = tag({"op": "link_parent", "key": k["key"], "pm_task_id": t["task_id"], "epic_id": t.get("epic_id")})
            ops.append(op)
            screen["new"].append({"kind": "parent", "name": k["key"], "status": _pm_key(t.get("status")),
                                  "due": t.get("due") or None})
            continue
        change = {}
        if k["desired"] != cached["key"]:
            change["name"] = k["desired"]
        if _pm_key(t.get("status")) != cached.get("status"):
            change["status"] = _pm_key(t.get("status"))
        if (t.get("due") or None) != cached.get("due"):
            if t.get("due"):
                change["due"] = t["due"]
            else:
                change["clear_due"] = True
        pr = priorities.get(t["task_id"])
        if ("due" in change or "clear_due" in change) and pr and pr != cached.get("priority"):
            change["priority"] = pr  # only with a new date: the last close may have ranked it since (P1)
        num = _pm_num(t["task_id"])
        if with_order and num is not None and num != cached.get("order"):
            change["order"] = num
        if change:
            ops.append(dict({"op": "set_parent", "key": cached["key"]}, **change))
            screen["changed"].append({"kind": "parent", "name": cached["key"], "change": change})
    for st in pm.get("subtasks", []):
        pkey = parent_key.get(st.get("task_id"))
        if pkey is None:
            continue
        parent = next((t for t in state.get("tasks", []) if t["key"] == pkey), None)
        entry = None
        for t in (x for x in own if x.get("pm_task_id")):
            entry = next((e for e in t.get("subitems") or [] if e.get("pm_subtask_id") == st["subtask_id"]), None)
            if entry is not None:
                pkey = t["key"]
                break
        if entry is None and parent is not None:
            entry = _find_sub(parent, st["title"])
            if entry is not None:
                ops.append({"op": "set_pm_link", "parent_key": pkey, "name": entry["name"],
                            "pm_subtask_id": st["subtask_id"]})
        if entry is None:
            screen["sub_new"].append({"parent_key": pkey, "name": st["title"], "status": _pm_key(st.get("status")),
                                      "due": st.get("due") or None, "op": _sub_op(pkey, st)})
            continue
        # An existing sub-item's order belongs to Notion (P3); only a new one takes the sheet's number.
        if _pm_key(st.get("status")) != entry.get("status"):
            sub_changed_pm.append({"parent_key": pkey, "name": entry["name"], "cached": entry.get("status"),
                                   "pm": _pm_key(st.get("status"))})
    return {"ops": ops, "screen": screen, "sub_changed_pm": sub_changed_pm, "notices": notices}


def _merge(total, part):
    """Add one source's plan into the round's plan: lists concatenate, counts add up, dicts merge per key."""
    for k, v in part.items():
        if k not in total:
            total[k] = v
        elif isinstance(v, dict):
            _merge(total[k], v)
        else:
            total[k] = total[k] + v
    return total


def build_pm_sources(kind, state, sources, workday):
    """Several PM sources -> one plan for one Notion write round (design §4 多 PM 來源).

    sources: [{"project_code", "pm"}]. pm-seed plans only the sources not seeded yet, pm-diff only the seeded
    ones; the others are listed in `skipped`. One source that is the binding itself = the single-source result.
    """
    build = {"pm-seed": build_pm_seed, "pm-diff": build_pm_diff}[kind]
    if len(sources) == 1 and sources[0]["project_code"] == state.get("project_code"):
        return build(state, sources[0]["pm"], workday)
    total, used, skipped = {"ops": [], "notices": []}, set(), []
    for s in sources:
        src = s["project_code"]
        if pm_seeded(state, src) != (kind == "pm-diff"):
            skipped.append(src)
            continue
        _merge(total, build(state, s["pm"], workday, src=src, used=used))
    empty = {"pm-seed": {"projects": [], "parents": [], "subs": 0},
             "pm-diff": {"new": [], "changed": [], "epic_done": [], "sub_new": []}}[kind]
    total["screen"] = _merge(empty, total.get("screen", {}))
    if kind == "pm-diff":
        total.setdefault("sub_changed_pm", [])
    total["skipped"] = skipped
    return total
