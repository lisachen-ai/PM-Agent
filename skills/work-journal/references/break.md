# Break and return

Record the times. On leaving, also save progress so the work can resume from the right place, unless it was just saved, and bring today's todo list up to date.

- **Step 1｜Get the time**
  - Run `{skill}/scripts/workday.py status`.
  - Use the time part of `now`.
  - `project_root` is null → say no workday records were found here, and stop.

- **Step 2｜Record it**
  - Leaving: run `workday.py break --at HH:MM`. On success, go to Step 3.
  - Back: run `workday.py return --at HH:MM`. Reply 「歡迎回來，中離 {minutes} 分鐘」 and stop.

- **Step 3｜Save progress before leaving**
  - `minutes_since_progress_save` is 5 or less → ask once: 「{last_progress_save} 剛存過進度，要再存一次嗎？」
    - Yes → save as below.
    - No → skip saving.
  - Otherwise → save without asking, unless no work happened in this conversation since the day started or since the last save. Then skip saving.
  - To save: hand the current state to progress-tracker as [handoffs](handoffs.md) describes under `progress-tracker: saving progress at a break`. progress-tracker updates the todo list itself after saving; do not call the todo skill again.
  - progress-tracker folder is missing → skip saving.

- **Step 4｜Update the todo list when nothing was saved**
  - No save finished (skipped for any reason above, or progress-tracker stopped on an error) and `{skill}/../work-journal-todo/` exists → run it with `caller = break` and keep the line it returns.
  - Saved → skip this step; progress-tracker already ran it.
  - The todo folder is missing → skip silently.

- **Step 5｜Reply**
  - 「已記錄中離 HH:MM」, then one line 「進度已存」 when saved, then the todo line when one came back (from progress-tracker or Step 4).

- **If the script returns an error**

  | `error` | What to do |
  |---|---|
  | `stale` | Say the earlier day was never closed and this break was not recorded. Ask the user to close that day first (say 「收工」), then say 「開工」. |
  | `not_started` | Say 「今天還沒開工，請先說「開工」」. |
  | `ended` | Say today is already closed. To keep working, say 「開工」. |
  | `no_open_break` | Say 「找不到還沒結束的中離紀錄」. |
  | `break_open` | Say the last break has not ended yet; ask whether they are back (say 「回來了」). |
  | anything else | Show its `message`. |
