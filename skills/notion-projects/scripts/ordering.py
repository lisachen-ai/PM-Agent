"""Execution-order numbers (順序): parse the journal 序, find duplicates, renumber. Pure, no Notion calls."""
import re

from notion_props import norm_id

_BLANK = {"", "—", "-", "–"}
_ORDER = re.compile(r"^(\d+)(?:\.(\d+))?$")
_ID_NUM = re.compile(r"(\d+)\s*$")


def pm_num(pm_id):
    """Last number of a PM ID: TK-7 -> 7, TK-7.2 -> 2 (order spec §4.3)."""
    m = _ID_NUM.search(pm_id or "")
    return int(m.group(1)) if m else None


def parse_order(text):
    """'1.2' -> (1, 2, True); '2' -> (2, None, True); blank -> (None, None, True); malformed -> (None, None, False)."""
    if text is None:
        return None, None, True
    if isinstance(text, int):
        return text, None, True
    t = str(text).strip()
    if t in _BLANK:
        return None, None, True
    m = _ORDER.match(t)
    if not m:
        return None, None, False
    return int(m.group(1)), (int(m.group(2)) if m.group(2) else None), True


def format_order(parent, sub):
    if parent is None:
        return ""
    return f"{parent}.{sub}" if sub is not None else str(parent)


def find_duplicates(items):
    """Groups (in first-seen order) of items sharing the same non-null `order`."""
    groups = {}
    for it in items:
        if it.get("order") is not None:
            groups.setdefault(it["order"], []).append(it)
    return [g for g in groups.values() if len(g) > 1]


def renumber(items, after=0):
    """id(item) -> after+1..after+n, sorted by (order, position); unnumbered items go last.

    after: the highest number PM owns in the level (_fixed), so renumbered non-PM items never take a PM number —
    they follow every PM number, like new standalone items (B3)."""
    ranked = sorted(enumerate(items), key=lambda p: (p[1].get("order") is None, p[1].get("order") or 0, p[0]))
    return {id(it): after + n + 1 for n, (_, it) in enumerate(ranked)}


def levels(state):
    """Yield (level, items, kind) for every numbering level of the cache; PM-linked items are excluded."""
    top = {}
    for t in state.get("tasks", []):
        if not t.get("pm_task_id"):
            top.setdefault(t.get("project"), []).append(t)
    for project, items in top.items():
        yield {"project": project, "parent_key": None}, items, "parent"
    for t in state.get("tasks", []):
        subs = [e for e in t.get("subitems") or [] if not e.get("pm_subtask_id")]
        if subs:
            yield {"project": t.get("project"), "parent_key": t["key"]}, subs, "sub"


def _order_op(level, kind, item, order):
    if kind == "parent":
        return {"op": "set_parent", "key": item["key"], "order": order}
    return {"op": "set_sub", "parent_key": level["parent_key"], "name": item["name"], "order": order}


def cache_conflicts(state, created=None):
    """Duplicate numbers in the cache, each level with the ops that renumber only the items that change.

    created given (start sync): blanks count with their order_init baseline numbers, so renumber_ops continue
    from it and every blank in the level gets its final number — applied together with order_init's ops in one
    apply call, each item ends with exactly one value (spec B2).
    """
    base = _baseline(state, created) if created is not None else {}
    out = []
    for level, items, kind in levels(state):
        dups = find_duplicates(items)
        if not dups:
            continue
        pool = [it for it in items if not it.get("order_unknown")]  # 順序 not read: never renumbered
        shadow = [dict(it, order=it["order"] if it.get("order") is not None else base.get(id(it))) for it in pool]
        new = renumber(shadow, max(_fixed(state, level, kind), default=0))
        out.append({"level": level,
                    "items": [{"name": it.get("name") if kind == "sub" else it["key"], "order": it["order"]}
                              for g in dups for it in g],
                    "renumber_ops": [_order_op(level, kind, it, new[id(sh)]) for it, sh in zip(pool, shadow)
                                     if new[id(sh)] != it.get("order")]})
    return out


