"""Values shared by every project-manager module: sheet names, statuses, cache and messages."""

# Worksheet names in the project Google Sheet.
DASHBOARD_SHEET = "📊 總覽 Dashboard"
SPRINT_SHEET = "🏃 Sprint 計畫"
TASK_SHEET = "📋 任務列表"
GANTT_SHEET = "📈 甘特圖"
WORK_LOG_SHEET = "📝 工作日誌"
SUBTASK_SHEET = "🔧 子任務清單"
MEMBER_SHEET = "👥 成員 & 貢獻度"

# Header lookups in formulas search A:<this column> of a sheet.
TASK_LOOKUP_LAST_COL = "AZ"

# Task statuses, in dropdown order.
STATUS_TODO = "Todo"
STATUS_IN_PROGRESS = "In Progress"
STATUS_REVIEW = "Review"
STATUS_DONE = "Done"
STATUS_BLOCKED = "Blocked"
TASK_STATUSES = [STATUS_TODO, STATUS_IN_PROGRESS, STATUS_REVIEW, STATUS_DONE, STATUS_BLOCKED]
SUBTASK_STATUSES = [STATUS_TODO, STATUS_IN_PROGRESS, STATUS_BLOCKED, STATUS_DONE]

# Column headers shared by several modules.
WORK_LOG_HEADERS = ["日期", "成員", "Epic ID", "Task ID", "進度說明", "工時", "交代事項", "Delay 說明"]
SUBTASK_HEADERS = ["Subtask ID", "Task ID", "Epic ID", "子任務名稱", "負責人", "狀態", "開始日期", "截止日期", "完成"]
# Some sheets name a column in English, older ones in Chinese; the first one present wins.
STATUS_HEADERS = ("Status", "狀態")
# Headers every command needs in 📋 任務列表; "Status" may also be written as its alias in STATUS_HEADERS.
TASK_REQUIRED_HEADERS = (
    "ID", "Parent ID", "Type", "Title", "Assignee", "Status", "Story Points", "Sprint", "Start Date", "Due Date",
)
DUE_HEADERS = ("Due Date", "截止日期")
GANTT_LIVE_HEADER = "EP 完成率"  # column H of a formula-driven chart; the old "EP %" marks a legacy chart
GANTT_FIXED_HEADERS = [
    "EP ID", "EP Title", "ID", "Title", "Assignee", "Type", "Status", GANTT_LIVE_HEADER, "Planned End", "Actual End",
]
GANTT_PROTECT_NOTE = "甘特圖由 📋 任務列表 的公式自動計算；請改任務列表，不要直接改這裡"
# Redesigned 🏃 Sprint 計畫: a dashboard-style overview (current-sprint label, header on row 3, one row per Sprint).
SPRINT_CURRENT_LABEL = "當前 Sprint"
SPRINT_HEADER_ROW = 3  # 1-based
SPRINT_HEADERS = ["Sprint", "開始", "結束", "目標／EP", "狀態", "完成率", "備註"]
SPRINT_COLUMNS = len(SPRINT_HEADERS)
SPRINT_COLUMN_WIDTHS = {"Sprint": 90, "開始": 100, "結束": 100, "目標／EP": 280, "狀態": 110, "完成率": 80, "備註": 220}
SPRINT_PLANNING = "Planning"
SPRINT_ACTIVE = "▶ Active"
SPRINT_COMPLETED = "Completed"
SPRINT_CANCELLED = "Cancelled"
SPRINT_STATUSES = [SPRINT_PLANNING, SPRINT_ACTIVE, SPRINT_COMPLETED, SPRINT_CANCELLED]
SPRINT_ROW_LABEL = "Sprint {n}"
SPRINT_EP_INDENT = "  "
SPRINT_GOAL_SEPARATOR = "、"
# The previous Sprint sheet layouts, recognised so they can be migrated.
LEGACY_DETAIL_HEADERS = ["ID", "名稱", "負責人", "開始", "截止", "狀態", "點數"]
LEGACY_SUMMARY_FIRST = "Sprint #"
SPRINT_PERCENT_FORMAT = "0%"
PERCENT_FORMAT = "0%"
PERCENT_ONE_DECIMAL_FORMAT = "0.0%"
EXPECTED_PCT_NOTE = "手動填寫：這位成員預計負擔的工作比例，用來和「實際貢獻%」比較"
SPRINT_HEADER_TEXT = {"red": 1.0, "green": 1.0, "blue": 1.0}
SPRINT_HEADER_BG = {"red": 0.18, "green": 0.49, "blue": 0.20}
SPRINT_ROW_BG = {"red": 0.91, "green": 0.96, "blue": 0.91}
SPRINT_ACTIVE_BG = {"red": 0.84, "green": 0.92, "blue": 0.99}
SPRINT_STATUS_COLORS = {
    SPRINT_PLANNING: {"red": 0.93, "green": 0.93, "blue": 0.93},
    SPRINT_ACTIVE: SPRINT_ACTIVE_BG,
    SPRINT_COMPLETED: {"red": 0.78, "green": 0.90, "blue": 0.79},
    SPRINT_CANCELLED: {"red": 0.96, "green": 0.80, "blue": 0.80},
}
# Task-list column widths by header (px); a header wider than this grows its column (see pm_format_tasks).
TASK_COLUMN_WIDTHS = {
    "ID": 70, "Parent ID": 70, "Type": 60, "Title": 260, "Assignee": 100, "甲方": 95, "Status": 90,
    "Story Points": 112, "Sprint": 60, "Start Date": 95, "Due Date": 95, "Notes": 180,
    "Blocked By": 100, "Actual End Date": 120,
}
# Weekday number (Monday=0) -> name shown for a weekend day in the work calendar.
WEEKEND_NAMES = {5: "週六", 6: "週日"}
HEADER_CHAR_PX_ASCII = 8
HEADER_CHAR_PX_WIDE = 14
HEADER_PADDING_PX = 16
# Date columns by header, per sheet; init formats them as yyyy-mm-dd.
DATE_HEADERS = {
    TASK_SHEET: ("Start Date", "Due Date", "Actual End Date"),
    WORK_LOG_SHEET: ("日期",),
    SUBTASK_SHEET: ("開始日期", "截止日期"),
}
DATE_NUMBER_FORMAT = "yyyy-mm-dd"

