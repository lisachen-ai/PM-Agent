# Status Map

#### Purpose
- This file is the only place that maps statuses between work-journal, project-manager (PM), and Notion. `scripts/notion_props.py` holds the same Notion mapping in code; keep both in sync.
- Journal icon meanings are owned by work-journal [journal-rules](../../work-journal/references/journal-rules.md) `## Status icons`. This file only maps them; do not redefine them elsewhere.

#### Internal keys
- Use exactly four internal keys in the project state, comparisons, script ops, and results: `todo`, `doing`, `blocked`, `done`.

#### Mapping table

| Key | work-journal | PM status | Notion 狀態 | Extra Notion write (done by `set_status`) |
|---|---|---|---|---|
| `todo` | listed in `## 明日待辦` (not started) | `Todo` | `待辦` | — |
| `doing` | 🔄 進行中 | `In Progress` | `進行中` | — |
| `doing` | 🔄 進行中 | `Review` | `進行中` | — |
| `blocked` | ⛔ 阻塞 | `Blocked` | `阻塞` | 備註 = blocker reason (`blocker_note`) |
| `done` | ✅ 完成 | `Done` | `完成` | 完成日 = workday, only on the first transition to done |

#### PM subtask statuses
- PM 子任務 uses `Todo`, `In Progress`, `Blocked`, `Done` (the 子任務清單 dropdown includes `Blocked`).
- Map them like PM task statuses: `Todo`=`todo`, `In Progress`=`doing`, `Blocked`=`blocked`, `Done`=`done`.

#### Priority map

| Key | Notion 優先級 |
|---|---|
| `high` | `高` |
| `mid` | `中` |
| `low` | `低` |

| Due date, counted from the base day | Key |
|---|---|
| overdue, the base day, or the next day | `high` |
| day 2 to day 7 | `mid` |
| day 8 or later | `low` |
| none, also when listed in `## 明日待辦` | `low` |

- Base day: today at start; the workday at close; the real closing day on a late close (`priority_base`).
- A parent takes the highest key among its own due date and its open sub-items'.
- Each close ranks every open item again, not only the day's rows, and writes only the levels that changed. Closed projects, and projects the hub has switched off, are left alone.
- Only `scripts/hierarchy.py` `rank_priorities` computes this table; never assign a priority by judgment. Only exception: work-journal's close screen reads the table for a row it just split or whose date it just changed, and the sync computes it again.
- The journal's 優先 column (1, 2, 3…) is the order of tomorrow's list, not this priority.

#### Normalization rules
- Callers may pass journal statuses as icons (✅/🔄/⛔); notion-sync converts them to keys on input.
- Normalize every source to a key before comparing. Compare keys, never raw strings.
- Treat PM `Review` as `doing`. Never raise a mismatch for `Review` vs `doing`.
- When writing back to PM, write `Todo`, `In Progress`, `Blocked`, or `Done`. Never write `Review`.
- Treat a PM status that is empty or not in this table as unknown; exclude that task from PM comparison and mention it once in the result summary.
- A Notion task whose 狀態 is empty or not in this table comes back from `pull` as `null`; ask the user which key it means before writing.
