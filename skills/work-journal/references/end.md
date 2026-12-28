# Close the workday

Build the day from files, confirm it once, save it, then mark the day closed.

Never read any AI's conversation logs. The day's items were written into the journal while work happened; the only way this conversation adds or changes journal rows is the todo skill at the start of Step 4.

Steps: 1 locate · 2 which day · 3 hours · 4 draft and confirm · 5 save progress · 6 write journal · 7 detail sheet · 8 Notion · 9 mark closed · 10 reply

- **Step 1｜Locate the project**
  - Run `{skill}/scripts/workday.py status`.
  - `project_root` is null → handle it as in [start](start.md) Step 1.
  - `error` in the output → show its `message` and stop.
  - `warnings` holds `state_corrupt` → say the workday state file is damaged and was left unchanged. Stop.
  - Resolve optional tools using [handoffs: Enabled integrations](handoffs.md#enabled-integrations); use those results for the confirmation screen and all sync steps.

- **Step 2｜Which day, and which kind of close**
  - `stale` is true → **late close**.
    - The day is `state.date`.
    - Ask once: 「{MM/DD} 大概幾點收工？還在工作可以說「用現在時間」，不知道可以說「未估」。」
    - 「用現在時間」 → the end time is the time part of `now`. Hours past midnight are counted correctly.
    - That day's journal is missing (`hours` returns `no_journal`) → ask once what time that day started, run `workday.py create-journal --date {day} --at HH:MM`, then continue.
    - If this conversation is that day's own conversation, suggest the time its last messages show.
  - `state.date` is today and `state.status` is `active` → **normal close**.
    - The day is today.
    - The end time is the time part of `now`.
  - `state.date` is today and `state.status` is `ended` → **update**.
    - Ask once: 「今天已經收工過，要更新今天的日誌嗎？」
    - No → stop. Write nothing.
    - Yes → use the current journal as the draft. Then ask once: 「收工後還有繼續工作嗎？」
      - Kept working → the end time is now.
      - Only fixing the content → keep the earlier end time (the time part of `state.ended_at`).
  - Anything else: no state, or no journal for today → **close without a start**.
    - Ask once what time the day started.
    - Run `workday.py start --at HH:MM`.
    - Continue as a normal close.

- **Step 3｜Work hours**
  - Run `workday.py hours --date {day} --end HH:MM`. When the user said 未估, run it with `--unknown` instead.
  - `closed_open_break` is true → say 「發現未結束的中離紀錄，以收工時間計算回歸」.
  - Keep `text` (for example `8h 0m`, or `未估`) and `hours`.
  - `error` → show its `message`. For `bad_break` or `no_start`, ask the user to fix that part of the journal (or give the start time), then run `hours` again. Never guess the hours.

- **Step 4｜Bring the list up to date, check it, confirm once**
  - **Todo first.** The todo folder is missing → skip silently. Otherwise:
    - Normal close or update → run `{skill}/../work-journal-todo/` with `caller = end` and keep its line.
    - Late close, and this conversation is that day's own conversation → run it with `caller = end` and `day` = that day, so the work done here reaches that day's journal.
    - Late close from any other conversation → skip it: this conversation's work belongs to today.
  - Never decide journal rows from this conversation here; only the todo skill does that.
  - Hub mode → run step 1 of [hub: Workday across projects](hub.md#workday-across-projects) now, and use its sources for the sheet read below and for Steps 6–9.
  - **Detail sheet read** (only when resolved activation is enabled and its tool is available): do the one sheet read of [handoffs](handoffs.md#project-manager-detail-sheet) now; hub mode → step 2 of the hub section, for each worked source.
  - **Read four sources**, and nothing else:
    1. the day's rows, from `{skill}/scripts/workday.py briefing --mode end --date {day}` (main source; add `--sheet-failed {codes}` for sheets that could not be read). Use it as [journal-rules: Items from briefing](journal-rules.md#items-from-briefing) says. The journal file itself is opened only in the last read below; its `evidence` comes from `briefing --rows --date {day}`, run once (hub mode already ran it). `error` → show its `message`, then read the day's journal file instead and leave names, numbers and priorities as written;
    2. rows of `{progress_dir}/index.md` dated `{day}`;
    3. the `{day}` block of `{progress_dir}/daily_log.md`;
    4. `git_log` from `workday.py status --git-since {day}`, as a hint only; never compare it commit by commit.
  - Hub mode → skip source 2 and the Safety net, and give no missing-index warning: the hub index keeps only each project's latest state, never the day's events.
  - **Safety net.** Every index row dated `{day}` must match a 今日工作項目 row by meaning, not wording. Keep the ones that match nothing.
  - **Evidence and file check.** Filter the evidence draft by [journal-rules: 依據文件](journal-rules.md#依據文件), then check that each remaining evidence path exists without opening it. Keep the progress index solely in sources 2 and Safety net above; report a missing index separately as a progress-source warning. Do not check the handoff; Step 5 writes it.
  - **Fill 「—」 cells.** Rows the todo skill left with 「—」 in 專案 or 專案代號: pre-fill real values following [journal-rules](journal-rules.md).
  - **Detail sheet** (only when resolved activation is enabled and its tool is available): follow [handoffs](handoffs.md), "Close: confirmation screen". Offer my task titles as 母項目 for 「—」 rows, and ask which side wins for each task whose journal status differs from the sheet, and for each entry of `sheet_dates`, with its schedule check.
  - **Build tomorrow's list.** 明日待辦 = the items of every project's `tomorrow` group, plus the ❓ items that go to 明天做 by the user's answer or by default. An item whose `in` holds `tomorrow` has its row already; a done or ⛔ item keeps none. Work on these rows, in this order:
    1. Write each new row from its item: 序, 專案 (`project`), 專案代號 (`project_code`), 母項目 (`parent`), 項目, 到期日 (`due`, left empty when null), 備註. The 今日工作項目 row stays as it is.
    2. **Split** a row that has no checkable result, or that holds two or more results that can be finished separately. A row that can be done as it is stays whole.
       - At most 5 sub-tasks from one row, each named by [What becomes a row](../../work-journal-todo/references/update-rules.md#what-becomes-a-row).
       - A sub-task → split into sub-tasks of the same 母項目. The original stays as the first one, renamed when its name no longer fits; the others are new.
       - A task (母項目 「—」, or 母項目 = 項目) → put the sub-tasks under it (母項目 = the task's name). The task keeps its name and due date; its own row leaves 明日待辦, and the first sub-task takes that row's 優先 and 備註.
       - The new parts get 明日待辦 rows only. A split shown for an ❓ item counts only when that item goes to 明天做.
       - List the parts together, right after the first one. Number new sub-tasks from the row's `max_sub_order` + 1, counting up.
    3. **Rename** only for a split, or when the user asked for another name. Change the name in both tables. When the item is already in Notion (`match: "listed"`), also remember the old one as `rename_from` for the Notion sync; a row that already holds `rename_from` was renamed during the day. A task is renamed only when the user asks; one the detail sheet owns, by [handoffs](handoffs.md), "Close: confirmation screen". With the detail sheet on, show 「（詳細表名稱不變）」 after the rename of a sub-task.
    4. **到期日**: never fill, change or clear one because the item is listed. Only the user's answer or request changes it; a cleared one is remembered as `clear_due: true`.
    5. **優先級**: only the 到期日 decides it: the item's `priority`. A row split here, or whose date changed here: by the table in [status-map](../../notion-projects/references/status-map.md#priority-map), counted from `priority_base`.
  - **Prepare the screen.** Work out everything listed under "One confirmation screen" first, including its lookups. Show nothing yet.
  - **Last read before the screen.** Other windows may have added rows since `briefing` ran. As the very last tool calls, after every lookup above and with no other call after them: read the day's journal file; hub mode → also get 交接未齊 as in step 5 of [hub: Workday across projects](hub.md#workday-across-projects). A row is new or changed compared with the `briefing` rows → run `briefing --mode end` again, update the draft, then do this last read again.
  - **One confirmation screen**: the briefing's `projects`, checked against that last read, with the changes worked out above. Use the close layout of [journal-rules: Items from briefing](journal-rules.md#items-from-briefing). Show it with the hours:
    - Unmatched index rows: 「這幾項進度總表有、日誌沒有，要補進今天的工作項目嗎？」 Accepted ones become rows following the todo skill's [update rules](../../work-journal-todo/references/update-rules.md#what-becomes-a-row).
    - Rows whose 備註 holds `待確認：…` (from any conversation), and items the todo skill just reported as 待確認: ask which row each one is, then remove the `待確認：…` text.
    - Two rows that describe the same work in different words (often from different conversations): 「這兩列看起來是同一件事，要合併嗎？」 On yes, keep the more advanced 狀態 (✅ > ⛔ > 🔄 > blank), the smaller 序 and the later 更新時間. Never merge without a yes.
    - Changes to names, numbers and rows, each on its own line under the row it changes. The user confirms them with the rest of the screen and may refuse any of them, a split included; never ask a separate question for them.
      - `rename` not null → 「對齊名稱：{journal name} → {listed name}」. This only corrects the journal; no `rename_from`.
      - `match: "new"` and the same work as an entry of `open_items`, worded differently → 「對齊名稱：{journal name} → {序} {listed name}」, and no 改號 line or 「（尚未建立）」. Both are on the screen → show them as one item, under the smaller ❓ number.
      - `renumber` not null → 「改號：{old} → {new}」.
      - A rename from **Build tomorrow's list** → 「改名：{old} → {new}」.
      - A split → 「拆分：{original} → {1}、{2}…」.
    - A status changed on this screen sets 更新時間 to the time part of `now`.
    - The paths of the filtered 依據文件 rows (relative to the project; full path for a document outside it). For each missing one: 「找不到檔案：{路徑}（可能改名或移動）」. Keep its row.
    - The user says 「對一下 spec」 → read those documents now, and list stages they define that have no 今日工作項目 row, as rows to add. This catches missing work; it does not judge progress.
    - **今日工作歸納**: 做了什麼, 遇到什麼問題, 新觀察 (optional), drafted from the four sources. Collect the day's decisions and reasons too; they go to the decision log in Step 5, not into the journal.
    - **優先** of the ▶ items, following [journal-rules](journal-rules.md#tool-ownership). Detail sheet only → use its planning context from [handoffs](handoffs.md#project-manager-detail-sheet); show the proposed 優先 ranks and their basis here for the user's confirmation. Notion-owned 優先 follows its sync result.
  - **Apply the answers to the draft.** One reply answers the whole screen; numbers are the `no` of the ❓ items.
    - 「確認」, or an ❓ item the user did not mention → its default: `due` → 明天做; `undated` → 之後; `reason` → 等待中 without a reason; a `sheet_dates` question → no date changes.
    - 明天做／要, or the user names an item of any other group → it gets a 明日待辦 row. Its date stays as it is, an empty one included.
      - A ⛔ item named this way is no longer blocked → its 今日 row gets 🔄, and the blocking reason leaves 備註.
    - 延後 + a date → the new date goes in the item's 今日工作項目 row, and it gets no 明日待辦 row. A new date that is still `next_day` or earlier → it also gets one.
    - 延後 without a date → ask once for the date.
    - 卡住 + a reason → ⛔ in its 今日 row, the reason first in 備註 and the rest of the note after it; no 明日待辦 row.
    - The user changes or removes a date, or a name → in the item's 今日 row and its 明日待辦 row.
    - The item has no 今日 row yet → add one with blank 狀態 and 更新時間 (⛔ sets both), so the change reaches Notion.
    - An item with `task_due` that is postponed → the date belongs to the task: write it in a 今日 row for the task itself (母項目 = 項目 = the task's name).
    - An item with `sheet: true` whose date changes → also a change for the detail sheet, after its schedule check: [handoffs](handoffs.md), "Close: confirmation screen".
  - The todo skill's never-delete and never-reorder rules bind only that skill. After the user confirms, this close may merge and reorder rows, and remove 明日待辦 rows. A 今日工作項目 row is the record of the day: only a confirmed merge removes one.
  - Never ask for anything the user already said.
  - The user confirms, or answers only ❓ items → the screen is confirmed; go on without showing it again. Any other change → redraft and show it again.

- **Step 5｜Save progress**
  - Hand the confirmed close to progress-tracker, using the mapping in [handoffs](handoffs.md).
  - Late close:
    - progress-tracker saves under today's date.
    - Start each decision with 「補記 MM/DD」.
    - Never write or change any progress file of the closed day.
  - The folder is missing → say in one line that progress was not saved, and continue.

- **Step 6｜Write the journal**
  - Hub mode → write as in step 5 of [hub: Workday across projects](hub.md#workday-across-projects).
  - Overwrite the day's journal (`{journal_dir}/{day}.md`) using [the template](../templates/journal.md).
  - Keep:
    - the 開始 time;
    - every `### 中離` block exactly as it is.
  - Fill in:
    - 結束: the end time.
    - 工時: `text`.
    - The confirmed tables and summary, keeping 更新時間 and `## 依據文件`. An older journal without them keeps its own layout.
    - 今日工作歸納: exactly what the user confirmed in Step 4.
  - When there were breaks, add one line under 時間紀錄: `- 中離：HH:MM–HH:MM、HH:MM–HH:MM`.
  - The template has no 決定了什麼 section. Never add one.
  - The write fails → name the file (relative to the project), say the confirmed content is still shown above so nothing is lost, skip Steps 7–8, and still run Step 9.

- **Step 7｜Detail sheet**
  - Hub mode → run it once per worked source, as in step 2 of [hub: Workday across projects](hub.md#workday-across-projects).
  - Run this step only when resolved detail-sheet activation is enabled and its tool is available. Disabled or unknown → no task lookup, per-task hours question or sheet write.
  - Map the confirmed rows to tasks and hand over the entries, following [handoffs](handoffs.md), "Close: hand-over". 母項目 and status differences were already settled in Step 4.
  - Ask how many hours each task took, one task at a time.
  - Check the total with `workday.py check-task-hours --hours h1,h2,... --total {hours}`:
    - `ok` is false → say how far over the day's hours the total is, and ask again.
    - Hours were 未估 → leave out `--total`, and tell the user the total was not checked.
  - Show one confirmation screen per task: its items, progress, hours, done or not. Also ask for optional notes for someone else and an optional reason for any delay.
  - The user confirms → hand the entries to project-manager (see [handoffs](handoffs.md)).
  - The user skips → send nothing.
  - The project-manager folder is missing → say in one line that it was skipped.

- **Step 8｜Notion**
  - Hub mode → run step 3 of [hub: Workday across projects](hub.md#workday-across-projects) instead.
  - Follow the activation result and warnings from [handoffs](handoffs.md#enabled-integrations). Enabled and available → run its end-of-day sync and write its fixes back into the journal under the ownership rules there.

- **Step 9｜Mark the day closed**
  - Always run this step, even if an earlier step was skipped or failed.
  - Normal close: `workday.py end --date {day} --end HH:MM`.
  - Late close: `workday.py end --date {day} --end HH:MM --late`. With 未估, pass the current time as `--end`.
  - Update: `workday.py end --date {day} --end HH:MM --update`.
  - Hub mode → `end` counts and records 交接未齊 itself; pass nothing more (step 5 of [hub: Workday across projects](hub.md#workday-across-projects)).

- **Step 10｜Reply**

  ```text
  ✅ 已收工（{day}）
  - 工時：{text}
  - 日誌：{journal path, relative to the project}
  - 進度：{saved, or skipped}
  - 代辦：{the todo line from Step 4; omit when none}
  ```

  - Late close started from the start flow → return to [start](start.md) Step 3.
