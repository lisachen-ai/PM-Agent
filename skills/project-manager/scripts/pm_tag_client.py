"""
Find client-side tasks in 任務列表 (blank 甲方 column, title suggests the client acts) and mark them Y.
Usage:
  python3 pm.py tag-client [--start FOLDER] list
    Prints the candidates as JSON: [{"task_id": "TK-3", "title": "..."}]
  python3 pm.py tag-client [--start FOLDER] apply --ids TK-3,TK-8
    Writes Y to the 甲方 column of those tasks and prints {"tagged": N}.
    An unknown task ID writes nothing.
"""
import json
import re

from pm_constants import EPIC_TYPE, TASK_SHEET
from pm_config import ProjectError, clear_cache, option_value
from sheets_api import SheetsClient
from sheet_schema import cell_range, get_cell, get_headers, require_task_headers

CLIENT_PATTERNS = [
    r"甲方", r"業主", r"客戶",
    r"提供.*資料", r"確認.*資料", r"審核",
    r"client.*provide", r"等待.*確認", r"需要.*提供",
    r"please.*confirm",
]


def detect_client_task(title: str) -> bool:
    """Return True if title semantically implies client action needed."""
    for pattern in CLIENT_PATTERNS:
        if re.search(pattern, title, re.IGNORECASE):
            return True
    return False


def find_jifang_col(headers: list) -> int:
    """Return 0-based index of 甲方 column, or -1 if not found."""
    try:
        return headers.index("甲方")
    except ValueError:
        return -1


def find_candidates(rows: list) -> list:
    """Return [{row_idx, task_id, title}] for blank-甲方 tasks matching patterns."""
    if not rows or len(rows) < 2:
        return []
    headers = rows[0]
    jifang_col = find_jifang_col(headers)
    if jifang_col == -1:
        return []
    id_col    = headers.index("ID")    if "ID"    in headers else -1
    title_col = headers.index("Title") if "Title" in headers else -1
    type_col  = headers.index("Type")  if "Type"  in headers else -1
    if id_col == -1 or title_col == -1:
        return []
    candidates = []
    for i, row in enumerate(rows[1:], start=1):
        if not row:
            continue
        max_needed = max(jifang_col, title_col, id_col)
        if len(row) <= max_needed:
            continue
        if type_col != -1 and len(row) > type_col and row[type_col] == EPIC_TYPE:
            continue
        jifang_val = row[jifang_col].strip() if jifang_col < len(row) else ""
        if jifang_val:
            continue
        title   = row[title_col] if title_col < len(row) else ""
        task_id = row[id_col]    if id_col   < len(row) else ""
        if detect_client_task(title):
            candidates.append({"row_idx": i, "task_id": task_id, "title": title})
    return candidates


def write_jifang_y(client, rows: list, confirmed: list):
    """Write Y to 甲方 column for confirmed tasks in Google Sheets."""
    if not confirmed or not rows:
        return
    headers = rows[0]
    jifang_col = find_jifang_col(headers)
    if jifang_col == -1:
        return
    payload = []
    for c in confirmed:
        sheet_row = c["row_idx"] + 1  # row_idx is 1-based offset in rows[1:]; +1 gives sheet row (header=row1)
        payload.append({
            "sheet": TASK_SHEET,
            "range": cell_range(TASK_SHEET, sheet_row, jifang_col + 1),
            "values": [["Y"]],
        })
    client.multi_sheet_write(payload)


def _task_rows(rows: list) -> dict:
    """{task_id: row_idx} for every non-Epic task; row_idx is the position in `rows`."""
    headers = get_headers(rows, TASK_SHEET)
    return {
        get_cell(row, headers, "ID"): i
        for i, row in enumerate(rows[1:], start=1)
        if get_cell(row, headers, "ID") and get_cell(row, headers, "Type") != EPIC_TYPE
    }


def _read_tasks(client) -> list:
    """The 任務列表 rows; ProjectError when empty or without a 甲方 column."""
    rows = client.batch_read([TASK_SHEET]).get(TASK_SHEET, [])
    require_task_headers(rows)
    if len(rows) < 2:
        raise ProjectError("no_tasks")
    if find_jifang_col(rows[0]) == -1:
        raise ProjectError("no_client_column")
    return rows


def run(cfg: dict, action: str = "list", *args):
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    rows = _read_tasks(client)
    if action == "list":
        candidates = [{"task_id": c["task_id"], "title": c["title"]} for c in find_candidates(rows)]
        print(json.dumps(candidates, ensure_ascii=False))
    elif action == "apply":
        raw_ids = (option_value(list(args), "--ids") or "").split(",")
        ids = list(dict.fromkeys(i.strip() for i in raw_ids if i.strip()))
        task_rows = _task_rows(rows)
        if not ids or any(i not in task_rows for i in ids):
            raise ProjectError("unknown_id")
        write_jifang_y(client, rows, [{"row_idx": task_rows[i], "task_id": i} for i in ids])
        clear_cache(cfg["project_code"])
        print(json.dumps({"tagged": len(ids)}))
    else:
        raise ProjectError("bad_input")
