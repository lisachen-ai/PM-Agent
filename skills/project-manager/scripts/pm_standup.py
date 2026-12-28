"""
Daily standup report generator.
Usage: python3 pm.py standup [--start FOLDER] [--user "Name"]
Output: Markdown printed to stdout. The Sprint is the one in 🏃 Sprint 計畫 B1; when that page has drifted
from 📋 任務列表 a sync line follows the report. Never writes.
"""
from datetime import date

from pm_constants import (
    DASHBOARD_SHEET, GANTT_SHEET, PROJECT_MESSAGES, SPRINT_SHEET, STANDUP_SYNC_LINE, STATUS_DONE, STATUS_IN_PROGRESS,
    STATUS_TODO, TASK_SHEET, WORK_LOG_SHEET, PREVIOUS_DAY_LABEL, STANDUP_NO_SPRINT_TASKS, EPIC_TYPE,
)
from pm_config import ProjectError, read_cache, write_cache
from pm_sync import current_sprint, plan_sync
from sheets_api import SheetsClient
from sheet_schema import business_days_overdue, rows_to_dicts, require_task_headers, safe_date


def detect_blockers(tasks: list, user: str) -> list:
    """Find tasks blocked by the current user's incomplete tasks."""
    user_task_ids = {t["ID"] for t in tasks
                     if t.get("Assignee") == user and t.get("Status") != STATUS_DONE}
    messages = []
    for t in tasks:
        blocked_by = t.get("Blocked By", "").strip()
        if blocked_by and blocked_by in user_task_ids and t.get("Assignee") != user:
            messages.append(
                f"{t['ID']} ({t.get('Title','')}) — {t.get('Assignee','?')} 等待你的 {blocked_by}"
            )
    return messages


def _progress_bar(pct: float, width: int = 12) -> str:
    filled = round(width * pct / 100)
    return "█" * filled + "░" * (width - filled)


def previous_log_entries(work_log: list, today: str) -> tuple:
    """(latest log date before today, all its entries); ("", []) when no earlier log exists."""
    today_date = safe_date(today)
    dated = [(safe_date(e.get("日期")), e) for e in work_log]
    earlier = [(d, e) for d, e in dated if d is not None and today_date is not None and d < today_date]
    if not earlier:
        return "", []
    latest = max(d for d, _ in earlier)
    return str(latest), [e for d, e in earlier if d == latest]


def mentions_user(text: str, user: str) -> bool:
    if not text or not user:
        return False
    token = f"@{user}"
    start = 0
    while True:
        idx = text.find(token, start)
        if idx == -1:
            return False
        end = idx + len(token)
        if end == len(text) or not (text[end].isalnum() or text[end] == "_"):
            return True
        start = end


def get_latest_work_log_entries(work_log: list, limit: int = 3) -> list:
    dated = [e for e in work_log if e.get("日期")]
    if not dated:
        return []
    latest_date = max(e.get("日期", "") for e in dated)
    latest_entries = [e for e in dated if e.get("日期") == latest_date]
    return latest_entries[-limit:]


def find_gantt_mismatches(tasks: list, gantt_rows: list) -> list:
    gantt_by_id = {g.get("ID"): g for g in gantt_rows if g.get("ID")}
    messages = []
    for t in tasks:
        task_id = t.get("ID")
        if not task_id or task_id not in gantt_by_id:
            continue
        g = gantt_by_id[task_id]
        task_status = t.get("Status", "")
        task_actual = t.get("Actual End Date", "")
        gantt_status = g.get("Status", "")
        gantt_actual = g.get("Actual End", "")
        if task_status != gantt_status or task_actual != gantt_actual:
            messages.append(
                f"{task_id}：任務列表 Status={task_status} / Actual End Date={task_actual}；"
                f"甘特圖 Status={gantt_status} / Actual End={gantt_actual}"
            )
    return messages


