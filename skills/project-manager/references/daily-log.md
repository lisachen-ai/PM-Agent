# Daily log and handovers

Record each task's progress, its own hours and notes for teammates in 📝 工作日誌.

- Closing the workday is owned by work-journal. It may call this flow with the entries already collected; then do not ask for them again.
- The user may also ask for this directly, for example 「記錄今天的進度」.

## Flow

- **Step 1｜collect one entry per task**
  - For each task the user worked on, get:
    - `task_id`, matched by meaning (unsure → ask)
    - `progress`, in the user's words
    - `work_hours`, that task's own hours. Ask 「這個任務今天做了幾小時？」 for each task. Never split the day's total yourself and never use the day's total for one task.
    - `task_done`, true or false
    - `handover`, a note for a teammate such as 「@Tom 請確認 schema」 (empty when none)
    - `delay_reason`, only when the task is past its due date
- **Step 2｜confirm**
  - Show the [confirmation screen](confirm-write.md): the rows added to 📝 工作日誌, and for each finished task the status and actual end date in 📋 任務列表.
  - Write 「同一天同一成員同一任務只留一筆，再送一次會取代舊的那一筆」 as one line on the screen when a row for that day and task may already exist.
- **Step 3｜write**
  - Save the entries as UTF-8 JSON in `.pm-agent/eod-entries.json`:

    `[{"date": "YYYY-MM-DD", "task_id": "TK-11", "progress": "...", "work_hours": 2.5, "task_done": false, "handover": "", "delay_reason": ""}]`

  - Run `pm.py eod --entries-file .pm-agent/eod-entries.json --start {project root}`.
  - `date` defaults to today and `member` to the saved `me`. Hours must be a number of 0 or more.
  - An unknown task ID refuses the whole file and writes nothing.
- **Step 4｜report**
  - The command prints `{"ok", "written", "not_written", "error", "entries", "hours", "warnings", "sprint_completed", "next_sprint"}`.
  - Show every line in `warnings` (overdue tasks).
  - `sprint_completed` set → follow [Sprint finished](tracking.md#sprint-finished).
  - Success → say how many entries (`entries`) and how many hours (`hours`) were recorded.
  - `written` lists 📈 甘特圖 → say the chart was redrawn (an old-format chart is converted on this write); otherwise it followed by formula.
  - Failure → report as in [confirm-write](confirm-write.md).
  - The same task marked finished in two entries is marked Done once.
