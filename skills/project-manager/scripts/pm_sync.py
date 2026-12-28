# scripts/pm_sync.py
"""Keep 🏃 Sprint 計畫 (and the dashboard's current-Sprint cells) consistent with 📋 任務列表.

`plan_sync` is pure: sheet values in, a `SyncPlan` out. `run` is the thin CLI around it:
  sync preview | sync apply | current-sprint N
"""
import copy
import json
import re
from typing import NamedTuple, Optional

from pm_config import ProjectError, clear_cache
from pm_constants import (
    DASHBOARD_SHEET, EPIC_TYPE, GANTT_SHEET, LEGACY_DETAIL_HEADERS, LEGACY_SUMMARY_FIRST, SPRINT_CANCELLED, SPRINT_COLUMNS,
    SPRINT_CURRENT_LABEL, SPRINT_EP_INDENT, SPRINT_HEADER_ROW, SPRINT_SHEET, STATUS_DONE, SYNC_LINE_ADD,
    SYNC_LINE_DASHBOARD, SYNC_LINE_DASHBOARD_SKIPPED, SYNC_LINE_DROP_SPRINT, SYNC_LINE_EPIC, SYNC_LINE_FORMULAS, SYNC_LINE_LEGACY,
    SYNC_LINE_NEW_SPRINT, SYNC_LINE_REFRESH, SYNC_LINE_B1_RESET, SYNC_LINE_REMOVE, TASK_FIELD_HEADERS, TASK_SHEET,
)
from pm_dashboard_charts import EPIC_DATA_ROW, dashboard_sprint_updates
from pm_gantt_refresh import gantt_steps
from pm_format_sprint import page_values, sprint_format_requests, sprint_number, sprint_rows, sprint_structure
from pm_rollup import apply_epic_rollup
from pm_write import Step, diff_payload, run_steps
from sheet_schema import get_headers, literal_sheet_text, quote_sheet, rows_to_dicts, require_task_headers
from sheets_api import SheetsClient, make_clear_format_request, make_clear_validation_request

_A, _D, _E, _G = 0, 3, 4, 6
_DATA = SPRINT_HEADER_ROW  # 0-based index of the first data row
_SPRINT_ROW = re.compile(r"^Sprint (\d+)$")
_NOTE_JOIN = "；"
_EP_NOTE = "{ep}：{note}"


class SyncPlan(NamedTuple):
    changed: bool
    lines: list
    updates: list
    structure: list
    current: int
    old_rows: int
    dashboard: bool
    legacy: bool = False
    sprint_changed: bool = True  # False: only Epic rows of 📋 任務列表 drifted; the Sprint page is untouched


def _cell(row: list, i: int) -> str:
    return str(row[i]).strip() if i < len(row) else ""


def _blank(raw: list) -> bool:
    return not any(any(str(c).strip() for c in row) for row in raw)


def page_kind(sprint_raw: list) -> str:
    if _blank(sprint_raw):
        return "legacy"
    first = sprint_raw[0] if sprint_raw else []
    if _cell(first, 0) == SPRINT_CURRENT_LABEL:
        return "new"
    if [str(c).strip() for c in first] == LEGACY_DETAIL_HEADERS or _cell(first, 0) == LEGACY_SUMMARY_FIRST:
        return "legacy"
    return "unknown"


def current_sprint(sprint_raw: list, fallback: int) -> int:
    if page_kind(sprint_raw) == "new" and sprint_raw and len(sprint_raw[0]) > 1:
        return sprint_number(sprint_raw[0][1]) or fallback
    return fallback


def _parse_new(raw: list):
    """(keep, {sprint: [ep ids]}) from a new-format page, rows 4 and below."""
    keep, eps, n = {}, {}, None
    for row in raw[_DATA:]:
        a = str(row[_A]).strip() if row else ""
        m = _SPRINT_ROW.match(a)
        if m:
            n = int(m.group(1))
            eps[n] = []
            keep[(n, "")] = {"cancelled": _cell(row, _E) == SPRINT_CANCELLED, "note": _cell(row, _G)}
        elif n is not None and a:
            keep[(n, a)] = {"cancelled": False, "note": _cell(row, _G)}
            eps[n].append(a)
    return keep, eps