def _item(state, op):
    """Cache entry an order op targets, or None."""
    want = lambda n: (n or "").strip().casefold()  # noqa: E731
    key = op.get("key") if op.get("op") == "set_parent" else op.get("parent_key")
    task = next((t for t in state.get("tasks", []) if want(t["key"]) == want(key)), None)
    if task is None or op.get("op") == "set_parent":
        return task
    return next((e for e in task.get("subitems") or [] if want(e["name"]) == want(op.get("name"))), None)


class BaselineMissing(Exception):
    """A renumbered level has a blank item placed by neither init_ops nor baseline (pull's order_init.ops)."""

    def __init__(self, names):
        self.names = names
        super().__init__(", ".join(names))


def merge_order_ops(state, init_ops, renumber_levels, baseline=None):
    """One op per item from start sync's answers (spec B2).

    init_ops: the init ops as finally confirmed (the AI's and the user's adjustments, answer-2 numbers last).
    renumber_levels: levels answered 「重新順編號」; each is renumbered 1..n from the confirmed values, blanks the
    user did not number placed by `baseline` (pull's unadjusted order_init ops) exactly like the renumber_ops
    preview. Items whose 順序 was not read (order_unknown) are never renumbered. Returns {"ops", "fixes"}: fixes
    are journal 序 texts (section "today": start sync only edits 今日), including every numbered sub-item under a top-level item whose number changed.
    Pure, read-only.
    """
    final = {id(it): op["order"] for op in init_ops or [] for it in [_item(state, op)] if it is not None}
    base = {id(it): op["order"] for op in baseline or [] for it in [_item(state, op)] if it is not None}
    wanted = [{"project": lv.get("project"), "parent_key": lv.get("parent_key")} for lv in renumber_levels or []]
    ops, value, changed = [], {}, set()
    for level, items, kind in levels(state):
        values = [final.get(id(it), it.get("order")) for it in items]
        if level in wanted:
            pool = [i for i, it in enumerate(items) if not it.get("order_unknown") or id(it) in final]
            lost = [items[i].get("name") or items[i]["key"] for i in pool
                    if values[i] is None and id(items[i]) not in base]
            if lost:  # ranking it by list position could differ from the preview the user saw
                raise BaselineMissing(lost)
            shadow = [dict(items[i], order=values[i] if values[i] is not None else base.get(id(items[i])))
                      for i in pool]
            new = renumber(shadow, max(_fixed(state, level, kind), default=0))
            for i, sh in zip(pool, shadow):
                values[i] = new[id(sh)]
        for it, v in zip(items, values):
            value[id(it)] = v
            if v is not None and v != it.get("order"):
                ops.append(_order_op(level, kind, it, v))
                changed.add(id(it))
    fixes = []
    by_key = {t["key"]: t for t in state.get("tasks", [])}
    for level, items, kind in levels(state):
        for it in items:
            if kind == "parent":
                if id(it) in changed:
                    fixes.append({"project": level["project"], "parent": None, "name": it.get("name") or it["key"],
                                  "order": str(value[id(it)]), "section": "today"})
                continue
            parent = by_key.get(level["parent_key"])
            top = value.get(id(parent), (parent or {}).get("order"))
            if value[id(it)] is None or not (id(it) in changed or id(parent) in changed):
                continue
            fixes.append({"project": level["project"], "parent": (parent or {}).get("name") or level["parent_key"],
                          "name": it["name"], "order": format_order(top, value[id(it)]) if top is not None else f"?.{value[id(it)]}",
                          "section": "today"})
    return {"ops": ops, "fixes": fixes}