# Task fields as named in change lists and plan JSON -> 📋 任務列表 header.
TASK_FIELD_HEADERS = {
    "id": "ID",
    "parent_id": "Parent ID",
    "type": "Type",
    "title": "Title",
    "assignee": "Assignee",
    "甲方": "甲方",
    "status": "Status",
    "story_points": "Story Points",
    "sprint": "Sprint",
    "start_date": "Start Date",
    "due_date": "Due Date",
    "notes": "Notes",
    "blocked_by": "Blocked By",
    "actual_end_date": "Actual End Date",
}
EPIC_TYPE = "Epic"
DEFAULT_TASK_TYPE = "Task"
EPIC_ID_PREFIX = "EP-"   # an Epic's ID is EP-<number>
TASK_ID_PREFIX = "TK-"   # every other planned item's ID is TK-<number>

CACHE_TTL_MINUTES = 30
DEFAULT_STORY_POINT_SCALE = [1, 2, 3, 5, 8]

# Google Sheets API pacing: seconds between calls, and retries on HTTP 429.
API_MIN_INTERVAL = 1.0
API_MAX_RETRIES = 4
API_BACKOFF_BASE = 2.0

# Plan adjustment (pm_adjust): fields an "update" may change, their zh-TW labels on the
# confirmation screen, and which fields make the Sprint plan or the Gantt chart change.
ADJUST_UPDATE_FIELDS = (
    "title", "assignee", "start_date", "due_date", "sprint", "status", "story_points", "blocked_by",
)
ADJUST_FIELD_LABELS = {
    "title": "名稱",
    "assignee": "負責人",
    "start_date": "開始",
    "due_date": "截止",
    "sprint": "Sprint",
    "status": "狀態",
    "story_points": "點數",
    "blocked_by": "前置任務",
}
ADJUST_GANTT_FIELDS = ("title", "assignee", "start_date", "due_date", "status")
ADJUST_EMPTY_VALUE = "（空）"
ADJUST_LINE_ADD = "{id} 新增：{title}"
ADJUST_LINE_DELETE = "{id} 刪除整列（{title}），工作日誌裡的紀錄保留"
ADJUST_LINE_SPRINT_MOVE = "{id} 從 Sprint {old} 移到 Sprint {new}"
ADJUST_LINE_SPRINT_ADD = "{id} 加入 Sprint {new}"
ADJUST_LINE_SPRINT_REMOVE = "{id} 從 Sprint {old} 移除"
ADJUST_WARN_SUBTASKS = "⚠ {id} 的子任務 {ids} 仍留在 🔧 子任務清單，不會一併刪除"
ADJUST_WARN_BLOCKED = "⚠ {ids} 的前置任務（Blocked By）仍指向 {id}，不會自動修改"
ADJUST_WARN_SEPARATOR = "、"
SYNC_LINE_LEGACY = "🏃 Sprint 計畫 是舊格式，會整張轉成新格式"
PREVIOUS_DAY_LABEL = "上一個工作日（{md}）"
STANDUP_NO_SPRINT_TASKS = "Sprint {n} 沒有任務"
STANDUP_SYNC_LINE = "⚠ 🏃 Sprint 計畫 跟任務列表不一致：{detail}。要同步嗎？（說「同步」）"
SYNC_LINE_ADD = "Sprint {n} 加入 {ep}"
SYNC_LINE_REMOVE = "Sprint {n} 移除 {ep}"
SYNC_LINE_NEW_SPRINT = "新增 Sprint {n}"
SYNC_LINE_DROP_SPRINT = "移除 Sprint {n}（已沒有任務）"
SYNC_LINE_FORMULAS = "修回 {count} 格被手動蓋掉的公式"
SYNC_LINE_DASHBOARD = "📊 總覽 Dashboard 的當前 Sprint 改讀 🏃 Sprint 計畫 B1"
SYNC_LINE_DASHBOARD_SKIPPED = "總覽頁版本不同，當前 Sprint 不會自動跟著變"
SYNC_LINE_REFRESH = "對齊 🏃 Sprint 計畫 的其他欄位（標題、備註或 B1）"
SYNC_LINE_EPIC = "對齊 {count} 格 Epic 列（狀態、點數、日期）"
SYNC_LINE_B1_RESET = "B1 不是有效的 Sprint 編號，改回 Sprint {n}"
ADJUST_LINE_GANTT = "{ids} 的時間條重畫（整張甘特圖依任務列表重建）"