def format_standup_report_v2(tasks: list, work_log: list, user: str,
                               project_name: str, sprint: int, today_str: str,
                               gantt: list = None) -> str:
    from datetime import date as date_cls
    today = date_cls.fromisoformat(today_str)
    prev_day, yesterday_entries = previous_log_entries(work_log, today_str)
    prev_label = PREVIOUS_DAY_LABEL.format(md=prev_day[5:].replace("-", "/")) if prev_day else ""

    sprint_tasks = [t for t in tasks if t.get("Sprint") == str(sprint) and t.get("Type") != EPIC_TYPE]

    # Group members
    members = {}
    for t in sprint_tasks:
        a = t.get("Assignee", "")
        if a:
            members.setdefault(a, {"in_progress": [], "done_today": [], "todo": []})
            if t.get("Status") == STATUS_IN_PROGRESS:
                members[a]["in_progress"].append(t)
            elif t.get("Status") == STATUS_DONE:
                members[a]["done_today"].append(t)
            elif t.get("Status") == STATUS_TODO:
                members[a]["todo"].append(t)

    # Delays
    delays = []
    for t in sprint_tasks:
        if t.get("Status") not in (STATUS_DONE,) and t.get("Due Date"):
            overdue = business_days_overdue(t.get("Due Date", ""), today)
            if overdue > 0:
                delays.append((t["ID"], t.get("Assignee", "?"), overdue))

    # Yesterday entries by member
    yesterday_by_member = {}
    for e in yesterday_entries:
        m = e.get("成員", "")
        if m:
            yesterday_by_member.setdefault(m, []).append(e)

    # Handovers: find @mentions that target current user
    handovers_for_me = []
    for e in yesterday_entries:
        ht = e.get("交代事項", "")
        if ht and mentions_user(ht, user):
            handovers_for_me.append(f"{e.get('成員','?')}: {ht}")

    lines = [f"📋 今日站立報告 — {today_str}  {project_name} Sprint {sprint}", ""]

    # Per-member section
    for member, info in members.items():
        lines.append(f"━━ {member} ━━")
        if info["in_progress"]:
            for t in info["in_progress"]:
                parent = t.get("Parent ID") or t.get("Epic ID", "")
                lines.append(f"  進行中：{t['ID']} {t.get('Title','')}（{parent}）")
        if info["done_today"]:
            for t in info["done_today"]:
                actual = t.get("Actual End Date", "")
                lines.append(f"  ✅ 昨日完成：{t['ID']}（Actual End: {actual}）")
        blocked = [t for t in info["in_progress"] if t.get("Blocked By")]
        for t in blocked:
            lines.append(f"  ⛔ 阻塞：{t.get('Blocked By','')} 尚未完成")
        # Yesterday plan
        y_entries = yesterday_by_member.get(member, [])
        for e in y_entries:
            progress = e.get("進度說明", "")
            handover = e.get("交代事項", "")
            if progress:
                lines.append(f"  {prev_label}說：{progress[:60]}")
            if handover:
                lines.append(f"  → 交接：{handover}")
        lines.append("")

    # Delay section
    if delays:
        lines.append("⚠️ Delay 警示")
        for task_id, assignee, days in delays:
            lines.append(f"  {task_id}（{assignee}）：已逾期 {days} 個工作日")
            lines.append(f"  → 請 {assignee} 今天填寫 delay 原因")
        lines.append("")

    # Handovers
    if handovers_for_me:
        lines.append(f"📩 交接給你（{user}）")
        for h in handovers_for_me:
            lines.append(f"  {h}")
        lines.append("")

    latest_entries = get_latest_work_log_entries(work_log, limit=3)
    yesterday_handover_keys = {
        (e.get("日期", ""), e.get("成員", ""), e.get("交代事項", ""))
        for e in yesterday_entries
        if mentions_user(e.get("交代事項", ""), user)
    }
    recent_for_me = [
        e for e in latest_entries
        if mentions_user(e.get("交代事項", ""), user)
        and (e.get("日期", ""), e.get("成員", ""), e.get("交代事項", "")) not in yesterday_handover_keys
    ]
    if recent_for_me:
        lines.append("📝 近期工作日誌交辦（最新日期近 3 筆）")
        for e in recent_for_me:
            handover = e.get("交代事項", "")
            lines.append(f"  {e.get('日期')} {e.get('成員')}: {handover[:100]}")
        lines.append("")

    mismatches = find_gantt_mismatches(sprint_tasks, gantt or [])
    if mismatches:
        lines.append("⚠️ 任務列表 / 甘特圖不一致")
        for m in mismatches[:5]:
            lines.append(f"  {m}")
        lines.append("")

    # Overall progress
    done_count = len([t for t in sprint_tasks if t.get("Status") == STATUS_DONE])
    total_count = len(sprint_tasks)
    pct = round(done_count / total_count * 100) if total_count else 0
    if not sprint_tasks:
        lines.append(STANDUP_NO_SPRINT_TASKS.format(n=sprint))
        return "\n".join(lines)
    lines.append(f"📊 Sprint {sprint} 進度：{_progress_bar(pct)} {pct}% （{done_count}/{total_count} tasks）")

    return "\n".join(lines)


def _default_user(cfg: dict) -> str:
    """`me`, else the first member; a project with neither is not set up."""
    if cfg["me"]:
        return cfg["me"]
    if cfg["members"]:
        return cfg["members"][0]["name"]
    raise ProjectError("not_set_up")


def run(cfg: dict, user: str = None):
    project = cfg["project_name"]
    user = user or _default_user(cfg)
    today_str = str(date.today())

    print("⏳ 從 Google Sheets 讀取資料...")
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    data = client.batch_read([TASK_SHEET, GANTT_SHEET, WORK_LOG_SHEET, SPRINT_SHEET, DASHBOARD_SHEET])
    tasks_raw = data.get(TASK_SHEET, [])
    require_task_headers(tasks_raw)
    gantt_raw = data.get(GANTT_SHEET, [])
    work_log_raw = data.get(WORK_LOG_SHEET, [])
    sprint = current_sprint(data[SPRINT_SHEET], cfg["current_sprint"])
    cache_data = read_cache(cfg["project_code"], ignore_ttl=True) or {}
    cache_data.update({"tasks": tasks_raw, "gantt": gantt_raw, "current_sprint": sprint})
    write_cache(cfg["project_code"], cache_data)

    tasks = rows_to_dicts(tasks_raw)
    gantt = rows_to_dicts(gantt_raw)
    work_log = rows_to_dicts(work_log_raw)
    report = format_standup_report_v2(tasks, work_log, user=user,
                                       project_name=project, sprint=sprint,
                                       today_str=today_str, gantt=gantt)
    print(report)
    try:
        plan = plan_sync(tasks_raw, data[SPRINT_SHEET], data[DASHBOARD_SHEET], cfg["current_sprint"])
    except ProjectError:  # an unrecognised Sprint page: report it, the standup itself is unaffected
        print(PROJECT_MESSAGES["sprint_format_unknown"])
    else:
        if plan.changed:
            print(STANDUP_SYNC_LINE.format(detail="；".join(plan.lines)))

