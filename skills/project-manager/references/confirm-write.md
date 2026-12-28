# Confirm before writing to the Sheet

Every command that writes to the Google Sheet uses this one screen: `init`, `plan`, `update`, `eod`, `members apply`, `tag-client apply`, `gantt-refresh`, `sync apply`, `current-sprint` and the plan adjustment ([adjust](adjust.md)).

## The screen

Show it in Traditional Chinese, in this shape:

```
📋 要寫入 Google Sheets，請確認：

【📋 任務列表】
- TK-7 建立使用者登入頁面與第三方 OAuth 串接：截止 12/10 → 12/24、負責人 Tom → Amy
【🏃 Sprint 計畫】
- TK-8 從 Sprint 2 移到 Sprint 3
（📊 總覽、👥 成員 & 貢獻度、📈 甘特圖 由公式自動更新，不另外寫入）

確認寫入？(y / 修改)
```

- **Step 1｜list only what changes**
  - Name each sheet that changes, then what changes in it, one line per change.
  - Show each task's name exactly as the Title in 📋 任務列表, character for character. Never shorten or reword it.
  - Leave out sheets that do not change.
  - Name the formula-driven sheets in one line, as in the example. Use that line only when those sheets exist and the write could change what they show.
  - 📈 甘特圖 follows 📋 任務列表 by formula. List 【📈 甘特圖】 as a changed sheet only when the command's `preview` has a 📈 甘特圖 key (the chart is redrawn because its rows or weeks change) or the flow says the command always redraws it; then drop it from the formula line.
- **Step 1b｜Sprint page rewrites**
  - When a write touches 🏃 Sprint 計畫 (`plan` on a Sheet that already has tasks, or the plan adjustment), keep the preview's Sprint lines under 【🏃 Sprint 計畫】 and add 「🏃 Sprint 計畫 若還是舊格式，會整張轉成新格式（備註與 Cancelled 保留）」.
- **Step 2｜wait**
  - `y` → run the command.
  - Anything else → change the proposal and show the screen again. Never write on silence or on a partial yes.
- **Step 3｜write once**
  - Run the command one time. Never repeat it to "make sure". (A `plan` refused with `bad_ids` is the one exception; see [When the write fails](#when-the-write-fails).)

## When the write fails

- **Step 1｜stop at the first error**
  - Never retry on your own. Never undo what was already written.
  - Exception: `plan` error `bad_ids` writes nothing; fix the IDs and resend as [plan](plan.md) Step 6 says.
- **Step 2｜report in this shape**
  - `init`, `plan`, `update`, `eod`, `members apply`, `gantt-refresh`, `sync apply`, `current-sprint` and `adjust apply` print `{"ok", "written", "not_written", "error", "message"}`. Show `message` as it is, then the two lists.
  - `format_failed` means the values were written but colours or column widths were not; say so.
  - A failure that prints only `{"ok": false, "error", "message"}` stopped before writing anything: show `message`.

```
已寫入：📋 任務列表
未寫入：📈 甘特圖
```

- **Step 3｜give one line to recover**
  - Only the Gantt chart failed → 「說『重畫甘特圖』即可補回」. That phrase runs `pm.py gantt-refresh --start {project root}`, which rebuilds the whole chart from 📋 任務列表 (show the confirmation screen first: 📈 甘特圖 is redrawn).
  - Anything else → ask whether to try again after the user has checked the sheets.
