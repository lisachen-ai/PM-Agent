# Track the project

Daily view, task updates, overdue and blocked work, and the team's 工作量.

- Before you explain any number (completion %, Blocked count, Sprint progress, hours), check its source with a command (`pm.py tasks --json --with-epics --plan`, `standup`, `current-sprint`). Give only causes that output shows. Nothing found → say you are not sure. Never guess a cause.

## Standup report

- **Step 1｜run it**
  - `pm.py standup --user "{me}" --start {project root}`. `{me}` is the saved `me` (`{skill}/../../shared/pm_settings.py get --key me --start {project root}`). Leaving out `--user` gives the same result.
  - Read the Sheet only. Never read journals, notes or memory to add to it.
- **Step 2｜show it**
  - The report lists every member's in-progress and done tasks, blocked tasks, the log lines of the last working day with entries, handovers that mention the user, and delay warnings.
  - The command always prints every member's section; narrowing is done by you.
  - Default → show only the section of `me`, the handovers addressed to them and the delay warnings, then one line saying the rest of the team is available.
  - The user says 「看全隊」 → show the full output.
- **Step 3｜follow up**
  - The output ends with a line starting 「⚠ 🏃 Sprint 計畫 跟任務列表不一致」 → show it and offer to sync; 「同步」 → [Sync the Sprint plan](#sync-the-sprint-plan).
  - Delays → ask for the reason, for example 「TK-11 delay 原因：等待外部 API」. Record it through [daily-log](daily-log.md) (`delay_reason`).
  - Handovers → say how many there are and remind the user to deal with them.
  - Otherwise → ask 「有任務完成了嗎？」.

## Update a task

- **Step 1｜match**
  - Match the user's words to a task ID by meaning. Unsure → list the candidates and ask.
- **Step 2｜confirm**
  - Status or note only → show the [confirmation screen](confirm-write.md): the status or note that changes in 📋 任務列表.
  - A new due date, start date, assignee or sprint for one task → first run `pm.py adjust preview` as in [adjust](adjust.md) Steps 3–4 with one `update` item, and build the screen from its `preview`. Several tasks, additions or deletions → follow [adjust](adjust.md) instead.
- **Step 3｜write**
  - `pm.py update '[{"id": "TK-3", "status": "Done", "notes": "..."}]' --start {project root}`.
  - `status` is one of `Todo`, `In Progress`, `Review`, `Done`, `Blocked`. Done also fills the actual end date.
  - Finished early → keep the planned start and due dates; only the actual end date is recorded. The client schedule then shows 「提前完成」 by itself.
  - `due`, `start` (`YYYY-MM-DD`), `assignee` and `sprint` may be given too. For a task in 📋 任務列表 they go through the plan adjustment, which writes only the changed cells, updates 🏃 Sprint 計畫 when a sprint changes (an old-format 🏃 Sprint 計畫 is left untouched; use 「同步」 to convert it), and redraws 📈 甘特圖 only when its rows or weeks change. The command reads the Sheet fresh and checks the whole request before writing; a refused date or owner writes nothing, not even the status.
  - Several tasks → one call with several items.
- **Step 4｜report**
  - The command prints `{"ok", "written", "not_written", "error", "skipped", "sprint_completed", "next_sprint"}`. `skipped` lists IDs found in no sheet; name them.
  - `written` lists 📈 甘特圖 → say the chart was redrawn; otherwise it followed by formula.
  - `sprint_completed` set → [Sprint finished](#sprint-finished).
  - Failure → report as in [confirm-write](confirm-write.md).

## Sprint finished

`update`, `eod` and `adjust apply` print `sprint_completed: N` once, when that write finished every task of the current sprint N.

- `next_sprint` is a number M → ask 「Sprint N 已完成，要把 Sprint M 設為進行中嗎？」. This question is the confirmation screen for `current-sprint`. Never switch on your own.
  - `y` → run `pm.py current-sprint M --start {project root}`. It writes only cell B1 of 🏃 Sprint 計畫; 📊 總覽 Dashboard follows by formula.
  - Anything else → leave it. Do not ask again later in the conversation.
- `next_sprint` is null → say 「所有 Sprint 都完成了」.

## Sync the Sprint plan

🏃 Sprint 計畫 is built from 📋 任務列表. Status and completion follow by formula; which sprints and EPs it lists is rewritten by a sync. Use this when the user says 「同步」 or after the standup's ⚠ line.

- **Step 1｜preview**
  - Run `pm.py sync preview --start {project root}`. It prints `{"changed", "lines"}`.
  - `changed` false → say the Sprint plan already matches the task list. Stop.
- **Step 2｜confirm**
  - Show the [confirmation screen](confirm-write.md) with `lines` under 【🏃 Sprint 計畫】 (and 【📊 總覽 Dashboard】 for a line that names it).
- **Step 3｜write**
  - After `y`, run `pm.py sync apply --start {project root}`. Report as in [confirm-write](confirm-write.md).
- Error `sprint_format_unknown` → show `message`; the sheet was not changed.
- The user asks which sprint is current → run `pm.py current-sprint --start {project root}` (no number; it only reads B1) and answer with its `current`. Never answer from the conversation or from memory.
- The user wants another current sprint → `pm.py current-sprint N --start {project root}` after a yes; error `sprint_needs_sync` → run this sync first.

## Machine-readable task list

- `pm.py tasks --json --start {project root}` prints `[{"task_id", "epic_id", "title", "status", "due"}]`.
- Objects also carry `actual_end_date`, and other keys may appear; read by key name.
- Add `--with-epics` for `{"project_name", "epics", "tasks", "subtasks"}`.
- Add `--mine` to keep only the tasks whose assignee equals the saved `me` (exact match after trimming). Each task then also carries `assignee`.
  - Without `--with-epics` the output is `{"me", "me_found", "tasks": [...]}`. With it, the same dict gets `"me"` and `"me_found"` keys and keeps only the epics, tasks and subtasks of my tasks. Subtasks are kept by their parent task, so a subtask assigned to me under someone else's task is not listed.
  - `me_found: false` → no task is assigned to `me` (a typo or a renamed member). Say so; never report 「今天沒有任務」.
  - `me` not set → the command stops with error `no_me`; send the user to member setup.
- Add `--plan` to give each task also `assignee`, `start_date`, `sprint`, `blocked_by` and `story_points`; [adjust](adjust.md) uses it.
- A fresh local cache answers `tasks` with no Sheets call and without the connection file.
- It only reads. Other skills use it to compare their own records with the Sheet.

## Team 工作量

- No command prints it. The hours come from the 📝 工作日誌 sheet, and 📊 總覽 Dashboard and 👥 成員 & 貢獻度 sum them by formula.
- The user asks → say where to look (those two sheets) and what the log holds. Never print the Sheet link.
- Hours are recorded through [daily-log](daily-log.md).