def read_keep(sprint_raw: list) -> dict:
    kind = page_kind(sprint_raw)
    if kind == "new":
        return _parse_new(sprint_raw)[0]
    keep = {}
    if kind == "legacy" and _cell(sprint_raw[0] if sprint_raw else [], 0) == LEGACY_SUMMARY_FIRST:
        for row in sprint_raw[1:]:
            n = sprint_number(_cell(row, _A))
            if n is not None:
                keep[(n, "")] = {"cancelled": _cell(row, _E) == SPRINT_CANCELLED, "note": _cell(row, _G)}
    return keep


def _carry_keep(keep: dict, structure: list):
    """(keep for the new rows, dropped sprints). A note of an EP that left its sprint moves to the sprint's note."""
    present = {(n, ep) for n, eps in structure for ep, _ in eps}
    sprints = {n for n, _ in structure}
    out = {k: dict(v) for k, v in keep.items() if k[0] in sprints and (k[1] == "" or k in present)}
    for (n, ep), v in keep.items():
        if n in sprints and ep and (n, ep) not in present and v["note"]:
            row = out.setdefault((n, ""), {"cancelled": False, "note": ""})
            joined = _EP_NOTE.format(ep=ep, note=v["note"])
            row["note"] = f'{row["note"]}{_NOTE_JOIN}{joined}' if row["note"] else joined
    return out, sorted({n for n, _ in keep} - sprints)


def _text_notes(rows: list) -> list:
    """Serialize display titles and notes after comparison; USER_ENTERED hides the quote prefix."""
    out = []
    for row in rows:
        row = list(row)
        row[_D] = literal_sheet_text(row[_D])
        if isinstance(row[_G], str) and row[_G]:
            row[_G] = "'" + row[_G]
        out.append(row)
    return out


def _differs(old_rows: list, desired: list) -> bool:
    if len(old_rows) != len(desired):
        return True
    for old, new in zip(old_rows, desired):
        if (_cell(old, _A) != str(new[_A]).strip() or _cell(old, _D) != str(new[_D]).strip()
                or _cell(old, _G) != str(new[_G]).strip()
                or (_cell(old, _E) == SPRINT_CANCELLED) != (new[_E] == SPRINT_CANCELLED)):
            return True
    return False


def _formula_mismatches(formulas: list, desired: list) -> int:
    count = 0
    for i, new in enumerate(desired):
        typed = formulas[_DATA + i] if _DATA + i < len(formulas) else []
        for j, value in enumerate(new):
            if isinstance(value, str) and value.startswith("="):
                if _cell(typed, j).replace(" ", "") != value.replace(" ", ""):
                    count += 1
    return count


def _line_diff(old_eps: dict, structure: list, dropped: list) -> list:
    lines = []
    for n, eps in structure:
        ids = [ep for ep, _ in eps]
        if n not in old_eps:
            lines.append(SYNC_LINE_NEW_SPRINT.format(n=n))
            continue
        lines += [SYNC_LINE_ADD.format(n=n, ep=ep) for ep in ids if ep not in old_eps[n]]
        lines += [SYNC_LINE_REMOVE.format(n=n, ep=ep) for ep in old_eps[n] if ep not in ids]
    return lines + [SYNC_LINE_DROP_SPRINT.format(n=n) for n in dropped]


