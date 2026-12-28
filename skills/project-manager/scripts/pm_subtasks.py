"""
Add new subtasks to 🔧 子任務清單 after a read-only preview.
Usage: python3 pm.py subtasks preview|apply --items-file FILE [--start FOLDER]
  FILE = [{"request_id", "task_id", "epic_id", "title", "status", "due", "assignee"}]; status is one of
  SUBTASK_STATUSES (blank means Todo). The Epic comes from the parent task's row in 📋 任務列表.
preview: reads the two sheets once, writes nothing to the Sheet, prints
  {"items": [{request_id, subtask_id, task_id, title}], "completed": [...], "uncompleted": [...]}
  and saves a fingerprint of what it read. IDs are `{task_id}.{n}`, n = the largest suffix in use under
  that task + 1, so a deleted `.1` is never reused while `.2` exists.
apply: reads again and refuses (preview_stale) unless the rows and items match the last preview; saves
  each request's ID before one batched append, then clears the PM cache. Prints the write envelope
  {"written", "not_written", "error"} plus items/completed/uncompleted. A retry checks a saved ID's row
  (same parent and title) before reporting it completed; a row that does not match is "uncertain".
"""
import hashlib
import json
from pathlib import Path

import pm_settings
from pm_config import ProjectError, clear_cache, option_value
from pm_constants import EPIC_TYPE, STATUS_TODO, SUBTASK_SHEET, SUBTASK_STATUSES, TASK_SHEET
from pm_write import Step, run_steps
from sheets_api import SheetsClient
from sheet_schema import get_cell, get_headers, quote_sheet, require_task_headers, row_from_mapping

REQUIRED_SUBTASK_HEADERS = ("Subtask ID", "Task ID", "Epic ID", "子任務名稱", "狀態")
TEXT_KEYS = ("due", "assignee", "epic_id")


def _key(title: str) -> str:
    return " ".join(str(title).split()).casefold()


def _read_items(path: str) -> list:
    """The validated request list; ProjectError("bad_input") before any API call."""
    try:
        items = json.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError:
        raise ProjectError("bad_input") from None
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ProjectError("bad_input")
    seen = set()
    for i in items:
        rid, task_id, title = i.get("request_id"), i.get("task_id"), i.get("title")
        if not all(isinstance(v, str) and v.strip() for v in (rid, task_id, title)) or rid in seen:
            raise ProjectError("bad_input")
        if (i.get("status") or STATUS_TODO) not in SUBTASK_STATUSES:
            raise ProjectError("bad_input")
        if any(i.get(k) is not None and not isinstance(i.get(k), str) for k in TEXT_KEYS):
            raise ProjectError("bad_input")
        seen.add(rid)
    return items


def _store_path(code: str) -> Path:
    return pm_settings.global_dir() / "subtasks" / f"{code}.json"


