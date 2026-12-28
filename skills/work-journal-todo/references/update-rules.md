# Todo update rules

Table columns, 序, 優先 and status icons are defined once in [journal-rules](../../work-journal/references/journal-rules.md). This file only says how to apply them during the day, from local data.

## Contents

- [What becomes a row](#what-becomes-a-row)
- [Notion alignment](#notion-alignment)
- [Change types](#change-types)
- [Column values](#column-values)
- [依據文件](#依據文件)
- [Old-format journals](#old-format-journals)
- [Ambiguous target](#ambiguous-target)

## What becomes a row

Resolve local tool activation as described under Column values before choosing a row's source. Activation unknown → preserve the known hierarchy and leave new external numbering/priority blank; do not assume the journal owns it.

- Rows follow three levels, from large to small; [Tool ownership](../../work-journal/references/journal-rules.md#tool-ownership) says which tool decides each level's names and order:
  - 專案 = one development unit: one skill, app, or deliverable that is built and shipped on its own. When the unit belongs to a larger effort, name it `{總專案名}｜{unit name}` (e.g. `PM Agent Plugin｜project-manager 通用版`) and code it `{總專案代號}-{unit-slug}` (lowercase letters, digits, hyphens; e.g. `pm-agent-plugin-project-manager`).
  - 母項目 = one block of work inside the 專案 with its own goal and done condition. There are no default names: never fall back to a bare 需求確認／實作／測試.
    - Name it by its purpose: a short noun phrase (aim for 15 characters or fewer, without the 專案 name) that still states the whole goal.
    - A block that mixes kinds of work names each kind: `測試與調整優化`, not `測試`.
    - When the plan names its stages or batches, keep those words: `第 7 階段：開源準備`, `第二批修正與真表實測`.
    - Split a block into one 母項目 per stage or batch when it will hold more than about 8 項目, or when its stages or batches each have their own done condition.
    - Put small fixes made after release under a 「後續追蹤」 母項目 of the same 專案.
  - 項目 = one concrete step inside the 母項目 that ends in a checkable result, named as action + object: `撰寫實作計畫`, `13 項真表實測`, `回歸測試`, `使用者驗收`.
- These naming rules apply only to new 母項目 and 項目. An item that already exists in Notion keeps its Notion name ([Notion alignment](#notion-alignment)).
- When the user confirms a plan, create its 母項目 from the plan's blocks at once, following the rules above.
- Detail-sheet activation confirmed enabled: 專案 = the Epic, 母項目 = the task title, 項目 = the step under that task (its subtask when one exists).
- Never add every small plan task (Task 1, Task 2 …) as a row when the plan groups them into parts; note progress in that step's 備註, e.g. `Task 3/5 完成`.
- Match before adding: a row already in the journal, or an item already in Notion ([Notion alignment](#notion-alignment)), with the same 專案, same 母項目 and same step meaning is the same item, even with different wording.

## Notion alignment

The journal and Notion must use the same names and 序. Rows already in the journal were aligned when written (carried from Notion at start, or added by this rule), so changing a row's 狀態, 備註 or 更新時間 needs no lookup. Align only when adding a row while Notion activation (see [Column values](#column-values)) is enabled.

- **Lookup.** Run `python {skill}/../notion-projects/scripts/notion_sync.py items --project-root {project_root} --code {專案代號}`. It reads only the local cache, never Notion. It lists every open 母項目 of that 專案 with its open sub-items, so one call per 專案 covers the run: reuse the output. Add `--parent {母項目}` only to look up a 母項目 that is not open (e.g. done) by name. Never read the cache file directly.
  - `bound: false` → this 專案 is not in Notion yet, so no Notion number can collide: treat its rows as journal-owned and number them by the journal-owned rules in [journal-rules: 序](../../work-journal/references/journal-rules.md#序-order-inside-its-parent) (a new 母項目 takes the 專案's next 母序 in the journal, its steps start at `.1`).
  - A missing script or an error → Notion stays the authority ([Tool ownership](../../work-journal/references/journal-rules.md#tool-ownership)): keep known names, leave the new row's 序 empty for the close, and never invent a number.
  - Notion activation disabled → no lookup; unknown → no lookup, new 序 empty.
- **Existing item.** The new row means the same work as a listed sub-item (an `aliases` entry is its old name) → write the Notion 項目 name exactly and 序 `{parent.order}.{sub-item order}`. A 母項目 that means the same block as a listed parent → write that parent's Notion name and number.
- **New item.** The journal decides the name, written by the naming rules in [What becomes a row](#what-becomes-a-row); Notion takes that name at close. Its number must be new at its level, both in Notion and in the journal:
  - New 項目 under a 母項目: child number = the larger of `max_sub_order` and the highest child number of that 母項目 in today's 今日工作項目 and 明日待辦, plus 1.
  - New 母項目 (`found: false`) or standalone row: number = the larger of `max_order` and the highest 母序 of that 專案 in the journal, plus 1; every row under a new 母項目 uses that 母序.
- Detail sheet also enabled: its task ID decides the 母項目 and its number; align only 項目 names and child numbers.
- The cache is the snapshot from the morning pull. Items added directly in Notion during the day are invisible here; the close check in [end](../../work-journal/references/end.md) and notion-projects' duplicate-number check catch them.

## Change types

| What happened in this conversation | Change |
|---|---|
| The user approved a plan (`caller = plan-confirmed`) | Add the approved plan's step rows that are missing, each under its 母項目 ([What becomes a row](#what-becomes-a-row), numbered by [Notion alignment](#notion-alignment) when Notion is enabled); 狀態 and 更新時間 blank. Mark the approved step (e.g. 設計確認) ✅. If the user also said to start now (「開始做」), set the next step to 🔄. |
| Work on a row started | 狀態 → 🔄 |
| Work on a row finished | 狀態 → ✅ |
| Work on a row is blocked | 狀態 → ⛔, reason in 備註 |
| A ⛔ row is no longer blocked | 狀態 → 🔄, and remove the blocking reason from 備註 |
| A step started and has no row | Add it with 🔄 |
| A step is blocked and has no row | Add it with ⛔, reason in 備註 |
| A finished step has no row | Add it with ✅ |
| The user moves an item to tomorrow (「這個明天做」) | Add a `## 明日待辦` row keeping the item's 序, 專案, 專案代號 and 母項目. Preserve an existing 優先; leave a new rank empty for the authority in journal-rules to set at close/sync. Copy its 到期日 as it is, empty included; never fill or change a date for this. Leave the 今日工作項目 row as it is. |
| The user changes an item's due date | 到期日 → the new date, in every table that has the item |
| The user removes an item's due date | 到期日 → `無`, in every table that has the item |
| The user renames an item | 項目 → the new name, and `原名：{old name}` in 備註 ([journal-rules: Rows](../../work-journal/references/journal-rules.md#rows)), in every table that has the item. Already holds `原名：` → keep that first old name. Added today and not in Notion yet → change only the name |

- A date or name change of an item with no row today → add its 今日工作項目 row with blank 狀態. The close syncs these changes to Notion and the detail sheet; never call them from here.
- Every status change sets 更新時間 to the time part of `now` (`HH:MM`). So does working on a row that already shows that status, such as a ⛔ carried from an earlier day.
- Never change a ✅ row back unless the user says so.
- Change only rows this conversation's work supports. Rows carried from Notion or the detail sheet, or written by other conversations, stay as they are unless this conversation did that work. Never mark a row done because it looks likely.
- Apply every change from one run together.

## Column values

Use only local data: today's journal rows, its 明日待辦, the status output, the project code setting and, with Notion enabled, the local `items` lookup. For tool ownership, read `notion_project_id` through `python {skill}/../../shared/pm_settings.py get --key notion_project_id --start {project root}` and use [Enabled integrations](../../work-journal/references/handoffs.md#enabled-integrations) for its interpretation. Do not run a remote sync, standup or setup from this todo flow.

- **專案 / 專案代號**:
  - Copy them from an existing row of the same project in today's journal or 明日待辦.
  - Notion enabled → pick the Notion project the work belongs to from `python {skill}/../notion-projects/scripts/notion_sync.py items --project-root {project_root}` (no `--code`), which lists this folder's Notion projects with their codes, bound project first.
  - None → 專案 = the name of the `project_root` folder; 專案代號 = the `project_code` setting, or 「—」 when it is not set. (journal-rules reads 「—」 as this folder's project.)
  - Work on a development unit with no rows yet → a new 專案 named and coded as in [What becomes a row](#what-becomes-a-row).
  - Still unclear → 「—」 in both; the close fills them.
- **Detail-sheet activation confirmed enabled**: copy 專案 and 專案代號 from an existing row of the same detail-sheet task. 母項目 is an existing task title from the table, or 「—」 when the work is not a task. Use its known parent number, not a sibling child's full 序. Parent number unknown → leave 序 empty for the close.
- **母項目**: the block name (see [What becomes a row](#what-becomes-a-row)); with Notion enabled, the Notion name when it already exists ([Notion alignment](#notion-alignment)).
- **序**: apply [Tool ownership](../../work-journal/references/journal-rules.md#tool-ownership) and its 序 rules using the local evidence above. Keep existing numbers. With Notion enabled, [Notion alignment](#notion-alignment) decides every new Notion-owned number. A new journal-owned child takes the next unused suffix under its parent. Never renumber existing rows or create a new sheet-owned parent from a local block name.
- **到期日**: only when the conversation states one (`MM/DD`), or `無` when the user removes it.
- **備註**: one short phrase or empty. No paths; paths go to 依據文件. A stage goes first, as in [journal-rules: Rows](../../work-journal/references/journal-rules.md#rows); when the stage changes, replace the old `階段：` text and keep the rest of the note.

## 依據文件

```markdown
## 依據文件
| 母項目 | 文件 | 路徑 |
|--------|------|------|
| 功能A｜需求釐清與設計確認 | 設計文件 | docs/spec-a.md |
```

- Add a row when the user confirmed, in this conversation, a spec, PRD or user flow that a 母項目 follows, and that 母項目 + path is not listed yet. Never add drafts or background reading.
- Apply [journal-rules: 依據文件](../../work-journal/references/journal-rules.md#依據文件) before adding a row; an `index.md` file is never evidence. Leave an already listed index row for the confirmed close to remove.
- 母項目 cell: write `{unit name}｜{母項目}` (e.g. `project-manager 通用版｜需求釐清與設計確認`), because the same 母項目 name can appear in several 專案.
- 文件 is a short label: 設計文件, PRD, user flow, 實作計畫.
- 路徑: relative to `project_root` for a file inside the project; the full path for a file outside it. This section is the only place in the journal where a path outside the project may appear.
- Never list the same 母項目 + path twice.

## Old-format journals

Journals made before this change may lack the 更新時間 column or the 依據文件 section.

- Write new and changed rows with the header the file already has. Never add the 更新時間 column to an old table.
- Add `## 依據文件` directly after the 今日工作項目 table only when there is a document row to write.

## Ambiguous target

When two or more open rows could be the target:

- `caller = user` (e.g. 「這項完成了」): ask one short question listing the candidates, e.g. 「是哪一項完成了？1.2 實作／2 撰寫說明」. Write nothing until answered.
- Any other caller: do not ask. Apply the clear changes. For each unclear one, add `待確認：{what happened, e.g. 可能已完成}` to the 備註 of every candidate row, so the close sees it from any conversation. Add 「待確認 N 項（{候選}）」 to the reply line.
- When a later run settles it, remove that `待確認：…` text from the candidates' 備註.