def plan_sync(task_values: list, sprint_raw: list, dashboard_raw: list, fallback_current: int,
              formulas: list = None) -> SyncPlan:
    kind = page_kind(sprint_raw)
    if kind == "unknown":
        raise ProjectError("sprint_format_unknown")
    tasks = rows_to_dicts(task_values)
    structure = sprint_structure(tasks)
    current = current_sprint(sprint_raw, fallback_current)
    old_keep = read_keep(sprint_raw)
    keep, dropped = _carry_keep(old_keep, structure)
    rows = sprint_rows(structure, get_headers(task_values, TASK_SHEET), keep) if structure else []

    lines, dashboard = [], False
    if kind == "legacy":
        changed = True
        if not _blank(sprint_raw):
            lines.append(SYNC_LINE_LEGACY)
        lines += [SYNC_LINE_DROP_SPRINT.format(n=n) for n in dropped
                  if old_keep[(n, "")]["note"] or old_keep[(n, "")]["cancelled"]]
    else:
        old_eps = _parse_new(sprint_raw)[1]
        changed = _differs(sprint_raw[_DATA:], rows)
        b1_bad = sprint_number(sprint_raw[0][1] if len(sprint_raw[0]) > 1 else "") is None
        if b1_bad:
            changed = True  # B1 blank or not a Sprint number: write the fallback
        if changed:
            lines = _line_diff(old_eps, structure, dropped)
            if b1_bad:
                lines.append(SYNC_LINE_B1_RESET.format(n=current))
            if not lines:
                lines.append(SYNC_LINE_REFRESH)
        elif formulas is not None:
            fixed = _formula_mismatches(formulas, rows)
            if fixed:
                changed = True
                lines.append(SYNC_LINE_FORMULAS.format(count=fixed))
    rolled = copy.deepcopy(task_values)
    if task_values:
        apply_epic_rollup(rolled[0], rolled[1:])
    epic_updates = diff_payload(TASK_SHEET, rolled[0], task_values, rolled) if task_values else []
    epic_lines = [SYNC_LINE_EPIC.format(count=len(epic_updates))] if epic_updates else []
    if not changed:
        return SyncPlan(bool(epic_updates), epic_lines, epic_updates, structure, current, len(sprint_raw), False, False,
                        sprint_changed=False)

    page = page_values(current, _text_notes(rows))
    page += [[""] * SPRINT_COLUMNS for _ in range(len(sprint_raw) - len(page))]
    updates = [{"sheet": SPRINT_SHEET, "range": f"{quote_sheet(SPRINT_SHEET)}!A1", "values": page}]
    updates += epic_updates
    lines += epic_lines
    if kind == "legacy":
        if len(dashboard_raw) > EPIC_DATA_ROW - 1 and _cell(dashboard_raw[EPIC_DATA_ROW - 1], 0) == EPIC_TYPE:
            updates += dashboard_sprint_updates()
            dashboard = True
            lines.append(SYNC_LINE_DASHBOARD)
        else:
            lines.append(SYNC_LINE_DASHBOARD_SKIPPED)
    return SyncPlan(True, lines, updates, structure, current, len(sprint_raw), dashboard, kind == "legacy")


def format_requests(plan: SyncPlan, sheet_id: int, old_rule_count: int, col_count: int = 0) -> list:
    if not plan.sprint_changed:
        return []
    reqs = []
    if plan.legacy:  # the old page's formatting on rows 1-3 is not reset by the new layout's requests
        reqs = [make_clear_format_request(sheet_id, 0, _DATA, SPRINT_COLUMNS),
                make_clear_validation_request(sheet_id, 0, _E)]
    return reqs + sprint_format_requests(sheet_id, plan.structure, plan.old_rows, [n for n, _ in plan.structure],
                                         old_rule_count, col_count)


def _sprint_tasks(values: list, n: int) -> list:
    h = TASK_FIELD_HEADERS
    return [t for t in rows_to_dicts(values)
            if t.get(h["type"], "") != EPIC_TYPE and sprint_number(t.get(h["sprint"], "")) == n]


def sprint_completed(before_values: list, after_values: list, current: int) -> Optional[int]:
    """`current` when its tasks were not all Done before and are all Done (at least one) after."""
    def all_done(values):
        tasks = _sprint_tasks(values, current)
        return bool(tasks) and all(t.get(TASK_FIELD_HEADERS["status"], "") == STATUS_DONE for t in tasks)
    return current if not all_done(before_values) and all_done(after_values) else None


def next_sprint(task_values: list, current: int, sprint_raw: list = None) -> Optional[int]:
    """The lowest unfinished, not Cancelled Sprint numbered above `current`; else the lowest earlier one; None when there is none."""
    cancelled = {n for (n, ep), v in read_keep(sprint_raw or []).items() if not ep and v["cancelled"]}
    open_sprints = [n for n, _ in sprint_structure(rows_to_dicts(task_values))
                    if n not in cancelled and any(t.get(TASK_FIELD_HEADERS["status"], "") != STATUS_DONE
                                                  for t in _sprint_tasks(task_values, n))]
    later = [n for n in open_sprints if n > current]
    return min(later) if later else (min(open_sprints) if open_sprints else None)


