# End Sync

#### Goal
- At workday end, push the confirmed work items, statuses, notes, and tomorrow's to-dos of one project to Notion after one user confirmation.
- Never write any journal file. Return status fixes; work-journal applies them.

#### Input (from work-journal, end of day)
```text
notion_sync_input:
  mode: end
  project_root: {PROJECT_ROOT}
  workday_date: {workday_date}           # the closed workday; differs from today on a late close
  detail_sheet: true|false               # "PM enabled" below; PM commands as in start-sync Input
  journal_items: [{order, insert, project, project_code, parent, name, status, due, note}]   # Step 4 confirmed; project / parent null = 「—」; project_code null when the journal has no 專案代號 column or the cell is 「—」; order = the 序 text ("1.2", "3", or null); insert true only when the AI placed a new item before existing ones
  tomorrow_todos: [{priority_rank, order, insert, project, project_code, parent, name, due, note}]  # Step 6 confirmed table rows
                                         # either list: optional rename_from = the old name of an item the user agreed to rename; clear_due true only when the user asked to remove the date
  priority_base: YYYY-MM-DD              # optional: the real closing day on a late close; absent = workday_date
  legacy: true|false                     # true when the workday journal uses the old 3-column / checkbox format
  prev_tomorrow_todos: [name]            # ## 明日待辦 of the journal dated before workday_date
  pm_sources: [{project_code, project_root, pm}]   # optional, hub mode only: several PM sources on this binding
```
- Input has `pm_sources` → also follow [pm-sources.md](pm-sources.md); it overrides only the PM steps it names.

#### Output
```text
notion_sync_result:
  status: synced | reconciled | unbound | pending | skipped
  summary_line: "【Notion】…"
  journal_carry_items: []
journal_status_fixes: [{name, status}]
journal_parent_fixes: [{name, parent}]   # classification changes the user made on the confirmation screen
tomorrow_order: [{rank, parent, name, priority, order, project_code?}]  # from plan; work-journal writes rank into 優先. project_code only when two rows share 母項目 + 項目 → match the row by it too
journal_order_fixes: [{project, parent, name, order, section}]  # plan's order_fills; section "today" → write order into that row's 序 in 今日工作項目 only, "tomorrow" → in 明日待辦 only
journal_code_fixes: [{old, new, name}]   # unknown_code option 2 (or a changed code in option 3): rewrite every row whose 專案代號 is old → 專案代號 new, 專案 name
journal_name_fixes: [{code, name}]       # project_name_mismatch: rewrite the 專案 cell of every row with this 專案代號 to name
```

#### Steps

- **Step 1｜Pull**
  - Run start-sync Step 1 as written in [start-sync.md](start-sync.md), with one difference:
    - Exit 3 on a bound folder → run `notion_sync.py defer --project-root {project_root} --input-file -` with this whole input as JSON on stdin, and return `status: pending`, `summary_line: "【Notion】無法連線 Notion，已保存今天的同步內容，下次開工補上"`. Stop.

- **Step 2｜Reconcile external changes**
  - Run start-sync Steps 2–4 (reconcile, missing tasks, new tasks) with `J` from `journal_items`. Accepted new tasks are tracked only; never add `journal_carry_items` in end mode.
  - Run those ops with `apply` right after the user answers, then run `replay`.
  - Overwrite the status of each affected item in `journal_items` with the decided `target_status`, and add the same fix to `journal_status_fixes`. Later steps compare against these updated statuses.
  - Re-read the state (read-only) for the updated `tasks`.

