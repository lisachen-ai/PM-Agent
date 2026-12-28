"""Start and close data in one read-only pass (spec 2026-12-19 §5-§8): journal rows matched to the detail sheet's
and Notion's cached items, numbered, levelled and sorted, with each project's handoff highlights.

Reads local files only: journal, handoffs, decision log, Notion cache, detail-sheet cache. Never writes, and never
calls Notion or Google.
"""
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

SKILLS = Path(__file__).resolve().parents[2]
for _folder in (SKILLS / "notion-projects" / "scripts", SKILLS / "project-manager" / "scripts"):
    if str(_folder) not in sys.path:
        sys.path.append(str(_folder))

import pm_hub  # noqa: E402
import pm_settings as ps  # noqa: E402
import journal_tables as tables  # noqa: E402
import pm_config  # noqa: E402
import sync_state  # noqa: E402
import task_rows  # noqa: E402
from hierarchy import HIGH_DAYS, MID_DAYS, PM_TO_KEY, _norm_status as status_key, rank_priorities  # noqa: E402
from notion_props import normalize_due  # noqa: E402
from ordering import parse_order  # noqa: E402

DETAIL_LIMIT, TEXT_LIMIT = 2, 300
STATUS_ORDER = {"doing": 0, "todo": 1, "blocked": 2}
STAGE = re.compile(r"^階段：([^；;]+)[；;]?\s*")
HANDOFF = re.compile(r"handoff_\d{4}-\d{2}-\d{2}\.md")
LOG_DAY = re.compile(r"^## (\d{4}-\d{2}-\d{2})", re.M)


def _cf(text: Optional[str]) -> str:
    return (text or "").strip().casefold()


def _find(nodes: List["Node"], name: Optional[str]) -> Optional["Node"]:
    """By current name first, then by an earlier name."""
    wanted = _cf(name)
    return next((n for n in nodes if _cf(n.name) == wanted), None) or \
        next((n for n in nodes if wanted in n.aliases), None)


class Node:
    """A task, or a sub-item when `task` is set."""

    def __init__(self, name, number=None, status="todo", due=None, priority=None, aliases=(), task=None, new=False):
        self.name, self.number, self.status, self.due, self.priority = name, number, status or "todo", due, priority
        self.aliases = {_cf(a) for a in aliases}
        self.task, self.new = task, new
        self.journal_only = False   # made from a journal row: neither Notion nor the sheet has it
        self.subs: List[Node] = []
        self.max_sub = 0
        self.mine = True
        self.picked = False         # start: in the list the user confirmed
        self.in_today = self.in_tomorrow = False   # has a row in that journal table
        self.rename_from: Optional[str] = None     # Notion's name, when a journal row asks for a new one
        self.row_status: Optional[str] = None      # close: the 狀態 its 今日工作項目 row holds
        self.newly_blocked = False  # close: blocked on the closed day, not before
        self.kept = False           # only carried so it does not vanish; nobody listed it for today
        self.clear_due = False
        self.date_differs, self.journal_due = False, None  # a sheet task whose journal date is another one
        self.priority_rank: Optional[int] = None
        self.notes: List[str] = []
        self.sheet = False          # the detail sheet owns this task
        self.project: Optional[str] = None
        self.code: Optional[str] = None

    @property
    def order(self) -> str:
        if self.task is None:
            return str(self.number) if self.number is not None else ""
        return f"{self.task.order}.{self.number}" if self.task.order and self.number is not None else ""

    @property
    def sort_key(self):
        numbers = [int(x) for x in re.findall(r"\d+", self.order)]
        return (STATUS_ORDER.get(self.status, 1), not numbers, numbers)

    @property
    def note(self) -> str:
        return "；".join(dict.fromkeys(n for n in self.notes if n))

    @property
    def listed(self) -> bool:
        return self.picked or self.in_today or self.in_tomorrow

    def rename(self, name: str) -> None:
        self.rename_from = self.name
        self.aliases.add(_cf(self.name))
        self.name = name

    def open_subs(self) -> List["Node"]:
        found = [s for s in self.subs if s.status != "done" and (self.mine or s.listed)]
        return sorted(found, key=lambda s: s.sort_key)

    def stands_alone(self) -> bool:
        """An open task that is an item itself: it has no sub-items, they were all done before today (a task known
        only from journal rows has no status of its own, so it is done then), or it is blocked and none says so."""
        if self.status == "done" or not (self.mine or self.listed):
            return False
        subs = self.open_subs()
        if not subs:
            return not self.subs or not (self.journal_only or any(s.row_status == "done" for s in self.subs))
        return self.status == "blocked" and all(s.status != "blocked" for s in subs)


