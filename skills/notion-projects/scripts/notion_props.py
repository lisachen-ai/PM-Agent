"""Encode/decode Notion page properties for the 個人指揮中心 databases.

The status mapping here mirrors references/status-map.md; keep both in sync.
"""

import re
from datetime import date

STATUS_TO_NOTION = {"todo": "待辦", "doing": "進行中", "blocked": "阻塞", "done": "完成"}
NOTION_TO_STATUS = {v: k for k, v in STATUS_TO_NOTION.items()}
PRIORITY_TO_NOTION = {"high": "高", "mid": "中", "low": "低"}
NOTION_TO_PRIORITY = {v: k for k, v in PRIORITY_TO_NOTION.items()}
SUMMARY = "構想摘要"
SCOPE = "範圍摘要"

_DUE_RE = re.compile(r"\s*@(?:(\d{4})-(\d{1,2})-(\d{1,2})|(\d{1,2})/(\d{1,2}))\s*$")


def norm_id(page_id):
    """Notion accepts IDs with or without dashes; compare them dashless and lowercase."""
    return (page_id or "").replace("-", "").lower()


def _text(value):
    return [{"type": "text", "text": {"content": value}}]


def _relation(page_id):
    return {"relation": [{"id": page_id}]}


def task_props(*, name=None, project_page_id=None, parent_page_id=None, status=None, due=None,
               source=None, pm_task_id=None, done_date=None, note=None, priority=None, clear_due=False,
               order=None):
    p = {}
    if name is not None:
        p["任務名稱"] = {"title": _text(name)}
    if project_page_id is not None:
        p["所屬專案"] = _relation(project_page_id)
    if parent_page_id is not None:
        p["上層項目"] = _relation(parent_page_id)
    if status is not None:
        p["狀態"] = {"select": {"name": STATUS_TO_NOTION[status]}}
    if due is not None:
        p["截止日"] = {"date": {"start": due}}
    elif clear_due:
        p["截止日"] = {"date": None}
    if priority is not None:
        p["優先級"] = {"select": {"name": PRIORITY_TO_NOTION[priority]}}
    if source is not None:
        p["來源"] = {"select": {"name": source}}
    if pm_task_id is not None:
        p["PM 任務 ID"] = {"rich_text": _text(pm_task_id)}
    if done_date is not None:
        p["完成日"] = {"date": {"start": done_date}}
    if note is not None:
        p["備註"] = {"rich_text": _text(note)}
    if order is not None:
        p["順序"] = {"number": order}
    return p


def project_props(*, name=None, code=None, domain=None, project_status=None, latest=None, due=None,
                  clear_due=False, summary=None, scope=None):
    p = {}
    if summary is not None:
        p[SUMMARY] = {"rich_text": _text(summary)}
    if scope is not None:
        p[SCOPE] = {"rich_text": _text(scope)}
    if name is not None:
        p["專案名稱"] = {"title": _text(name)}
    if code is not None:
        p["專案代號"] = {"rich_text": _text(code)}
    if domain is not None:
        p["領域"] = {"select": {"name": domain}}
    if project_status is not None:
        p["專案狀態"] = {"select": {"name": project_status}}
    if latest is not None:
        p["最新進度"] = {"rich_text": _text(latest)}
    if due is not None:
        p["截止日"] = {"date": {"start": due}}
    elif clear_due:
        p["截止日"] = {"date": None}
    return p


def _plain(prop):
    if not prop:
        return ""
    items = prop.get(prop.get("type"), []) or []
    return "".join(i.get("plain_text", "") for i in items)


def _select(prop):
    sel = (prop or {}).get("select")
    return sel.get("name") if sel else None


def _date(prop):
    d = (prop or {}).get("date")
    return d.get("start")[:10] if d and d.get("start") else None


def _ids(prop):
    return [norm_id(r["id"]) for r in (prop or {}).get("relation", [])]


def _number(prop):
    if not prop:
        return None
    if prop.get("type") == "number":
        return prop.get("number")
    inner = prop.get(prop.get("type")) or {}
    return inner.get("number")


def read_task(page):
    props = page.get("properties", {})
    return {
        "page_id": norm_id(page.get("id")),
        "name": _plain(props.get("任務名稱")),
        "status": NOTION_TO_STATUS.get(_select(props.get("狀態"))),
        "due": _date(props.get("截止日")),
        "project_ids": _ids(props.get("所屬專案")),
        "parent_ids": _ids(props.get("上層項目")),
        "pm_task_id": _plain(props.get("PM 任務 ID")) or None,
        "priority": NOTION_TO_PRIORITY.get(_select(props.get("優先級"))),
        "order": _number(props.get("順序")),
        "created": page.get("created_time"),
        "in_trash": bool(page.get("in_trash")),
    }


def read_project(page):
    props = page.get("properties", {})
    progress = _number(props.get("進度"))
    tasks = _number(props.get("任務數"))
    blocked = _number(props.get("阻塞中"))
    return {
        "page_id": page.get("id"),
        "name": _plain(props.get("專案名稱")),
        "code": _plain(props.get("專案代號")),
        "domain": _select(props.get("領域")),
        "project_status": _select(props.get("專案狀態")),
        "progress": float(progress) if progress is not None else None,
        "tasks": int(tasks) if tasks is not None else None,
        "blocked": int(blocked) if blocked is not None else None,
        "latest": _plain(props.get("最新進度")),
        "icon": (page.get("icon") or {}).get("emoji") if (page.get("icon") or {}).get("type") == "emoji" else None,
    }


def parse_due(name, workday):
    m = _DUE_RE.search(name)
    if not m:
        return name, None
    try:
        if m.group(1):
            due = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        else:
            month, day = int(m.group(4)), int(m.group(5))
            due = date(workday.year, month, day)
            if due < workday:
                due = date(workday.year + 1, month, day)
    except ValueError:
        return name, None
    return name[: m.start()].rstrip(), due.isoformat()


def normalize_due(value, workday):
    """Any reasonable due text (ISO, YYYY-M-D, YYYY/MM/DD, MM/DD) -> ISO date string, or None when unparseable."""
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) > 10 and text[10] in "T ":  # ISO datetime: keep the date part
        text = text[:10]
    wd = workday if isinstance(workday, date) else date.fromisoformat(workday)
    return parse_due(f"x @{text.replace('/', '-') if text.count('/') == 2 else text}", wd)[1]