- **Step 3｜Build the plan**
  - Old-format input (`legacy: true`): pipe every name as a JSON list to `notion_sync.py parse-due --workday {workday_date}` and use the returned `name` and `due`; treat every row as `parent: null`.
  - PM enabled: run `pm.py tasks --json --with-epics --start {project_root}` once (reuse the result from Step 2 when it already ran) as `pm`; otherwise `pm: null`.
  - For each row with `parent: null` whose name matches no `tasks` key or alias exactly but is semantically close to one, plan a question `「{name}」是不是任務「{key}」？(y/n)`; ask these before the plan, and `y` → op `{"op":"add_alias","key","alias":<name>}` applied with `apply` right away.
  - Run `notion_sync.py plan --project-root {project_root} --workday {workday_date} --input-file -` with stdin `{"today": journal_items, "tomorrow": tomorrow_todos, "pm": pm, "legacy": legacy, "order_choice": null, "priority_base": priority_base}`. Pass `rename_from` and `clear_due` on the rows unchanged.
  - The script owns matching, parent status derivation, due changes, and priorities. It re-ranks every open item of the bound project and its sub-projects by date and lists the changed ones the journal has no row for in `priority_changes`; an item in both tables takes its 明日待辦 date. `rename_from` renames a sub-item, or a task Notion owns; never a PM task. An item's identity is its full path: 專案 ＋ 母項目 ＋ 項目. A row matches only the item on its own path; the script never moves or copies an item from another parent or project. Never add, drop, or edit its ops by judgment.
  - The script matches each row by `project_code` first (name ignored); only rows without a code fall back to the 專案 name. A code is never aliased.
  - Notices `unknown_code` (PM disabled, or hub mode; rows that carry a code) → before Step 4, first run `notion_sync.py idea-find --code "{code}"` for each, then ask once for all unknown codes (reply 「1」 or 「pm-agent:1, abc:4」):
    ```text
    專案代號「{code}」在這個資料夾沒有登記（{rows} 列）：
    1. Notion 上已有這個代號（{name}｜{status}）→ 登記為子專案
    2. 代號打錯 → 改成：{list of known codes with names}
    3. 建立新專案，代號就用「{code}」（格式不合或已存在時請改）
    4. 先不同步這幾列
    ```
    - Show option 1 only when `idea-find` returned `match: unique`; `{name}` and `{status}` come from that `idea-find` item.
    - Option 2's list: the bound project `{project_code}（{project_name}）` and each `sub_projects` entry `{code}（{name or key}）`.
    - `1` → status `構想中`: run the [ideas.md](ideas.md) `Start an idea` Step 4 confirmation (G3) and Step 5 (`activate --code`, then `adopt_project`); any other status: op `{"op":"adopt_project","name":<Notion name>,"project_page_id","code","icon"}` (`icon` from `notion_sync.py projects` for that code; null when none).
    - `2` → the user picks a known code → add `{old: <code>, new: <picked code>, name: <its name>}` to `journal_code_fixes` and change those rows' `project_code` and `project` in the input. No op.
    - `3` → op `{"op":"create_sub_project","name":<the rows' 專案 name>,"code":<code>}` (ask for a name first when the 專案 cell is empty or 「—」). Result `errors` with `invalid_code` or `code_exists` → say `代號「{code}」格式不合或已存在，請改一個`, retry with the new code, and add `{old, new, name}` to `journal_code_fixes`.
    - `4` → no op; those rows stay unsynced and are listed on the Step 5 screen.
    - Hub mode (input has `pm_sources`, even an empty list): option 3 reads `3. 這個專案還沒登錄到中控：請到該專案資料夾說「上班」完成登錄，下次同步就會帶上`. `3` → no op, like `4`. Never create a project in Notion for it.
    - Every option keeps the journal rows; only their code may change (option 2).
    - `apply` these ops, then run `plan` again with the updated input.
  - Notices `project_name_mismatch` → no question; add `{code, name: notion_name}` to `journal_name_fixes` and show the Step 5 提醒 line. The Notion project is never renamed.
  - Notices `pm_code_mismatch` (PM enabled only) → no question; routing follows PM. Show the Step 5 提醒 line.
  - Notices `new_project` (PM disabled only; rows without a code) → before Step 4, ask once for all unknown names:
    ```text
    🆕 專案「{name}」不在 Notion 上（{rows} 列）：
    1. 建立新專案（emoji 自動挑選）　2. 對應到既有專案　3. 歸到綁定的專案
    回覆格式：「1」或「旅遊:1, notion-sync:3」
    ```
    - `1` → op `{"op":"create_sub_project","name":<name>}`.
    - `2` → list `notion_sync.py projects` (`{icon} {name}`) and ask which one:
      - the bound project → op `{"op":"alias_project","name":<name>,"target":null}`;
      - a key of the state's `sub_projects` → op `{"op":"alias_project","name":<name>,"target":<key>}`;
      - any other Notion project → op `{"op":"adopt_project","name":<name>,"project_page_id","code","icon"}` with that project's listed values.
    - `3` → op `{"op":"alias_project","name":<name>,"target":null}`.
    - `apply` these ops, then run `plan` again with the same input. Rows of a name the user did not answer stay unsynced and are listed on the screen.
  - `order_conflicts` non-empty → the plan's `ops` are empty; write nothing. Before Step 4, ask once, one block per conflict:
    ```text
    ⚠️ 「{level.parent_key or 專案 level.project or 綁定專案}」底下序號重複：
       {order} {name}      ← one line per item
    1. 重新順編號（依目前號碼，同號依 journal 列序 → 1、2、3…）　2. 我自己改號碼　3. 維持原樣
    ```
    - `1` → run `plan` again with `"order_choice": "renumber"`.
    - `2` → the user gives new numbers; update those rows' `order` and run `plan` again (the check runs again).
    - `3` → run `plan` again with `"order_choice": "keep"`.
    - Keep the chosen `order_choice` in every later `plan` run of this sync (e.g. after `修改`).