def _load_store(code: str) -> dict:
    path = _store_path(code)
    if not path.exists():
        return {"preview": None, "requests": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {"preview": None, "requests": {}}
    return {"preview": data.get("preview"), "requests": data.get("requests") or {}}


def _save_store(code: str, store: dict) -> None:
    pm_settings.write_text_atomic(_store_path(code), json.dumps(store, ensure_ascii=False, indent=2), private=True)


def _fingerprint(raw: dict, items: list) -> str:
    text = json.dumps([raw[TASK_SHEET], raw[SUBTASK_SHEET], items], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read(cfg: dict) -> tuple:
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    raw = client.batch_read([TASK_SHEET, SUBTASK_SHEET])
    require_task_headers(raw[TASK_SHEET])
    subs = raw[SUBTASK_SHEET]
    if not subs or any(h not in subs[0] for h in REQUIRED_SUBTASK_HEADERS):
        raise ProjectError("bad_subtask_headers")
    return client, raw


def _parents(tasks_raw: list) -> dict:
    """{task_id: epic_id} of the non-Epic tasks."""
    headers = get_headers(tasks_raw, TASK_SHEET)
    out = {}
    for row in tasks_raw[1:]:
        task_id = get_cell(row, headers, "ID").strip()
        if task_id and get_cell(row, headers, "Type") != EPIC_TYPE and not task_id.startswith("EP-"):
            out[task_id] = get_cell(row, headers, "Parent ID").strip()
    return out


def _existing(subs_raw: list) -> dict:
    """{subtask_id: (task_id, title)} of the rows in 🔧 子任務清單."""
    headers = get_headers(subs_raw, SUBTASK_SHEET)
    out = {}
    for row in subs_raw[1:]:
        sub_id = get_cell(row, headers, "Subtask ID").strip()
        if sub_id:
            out[sub_id] = (get_cell(row, headers, "Task ID").strip(), get_cell(row, headers, "子任務名稱"))
    return out


def _plan(items: list, raw: dict, requests: dict) -> tuple:
    """(new rows to add, completed, uncompleted) for the requests against the rows as read."""
    parents, existing = _parents(raw[TASK_SHEET]), _existing(raw[SUBTASK_SHEET])
    used, titles = {}, {}
    for sub_id, (task_id, title) in existing.items():
        prefix, _, suffix = sub_id.rpartition(".")
        if prefix and suffix.isdigit():
            used[prefix] = max(used.get(prefix, 0), int(suffix))
        titles.setdefault((task_id, _key(title)), sub_id)
    new, completed, uncompleted = [], [], []
    for i in items:
        rid, task_id, title = i["request_id"], i["task_id"].strip(), i["title"].strip()
        saved = requests.get(rid)
        if saved and saved["subtask_id"] in existing:
            row = existing[saved["subtask_id"]]
            if row[0] == saved["task_id"] and _key(row[1]) == _key(saved["title"]):
                completed.append({"request_id": rid, "subtask_id": saved["subtask_id"]})
            else:
                uncompleted.append({"request_id": rid, "reason": "uncertain", "subtask_id": saved["subtask_id"]})
            continue
        if task_id not in parents:
            uncompleted.append({"request_id": rid, "reason": "unknown_parent"})
            continue
        if (task_id, _key(title)) in titles:
            uncompleted.append({"request_id": rid, "reason": "title_exists",
                                "subtask_id": titles[(task_id, _key(title))]})
            continue
        used[task_id] = used.get(task_id, 0) + 1
        sub_id = f"{task_id}.{used[task_id]}"
        titles[(task_id, _key(title))] = sub_id
        new.append({"request_id": rid, "subtask_id": sub_id, "task_id": task_id, "epic_id": parents[task_id],
                    "title": title, "status": i.get("status") or STATUS_TODO, "due": i.get("due") or "",
                    "assignee": i.get("assignee") or ""})
    return new, completed, uncompleted


def _item_view(new: list) -> list:
    return [{k: n[k] for k in ("request_id", "subtask_id", "task_id", "title")} for n in new]


def _rows(headers: list, new: list) -> list:
    return [row_from_mapping(headers, {"Subtask ID": n["subtask_id"], "Task ID": n["task_id"],
                                       "Epic ID": n["epic_id"], "子任務名稱": n["title"], "負責人": n["assignee"],
                                       "狀態": n["status"], "開始日期": "", "截止日期": n["due"], "完成": ""})
            for n in new]


def _preview(cfg: dict, items: list) -> None:
    out = {"items": [], "completed": [], "uncompleted": []}
    if items:
        _client, raw = _read(cfg)
        store = _load_store(cfg["project_code"])
        new, out["completed"], out["uncompleted"] = _plan(items, raw, store["requests"])
        out["items"] = _item_view(new)
        store["preview"] = _fingerprint(raw, items)
        _save_store(cfg["project_code"], store)
    print(json.dumps(out, ensure_ascii=False))


def _apply(cfg: dict, items: list) -> dict:
    code = cfg["project_code"]
    if not items:
        return {"written": [], "not_written": [], "error": None, "items": [], "completed": [], "uncompleted": []}
    client, raw = _read(cfg)
    store = _load_store(code)
    if store["preview"] != _fingerprint(raw, items):
        raise ProjectError("preview_stale")
    new, completed, uncompleted = _plan(items, raw, store["requests"])
    store["preview"] = None  # one apply per preview
    for n in new:  # saved before the append, so a lost response can be proven on retry
        store["requests"][n["request_id"]] = {k: n[k] for k in ("subtask_id", "task_id", "title")}
    _save_store(code, store)
    if not new:
        return {"written": [], "not_written": [], "error": None, "items": [], "completed": completed,
                "uncompleted": uncompleted}
    subs = raw[SUBTASK_SHEET]
    append = {"sheet": SUBTASK_SHEET, "range": f"{quote_sheet(SUBTASK_SHEET)}!A{len(subs) + 1}",
              "values": _rows(subs[0], new)}
    try:
        result = run_steps([Step([SUBTASK_SHEET], lambda: client.multi_sheet_write([append]))])
    finally:
        clear_cache(code)  # the Sheet may have changed even when the call failed
    if SUBTASK_SHEET in result["written"]:
        done = [{"request_id": n["request_id"], "subtask_id": n["subtask_id"]} for n in new]
        return {**result, "items": _item_view(new), "completed": completed + done, "uncompleted": uncompleted}
    unknown = [{"request_id": n["request_id"], "reason": "result_unknown", "subtask_id": n["subtask_id"]}
               for n in new]
    return {**result, "items": [], "completed": completed, "uncompleted": uncompleted + unknown}


def run(cfg: dict, action: str = "", *args: str):
    path = option_value(list(args), "--items-file")
    if action not in ("preview", "apply") or not path:
        raise ProjectError("bad_input")
    items = _read_items(path)
    if action == "preview":
        return _preview(cfg, items)
    return _apply(cfg, items)