def assign_level(members, choice=None):
    """Final numbers for one level.

    members: [{"current": int|None, "wanted": int|None, "insert": bool}] — cached-only items first, then rows in
    journal order. wanted wins over current; an insert pushes the items at and after its number by one until the
    first gap; blanks take max + 1. Returns (final, duplicate index groups, has_gap); with choice "renumber" the
    duplicates are resolved by renumbering the whole level 1..n.
    """
    final = [m["wanted"] if m.get("wanted") is not None else m.get("current") for m in members]
    for i, m in enumerate(members):
        if not (m.get("insert") and m.get("wanted") is not None):
            continue
        cur = m["wanted"]
        others = sorted((j for j in range(len(members)) if j != i and final[j] is not None and final[j] >= cur),
                        key=lambda j: final[j])
        for j in others:
            if final[j] != cur:
                break
            final[j] += 1
            cur = final[j]
    top = max([f for f in final if f is not None], default=0)
    for i, f in enumerate(final):
        if f is None:
            top += 1
            final[i] = top
    groups = {}
    for i, f in enumerate(final):
        groups.setdefault(f, []).append(i)
    dups = [g for g in groups.values() if len(g) > 1]
    if dups and choice == "renumber":
        ranked = sorted(range(len(final)), key=lambda i: (final[i], i))
        for n, i in enumerate(ranked):
            final[i] = n + 1
        dups = []
    has_gap = sorted(set(final)) != list(range(1, len(set(final)) + 1))
    return final, dups, has_gap


def _baseline(state, created):
    """{id(item): number} for every unnumbered non-PM item (spec §4.6): after the level's max, by due then creation."""
    created = {norm_id(k): v for k, v in (created or {}).items()}
    out = {}
    for level, items, kind in levels(state):
        blank = [it for it in items if it.get("order") is None and not it.get("order_unknown")]
        if not blank:
            continue
        top = max([it["order"] for it in items if it.get("order") is not None] + _fixed(state, level, kind),
                  default=0)
        blank.sort(key=lambda it: (it.get("due") is None, it.get("due") or "", created.get(norm_id(it.get("page_id") or "")) or ""))
        for n, it in enumerate(blank, start=top + 1):
            out[id(it)] = n
    return out


def _fixed(state, level, kind):
    """Numbers PM owns in a level that also holds non-PM items: a PM project's standalone items and unlinked
    sub-items are numbered after them, as the plan does (B3)."""
    if kind == "sub":
        parent = next((t for t in state.get("tasks", []) if t["key"] == level["parent_key"]), {})
        return [e["order"] for e in parent.get("subitems") or [] if e.get("pm_subtask_id") and e.get("order") is not None]
    nums = [t.get("order") if t.get("order") is not None else pm_num(t["pm_task_id"])
            for t in state.get("tasks", []) if t.get("pm_task_id")
            and t.get("project") == level["project"] and not t.get("epic_id")]
    return [n for n in nums if n is not None]


def order_init(state, created):
    """Baseline numbers for unnumbered non-PM items (spec §4.6): after the level's max, by due then creation time.

    created: {page_id: created_time}. Pure; the caller already holds this data from pull.
    """
    base = _baseline(state, created)
    ops, screen, numbers = [], [], {}
    for t in state.get("tasks", []):
        if t.get("order") is not None:
            numbers[id(t)] = t["order"]
    pending = []
    for level, items, kind in levels(state):
        for it in sorted((it for it in items if id(it) in base), key=lambda it: base[id(it)]):
            n = base[id(it)]
            ops.append(_order_op(level, kind, it, n))
            if kind == "parent":
                numbers[id(it)] = n
                screen.append({"project": level["project"], "parent": None, "name": it["key"], "order": str(n)})
            else:
                pending.append((level, it, n))
    by_key = {t["key"]: t for t in state.get("tasks", [])}
    for level, it, n in pending:
        parent_no = numbers.get(id(by_key.get(level["parent_key"])))
        screen.append({"project": level["project"], "parent": level["parent_key"], "name": it["name"],
                       "order": format_order(parent_no, n) if parent_no is not None else f"?.{n}"})
    return {"ops": ops, "screen": screen}