- **Step 4｜Add the remaining ops**
  - Each name in `prev_tomorrow_todos` absent from both `journal_items` and `tomorrow_todos`, and a known task in `todo` → stale to-do; ask in Step 5: `保留` or no answer → no op; `刪除` → ask `確認刪除「{key}」？（會移到 Notion 垃圾桶，30 天內可還原）(y/n)` once; `y` → op `{"op":"trash_task","key"}`, anything else → no op. Then go on without showing the screen again.
  - Project summary, counted from `journal_items` after Step 2 fixes; a row with no status is not counted. `n_blocked` also counts the project's items that are `blocked` in the local state and have no status in `journal_items`: an item still waiting gets no row of its own. One pair per project with at least one row that has a status, counting only that project's rows: the bound project (no extra field), each sub-project (add `"sub_project": <key>`), or with PM each Epic (add `"epic_id"`) plus the bound project when standalone rows exist:
    - `{"op":"project_log","lines":["完成 {n_done}｜進行中 {n_doing}｜阻塞 {n_blocked}", "下一步：{first tomorrow_todos name or —}", <"{name}：{note}" for each item with a note>]}`
    - `{"op":"set_latest","text":"[{MM/DD}] 完成 {n_done}｜進行中 {n_doing}｜阻塞 {n_blocked}；下一步：{first tomorrow_todos name or —}"}`

  - Last, pipe the plan's ops followed by this step's ops as a JSON list to `notion_sync.py unwritten --project-root {project_root} --workday {workday_date} --ops-file -` (local, writes nothing). It returns `ops`: the ones Notion does not hold yet.
    - `ops` non-empty, or a list in the plan's `pm_writes` non-empty → Step 5 with the full screen; Step 6 still sends every op.
    - `ops` and every `pm_writes` list empty → an earlier close today already wrote all of it. Skip the full screen:
      - Open questions (notices `pm_status_hint`, `parent_close`, `project_close`, and stale to-dos) → show `Notion 沒有變動，只剩這幾項要你決定：` and only those lines, worded as in Step 5. An answer that writes something → Step 6 with only the writes of those answers. No such answer → as in the next line.
      - No open question, or none that writes → no `apply`; return `status: synced`, `summary_line: "【Notion】沒有變動"`, with `tomorrow_order` and the journal fixes as for `y` in Step 5.