NO_COMPLETION = {"sprint_completed": None, "next_sprint": None}


def completion_fields(before_values: list, after_values: list, current: int, sprint_raw: list = None) -> dict:
    """The two result keys every write reports: the Sprint just completed and, only then, the next one."""
    done = sprint_completed(before_values, after_values, current)
    return {"sprint_completed": done, "next_sprint": next_sprint(after_values, current, sprint_raw) if done else None}


def sync_sheets(plan: SyncPlan) -> list:
    """The sheets a changed plan writes, for the write Step; [] when nothing changed."""
    if not plan.changed:
        return []
    epic = [TASK_SHEET] if any(u.get("sheet") == TASK_SHEET for u in plan.updates) else []
    sprint = [SPRINT_SHEET] + ([DASHBOARD_SHEET] if plan.dashboard else []) if plan.sprint_changed else []
    return sprint + epic


def sync_format(client, plan: SyncPlan) -> list:
    """The plan's format requests, read against the live Sprint sheet; [] when nothing changed."""
    if not plan.sprint_changed:
        return []
    return format_requests(plan, client.sheet_ids()[SPRINT_SHEET], client.conditional_rule_count(SPRINT_SHEET),
                           client.column_count(SPRINT_SHEET))


# --- CLI --------------------------------------------------------------------------------

def _read_all(client, cfg: dict) -> tuple:
    """(plan, the rows read)."""
    data = client.batch_read([TASK_SHEET, SPRINT_SHEET, DASHBOARD_SHEET, GANTT_SHEET])
    require_task_headers(data[TASK_SHEET])
    formulas = client.read_formulas(SPRINT_SHEET)
    fallback = sprint_number(cfg.get("current_sprint")) or 1
    return plan_sync(data[TASK_SHEET], data[SPRINT_SHEET], data[DASHBOARD_SHEET], fallback, formulas), data


def apply(client, cfg: dict, plan: SyncPlan, data: dict = None) -> dict:
    """Write the plan; `data` (the rows the plan was made from) lets a changed task list also bring the Gantt chart in step."""
    if not plan.changed:
        return {"written": [], "not_written": [], "error": None, "changed": False, "lines": []}
    sheets = sync_sheets(plan)
    requests = sync_format(client, plan)
    steps = [
        Step([], lambda: clear_cache(cfg["project_code"])),  # first, so a later failure leaves no stale cache
        Step(sheets, lambda: client.multi_sheet_write(plan.updates)),
        Step([], lambda: client.batch_format(requests), error="format_failed"),
    ]
    if data:
        rolled = copy.deepcopy(data[TASK_SHEET])
        apply_epic_rollup(rolled[0], rolled[1:])
        steps += gantt_steps(client, cfg, rolled, data[GANTT_SHEET])
    return {**run_steps(steps), "changed": True, "lines": plan.lines}


def _set_current(client, args: tuple):
    """No number: print the Sprint in B1 (one read). With a number: switch to it."""
    n = sprint_number(args[0]) if args else None
    if args and n is None:
        raise ProjectError("bad_input")
    raw = client.batch_read([SPRINT_SHEET])[SPRINT_SHEET]
    if page_kind(raw) != "new":
        raise ProjectError("sprint_needs_sync")
    if not args:
        b1 = sprint_number(raw[0][1]) if len(raw[0]) > 1 else None
        if b1 is None:
            raise ProjectError("sprint_b1_invalid")
        print(json.dumps({"ok": True, "current": b1}))
        return None
    result = run_steps([Step([SPRINT_SHEET], lambda: client.multi_sheet_write(
        [{"range": f"{quote_sheet(SPRINT_SHEET)}!B1", "values": [[n]]}]))])
    return {**result, "current": n}


def run(cfg: dict, action: str = "", *args):
    if action not in ("preview", "apply", "current-sprint"):
        raise ProjectError("bad_input")
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    if action == "current-sprint":
        return _set_current(client, args)
    plan, data = _read_all(client, cfg)
    if action == "apply":
        return apply(client, cfg, plan, data)
    print(json.dumps({"changed": plan.changed, "lines": plan.lines}, ensure_ascii=False))
    return None