# A secrets value containing any of these (case-insensitive) is still the template text.
PLACEHOLDER_PATTERNS = ("YOUR_", "yourname", "example.com", "CHANGEME", "placeholder")

# Fixed zh-TW messages for ProjectError; none may hold a path, URL or key.
PROJECT_MESSAGES = {
    "bad_headers": "📋 任務列表 的表頭被改動或缺少欄位（{missing}），沒有讀取也沒有寫入；請把表頭改回原樣再試",
    "missing_shared": "找不到 pm-agent 的共用程式，請安裝完整的 pm-agent plugin",
    "members_not_set": "還沒設定成員，請先完成成員設定",
    "me_not_set": "還沒設定「我是誰」，請先完成成員設定",
    "no_me": "還沒設定「我是誰」，無法只列出你的任務，請先完成成員設定",
    "not_set_up": "這個資料夾還沒有專案設定，請先完成專案設定",
    "no_secrets": "找不到試算表連線設定，請先填好專案的連線檔",
    "cannot_open": (
        "無法自動打開連線檔。請另開一個終端機視窗執行下面這行（不要在 AI 對話框用 ! 執行），"
        "它會顯示連線檔的位置；不要把結果貼到對話裡：\n"
        "{python} \"{script}\" secret-file --print --start \"{start}\""
    ),
    "placeholder_secrets": "連線檔還是範本內容，請填入真正的試算表網址和金鑰檔位置",
    "key_in_cloud": "金鑰檔不能放在雲端同步資料夾，請移到本機資料夾",
    "sheet_error": "無法連線到試算表，請確認網址、金鑰檔與分享權限",
    "bad_input": "輸入的資料格式不對，沒有執行",
    "bad_ids": "編號有問題，沒有寫入任何資料：{problems}",
    "run_failed": "執行失敗，請先確認試算表目前內容再重試",
    "file_error": "讀寫本機檔案失敗",
    "missing_dependency": "缺少必要套件，請先安裝 requirements.txt",
    "bad_line": "成員清單有一行沒有姓名，請用「姓名 - 角色」格式，沒有更動",
    "bad_country": "找不到這個國家或地區的假日資料，請改填國家代碼（例如 TW、JP、US）或只排除週末",
    "duplicate": "成員清單有重複的姓名，沒有更動",
    "me_not_member": "「我是誰」必須是成員清單裡的一位，沒有更動",
    "rename_not_supported": "不能一次同時新增與移除成員（等同改名，任務會對不上人），請分兩次處理，沒有更動",
    "name_overlap": "成員姓名不能包含另一位成員的姓名（例如 Jo 與 John），沒有更動",
    "unknown_id": "有任務編號在任務列表找不到，沒有寫入任何資料",
    "id_exists": "要新增的任務編號已經在任務列表裡，沒有寫入任何資料",
    "not_member": "負責人不在成員清單裡，沒有寫入任何資料",
    "bad_date": "日期格式不對（要是 YYYY-MM-DD），沒有寫入任何資料",
    "due_before_start": "有任務的截止日早於開始日，沒有寫入任何資料",
    "epic_has_tasks": "要刪除的 Epic 底下還有沒刪除的任務，沒有寫入任何資料",
    "bad_field": "變更清單有不支援的欄位或值，沒有寫入任何資料",
    "sprint_format_unknown": "🏃 Sprint 計畫 的格式無法辨識，沒有改動這張表",
    "sprint_b1_invalid": "🏃 Sprint 計畫 的 B1 不是有效的 Sprint 編號，請先說「同步」修正",
    "sprint_needs_sync": "🏃 Sprint 計畫 還是舊格式，請先說「同步」轉成新格式",
    "format_failed": "資料已寫入，但格式（顏色、欄寬）沒有套用完成",
    "delete_failed": "資料已寫入，但要刪除的任務列沒有刪除，甘特圖也沒有重畫，請再執行一次調整",
    "bad_hours": "工時必須是 0 以上的數字，沒有寫入任何資料",
    "no_tasks": "任務列表沒有資料",
    "no_client_column": "任務列表找不到「甲方」欄",
    "no_client_tasks": "沒有任務標記為甲方任務，請先標記甲方任務",
    "bad_subtask_headers": "🔧 子任務清單 沒有表頭或表頭被改動，沒有讀取也沒有寫入；請把表頭改回原樣再試",
    "preview_stale": "子任務清單在預覽後有變動（或還沒預覽），沒有寫入任何資料；請重新預覽再確認",
}

CLIENT_NOTE_EARLY = "提前完成"