- **Step 5｜Confirm once (G4)**
  - Render the plan's `tree`, `standalone`, and `notices` on one screen, grouped by each entry's `project` (heading `{icon} {project name}`; null = the bound project) when more than one project appears; omit empty sections; show statuses with zh-TW labels and priorities as 高／中／低:
    ```text
    📋 Notion 同步確認｜{project_code}｜{workday_date}

    {order} {parent}（{parent_status label}）{🆕 新母項目 when is_new}{｜改名 {old} → {new} when parent_rename}{｜截止 {old} → {new} when parent_due}{｜優先 {old} → {new} when parent_priority}
       ├ {order} {child name}  {改名 {old} → {new} when change.name}{（詳細表名稱不變） when change.name and PM enabled}  {old status} → {new status}｜截止 {old} → {new}｜優先 {old} → {new}  {（會新增到 PM） when child.pm_label}
       └ 🆕 {order} {child name}（{status label}，截止 {due}，優先 {priority}）{（自動編號） when the row is in order_fills}
    獨立項目：
       └ {order} {name}  {old} → {new}
    優先級更新 {n} 項（期限變近）：                                  ← priority_changes; no question
    - {order} {name}  {old} → {new}｜{MM/DD} 到期                     ← 「沒有日期」 when due is null
    序號變動（order_shifts：既有項目的號碼改變）：
    - {name}  {from} → {to}
    提醒：
    - 這幾項沒有對應的 PM Task：{names}                       ← notices no_pm_task
    - 「{parent}」journal 截止 {journal_due}，PM 為 {pm_due}，以 PM 為準  ← notices pm_due_conflict
    - 子項目已全部完成，要把 PM 的「{parent}」改成完成嗎？(y/n)  ← notices pm_status_hint
    - 「{parent}」的子項目快取未更新，這幾列本次未同步：{names}   ← notices cache_stale (run Step 1 `pull` again, then Step 3)
    - 「{parent}」底下已經有「{new}」，「{old}」這次不改名，其他變更照常  ← notices rename_conflict
    - 「{level.parent_key or 專案}」序號有跳號  ← notices order_gap
    - 「{name}」的序「{text}」看不懂，已自動編號  ← notices bad_order
    - PM 截止日格式無法辨識，已略過：{name}（{value}）            ← notices pm_due_unparsed (if present)
    - 專案代號 {code} 在 Notion 的名稱是「{notion_name}」，日誌寫「{journal_name}」，以代號為準  ← notices project_name_mismatch
    - 「{name}」的專案代號寫「{code}」，PM 對應的是「{expected}」，仍依 PM 歸類  ← notices pm_code_mismatch
    - 「{parent}」的子項目都完成了，要把母項目標成完成嗎？(y/n)  ← notices parent_close (one line each)
    - 專案「{name}」的任務都完成了，明天也沒有待辦，要標成結案嗎？(y/n)  ← notices project_close (one line each)
    待辦未處理：
    - {key}：保留 / 刪除？
    明日待辦排序（tomorrow_order）：
    {rank}. {order} {parent} ▸ {name}（優先 {priority}）
    PM 子任務：新增 {len(subtasks_new)}、更新 {len(subtasks_update)}   ← PM enabled only
    專案摘要：
    - {set_latest text}

    確認送出？(y / 修改 / 略過)
    修改範例：「把 {child} 移到 {parent}」「{child} 獨立」「{child} 改成 1.3」
    ```
  - `修改`:
    - Changing a 序 → update that row's `order` (`insert: true` when it must go before an existing item), run Step 3's `plan` again, and show the screen again.
    - Moving or detaching a row → change that row's `parent` (with PM, only to a PM Task title or null), run Step 3's `plan` again, add `{name, parent}` to `journal_parent_fixes`, and show the screen again. The row then syncs as a new item on its new path; an existing Notion item never moves. Tell the user once: 「Notion 上原本那筆不會搬，要搬請到 Notion 改母項目」.
    - Cancelling a task → after `確認刪除「{key}」？（會移到 Notion 垃圾桶，30 天內可還原）(y/n)` add `{"op":"trash_task","key"}`; then show the screen again.
  - Each `parent_close` line answered `y` → add that notice's `op` to the Step 6 ops (完成日 is written as for any item that becomes done). `n` or no answer → no op; the line returns at the next close while every sub-item stays done. A project whose last parent is closed this way is offered 結案 at the next close.
  - Each `project_close` line answered `y` → add `{"op":"set_project","sub_project":<project>,"project_status":"結案"}` to the Step 6 ops (leave out `sub_project` when `project` is null: the bound project). `n` or no answer → no op; the hint returns at the next close while the project stays all done.
  - `y` → go to Step 6. Return `tomorrow_order` to the caller so work-journal writes `rank` into the 優先 column, and the latest plan's `order_fills` as `journal_order_fixes` so it writes `order` into the 序 column of the section each entry's `section` names (`today` = 今日工作項目, `tomorrow` = 明日待辦), never into the other section.
  - `y` → also return `journal_code_fixes` and `journal_name_fixes` so work-journal rewrites the 專案代號 and 專案 cells.
  - `略過` → no `apply`; return `status: skipped`, `summary_line: "【Notion】本次略過"`, `journal_order_fixes: []`, `tomorrow_order: []` (the journal's 序 and 優先 stay as written). Still return `journal_code_fixes` and `journal_name_fixes`: they correct the journal, not Notion. `last_synced_at` stays unchanged, so the next sync raises the same changes again.

- **Step 6｜Write**
  - Run `notion_sync.py apply --project-root {project_root} --workday {workday_date} --ops-file -` with the plan's ops followed by the Step 4 ops.
  - PM enabled, after `apply`:
    - `pm_writes.subtasks_new` non-empty → new children for the detail sheet, added only through PM's own preview and approval:
      - Run `notion_sync.py pm-requests --input-file -` with `{"pm_new": <pm_writes.subtasks_new>, "pm": <pm>}` on stdin (no network). `status: pm_deferred` → tell the user `PM 資料不完整，這次先不建立 PM 子任務：{problems}` and skip the rest of this bullet (no PM preview, no `pm-links`); continue at the `pm_writes.subtasks_update` bullet.
      - `ambiguous` entries → tell the user `PM 已有多筆同名子任務，這次不連結：{parent_key} ▸ {title}`; they are not created.
      - `create` non-empty → write it as JSON to `{project_root}/.pm-agent/notion/pm-subtasks.json` and run `pm.py subtasks preview --items-file "{that file}" --start {project_root}` (writes nothing). Show its `items` as `{subtask_id} {title}（母任務 {task_id}）` and ask `要在專案管理表新增這些子任務嗎？(y / 略過)`.
        - `y` → `pm.py subtasks apply --items-file "{that file}" --start {project_root}`. `preview_stale` → rerun the preview and ask again. Report its `not_written` / `error` as `PM 未新增：{titles}`.
        - On 略過, nothing is written to the sheet; the Notion children stay without a PM link.
        - Delete the file afterwards.
      - Run `notion_sync.py pm-links --input-file -` with `{"pm_new": <pm_writes.subtasks_new>, "result": <the subtasks apply output, or {}>}` on stdin; run its `ops` plus `pm-requests`' `links` in one more `apply`.
    - `pm_writes.subtasks_update` non-empty → run once `pm.py update '<subtasks_update json list>' --start {project_root}`.
    - Each `pm_status_hint` the user answered `y` → add `{"id": task_id, "status": "Done"}` to that same `pm.py update` list.
    - A failed PM command → tell the user `PM 未更新：{ids}` and continue; never retry it automatically.
  - Failed writes are queued in `pending` by the script and replayed at the next start.
  - After every `apply` (including the extra ones above), show each item of the result's `warnings`: `PM 截止日格式無法辨識，已略過：{key}（{value}）`  ← warnings bad_due (the write went ahead without that date).
  - Ops listed in the result's `errors` (unknown task, invalid value, or a permanent Notion error such as `validation_error`) are not retried; tell the user `【Notion】未寫入：{key}（{error}）` for each.

- **Step 7｜Return**
  - `summary_line`: `【Notion】紀錄 {b}、狀態變更 {d}、新任務 {c}` (count sub-items and parents together); add `、{f} 筆寫入失敗，已排入下次重試` when `failed` > 0.
  - `status`: `reconciled` when the user answered a Step 2 gate, else `synced`.
