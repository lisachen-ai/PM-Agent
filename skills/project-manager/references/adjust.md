# Adjust the plan

Change dates, owners or sprints, add tasks or delete tasks, many at once, then write them in one go.

- Examples: 「登入延兩週」, 「Tom 的任務改給 Amy」, 「加一個付款功能」, 「TK-9 不做了」.
- A single date, assignee or sprint change from [tracking](tracking.md) runs through the same command; this flow is for anything that touches more than one task.

## Flow

- **Step 1｜read the plan**
  - Run `pm.py tasks --json --with-epics --plan --start {project root}`.
  - Each task then carries `assignee`, `start_date`, `due`, `sprint`, `status`, `blocked_by` and `story_points`; read them by key name.
- **Step 2｜list every affected task**
  - Direct changes: the tasks the user named, matched by meaning (unsure → list the candidates and ask).
  - Pushed later: tasks whose `Blocked By` names a moved task, and tasks that follow it in date order inside the same Epic. Keep each one's length in days.
    - `work_calendar` saved (`{skill}/../../shared/pm_settings.py get --key work_calendar --start {project root}`) → run only the `pm.py calendar` command of [plan](plan.md) Step 3b with the saved answers (no new questions, no new save; `--from` the moved task's start, `--to` three months after the plan's latest due date), and keep pushed start and due dates off the excluded dates. A delay given in days (「延後 3 天」) then counts working days. Not saved → before proposing any date, ask the calendar questions of [plan](plan.md) Step 3 in one message and run Step 3b.
  - Reassignments, additions (new ID after the highest existing one of its kind) and deletions.
  - Give each item a 理由 in Traditional Chinese.
  - A dependency you cannot read from `Blocked By` or the dates → mark it 「不確定」 and ask before going on.
  - Only names from the saved members may be owners. Never suggest roles or new members.
- **Step 3｜write the change file**
  - Save a UTF-8 JSON list in `.pm-agent/adjust-changes.json`, one item per change:
    - `{"op": "update", "id": "TK-7", "fields": {"due_date": "2026-12-24", "assignee": "Amy"}}`
      - `fields` may hold `title`, `assignee`, `start_date`, `due_date`, `sprint` (a number), `status`, `story_points`, `blocked_by`.
    - `{"op": "add", "task": {"id": "TK-12", "parent_id": "EP-2", "type": "Task", "title": "...", "assignee": "...", "story_points": 3, "sprint": 2, "start_date": "YYYY-MM-DD", "due_date": "YYYY-MM-DD"}}`
    - `{"op": "delete", "id": "TK-9"}`
  - Dates are `YYYY-MM-DD`. Deleting an Epic needs every task under it deleted in the same file.
- **Step 4｜preview**
  - Run `pm.py adjust preview --changes-file .pm-agent/adjust-changes.json --start {project root}`.
  - It prints `{"errors": [{"index", "error"}], "preview": {sheet: [lines]}}`.
  - `errors` holds one item with `error` `sprint_format_unknown` (`index` -1) → show its message and stop; the 🏃 Sprint 計畫 format is not recognised, nothing was written.
  - Any other `errors` not empty → fix the item at `index` (the position in the list, from 0) and preview again. Never show the confirmation screen while errors remain.
- **Step 5｜confirm**
  - Show the [confirmation screen](confirm-write.md) built from `preview`: one 【sheet】 heading per key, its lines under it.
  - Add these lines to the screen when they apply:
    - A delete → 「刪除會移除整列；📝 工作日誌裡這個任務的紀錄會保留」.
    - A delete also leaves things behind, and the preview adds a ⚠ line under 【📋 任務列表】 for each: the task's subtasks stay in 🔧 子任務清單 (no cascade delete), and other tasks' `Blocked By` still names it. Keep these ⚠ lines on the screen. If the user wants them cleaned up, add `update` changes (`blocked_by`) for the blocked tasks; subtasks are edited in the Sheet by hand.
    - 📋 任務列表 is always listed; only the changed cells are written.
    - 📈 甘特圖 is listed only when `preview` has its key (the chart is redrawn).
    - 🏃 Sprint 計畫 is listed only when a change adds or deletes a task or changes a sprint or title. Keep its lines (which sprint a task moves to, then what the sync rewrites: Sprints added or removed, a removed Sprint's note, an old-format conversion).
  - Anything other than `y` → go back to Step 2 with the user's correction.
- **Step 6｜write**
  - Run `pm.py adjust apply --changes-file .pm-agent/adjust-changes.json --start {project root}` once.
  - It re-reads the Sheet and checks the list again. Someone changed the Sheet since the preview → it stops with an error and writes nothing; read the plan again (Step 1).
  - Order: 📋 任務列表 (and 🏃 Sprint 計畫 when listed) in one call, then the formatting, then a redraw of 📈 甘特圖 only when its rows or weeks change.
  - Error `sprint_format_unknown` → show `message`; nothing was written.
  - A status set to `Done` here also fills the actual end date with today, as `update` does.
- **Step 7｜report**
  - Success prints `{"ok": true, "written", "not_written", "error": null, "changed": N, "sync_lines", "sprint_completed", "next_sprint"}` → say 「改了 N 項，寫入：」 followed by the `written` sheets. `sync_lines` not empty → list them under 🏃 Sprint 計畫.
  - `sprint_completed` set → follow [Sprint finished](tracking.md#sprint-finished).
  - Failure → report `written` and `not_written` as in [confirm-write](confirm-write.md). Only 📈 甘特圖 not written → 「說『重畫甘特圖』即可補回」, which runs `pm.py gantt-refresh --start {project root}`.
