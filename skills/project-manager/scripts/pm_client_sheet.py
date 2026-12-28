"""
Generate client deliverable .xlsx from internal Google Sheets task data.
Usage: python3 pm.py client-sheet [--start FOLDER]
Output: {PROJECT_ROOT}/exports/client-schedule-YYYY-MM-DD.xlsx
"""
import sys
from datetime import date
from pathlib import Path

from pm_config import ProjectError
from pm_constants import CLIENT_NOTE_EARLY, EPIC_TYPE, TASK_SHEET
from sheets_api import SheetsClient
from sheet_schema import rows_to_dicts, require_task_headers, safe_date

HEADERS = ["編號", "任務說明", "預計開始", "預計交付", "實際完成",
           "附件一", "附件二", "附件三", "甲方說明", "調整說明"]


def filter_client_tasks(tasks: list) -> list:
    """Return non-Epic tasks where 甲方 == 'Y' (uppercase)."""
    return [
        t for t in tasks
        if t.get("Type", t.get("type", "")) != EPIC_TYPE
        and t.get("甲方", "").strip() == "Y"
    ]


def group_by_epic(client_tasks: list, all_tasks: list) -> list:
    """Group client tasks under their parent Epics, preserving Epic order."""
    epics = {
        t.get("ID", t.get("id", "")): t
        for t in all_tasks
        if t.get("Type", t.get("type", "")) == EPIC_TYPE
    }
    groups = {}
    for t in client_tasks:
        parent = t.get("Parent ID", t.get("parent_id", ""))
        if parent not in groups:
            groups[parent] = {"epic": epics.get(parent, {"ID": parent, "Title": parent}), "tasks": []}
        groups[parent]["tasks"].append(t)
    # Return in Epic insertion order from all_tasks
    ordered = []
    seen = set()
    for t in all_tasks:
        ep_id = t.get("ID", t.get("id", ""))
        if t.get("Type", t.get("type", "")) == EPIC_TYPE and ep_id in groups and ep_id not in seen:
            ordered.append(groups[ep_id])
            seen.add(ep_id)
    # Warn about tasks with unknown parent Epic
    all_client_parent_ids = {t.get("Parent ID", t.get("parent_id", "")) for t in client_tasks}
    missing_parents = all_client_parent_ids - seen
    for missing in missing_parents:
        print(f"⚠️  找不到 Epic '{missing}'，對應任務略過", file=sys.stderr)
    return ordered


def assign_numbering(groups: list) -> list:
    """Assign 1.1, 1.2... numbering. Returns flat list of {type, number, data}."""
    items = []
    for ep_idx, group in enumerate(groups, start=1):
        items.append({"type": "epic", "number": str(ep_idx), "data": group["epic"]})
        for tk_idx, task in enumerate(group["tasks"], start=1):
            items.append({"type": "task", "number": f"{ep_idx}.{tk_idx}", "data": task})
    return items


def _early_note(due, actual) -> str:
    """CLIENT_NOTE_EARLY when actual end < due; blank if either is missing or unparseable."""
    actual_day, due_day = safe_date(actual), safe_date(due)
    return CLIENT_NOTE_EARLY if actual_day and due_day and actual_day < due_day else ""


def build_xlsx(numbered_items: list, output_path: str):
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "客戶時程表"

    side = Side(style="thin")
    border = Border(left=side, right=side, top=side, bottom=side)

    def style_row(row, fill=None, bold=False, white=False):
        """One style helper for every written cell: thin border, Arial 12."""
        for col in range(1, len(HEADERS) + 1):
            c = ws.cell(row, col)
            c.border = border
            c.font = Font(name="Arial", size=12, bold=bold, color="FFFFFF" if white else None)
            if fill:
                c.fill = PatternFill("solid", fgColor=fill)
            if col == 2 and not bold:
                c.alignment = Alignment(wrap_text=True, vertical="top")

    for col, h in enumerate(HEADERS, start=1):
        ws.cell(1, col, h)
    style_row(1, fill="2F5496", bold=True, white=True)

    EPIC_COLORS = ["4472C4", "ED7D31", "A9D18E", "FF0000", "7030A0"]
    row = 2
    for item in numbered_items:
        if item["type"] == "epic":
            ep = item["data"]
            ep_color = EPIC_COLORS[(int(item["number"]) - 1) % len(EPIC_COLORS)]
            ws.cell(row, 1, f"{item['number']}. {ep.get('Title', ep.get('title',''))}")
            style_row(row, fill=ep_color, bold=True, white=True)
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=10)
        else:
            t = item["data"]
            start = t.get("Start Date", t.get("start_date", ""))
            due = t.get("Due Date", t.get("due_date", ""))
            actual = t.get("Actual End Date", t.get("actual_end_date", ""))
            ws.cell(row, 1, item["number"])
            ws.cell(row, 2, t.get("Title", t.get("title", "")))
            ws.cell(row, 3, start)
            ws.cell(row, 4, due)
            ws.cell(row, 5, actual)
            ws.cell(row, 10, _early_note(due, actual))
            style_row(row)
        row += 1

    widths = [8, 50, 12, 12, 12, 20, 20, 20, 20, 20]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w

    # This export contains data only. Keep every external string literal, including '=...'.
    for cells in ws.iter_rows():
        for cell in cells:
            if isinstance(cell.value, str):
                cell.data_type = "s"

    wb.save(output_path)


def run(cfg: dict, *args):
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    raw = client.batch_read([TASK_SHEET]).get(TASK_SHEET, [])
    require_task_headers(raw)
    if len(raw) < 2:
        raise ProjectError("no_tasks")
    if "甲方" not in raw[0]:
        raise ProjectError("no_client_column")

    tasks = rows_to_dicts(raw)
    client_tasks = filter_client_tasks(tasks)
    if not client_tasks:
        raise ProjectError("no_client_tasks")

    groups = group_by_epic(client_tasks, tasks)
    numbered = assign_numbering(groups)

    root = Path(cfg["project_root"])
    relative = Path("exports") / f"client-schedule-{date.today()}.xlsx"
    (root / relative).parent.mkdir(parents=True, exist_ok=True)
    build_xlsx(numbered, str(root / relative))
    print(f"✅ 客戶時程表已生成：{relative.as_posix()}")
