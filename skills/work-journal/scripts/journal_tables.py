"""Journal tables -> rows (format: references/journal-rules.md). Reads text only; never writes."""
import re
from typing import Any, Callable, Dict, List, Optional

WORK, NEXT, DOCS = "## 今日工作項目", "## 明日待辦", "## 依據文件"
PATH_MARK = "▸"
NO_DATE = "無"  # in 到期日: the user asked to remove the date
RENAME_MARK = "原名："  # in 備註: the user asked for a new name; the old one follows
_RENAMED = re.compile(rf"(?:^|[；;])\s*{RENAME_MARK}([^；;]+)")
_BLANK = ("", "—", "-")
_CHECKBOX = re.compile(r"[-*]\s*\[( |x|X)\]\s*(.+)")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


def _sections(text: str) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    current: List[str] = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("## "):
            current = out.setdefault(line, [])
        elif line:
            current.append(line)
    return out


def _table(lines: List[str]) -> List[Dict[str, str]]:
    """Table rows as {header: cell}; separator rows and empty rows are left out."""
    headers: Optional[List[str]] = None
    rows = []
    for line in lines:
        if not line.startswith("|"):
            continue
        body = line[1:-1] if line.endswith("|") and not line.endswith("\\|") else line[1:]
        cells = [c.strip().replace("\\|", "|") for c in _CELL_SPLIT.split(body)]
        if headers is None:
            headers = cells
        elif any(cells) and not all(set(c) <= set("-: ") for c in cells):
            rows.append(dict(zip(headers, cells)))
    return rows


def _real(cell: Optional[str]) -> Optional[str]:
    return None if (cell or "").strip() in _BLANK else cell.strip()


def _row(cells: Dict[str, str], iso: Callable[[str], Optional[str]]) -> Optional[Dict[str, Any]]:
    name = _real(cells.get("項目") or cells.get("工作項目"))
    if name is None:
        return None
    parent, note = _real(cells.get("母項目")), (cells.get("備註") or "").strip()
    due = _real(cells.get("到期日"))
    row = {"order": _real(cells.get("序")), "project": _real(cells.get("專案")),
           "project_code": _real(cells.get("專案代號")), "parent": parent, "name": name,
           "due": (iso(due) or due) if due else None, "note": note}
    if due == NO_DATE:
        row.update(due=None, clear_due=True)
    renamed = _RENAMED.search(note)
    if renamed:
        row["rename_from"] = renamed.group(1).strip()
        row["note"] = note = "；".join(x for x in (note[:renamed.start()], note[renamed.end():].lstrip("；;")) if x)
    if parent and PATH_MARK in parent:  # a path names the sub-item; the row's own 項目 is its detail
        row["parent"], row["name"] = (p.strip() for p in parent.split(PATH_MARK, 1))
        row["note"] = "；".join(x for x in (name, note) if x)
    return row


def parse(text: str, iso: Callable[[str], Optional[str]]) -> Dict[str, Any]:
    """{today, tomorrow, evidence, legacy}. `iso` turns a 到期日 cell into an ISO date (None when unreadable)."""
    sections = _sections(text)
    work, later = _table(sections.get(WORK, [])), _table(sections.get(NEXT, []))
    today, tomorrow = [], []
    for cells in work:
        row = _row(cells, iso)
        if row:
            today.append(dict(row, status=(cells.get("狀態") or "").strip()))
    for cells in later:
        row = _row(cells, iso)
        if row:
            rank = cells.get("優先") or ""
            tomorrow.append(dict(row, priority_rank=int(rank) if rank.isdigit() else None))
    boxes = [m for m in map(_CHECKBOX.match, sections.get(NEXT, [])) if m]
    for box in boxes:
        if box.group(1) == " ":
            tomorrow.append(dict(_row({"項目": box.group(2)}, iso), priority_rank=None))
    evidence = [{"parent": c.get("母項目", ""), "document": c.get("文件", ""), "path": c.get("路徑", "")}
                for c in _table(sections.get(DOCS, []))]
    legacy = bool(boxes) or any("母項目" not in cells for cells in work + later)
    return {"today": today, "tomorrow": tomorrow, "evidence": evidence, "legacy": legacy}