class Group:
    """One project: its tasks from the detail sheet, Notion or the journal (journal-rules: Tool ownership)."""

    def __init__(self, code: str, name: Optional[str]):
        self.code, self.name = code, name
        self.tasks: List[Node] = []
        self.parents_from = self.children_from = "journal"
        self.max_order = 0
        self.sheet_read_at: Optional[str] = None

    def add_view(self, view: Dict[str, Any], task: Optional[Node] = None) -> Node:
        """A Notion task view; with `task`, only its sub-items and earlier names join that sheet task."""
        if task is None:
            task = Node(view["name"], view.get("order"), view.get("status"), view.get("due"), view.get("priority"),
                        view.get("aliases") or ())
            self.tasks.append(task)
        else:
            task.aliases |= {_cf(view["name"])} | {_cf(a) for a in view.get("aliases") or ()}
        task.max_sub = view.get("max_sub_order") or 0
        task.subs = [Node(s["name"], s.get("order"), s.get("status"), s.get("due"), s.get("priority"),
                          s.get("aliases") or (), task) for s in view["subitems"]]
        return task

    def place(self, row: Dict[str, Any]) -> Node:
        """The node a journal row belongs to; a missing one is added with a free number."""
        a, b, _ = parse_order(row.get("order"))
        task = _find(self.tasks, row["parent"] or row["name"])
        if task is None and row.get("rename_from") and _cf(row["parent"] or row["name"]) == _cf(row["name"]):
            task = _find(self.tasks, row["rename_from"])
            if task is not None:
                task.rename(row["name"])
        if task is None:
            task = Node(row["parent"] or row["name"], self._top_number(a), due=None, new=self.parents_from != "journal")
            task.project, task.code = row.get("project"), row.get("project_code")
            task.journal_only = True
            self.max_order = max(self.max_order, task.number or 0)
            self.tasks.append(task)
        if not row["parent"] or _cf(row["name"]) in {_cf(row["parent"]), _cf(task.name)}:
            return task
        node = _find(task.subs, row["name"])
        if node is None and row.get("rename_from"):
            node = _find(task.subs, row["rename_from"])
            if node is not None:
                node.rename(row["name"])
        if node is None:
            owned = self.children_from == "journal"
            number = b if b is not None and (owned or b > task.max_sub) else task.max_sub + 1
            node = Node(row["name"], number, task=task, new=not owned)
            node.journal_only = True
            task.max_sub = max(task.max_sub, number)
            task.subs.append(node)
        return node

    def _top_number(self, wanted: Optional[int]) -> int:
        if wanted is not None and (self.parents_from == "journal" or wanted > self.max_order):
            return wanted
        return self.max_order + 1


