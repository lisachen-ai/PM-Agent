# Journal table rules

Rules for the tables in every journal: `## 今日工作項目`, `## 依據文件` and `## 明日待辦`. Notion and the detail sheet sync from the item columns, so never add, drop or rename a column beyond these.

```text
| 序 | 專案 | 專案代號 | 母項目 | 項目 | 狀態 | 更新時間 | 到期日 | 備註 |
| 母項目 | 文件 | 路徑 |
| 優先 | 序 | 專案 | 專案代號 | 母項目 | 項目 | 到期日 | 備註 |
```

- 更新時間 (`HH:MM`) is the last time the row's 狀態 changed. Leave it empty for a row nobody touched today; ⛔ without it = blocked since an earlier day. 明日待辦 has no 更新時間.
- 更新時間 and the 依據文件 section are never sent to Notion or the detail sheet.
- Start adds the opening rows. During the day, only this plugin's work-journal-todo skill edits these tables, row by row. Only the close rewrites the whole journal.

Contents: [依據文件](#依據文件) · [Rows](#rows) · [專案 and 專案代號](#專案-and-專案代號) · [Tool ownership](#tool-ownership) · [序](#序-order-inside-its-parent) · [優先](#優先-tomorrows-pick) · [Items from briefing](#items-from-briefing) · [Status icons](#status-icons) · [Older journals](#older-journals)

## 依據文件

- One row per 母項目 and document it follows: a confirmed spec, PRD or user flow. 文件 is a short label (設計文件, PRD, user flow, 實作計畫).
- Exclude files named `index.md`: they track progress, not the work's requirements. Filter them out when adding, carrying or presenting evidence. On close, omit any existing index evidence rows from the draft and remove them only after the user confirms; leave older journals untouched. Keep the progress index as the separate close-time cross-check in [end](end.md).
- 路徑 is relative to the project for a file inside it, and the full path for a file outside it. This is the only place in the journal where a path outside the project may appear.
- Never list the same 母項目 + 路徑 twice. With no rows the section holds `（無）`.

## Rows

- One row = one sub-task. The hierarchy is 專案 ▸ 母項目 (the task) ▸ 項目 (the sub-task), never a third level below 專案.
- 母項目 「—」 = the row itself is a task.
- Put explanations in 備註. Never write them as extra rows or indented lines.
- Stage: the step a sub-task has reached (e.g. waiting for acceptance) goes at the start of 備註 as `階段：{text}`, followed by 「；」 and the rest of the note: `階段：待驗收；等客戶回覆`. No stage → write nothing. Never make a stage a row or a Notion item.
- 到期日 is `MM/DD` or `YYYY-MM-DD`. Leave it empty when there is no due date. Only the user sets, changes or removes a date; listing an item for tomorrow never does.
- What the user asked to change during the day waits in the row until the close syncs it:
  - a removed date → 到期日 `無`;
  - a new name → 項目 (or 母項目 = 項目 for a task) holds the new name, and 備註 starts with `原名：{old name}`, after any `階段：…；`.

## 專案 and 專案代號

- 專案 is the project the row belongs to. 專案代號 is that project's code.
- Fill both with real values on every new row, including rows of the project this folder belongs to.
- Read 「—」 in an older row as this folder's project.
- With the detail sheet on:
  - 專案 is the Epic of the row's task.
  - 專案代號 is `{project code}-{epic id}`.
  - 母項目 must be a task title from the detail sheet, or 「—」.
- Pre-fill these cells yourself. The user only confirms them.
- Rows written during the day by work-journal-todo may hold 「—」 here when it could not tell the project. The close fills them with real values before its confirmation screen.

## Tool ownership

Use the activation result from [handoffs](handoffs.md#enabled-integrations), not the presence of a skill folder, to choose the row authority. This table is the only place that says where names and order come from.

| Enabled tools | 專案 and 母項目: name and order | 項目: name and order | Tomorrow's 優先 |
|---|---|---|---|
| Detail sheet + Notion | Detail sheet | Notion | Notion |
| Detail sheet only | Detail sheet | Journal | Propose from the sheet's due dates, Blocked By and current Sprint; user confirms at close |
| Notion only | Notion | Notion | Notion |
| Journal only | Journal | Journal | Propose from due dates and the work; user confirms at close |

- With the detail sheet on, Notion's projects and tasks follow the sheet. Never change a sheet task's name, order or due date from the journal or Notion on your own; a name or due date the user asks to change goes to the sheet first, by [handoffs](handoffs.md#project-manager-detail-sheet), "Close: confirmation screen".
- A configured tool that fails remains the authority; preserve known values and leave unknown external order/priority blank. Report the failure instead of silently switching to journal authority.
- Activation unknown → preserve existing values and defer new external numbering or priority until resolved. Never treat a settings error as a disabled tool.

## 序 (order inside its parent)

- `{parent number}.{child number}` for a sub-item, e.g. `1.2`. One number for a standalone row.
- Number parents per 專案, and children per 母項目.
- With the detail sheet on, take the parent number from its task ID (`TK-7.2` → `7.2`). A row representing the whole task uses that number. Child rows append a child number; never copy a sibling child's full 序 onto a new child.
- With Notion on, preserve known child numbers and apply its order fixes only within the authority above. An item already in Notion uses Notion's number; a new Notion-owned item takes the larger of Notion's highest number at its level (from the local cache) and the journal's, plus 1, written when the row is added ([work-journal-todo Notion alignment](../../work-journal-todo/references/update-rules.md#notion-alignment)). Cache lookup unavailable → leave 序 empty until sync; never number from the journal alone. A 專案 the lookup reports as not in Notion (`bound: false`) is journal-owned until Notion creates it.
- With journal-owned children:
  - Keep existing numbers.
  - Give a new child the next unused suffix under its parent. With journal-owned parents, give a new parent or standalone item the next number in its project.
  - Exception: the new item must come before an open item, because that item depends on it or it is clearly more urgent (earlier due date, or the user said so). Then give it that number and mark it `insert`. Never renumber a sheet-owned parent.
  - Show which items an insert pushes back, e.g. `2 → 3`. The user confirms.
- A table without 序 is unnumbered. Never invent numbers for it.

## 優先 (tomorrow's pick)

- 優先 ranks 明日待辦 rows across projects. It is not the same as 序.
- Follow Tool ownership above. With Notion on, preserve known ranks and use its returned ranks for matching tomorrow rows, whether or not the detail sheet is on. New ranks stay empty until sync.
- With journal-owned priority, propose 1, 2, 3… on the close confirmation screen; the user confirms or reorders.
  - Detail sheet only: use the planning context from [handoffs](handoffs.md#project-manager-detail-sheet). Identify unresolved blockers; do not present a blocked item as ready. Use due dates and current Sprint to explain the suggested order. If context is unavailable, flag the missing basis on that screen instead of assuming no blockers.
  - Write confirmed ranks only to the child rows' 優先 cells in `## 明日待辦`. Do not send these ranks to progress-tracker or write them to the detail sheet. Keep the next-action text in the normal progress handoff.

## Items from `briefing`

`{skill}/scripts/workday.py briefing` reads the journals, handoffs, decision logs and the local Notion and detail-sheet caches once, matches each row to its item under Tool ownership, and returns names, numbers, statuses, due dates and priorities ready to show. Start, same-day start and close all use it.

- Use its output as given. Never match, renumber, sort or pick items again, and never open those files yourself to check or extend it.
- Status words: `todo` 待辦, `doing` 進行中, `blocked` 阻塞, `done` 完成. Priority words: `high` 高, `mid` 中, `low` 低.
- A number that is empty → leave it out of the line. A 到期日 cell written into a table is `YYYY-MM-DD`.
- An item that Notion or the sheet does not have yet (`unmatched` at start, `match: "new"` at close) → add 「（尚未建立）」 on the screen only, never in a table cell.
- Start layout: [start](start.md) Step 7.
- Close layout: one block for every entry of `projects`, also one that has only ⏳; its groups in this order, empty ones left out. Every item is already in its group; never move one by judgment, only by the user's answer.

  ```text
  {name}（{code}）
    ✅ 今天完成
      {序} {項目}[｜{備註}]
    ▶ 明天做
      {序} {項目}[｜{到期}]｜{高／中／低}[｜{備註}]
    ❓ 要你決定
      [{no}] {序} {項目}｜{到期}，今天沒動 → 明天做／延後（給日期）／卡住（給原因）？   ← ask "due"
      [{no}] {序} {項目}｜沒有日期，今天沒動 → 明天要做嗎？                              ← ask "undated"
      [{no}] {序} {項目}｜今天卡住 → 原因是？                                           ← ask "reason"
    ⛔ 等待中
      {序} {項目}｜{原因}
    ⏳ 之後（點名才排明天）
      {序} {項目}[｜{到期}][｜Notion 標高]
      另有 {later_more} 項

  直接回「確認」＝有日期的排明天、沒日期的留到之後，或例如：「1 延到 12/23，2 卡住：等資料，3 要」
  ```

  - 到期 = `due_text`. An item with `task_due` shows 「任務「{parent}」{MM/DD} 到期」 instead. 「Notion 標高」 only with `marked_high`: a remark, never a question.
  - ⛔ without a `note`, or with only 「同步自 …」 → 「還沒寫原因」. No ❓ item in any project → the last line is only 「直接回「確認」，或告訴我要改哪一項」.
  - Journal-owned 優先 → add 「｜順序 {1, 2, 3…}」 to the ▶ items.

## Status icons

| Icon | Meaning |
|---|---|
| ✅ | 完成 |
| 🔄 | 進行中 |
| ⛔ | 阻塞 |

Leave the 狀態 cell empty for an item that has not started.

## Older journals

- A table without 更新時間 is read the same way; rows written into it keep its header.
- A journal without `## 依據文件` has no documents.
- A table without 專案代號 → send `project_code: null`.
- A table without 專案 → send `project: null`.
- A 3-column table or a checkbox to-do list is `legacy`.
  - Its rows have no 母項目 and no 到期日.
  - Read the checkbox list as written.
