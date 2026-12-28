# Hub mode

A hub is one folder that keeps the journal, the workday state and the progress records of every registered project. Hub mode is on when the `hub` field of `workday.py status` or `context.py` is not null; otherwise every rule elsewhere applies unchanged.

## Contents

- [Paths and values](#paths-and-values)
- [Script errors](#script-errors)
- [Shared writes](#shared-writes)
- [Workday across projects](#workday-across-projects)
- [Tool switches](#tool-switches)
- [Registry changes](#registry-changes)

## Paths and values

- `project_root` is the project's own folder. Use it only for project-manager calls (`--start {project root}`) and that project's own settings.
- Journals, workday state and progress records live only where the scripts point: `journal_dir`, `today_journal`, `progress_dir`, `index_file`. Never create `.pm-agent/` in `project_root` or in `hub.work_root`.
- Wherever a rule runs `pm_settings.py init-project --start {project_root}` to keep records out of git, run it with `--start {hub.hub_root}` instead.
- Notion is bound on the hub, never on a project. Wherever a rule passes `{project_root}` to `notion_sync.py items` (`--project-root`) or to the `notion_project_id` read (`--start`), pass `{hub.hub_root}` instead. The result of that read alone decides whether Notion is on, in every flow; a registry flag only leaves out one project's rows, as the Registry flags rule below says.
- Show paths relative to `hub.hub_root`.
- Wherever a rule falls back to the folder name for 專案 or to the `project_code` setting for 專案代號, use `hub.name` and `hub.code` instead.
- Registry flags belong to one project. Start and close ignore `hub.pm_enabled` and `hub.notion_enabled`, and take each project's flags from [Workday across projects](#workday-across-projects). Todo and break use them for this folder's own project only: `hub.pm_enabled` false → no detail sheet for its rows; `hub.notion_enabled` false → no Notion for its rows. Skip silently, and never ask the detail-sheet opt-in question in hub mode.

## Script errors

| `error` | Do |
|---|---|
| `unregistered` | In work-journal start → register the folder, following [start](start.md) Step 1. Anywhere else → say 「這個資料夾還沒登錄到中控，請先說「上班」完成登錄。」 and stop. |
| `busy` | Another session holds the shared write lock; the script already waited a minute and wrote nothing. Show its `message`, name each file already written and each one still waiting, and stop. Retry only when the user asks. |
| any other code | Show its `message`, write nothing, and stop. |

Never build a second hub, guess another project's code, or edit `projects.json` yourself.

## Shared writes

Every session writes the same journal files, so each change to them runs inside one lock. `workday.py` and `context.py --index-status` take the lock themselves. Add or change journal rows only with the edit tool, one row at a time; never read a journal file with a shell command or Python and write the whole file back. Two exceptions: a start that just created today's journal adds all its opening rows in one edit, and the close writes the day's template ([Workday across projects](#workday-across-projects) step 5). Your own edits to any journal file (`journal_dir`) follow these steps:

1. Run `{skill}/../../shared/pm_lock.py acquire --session {this session's name, else the skill name}` and keep its `token`.
   - `error` → handle it as in [Script errors](#script-errors); make none of the edits.
2. Read the journal file again, and base every edit on this new text, never on an earlier read. A row you planned to change that another session changed since your earlier read → keep their text and leave that row out.
3. Make the edits right away. Never hold the lock while waiting for the user, reasoning at length, or calling Notion or project-manager.
4. Run `pm_lock.py release --token {token}`.
   - `lock_lost` → the lock timed out and another session may have written. Run steps 1–2 again, check that each of your edits is still in the file, redo only the missing ones, then release.

## Workday across projects

In hub mode, whichever session says 上班 or 收工 runs the day for every registered project. Start Steps 5–7 and close Steps 4 and 6–9 follow this section in place of the single-project detail-sheet and Notion rules of [handoffs](handoffs.md#enabled-integrations); every other rule there (gates, screens, what is written) still applies, once per source.

### 1. Find today's sources

- Codes: `codes` from `workday.py briefing --rows` (start [Step 4](start.md); at close run it here with `--date {day}`), exactly as given (`a-EP-1` stays `a-EP-1`).
- At close, a **worked source** is a source that owns at least one `## 今日工作項目` row (by `rows`). Only worked sources get step 2; a project with only 明日待辦 rows is never a source of today's hours.
  - Exception: the user changes a sheet task's date in another project, or `sheet_dates` names one → before its schedule check, run `sources` again with that project's code added, then step 2 for it. It still gets no hours question.
- First run `{skill}/../../shared/pm_hub.py sync-tools`, and report each `turned_on` entry as in [Tool switches](#tool-switches).
- Run `{skill}/../../shared/pm_hub.py sources --date {day}` with the codes as a JSON list on stdin. `error` → [Script errors](#script-errors).
- Use its output for the rest of the flow:
  - `sources`: the projects involved today, each with `project_code`, `name`, `root_path`, `pm`, `notion`.
  - `unresolved`: codes that match no registered project. At close, send their rows to Notion unchanged; notion-projects asks about them. Never guess their project.
  - `disabled`: their rows stay in the journal only. The briefing's `attention` reports both `unresolved` and `disabled`; do not say them twice.
  - `not_to_notion`: codes whose rows are never sent to Notion.
  - `read_first`: projects whose detail sheet may hold an Epic added today for an `unresolved` code.
    - Run step 2 for each one not read yet in this flow and, on a same-day start, not in `pm-read`'s `read` list.
    - Then run `sources` again with the same codes and use the new output. Run this once; codes still unresolved stay unresolved.
    - A project read here that becomes a source keeps that read as its `pm`: its remaining step-2 entries run without another `pm.py tasks` call. A sheet already read in this flow is never read again.
  - `sheet_only`: projects that use the detail sheet but own no row yet, such as a new one. Start only: treat each as one more source in steps 2 and 3, so its tasks reach the briefing and Notion. At close, ignore it.

### 2. Detail sheet, one source at a time

- For each entry of `sources` with `pm` true (at close: each worked source):
  - Run `pm_settings.py get --key detail_sheet --start {root_path}`. Not `true` → say 「【詳細表】{name} 的專案設定沒有開詳細表，本次略過」 and skip this source.
  - Do the one sheet read of [handoffs](handoffs.md#project-manager-detail-sheet) with `--start {root_path}` (it says when to add `--plan`; "Notion off" there means this source's `notion` is false or Notion is not on for the hub); keep it as this source's `pm` for step 3 and for everything else this flow needs from the sheet. Then run `{skill}/../../shared/pm_hub.py learn-codes --code {project_code}` with that output on stdin.
  - Run the [project-manager](handoffs.md#project-manager-detail-sheet) entries with `--start {root_path}`. A row built from this source uses `{project_code}` from `sources`, so its 專案代號 is `{project_code}-{epic_id}`.
  - Start only: every call above succeeded → run `{skill}/scripts/workday.py pm-read-mark --code {project_code}`.
  - A failure → ask once 「【詳細表】{name} 讀取失敗，要再試一次嗎？」 (user 2026-12-12). 再試 → run this source's step 2 again once, before step 3. No, no answer, or it fails again → say 「【詳細表】{name} 讀取失敗，本次略過」 and go on with the next source. Never mark a failed read as read. Pass every source that failed or was skipped here to the briefing's `--sheet-failed`.
- Never run project-manager with `--start {hub.hub_root}`, and never for a project outside `sources`.
- Apply [journal-rules: Tool ownership](journal-rules.md#tool-ownership) to each source's rows with that source's own tools: detail sheet = read in this step, Notion = its `notion` flag and step 3.
- Close: check all sources' task hours together with one `workday.py check-task-hours` call against the day's hours.

### 3. Notion, one round for the whole hub

- Notion not on ([Paths and values](#paths-and-values)) → skip this step.
- Run `workday.py sync-claim --mode start|end --session {this session's name, else the skill name}`. Add `--date {day}` on a late close and `--again` on an update close.
  - `claimed` false, `status` running → say 「另一個視窗正在同步 Notion（{by}，{at} 開始），這次不再同步」. Skip the rest of this step.
  - `claimed` false, any other status → say 「今天的 Notion 同步已經跑過，這次不重跑」. Skip the rest of this step.
- Link first: for each source with `notion` true and `pm` false that owns a row being sent, run notion-projects' [hub link](../../notion-projects/references/hub-link.md) with `project_root` = `hub.hub_root`, its `project_code` and `name`, `timing: before_sync`.
  - Already linked → it returns at once without Notion. Show its `summary_line` unless the result is `linked`.
  - Not linked after it → its rows stay out of this round: show 「{name} 還沒連到 Notion，這些列這次不同步」, keep them in the journal, and never send them to the unknown-code question.
- Run the start or end sync of [handoffs](handoffs.md) with:
  - `project_root` = `hub.hub_root`;
  - `pm_sources` = `[{project_code, project_root, pm}]` for every source read in step 2 whose `notion` is true, always passed, as `[]` when none; `detail_sheet` = true when that list is not empty, otherwise false;
  - the rows, leaving out:
    - every row whose 專案代號 is in `not_to_notion`;
    - every row of a project left unlinked above;
    - every row of a source with `pm` true whose sheet was not read in step 2 (failed or skipped). A source without its PM data never syncs as a project without PM; show 「{name} 的詳細表沒讀到，這些列這次不同步」 and keep them in the journal.
- Then run `workday.py sync-finish --mode {same} --session {same} --result done`, or `--result failed` when the sync failed or stopped early.

### 4. Start: briefing and late sources

- The briefing of [start](start.md) Step 7 covers every enabled project, sources or not, with each one's newest handoff and decisions, and reports missing handoffs itself.
- Notion carried rows whose code is in neither `rows` nor `unresolved` → run `sources` again with only those codes, and run step 2 for its new PM sources only. Never run step 3 again.
- Same-day start (start Step 3 found today's journal):
  - Before step 2, run `{skill}/scripts/workday.py pm-read`. A source in its `read` list gets no project-manager call at all; run step 2 only for the others. The user said to read again (「重新讀取」) → run step 2 for every source.
  - A source not read again is shown from its cache, however old; never pass it to `--sheet-failed`.

### 5. Close: one write, missing handoffs

- Confirmation screen: one line for each source whose detail sheet was not read or whose rows will stay out of Notion, marked 未同步. Say nothing about the other sources; their Notion sync runs after the confirmation.
- Step 6 (write the journal; this replaces [Shared writes](#shared-writes) step 2's "leave that row out" for the close):
  - Keep the journal text the confirmation screen was built from. Run [Shared writes](#shared-writes) steps 1–2.
  - The file now differs from the kept text → release the lock, keep the newer rows, show only those rows (「確認後日誌又被改了：{row}：{old} → {new}」) and ask once to confirm them; then take the lock again, read again, and write.
  - Never write the confirmed draft over a row that changed after it was shown.
- 交接未齊: right before the confirmation screen, run `{skill}/../../shared/pm_hub.py handoff-missing --date {day}`. It counts the day's 今日工作項目 rows with a 狀態 and an 更新時間, the ones somebody worked on (hub included), and leaves out this session's own project, which Step 5 saves. Its `handoff_missing` not empty → add 「交接未齊：{codes}」 under 遇到什麼問題 in 今日工作歸納. Never build, change or pass this list yourself: `workday.py end` in Step 9 counts it again with the same script and records it. Never write another project's handoff.

## Tool switches

A project's detail-sheet or Notion switch in the registry is on only when that tool is ready to use: the detail sheet is on in the project's own settings, or the hub is bound to Notion. The script refuses anything else with `not_ready`.

- The user asks to use the detail sheet or Notion for a project (the project they name, else this folder's `hub.code`). The request is the confirmation; ask nothing more.
  - Run `{skill}/../../shared/pm_hub.py set-tools --code {code} --pm on` (detail sheet) or `--notion on` (Notion).
  - Notion for a project whose `pm_enabled` is false, with the hub already bound → before `set-tools`, run notion-projects' [hub link](../../notion-projects/references/hub-link.md) with `project_root` = `hub.hub_root`, its code and name, `timing: tool_on`. Show its `summary_line` unless the result is `linked`. Linked → run `set-tools`. Not linked → the switch stays off; stop.
  - Done → say 「已在中控打開 {name} 的{詳細表／Notion}，下次上班或收工起會一起處理。」
  - `not_ready` for the detail sheet → the switch stays off. Say 「{name} 還沒設定詳細表，先帶你設定。」 This session works in that project's folder → follow project-manager's own setup there now. Otherwise → ask the user to say 「開始專案管理」 in `{root_path}`. The next start or close turns the switch on once that setup is done.
  - `not_ready` for Notion → the switch stays off. Say 「中控還沒綁定 Notion，先帶你綁定。」 and follow notion-projects' binding with `--project-root {hub.hub_root}`. Once it succeeds in this conversation, run the hub link above when it applies, then the same `set-tools` command again.
- The user asks to stop using one → run `set-tools --code {code} --pm off` or `--notion off` and say so. Never turn a tool off on your own.
- Start and close run `sync-tools` first (see [Workday across projects](#workday-across-projects)). Each `turned_on` entry → add 「已在中控打開 {name} 的詳細表（專案裡已設定好）」 to 【要先處理】 at start or to the confirmation screen at close.
- The detail sheet turns on (`--pm on` or a `turned_on` entry) for a project whose code `notion_sync.py items --project-root {hub.hub_root}` lists → also say once 「{name} 之後以詳細表為準；Notion 上原本的專案和項目保留不動」.

## Registry changes

Only work-journal changes the registry or the hub setting, through `{skill}/../../shared/pm_hub.py`. Registering a folder or a worktree needs the user to confirm the exact values shown (start Step 1); tool switches follow [Tool switches](#tool-switches).