class Context:
    """Everything the two modes share: settings, caches, projects and journals of one start or close."""

    def __init__(self, root: Path, start: Path, moment: datetime, failed: List[str]):
        self.root, self.start, self.moment, self.failed = root, start, moment, {_cf(c) for c in failed}
        self.today = moment.strftime("%Y-%m-%d")
        self.identity = pm_hub.resolve(start)
        self.attention: List[Dict[str, str]] = []
        self.groups: Dict[str, Group] = {}
        self.owners: Dict[str, str] = {}
        self.disabled: set = set()
        self.registry = pm_hub.load(root) if self.identity else []
        self.own = self.identity["code"] if self.identity else ps.get("project_code", root) or root.name
        self.state = self._notion_state()

    def note(self, kind: str, text: str) -> None:
        self.attention.append({"kind": kind, "text": text})

    # --- journals ---

    def iso(self, day: str):
        return lambda cell: normalize_due(cell, day)

    def journal(self, day: str) -> Dict[str, Any]:
        path = ps.journal_dir(self.root) / f"{day}.md"
        return tables.parse(path.read_text(encoding="utf-8-sig") if path.exists() else "", self.iso(day))

    def journal_day(self, wanted: Optional[str], before: Optional[str] = None) -> Optional[str]:
        """The asked day, else the latest journal up to today, or earlier than `before`."""
        if wanted:
            return wanted
        folder = ps.journal_dir(self.root)
        days = sorted(p.stem for p in folder.glob("????-??-??.md")
                      if (p.stem < before if before else p.stem <= self.today)) if folder.is_dir() else []
        return days[-1] if days else None

    # --- projects ---

    def _notion_state(self) -> Optional[Dict[str, Any]]:
        try:
            if not str(ps.get("notion_project_id", self.root) or "").strip():
                return None
            state = sync_state.load_state(self.root)
        except (ps.SettingsError, sync_state.StateCorrupt):
            state = None
        if state is None:
            self.note("notion_unreadable", "Notion 的本機資料讀不到，本次只用日誌的項目")
            return None
        return state if state.get("enabled", True) else None

    def build(self, codes: List[str]) -> None:
        """Make one group per project: every project of `codes`, plus every enabled one Notion or a sheet knows."""
        if self.identity:
            found = pm_hub.sources(self.today, codes)
            self.owners = dict(found["rows"])
            self.disabled = {r["project_code"] for r in self.registry if not r["enabled"]}
            if found["disabled"]:
                self.note("disabled", f"{'、'.join(found['disabled'])} 在中控是停用狀態，這些列只留在日誌、這次不處理")
            if found["unresolved"]:
                self.note("unresolved_code", f"這幾列的專案代號對不到登錄的專案：{'、'.join(found['unresolved'])}")
            for rec in [dict(project_code=pm_hub.HUB_CODE, name=None, root_path=None, pm_enabled=False,
                             notion_enabled=True, enabled=True)] + self.registry:
                if rec["enabled"]:
                    self._group(rec["project_code"], rec["name"], rec["root_path"] if rec["pm_enabled"] else None,
                                rec["notion_enabled"])
        else:
            sheet_on = ps.get("detail_sheet", self.root) is True
            group = self._group(self.own, None, self.root if sheet_on else None, True)
            epics = {_cf(t.code) for t in group.tasks if t.code}
            self.owners = {c: self.own for c in codes if _cf(c) == _cf(self.own) or _cf(c) in epics
                           or (sheet_on and _cf(c).startswith(_cf(self.own) + "-"))}
        known = [p["code"] for p in sync_state.local_items(self.state)["projects"] if p.get("code")]
        for code in known + [c for c in codes if c not in self.owners]:
            if _cf(code) not in {_cf(c) for c in list(self.groups) + list(self.disabled)} and (
                    not self.identity or _cf(code) not in {_cf(r["project_code"]) for r in self.registry}):
                self._group(code, None, None, True)

    def _group(self, code: str, name: Optional[str], sheet_root: Any, notion: bool) -> Group:
        group = self.groups[code] = Group(code, name)
        if sheet_root is not None and self._read_sheet(group, Path(sheet_root), notion):
            return group
        if sheet_root is None and notion and self.state is not None:
            view = sync_state.local_items(self.state, code, with_done=True)
            if view["bound"]:
                group.parents_from = group.children_from = "notion"
                group.name, group.max_order = view["project"] or name, view["max_order"]
                for parent in view["parents"]:
                    group.add_view(parent)
        return group

    def _read_sheet(self, group: Group, root: Path, notion: bool) -> bool:
        """Fill the group from the cached detail sheet. False = use the journal's rows (P4, P8)."""
        own = ps.get("project_code", root) or group.code
        raw = None if _cf(group.code) in self.failed else pm_config.read_cache(own, ignore_ttl=True)
        # Only projects with rows today, or whose read just failed, are worth a word; say nothing about the others.
        involved = not self.identity or group.code in self.owners.values() or _cf(group.code) in self.failed
        if not raw or not raw.get("tasks"):
            if involved:
                self.note("sheet_failed", f"{group.name or group.code} 的詳細表沒讀到，這次用日誌的項目，不同步")
            return False
        me = (ps.get("me", root) or "").strip()
        data = task_rows.extract_hierarchy(raw["tasks"], raw.get("subtasks") or [], group.name or group.code)
        if not any(me and task_rows.is_mine(t, me) for t in data["tasks"]):
            if involved:
                self.note("no_me", f"{group.name or group.code} 的詳細表裡找不到你的任務，這次用日誌的項目；請確認「我是誰」的設定")
            return False
        stamp = datetime.fromtimestamp(pm_config.cache_path(own).stat().st_mtime, self.moment.tzinfo)
        group.sheet_read_at = stamp.strftime("%H:%M" if stamp.strftime("%Y-%m-%d") == self.today else "%m/%d %H:%M")
        group.parents_from = "sheet"
        views = sync_state.pm_items(self.state, group.code) if notion and self.state is not None else {}
        group.children_from = "notion" if notion and self.state is not None else "journal"
        epics = {e["epic_id"]: e["title"] for e in data["epics"]}
        for t in data["tasks"]:
            node = Node(t["title"], t["task_id"].split("-", 1)[-1], PM_TO_KEY.get(t["status"]),
                        normalize_due(t["due"], self.today))
            node.sheet, node.mine = True, task_rows.is_mine(t, me)
            node.project = epics.get(t["epic_id"])
            node.code = f"{group.code}-{t['epic_id']}" if t["epic_id"] else group.code
            group.max_order = max([group.max_order] + [int(n) for n in re.findall(r"\d+", node.order)[:1]])
            group.tasks.append(node)
            if t["task_id"] in views:
                group.add_view(views[t["task_id"]], node)
        return True

    def group_of(self, row: Dict[str, Any]) -> Optional[Group]:
        """The row's project; None for a disabled one."""
        code = row.get("project_code") or self.own
        owner = self.owners.get(code, code)
        if _cf(owner) in {_cf(c) for c in self.disabled}:
            return None
        found = next((g for c, g in self.groups.items() if _cf(c) == _cf(owner)), None)
        if found is None:
            found = self.groups[owner] = Group(owner, row.get("project"))
        found.name = found.name or row.get("project")
        return found

    # --- handoff highlights ---

    def highlights(self, code: str) -> Dict[str, str]:
        folder = pm_hub.progress_dir(self.root, code) if self.identity else ps.progress_dir(self.root)
        names = sorted(p.name for p in folder.iterdir() if HANDOFF.fullmatch(p.name)) if folder.is_dir() else []
        text = (folder / names[-1]).read_text(encoding="utf-8-sig") if names else ""
        sections: Dict[str, List[str]] = {}
        current: Optional[List[str]] = None
        for line in text.splitlines():
            if line.startswith("## "):  # a handoff holding several sessions: the first one is the newest
                current = None if line[3:].strip() in sections else sections.setdefault(line[3:].strip(), [])
            elif line.startswith("# "):
                current = None
            elif current is not None and line.strip():
                current.append(re.sub(r"^[-*] ", "", line.strip()))
        blocked = [x for x in sections.get("現在到哪", []) if x.startswith("目前阻塞點")]
        log = folder / "daily_log.md"
        found = {"goal": sections.get("任務目標", []), "next": sections.get("下次第一步", []),
                 "limits": blocked + sections.get("邊界／不能碰", []),
                 "decisions": _decisions(log.read_text(encoding="utf-8-sig")) if log.exists() else []}
        return {k: _short("；".join(v)) for k, v in found.items() if v}


