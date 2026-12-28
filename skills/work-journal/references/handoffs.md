# What work-journal hands to other skills

## Contents

- [Enabled integrations](#enabled-integrations)
- [Save progress at close](#progress-tracker-saving-progress-at-close)
- [Save progress at a break](#progress-tracker-saving-progress-at-a-break)
- [Notion start](#notion-projects-start-of-day)
- [Notion end](#notion-projects-end-of-day)
- [Detail sheet](#project-manager-detail-sheet)

Other skills are reached only through folders next to this skill:

- `{skill}/../progress-tracker/`
- `{skill}/../notion-projects/`
- `{skill}/../project-manager/`

Never stop the workday because another skill is missing or fails. Use the activation checks below before calling optional integrations; follow the start, break or end flow for other sibling skills.

## Enabled integrations

Resolve these once per start or close and reuse the results for table ownership and presentation.

- **Hub mode** (`hub` is not null): [hub: Paths and values](hub.md#paths-and-values) says which folder the Notion check below reads and what the registry flags mean; start and close take the detail sheet per source from [hub: Workday across projects](hub.md#workday-across-projects).

- **Detail sheet**: use `detail_sheet` from `workday.py status`. True means enabled; false or null means disabled, subject to start's existing one-time opt-in check. If `warnings` contains `corrupt` or `io`, or the value is neither boolean nor null, say 「【詳細表】無法確認專案設定，本次未同步」 and keep activation unknown.
- **Notion**: run `python {skill}/../../shared/pm_settings.py get --key notion_project_id --start {project root}`. Use `value` only to decide activation; do not print the binding ID.
  - Nonempty string → enabled, even if the sibling folder is missing.
  - Null or empty/whitespace-only string → disabled.
  - `error`, command failure or a non-string non-null value → say 「【Notion】無法確認專案設定，本次未同步」, keep activation unknown and do not sync. Do not initialize or change settings here.
- **Disabled** → make no integration call and show no tool heading, not-configured line or skip line.
- **Enabled** → check the sibling folder before running its skill. Missing folder: 「【Notion】已啟用，但找不到同步工具，本次未同步」 or 「【詳細表】已啟用，但找不到專案管理工具，本次未同步」. A failed sync shows the corresponding failure warning once; keep other journal work going.
- **Unknown** → show the settings warning once and defer that integration. Do not apply disabled-tool numbering rules.
  - Use this resolved result in start, end and todo; never branch again on the raw `detail_sheet` value.
  - Notion's payload requires a known `detail_sheet` boolean. If that activation is unknown and Notion is enabled, say 「【Notion】詳細表啟用狀態未確認，本次未同步」 and defer Notion too; never send a guessed boolean.

Use [journal-rules](journal-rules.md#tool-ownership) for parent/child ownership and priority in each enabled-tool combination.

## progress-tracker: saving progress at close

- Follow `{skill}/../progress-tracker/SKILL.md`, Save flow, as **called from the close**: it skips its todo update, because the close already ran it and confirmed the list.
- Hand it what the close already collected. Never ask the user again.

| What the close collected | Handoff section |
|---|---|
| Today's work names and 今日工作歸納 | 任務目標 |
| Status of today's items | 現在到哪 |
| ⛔ items | 目前阻塞點 |
| 明日待辦 | 下次第一步 |
| Decisions and their reasons, from the confirmed summary | decision log |
| What the user said must not be touched | 邊界／不能碰 (omit when empty) |

Pass 明日待辦 as next-action text without the journal's 優先 ranks; those ranks stay in the journal.

On a late close:

- progress-tracker saves under today's date, as it always does. Never write or change any progress file of the day being closed.
- Start each decision with 「補記 MM/DD」, using the date of the day being closed.

## progress-tracker: saving progress at a break

- Follow `{skill}/../progress-tracker/SKILL.md`, Save flow, with what this conversation already shows.
- Ask the user nothing, not even 下次第一步. Infer 下次第一步 from the conversation: the next concrete action at the point of leaving.
- Decisions made since the last save go to the decision log as usual.
- It then runs the todo update itself (`caller = checkpoint`) and returns that line; show it in the break reply.

## notion-projects: start of day

Run only after Enabled integrations resolves Notion as enabled and the sibling folder is present.

Hub mode → pass the values set in step 3 of [hub: Workday across projects](hub.md#workday-across-projects), including `pm_sources`.

Ask notion-projects for its start-of-day sync, and pass:

- `project_root`
- `workday_date`: today
- `detail_sheet`: true or false
- `journal_items`: `journal_items` of `briefing --rows` ([start](start.md) Step 4), unchanged.

Use what comes back:

- `status` is neither `synced` nor `reconciled` → `summary_line` goes in 【要先處理】. Otherwise do not show it.
- `journal_carry_items`: [start](start.md) Step 8 says which become rows of today's `## 今日工作項目`, with 更新時間 empty. Never duplicate a row that already exists.
- Apply `journal_order_fixes` to matching rows (match by 母項目 and 項目) under Tool ownership: with the detail sheet on, retain its parent number and accept only child-order fixes under that parent. Conflicting parent fixes → show the conflict; leave the sheet-owned parent unchanged.

If it fails, show 「【Notion】同步失敗，本次略過」 and continue.

In every `journal_items` and `tomorrow_todos` sent to notion-projects, leave out 更新時間 and the 依據文件 section.

## notion-projects: end of day

Run only after Enabled integrations resolves Notion as enabled and the sibling folder is present.

Hub mode → pass the values set in step 3 of [hub: Workday across projects](hub.md#workday-across-projects), including `pm_sources`.

Ask notion-projects for its end-of-day sync, and pass:

- `project_root`, `workday_date`, `detail_sheet`
- `journal_items`: confirmed rows of `## 今日工作項目`.
  - Each row has: `order` (序 text or null), `insert` (true only for an insert), `project`, `project_code`, `parent`, `name`, `status`, `due`, `note`.
- `tomorrow_todos`: confirmed rows of `## 明日待辦`.
  - Each row has: `priority_rank`, `order`, `insert`, `project`, `project_code`, `parent`, `name`, `due`, `note`.
- On a row of either list, only when it applies: `rename_from` (the old name of an item whose rename the user confirmed, at the close or during the day: `rename_from` of `briefing --mode end`) and `clear_due: true` (the user asked to remove its date: 到期日 `無`). A row with 備註 `原名：…` is sent without that text.
- `priority_base`: `priority_base` from `briefing --mode end`.
- `legacy`: true only for a 3-column table or a checkbox to-do list.
- `prev_tomorrow_todos`: the item names in `## 明日待辦` of the latest journal before `workday_date`: take the newest file name in `journal_dir` dated before that day, run `briefing --rows --date {that date}`, and use the names in its `tomorrow_todos`. Empty only when there is no earlier journal. Never open that journal.

Apply what comes back to the closed day's journal:

| Returned | Write into |
|---|---|
| `journal_status_fixes` | the 狀態 icon of the matching `## 今日工作項目` row |
| `journal_parent_fixes` | that row's 母項目 cell (`—` for null) |
| `journal_code_fixes` `{old, new, name}` | every row of both tables whose 專案代號 is `old`: 專案代號 = `new`, 專案 = `name` |
| `journal_name_fixes` `{code, name}` | the 專案 cell of every row with that 專案代號 |
| `tomorrow_order[].rank` | the 優先 cell of the matching `## 明日待辦` row, with or without the detail sheet |
| `journal_order_fixes` | the 序 cell of the matching row in its named table (`today` or `tomorrow`), with the same parent-authority check as start |

With the detail sheet on, accept `journal_parent_fixes` only when they identify an existing sheet task; a conflicting parent → show the difference and ask which sheet task the row belongs to. Never create a replacement parent from Notion. Other returned fields keep their existing behavior.

Then show `summary_line`. If it fails, show 「【Notion】同步失敗，本次略過」 and continue.

## project-manager: detail sheet

Reach project-manager only through `{skill}/../project-manager/`, and run only the commands its SKILL.md lists for other skills.

Run the following entries only when resolved detail-sheet activation is enabled and the sibling folder is present. Unknown or disabled → no task lookup, standup, per-task hours question or sheet write.

- **The one sheet read**
  - Run `{skill}/../project-manager/scripts/pm.py tasks --json --with-epics --start {project root}` once per start or close, and reuse its output for everything below and for the Notion sync. At a close with Notion off, add `--plan` to this same call.
  - The briefing picks my tasks from the cache this read fills; never read the sheet again with `--mine`. When it cannot tell which tasks are mine, its `attention` says so. Never say there are no tasks.

- **Planning context for tomorrow (detail sheet only)**
  - Use the one sheet read, taken with `--plan`. This existing read-only flag exposes each task's `due`, `blocked_by` and `sprint`; keep all tasks here so blocker completion can be checked, while the journal's candidate rows remain the user's tasks.
  - Use the current Sprint stated in its `standup` report; request that report if no current one is available. Do not read local `current_sprint` as an independent authority or inspect private cache/connection files.
  - Use this context for the journal-owned priority proposal in [journal-rules](journal-rules.md#優先-tomorrows-pick). Missing fields, a failed command or an unresolved blocker reference are unknown, not proof that a task is unblocked. Preserve candidate rows and identify the uncertainty on the close confirmation screen.

- **Start of day**
  - Do the one sheet read, then ask project-manager for today's standup and keep only the handovers addressed to me. A handover whose task is not shown in 【今天待辦】 goes in 【要先處理】. Show no other part of the standup; the to-do list already marks what is overdue.
  - The briefing's `rows_to_write` writes a task that has no sub-task with 母項目 = 項目 = the task title. Keep such a row as it is; it is the task itself, shown as one line.

- **Close: confirmation screen (end.md Step 4)**
  - 母項目 choices for rows whose 母項目 is 「—」 = the task names of that project in the briefing's `open_items`, which are mine only. The user picks one per row or keeps 「—」.
  - Compare each task's journal status with its sheet status from the one sheet read.
    - They differ → ask which wins.
    - The user picks the journal or Notion → remember the change (`task_done`, or a new status, due date or assignee for that task).
    - List every such change on the same confirm-write screen as `eod` (project-manager's `references/confirm-write.md`). Nothing is written before the user confirms.
    - A due date or assignee change → run `pm.py adjust preview` first, as in project-manager's `references/tracking.md`, and build that screen's lines from its `preview`.
    - After the user confirms, run `pm.py eod` for the entries, then `pm.py update '[{"id": "TK-7", "status"|"due"|"assignee": ...}]'` for the other changes.
  - The user postpones or clears the date of an item with `sheet: true`, on the close screen or during the day → it is the date of the sheet task (the item, or its 母項目 when the item has `task_due`): one of the due date changes above.
  - **Dates that differ**: each entry of the briefing's `sheet_dates` is a sheet task whose journal date is another one, because the user asked for it during the day or someone changed the sheet. Ask on the close screen, with the other ❓ items: 「[{no}] {序} {任務}｜詳細表 {sheet}，日誌 {journal} → 用哪個？」 (`null` → 「無日期」), the schedule check's lines under it.
    - It replaces the task's own ❓ "due" question; number the ❓ items again.
    - 日誌 → a due date change as above. A date later than `next_day` also takes a task that is not 🔄 out of 明日待辦, like 延後.
    - 詳細表 → the sheet stays; write its date in the journal rows.
    - No answer, or only 「確認」 → the sheet and the journal dates both stay; a new 明日待辦 row takes the journal date, so the question is asked again next time. Never write the sheet from a difference the user did not decide.
  - **Schedule check**: for every new due date of a sheet task, asked in `sheet_dates` or given in a reply, before the sheet is written.
    - Run `pm.py tasks --json --with-epics --plan --start {project root}` once; the cache answers it, so it is not a second sheet read. Never pass this output to the Notion sync.
    - Look at: the task's own start date and length; tasks in its `blocked_by` that end on or after its start; tasks whose `blocked_by` names it, or that follow it by date in the same Epic, and start on or before the new due date; a `sprint` whose other tasks all end before it. Follow a moved task on to the tasks it pushes.
    - The sheet recalculates an Epic's start and due date from its tasks (earliest start, latest due). The new date changes them → say so in the 時程 line and list it on the confirm-write screen as 「{Epic} 截止日跟著變：{old} → {new}」. Never say the Epic's date stays.
    - Show at most 3 lines: 「時程：{可配合／會影響 {任務}（{日期}）}」 and 「建議：{照改／改到 {日期}／{任務} 一起順延到 {日期}}」. Nothing affected → only 「時程：可配合」. Missing dates or `blocked_by` → say what could not be checked; never call it fine. No saved `work_calendar` → add 「未排除假日」 to a suggested date; ask no calendar question here.
    - It is advice: only the dates the user accepts are written, all on the one confirm-write screen. A date first given in a reply → its lines go on that screen.
  - The user wants another name for a sheet task → project-manager's `references/adjust.md` (`fields.title`), with its own preview and confirmation. Never as `rename_from`.
  - After these writes succeed, put the new values into the task, and into its Epic when its dates moved with it, in the held sheet read before it goes to the Notion sync, so both tools end with the same value. A failed write → keep the old value there and say so.

- **Close: hand-over (end.md Step 7)**
  - Map each confirmed row to a task by its 母項目 (a task title). Two tasks share that title → ask which one.
  - After the user confirms, hand it one entry per task:

    ```json
    {"date": "YYYY-MM-DD", "task_id": "TK-7", "progress": "...", "work_hours": 1.5,
     "task_done": false, "handover": "", "delay_reason": ""}
    ```

    - `work_hours` is that task's own hours. Never the whole day's hours.
    - `progress` holds the task's items and their status, followed by 今日工作歸納.
    - Items whose 母項目 is 「—」 are not sent. List them once as 「這幾項沒有對應的任務」.