def _short(text: str) -> str:
    return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT - 1] + "…"


def _decisions(text: str) -> List[str]:
    """What was decided on the newest day of the decision log, newest first."""
    marks = list(LOG_DAY.finditer(text))
    if not marks:
        return []
    newest = max(m.group(1) for m in marks)
    found: List[str] = []
    for i, m in enumerate(marks):
        if m.group(1) == newest:
            block = text[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
            found += [line.strip()[5:].strip() for line in block.splitlines() if line.strip().startswith("- 解法：")]
    return [x for x in reversed(found) if x]


# --- modes ---------------------------------------------------------------------


def _codes(journal: Dict[str, Any]) -> List[str]:
    return list(dict.fromkeys(r["project_code"] for r in journal["today"] + journal["tomorrow"] if r["project_code"]))


def rows(ctx: Context, wanted: Optional[str]) -> Dict[str, Any]:
    """The journal's rows as the syncs take them, before any lookup (G2)."""
    day = ctx.journal_day(wanted)
    journal = ctx.journal(day) if day else {"today": [], "tomorrow": [], "evidence": [], "legacy": False}
    return {"day": day, "same_day": day == ctx.today, "legacy": journal["legacy"], "codes": _codes(journal),
            "journal_items": journal["today"], "tomorrow_todos": journal["tomorrow"], "evidence": journal["evidence"]}


def _unit(node: Node, base: str) -> Dict[str, Any]:
    stage = STAGE.match(node.note)
    due = node.due
    text = ""
    if due:
        text = "今天到期" if due == base else f"{due[5:7]}/{due[8:10]} 到期" + ("，已逾期" if due < base else "")
    out = {"order": node.order, "name": node.name, "status": node.status, "stage": stage.group(1).strip() if stage else "",
           "due": due, "due_text": text, "priority": _rank(due, base), "note": node.note[stage.end():] if stage else node.note,
           "detail": False}
    if node.new:
        out["unmatched"] = True  # not on Notion or the sheet yet
    return out


def _sorted(nodes: List[Node]) -> List[Node]:
    return sorted(nodes, key=lambda n: n.sort_key)


def _todays(group: Group, base: str, same_day: bool) -> Dict[str, List[Node]]:
    """Today's list: what the user confirmed, plus what is due by tomorrow. Everything else waits or comes later."""
    out: Dict[str, List[Node]] = {"confirmed": [], "added": [], "waiting": [], "later": []}
    for t in group.tasks:
        units = t.open_subs()
        if t.stands_alone() or (t.picked and t.status != "done" and not units):
            units = units + [t]
        free = [u for u in units if u.status != "blocked"]
        confirmed = [u for u in free if u.picked]
        added = [u for u in free if not u.picked and _urgent(u.due, base) and not (same_day and u.in_tomorrow)]
        if free and not confirmed and t not in units and t.status not in ("done", "blocked"):
            if t.picked:  # the task itself is listed or due, but none of its sub-items is (G3)
                confirmed = free[:1]
                added = [u for u in added if u is not free[0]]
            elif not added and _urgent(t.due, base):
                added = free[:1]
        out["confirmed"] += confirmed
        out["added"] += added
        out["waiting"] += [u for u in units if u.status == "blocked"]
        out["later"] += [u for u in free if u not in confirmed and u not in added]
    return {k: _sorted(v) for k, v in out.items()}


def _shown(units: List[Node], base: str, offset: int) -> List[Dict[str, Any]]:
    """Items under their tasks; the first items of a project (counted from `offset`) also show their note."""
    shown: Dict[int, Dict[str, Any]] = {}
    for i, node in enumerate(units, offset):
        unit = dict(_unit(node, base), detail=i < DETAIL_LIMIT)
        top = node.task or node
        if top is node:
            shown[id(top)] = dict(unit, children=[])
        else:
            shown.setdefault(id(top), {"order": top.order, "name": top.name, "status": top.status, "due": top.due,
                                       "note": top.note, "children": []})["children"].append(unit)
    return list(shown.values())


def start(ctx: Context) -> Dict[str, Any]:
    day = ctx.journal_day(None)
    same_day = day == ctx.today
    journal = ctx.journal(day) if day else {"today": [], "tomorrow": [], "evidence": []}
    ctx.build(_codes(journal))
    done = _place_start(ctx, journal, same_day, _earlier(ctx, ctx.today) if same_day else Earlier())
    projects, waiting, to_write, later = [], [], [], 0
    for group in ctx.groups.values():
        found = _todays(group, ctx.today, same_day)
        chosen = found["confirmed"] + found["added"]
        later += len(found["later"])
        to_write += [_journal_row(group, n) for n in chosen]
        # what only the journal keeps (an item, the reason it waits) would vanish tomorrow, so it is carried too
        to_write += [_journal_row(group, n, "⛔") for n in found["waiting"] if n.journal_only or n.note]
        to_write += [_journal_row(group, n) for n in found["later"] if n.journal_only]
        for n in found["waiting"]:
            row = _journal_row(group, n)
            waiting.append(dict({"code": group.code}, **{k: row[k] for k in ("order", "parent", "name", "note")}))
        if not chosen:
            continue
        entry = {"name": group.name or group.code, "code": group.code,
                 "tasks": _shown(found["confirmed"], ctx.today, 0),
                 "added": _shown(found["added"], ctx.today, len(found["confirmed"])),
                 "done": done.get(group.code, 0), "context": ctx.highlights(group.code)}
        if group.sheet_read_at:
            entry["sheet_read_at"] = group.sheet_read_at
        projects.append(entry)
    return {"date": ctx.today, "same_day": same_day, "projects": projects, "waiting": waiting, "later": later,
            "attention": ctx.attention, "rows_to_write": [] if same_day else to_write,
            "evidence_rows": [] if same_day else _evidence(journal)}


def _row_key(row: Dict[str, Any]):
    return row.get("project_code"), _cf(row.get("parent")), _cf(row["name"])


class Earlier:
    """The journal before the one at hand: the open rows of its 今日工作項目, and what it listed for tomorrow."""

    def __init__(self, journal: Optional[Dict[str, Any]] = None):
        journal = journal or {"today": [], "tomorrow": []}
        statuses = {_row_key(r): status_key(r.get("status")) for r in journal["today"]}
        self.open = {k: s for k, s in statuses.items() if s != "done"}
        self.listed = {_row_key(r) for r in journal["tomorrow"]}

    def status(self, row: Dict[str, Any]) -> Optional[str]:
        """🔄/⛔ of the same item: start writes a carried row with a blank status (spec §5.2.1)."""
        found = self.open.get(_row_key(row))
        return found if found in ("doing", "blocked") else None

    def only_kept(self, row: Dict[str, Any], node: Node, base: str) -> bool:
        """Start carried this journal-only row so it does not vanish; it was neither listed nor urgent."""
        key = _row_key(row)
        return (node.journal_only and not row.get("status") and key in self.open and key not in self.listed
                and not _urgent(row["due"], base))


def _earlier(ctx: Context, before: str) -> Earlier:
    day = ctx.journal_day(None, before=before)
    return Earlier(ctx.journal(day) if day else None)


def _place_start(ctx: Context, journal: Dict[str, Any], same_day: bool, earlier: Earlier) -> Dict[str, int]:
    """Put the journal's rows on their items; today's journal is newer than the caches. Returns done counts."""
    done: Dict[str, int] = {}
    for section, row in [("today", r) for r in journal["today"]] + [("tomorrow", r) for r in journal["tomorrow"]]:
        status = status_key(row.get("status")) or None
        group = ctx.group_of(row)
        if group is None or (status == "done" and not same_day):
            continue
        node = group.place(row)
        known = not node.new and (group.parents_from if node.task is None else group.children_from) != "journal"
        if section == "today" and not status and not known:
            status = earlier.status(row)
        node.due = node.due or row["due"]
        if status and (same_day or not known):
            node.status = status
        if section == "tomorrow" and node.status == "done" and not known:
            node.status = "todo"
        pick = section == ("today" if same_day else "tomorrow") and not (
            same_day and earlier.only_kept(row, node, ctx.today))
        if pick and not node.picked:
            node.notes = []  # the picked row's note replaces the one of an earlier table
        node.picked = node.picked or pick
        if pick or not node.picked:
            node.notes.append(row["note"])
        if same_day and section == "today" and node.status == "done" and not node.in_today:
            done[group.code] = done.get(group.code, 0) + 1
        node.in_today = node.in_today or section == "today"
        node.in_tomorrow = node.in_tomorrow or section == "tomorrow"
    return done


def _journal_row(group: Group, node: Node, status: str = "") -> Dict[str, Any]:
    top = node.task or node
    parent = top.name if node.task is not None or top.sheet else None
    # a rename Notion does not know yet stays in 備註, or the next sync would add the item a second time
    note = "；".join(x for x in (f"{tables.RENAME_MARK}{node.rename_from}" if node.rename_from else "", node.note) if x)
    return {"order": node.order, "project": top.project or group.name or group.code, "project_code": top.code or group.code,
            "parent": parent, "name": node.name, "status": status, "due": node.due, "note": note}


def _evidence(journal: Dict[str, Any]) -> List[Dict[str, str]]:
    """Documents of work that is still open or picked for today (journal-rules: 依據文件)."""
    live = [r for r in journal["today"] if status_key(r["status"]) != "done"] + journal["tomorrow"]
    kept = []
    for e in journal["evidence"]:
        parent, _, child = (x.strip() for x in e["parent"].split("｜", 1)[-1].partition(tables.PATH_MARK))
        match = any(_cf(parent) in (_cf(r["parent"]), _cf(r["name"]) if not r["parent"] else None)
                    and (not child or _cf(r["name"]).startswith(_cf(child))) for r in live)
        if match and Path(e["path"]).name != "index.md" and e not in kept:
            kept.append(e)
    return kept


def _rank(due: Optional[str], base: str) -> str:
    return rank_priorities([{"id": 0, "due": due, "status": "todo"}], base)[0]


def _plus(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _urgent(due: Optional[str], base: str) -> bool:
    return bool(due) and due <= _plus(base, HIGH_DAYS)


def _settle(placed: List[Any], earlier: Earlier, base: str) -> None:
    """Put what the day's rows say on their items. One item in both tables is one item: 明日待辦 is what the user
    confirmed last, so its date wins; a blank there keeps 今日's, unless the user asked to remove the date."""
    dates: Dict[int, List[Dict[str, Any]]] = {}
    for section, row, _, node in sorted(placed, key=lambda p: p[0] != "tomorrow"):
        if node is None:
            continue
        dates.setdefault(id(node), []).append(row)
        node.notes.append(row["note"])
        if section == "tomorrow":
            node.in_tomorrow, node.priority_rank = True, row["priority_rank"]
            continue
        node.in_today = True
        node.kept = earlier.only_kept(row, node, base)
        status = status_key(row["status"]) or None
        if status:
            node.newly_blocked = status == "blocked" != node.status and earlier.status(row) != "blocked"
            node.status = node.row_status = status
    for _, _, _, node in placed:
        if node is None:
            continue
        found = dates[id(node)]
        cleared = any(r.get("clear_due") for r in found)
        if node.task is None and node.sheet:  # the sheet owns its tasks' dates: a different one is asked about
            asked = found[0]["due"] or (None if cleared else next((r["due"] for r in found if r["due"]), node.due))
            node.date_differs, node.journal_due = asked != node.due, asked
            continue
        if found[0]["due"] or cleared:
            node.due = found[0]["due"]
        else:
            node.due = next((r["due"] for r in found if r["due"]), node.due)
        node.clear_due = cleared and not node.due


def _close_case(node: Node, day: str, next_day: str) -> Optional[str]:
    """Where an item goes at the close; the first matching case wins (PRD 5.2.3). None = not on the screen."""
    if node.status == "done":
        return "done" if node.row_status == "done" else None
    if node.status == "blocked":
        return "reason" if node.newly_blocked and not node.note else "waiting"
    if node.row_status == "doing" or node.in_tomorrow:
        return "tomorrow"
    if node.due and node.due <= next_day:
        return "due" if node.due <= day else "tomorrow"
    return "undated" if node.in_today and not node.due and not node.kept else "later"


ASKS = ("due", "undated", "reason")


def _close_group(ctx: Context, group: Group, day: str, next_day: str) -> Optional[Dict[str, Any]]:
    """One project on the close screen; None when none of its items is named there."""
    found: List[Any] = []
    for t in group.tasks:
        subs = _sorted([s for s in t.subs if t.mine or s.listed])
        units = subs + ([t] if t.stands_alone() or t.listed else [])
        cases = {id(u): _close_case(u, day, next_day) for u in units}
        task_due = None
        if t not in units and t.status not in ("done", "blocked") and t.due and t.due <= next_day \
                and not {"tomorrow", "due"} & set(cases.values()):
            task_due = next((s for s in subs if cases[id(s)] in ("undated", "later")), None)  # the task is due (G3)
            if task_due is not None:
                cases[id(task_due)] = "due" if t.due <= day else "tomorrow"
        found += [(u, cases[id(u)], t.due if u is task_due else None) for u in units if cases[id(u)]]
    out: Dict[str, Any] = {"name": group.name or group.code, "code": group.code, "done": [], "tomorrow": [], "ask": [],
                           "waiting": [], "later": [], "later_more": 0}
    for node, case, task_due in sorted(found, key=lambda f: f[0].sort_key):
        item = dict(_unit(node, day), **_journal_row(group, node))
        item.update(status=node.status, priority=_rank(node.due, ctx.today), max_sub_order=(node.task or node).max_sub,
                    **{"in": [k for k, yes in (("today", node.in_today), ("tomorrow", node.in_tomorrow)) if yes]})
        del item["detail"], item["stage"]
        owned = (node.task or node) if task_due else node
        extra = {"task_due": task_due, "priority_rank": node.priority_rank, "clear_due": node.clear_due,
                 "rename_from": node.rename_from, "sheet": owned.task is None and owned.sheet}
        item.update({k: v for k, v in extra.items() if v})
        if case == "later":
            marked = node.priority == "high" and item["priority"] != "high"
            if not marked and not (node.due and node.due <= _plus(ctx.today, MID_DAYS)):
                out["later_more"] += 1
                continue
            if marked:
                item["marked_high"] = True
        elif case in ASKS:
            item["ask"], case = case, "ask"
        out[case].append(item)
    return out if any(out[k] for k in ("done", "tomorrow", "ask", "waiting", "later")) else None


def end(ctx: Context, wanted: Optional[str]) -> Dict[str, Any]:
    """The close screen by project, the day's rows with what should change in them, and the open items for rows
    nothing matched."""
    day = wanted or ctx.today
    next_day = _plus(ctx.today, 1)
    journal = ctx.journal(day)
    ctx.build(_codes(journal))
    placed = []
    for section in ("today", "tomorrow"):
        for row in journal[section]:
            group = ctx.group_of(row)
            placed.append((section, row, group, group.place(row) if group else None))
    open_items = {g.code: _open_items(g) for g in ctx.groups.values()}  # before the rows' statuses are applied
    _settle(placed, _earlier(ctx, day), ctx.today)
    out, fresh = [], {}
    for section, row, group, node in placed:
        entry = dict(row, section=section, match="journal", rename=None, renumber=None)
        if section == "today":
            entry["status"] = status_key(row["status"]) or None
        if node is None:  # a disabled project's row stays as written
            out.append(entry)
            continue
        top = node.task or node
        owner = group.parents_from if node.task is None else group.children_from
        if node.new:
            entry["match"] = "new"
            fresh[group.code] = group
        elif owner != "journal":
            entry["match"] = "listed"
        parent = top.name if row["parent"] else None
        if (parent, node.name) != (row["parent"], row["name"]):
            entry["rename"] = {"parent": parent, "name": node.name}
        if node.order and node.order != (row["order"] or ""):
            entry["renumber"] = node.order
        entry["max_sub_order"] = top.max_sub
        entry["due"] = node.due
        if node.due:
            entry.pop("clear_due", None)
        if section == "tomorrow":
            entry["priority"] = _rank(node.due, ctx.today)
        out.append(entry)
    projects = [p for p in (_close_group(ctx, g, day, next_day) for g in ctx.groups.values()) if p]
    for number, item in enumerate((i for p in projects for i in p["ask"]), 1):
        item["no"] = number
    sheet_dates = [{"code": g.code, "order": t.order, "name": t.name, "sheet": t.due, "journal": t.journal_due}
                   for g in ctx.groups.values() for t in g.tasks if t.date_differs and t.status != "done"]
    return {"date": day, "next_day": next_day, "priority_base": ctx.today, "projects": projects, "rows": out,
            "sheet_dates": sheet_dates, "open_items": [open_items[c] for c in fresh], "attention": ctx.attention}


def _open_items(group: Group) -> Dict[str, Any]:
    brief = lambda n: {"order": n.order, "name": n.name, "status": n.status}  # noqa: E731
    return {"code": group.code, "max_order": group.max_order, "tasks": [
        dict(brief(t), max_sub_order=t.max_sub, items=[brief(s) for s in t.open_subs() if not s.new])
        for t in group.tasks if t.mine and not t.new and t.status != "done"]}
