# Start Sync

#### Goal
- At workday start, detect Notion changes made since the last sync, reconcile them with work-journal and PM, and return a one-line summary plus items to carry into today's journal.
- Never write any journal file. Return data only; work-journal writes it.

#### Input (from work-journal, start of day)
```text
notion_sync_input:
  mode: start
  project_root: {PROJECT_ROOT}
  workday_date: {TODAY}
  detail_sheet: true|false             # the project-manager detail sheet is enabled for this folder
  journal_items: [{project, project_code, parent, name, status, due, note}] # previous journal's ## 今日工作項目; project / parent null = 「—」 (always null for an old-format journal); project_code null when the journal has no 專案代號 column or the cell is 「—」
  pm_sources: [{project_code, project_root, pm}]   # optional, hub mode only: several PM sources on this binding
```
- Input has `pm_sources` → also follow [pm-sources.md](pm-sources.md); it overrides only the PM steps it names.
- "PM enabled" below means `detail_sheet: true`. PM is reached only as `python3 {skill_dir}/../project-manager/scripts/pm.py <command> --start {project_root}`, with the commands named in these references; never read project-manager's settings, connection file, or cache.

#### Output
```text
notion_sync_result:
  status: synced | reconciled | unbound | pending | skipped
  summary_line: "【Notion】…"
  journal_carry_items: [{order, project, project_code, parent, name, status, due, note}]   # project + project_code: see the rule below; order: 序 text or null
journal_order_fixes: [{project, project_code, parent, name, order, section}]   # 序 values for today's journal rows (Notion edits, initial numbering, renumbering); section is always "today" in start mode
```

#### Project name and code of returned rows
- Fill both `project` and `project_code` of every `journal_carry_items` and `journal_order_fixes` entry with real values, the bound project included; work-journal writes both cells.
  - Bound project (cached task `project` null) → `project_code` = the state's `project_code`; `project` = `project_name` (the code when it is null).
  - Sub-project (cached task `project` = a `sub_projects` key) → that entry's `code` and `name` (the key when `name` is missing).
  - PM enabled, item under an Epic → the Epic project: `project_code` = `{project_code}-{epic_id}`, `project` = the Epic name; an item without an Epic → the bound project.
  - An order fix for an existing journal row → copy the row's own `project_code` when it has one.

#### Steps

- **Step 1｜Pull**
  - Convert `journal_items[].status` to internal keys per [status-map.md](status-map.md).
  - Run `python3 {skill_dir}/scripts/notion_sync.py pull --project-root {project_root}`.
    - `{"status":"disabled"}` → return `status: unbound`, `summary_line: "【Notion】此專案不同步"`. Stop.
    - Exit 2 `not_bound` → return `status: unbound`, `summary_line: "【Notion】此資料夾尚未綁定 Notion；要同步請說「綁定 notion」"`. Never start binding from a workday flow. Stop.
    - `{"status":"code_mismatch_pending"}` → return `status: skipped`, `summary_line: "【Notion】本資料夾的專案代號兩邊不一致（同步紀錄 {state_code}／設定 {settings_code}），Notion 同步先暫停；日誌照常"`, and after the briefing ask `要以哪個代號為準？（{state_code}／{settings_code}／之後再說）`. Run `notion_sync.py code-resolve --project-root {project_root} --code "{chosen}"`: `resolved` → sync resumes at the next start; `needs_code_change` → [bind-project.md](bind-project.md) Step 6; `pm_code_established` → say `這個代號已由專案管理表建立，只能選 {settings_code}。` Stop.
    - Exit 2 `code_change_incomplete` → return `status: skipped`, `summary_line: "【Notion】改代號還沒完成，同步暫停；請說「改專案代號」重新預覽補完"`. Stop.
    - Exit 2 `binding_mismatch` or `activation_unknown` → return `status: skipped`, `summary_line: "【Notion】本資料夾的綁定紀錄不一致，本次略過；請說「綁定 notion」重新確認"`. Never edit the files. Stop.
    - Exit 2 `state_corrupt` → return `status: skipped`, `summary_line: "【Notion】同步紀錄檔格式錯誤，本次略過同步，請說「綁定 notion」處理"`. Never overwrite the file. Stop.
    - Exit 2 `connection_missing`, `connection_placeholder`, `connection_unreadable`, `settings_error`, or another setup code → return `status: skipped`, `summary_line: "【Notion】Notion 連線尚未設定完成，本次略過；請說「設定 Notion」"`. Stop.
    - Exit 3 → return `status: pending`, `summary_line: "【Notion】無法連線 Notion，下次開工再補同步"`. Stop.
  - Read the state (read-only) for the cached `tasks`; `pull` has already rebuilt each task's `subitems` from Notion.
  - PM enabled: run `pm.py tasks --json --with-epics --start {project_root}` once as `pm` (never `--mine`); reuse it in every later step. If it fails, skip Step 4.5 and add `PM 狀態讀取失敗，本次未比對 PM` to the summary.
  - PM enabled and the state has `pm_seeded_at` → run `notion_sync.py pm-diff --project-root {project_root} --workday {workday_date} --input-file -` with `pm` on stdin now (read-only); Step 2 uses its `sub_changed_pm` and Step 4.5 shows its `screen`. Show each of its `notices` (and `pm-seed`'s) as `PM 截止日格式無法辨識，已略過：{name}（{value}）`  ← notices pm_due_unparsed.

- **Step 1.5｜Execution order (順序)**
  - `order_field_missing: true` → ask once:
    ```text
    Notion 任務資料庫還沒有「順序」欄位，要加上嗎？加上後母項目與子項目會依執行順序排列，不再依名稱排。(y/n)
    ```
    - `y` → run `notion_sync.py ensure-order-field`, tell the user `請在 Notion 任務資料庫的視圖（含子項目展開的視圖）把排序改成「順序」遞增；這一步程式無法代做。`, then run Step 1 `pull` again.
    - `n` → skip the rest of this step; ask again at the next start.
  - `order_init` present → initial numbering; do it before every later step:
    - Start from its `screen` (the script's baseline: due date first, then creation time; existing numbers kept).
    - Adjust only by this principle, changing as few numbers as possible: an item another item depends on goes first (B cannot be done without A → A before B); otherwise the clearly higher-priority item goes first (explicit or earlier due date, clearly more important); otherwise keep the baseline. Never create duplicates in one level.
    - Ask once:
      ```text
      🔢 初始化執行順序｜{project_code}
      {order} {parent ▸}{name}         ← one line per screen entry, grouped by project when 2+
      我調整的地方：
      - {name}：{baseline} → {new}（{reason}）   ← omit the section when none
      確認寫入 Notion？(y / 修改 / 略過)
      ```
    - `y` → keep the `ops` with each adjusted `order` value replaced (the AI's and the user's adjustments) as `init_ops`; write nothing yet. `修改` → change numbers and show again. `略過` → no op (`init_ops: []`); offered again at the next start.
  - `order_changed` non-empty → no question; add each to `journal_order_fixes` with `section: "today"` (`order` = the new number with its parent's number, e.g. `1.3`) and show `Notion 改了順序：{order} {name}` in the summary. An entry with `parent_key: null` is a 母項目 or standalone item: for a 母項目, add a fix for every journal row under it with the new prefix (`3.1`, `3.2`…), so the old prefix never renumbers it back at end of day. An entry with a `project` field is a task whose name another project also uses: its journal rows are the ones of that project (null = the bound project), with 母項目 = `parent` when present instead of `parent_key`.
  - `order_conflicts` non-empty → ask once, one block per conflict, with the end-sync duplicate screen ([end-sync.md](end-sync.md) Step 3):
    - `1` → add that conflict's `level` to `renumber`; write nothing yet.
    - `2` → the user gives numbers → append ops `{"op":"set_sub","parent_key","name","order"}` (or `{"op":"set_parent","key","order"}` for the top level) to `init_ops` (a later op for the same item wins); after the `order-merge` write below, run Step 1 `pull` again to check for duplicates.
    - `3` → no op.
  - `init_ops` or `renumber` non-empty → run once `notion_sync.py order-merge --project-root {project_root} --input-file -` with stdin `{"init_ops": init_ops, "renumber": renumber, "baseline": <order_init.ops exactly as pull returned them, or []>}` (read-only). It renumbers each chosen level from the confirmed init numbers (blanks placed as in the `renumber_ops` preview) and returns one op per item. `apply` its `ops` in one call and add each of its `fixes` to `journal_order_fixes` (they already include the new prefix for every sub-item under a 母項目 whose number changed). Never `apply` `order_init.ops` or `renumber_ops` directly; `renumber_ops` only preview the script baseline.
    - Exit 2 `baseline_missing` → `baseline` was left out or changed: resend with `baseline` = pull's `order_init.ops` exactly as returned.

- **Step 2｜Reconcile known tasks and sub-items (G2)**
  - Build triples for every key in the pull result's `changed` and `unresolved`, and for every sub-item in `sub_changed` and (PM enabled) `pm-diff`'s `sub_changed_pm` from Step 1, with `J` from `journal_items`, and run [reconcile.md](reconcile.md). It executes its Notion and PM writes right after the user answers.
  - Append each returned journal fix to `journal_carry_items` with its `parent` (null for a top-level task), `due` from the cache, and `note: "同步自 Notion/PM"`.

- **Step 3｜Missing tasks (G3b)**
  - For each entry in `missing`, ask once for all:
    ```text
    任務「{key}」在 Notion 找不到了（可能被刪除或移出專案）：
    1. 重新綁定到其他任務　2. 建立新任務　3. 從追蹤移除
    回覆格式：「全部 3」或「1:2, 2:3」
    ```
  - `1` → show the `new` list from Step 1 and ask which one; op `{"op":"rebind","key","page_id","project","order","order_unknown"}` (`project`, `order` and `order_unknown` copied from that `new` entry; omit the ones it lacks) and remove that page from Step 4's list.
  - `2` → op `{"op":"untrack","key"}` then `{"op":"create_task","key","name","project","status":<cached status>,"source":"journal","subitems":[]}` (`name` and `project` copied from the cached task; omit the ones it lacks or that are null).
  - `3` → op `{"op":"untrack","key"}`.

- **Step 4｜New tasks created in Notion (G3)**
  - If `new` is non-empty, ask once:
    ```text
    Notion 上有新增的任務：
    1) ［{project name}］{name}（{status label}）
    要加入今天的工作項目並開始追蹤嗎？回覆「全部」「1,3」或「不要」
    ```
    - `［{project name}］`: shown only when the state has `sub_projects`. Take the name from the `new` entry's `project` by the rule in [Project name and code of returned rows](#project-name-and-code-of-returned-rows); an entry without `project` belongs to the bound project.
  - Accepted → op `{"op":"track","page_id","key":<name>,"status","project","order","order_unknown"}` (`project`, `order` and `order_unknown` copied from the `new` entry; omit the ones it lacks); append `{project, project_code, parent: null, name, status, due: null, note: "同步自 Notion"}` (`project` and `project_code` by that same rule) to `journal_carry_items`.
  - Declined → op `{"op":"ignore","page_id"}` so it is never offered again.

- **Step 4.5｜PM → Notion (G5 / G6, PM enabled only)**
  - The state has no `pm_seeded_at` → run `notion_sync.py pm-seed --project-root {project_root} --workday {workday_date} --input-file -` with `pm` on stdin; show its `notices` as `PM 截止日格式無法辨識，已略過：{name}（{value}）` (pm_due_unparsed), then ask once:
    ```text
    📋 PM → Notion 初次建立｜{pm.project_name}
    新專案（Epic）{n} 個：
    - {name}（截止 {due}）
    新母項目（Task）{m} 個：
    - {epic} ▸ {name}（{status label}，截止 {due}，優先 {priority}）
    既有子任務 {subs} 個一起建立
    每個新專案的 emoji 自動挑選，之後可在 Notion 更換
    確認建立？(y / 略過)
    ```
    - `y` → `apply` the returned `ops` as one batch. `略過` → no op; ask again at the next start.
  - Otherwise use the Step 1 `pm-diff` result; when `screen.new`, `screen.changed`, `screen.epic_done`, or `screen.sub_new` is non-empty, ask once:
    ```text
    📋 PM → Notion 更新
    新增：
    - {kind 專案/母項目}：{name}（截止 {due}）
    變更：
    - {name}：{field} {old} → {new}
    Epic 已完成：
    - 要把 Notion 專案「{name}」改成結案嗎？(y/n)
    PM 新增的子任務（要帶進今天的 journal 嗎？）：
    1) {parent_key} ▸ {name}（{status label}）
    確認？回覆「y」或「y, 子任務 1,3」
    ```
    - Also list reconcile's `pm_revert` items under 變更 (`{key}：Notion {N} → PM {P}`); show the G6 screen whenever any of these exist, even when `pm-diff` found nothing.
    - `y` → `apply` the returned `ops` and the `pm_revert` ops, plus each accepted `epic_done[].op` and `sub_new[].op`; append each accepted sub-task to `journal_carry_items` as `{parent: parent_key, name, status, due, note: "同步自 PM"}`.

- **Step 4.6｜Sub-items added directly in Notion**
  - If `sub_new` from Step 1 is non-empty, ask once:
    ```text
    Notion 上有新增的子項目：
    1) {parent_key} ▸ {name}（{status label}）
    要加入今天的工作項目嗎？回覆「全部」「1,3」或「不要」
    ```
  - Accepted → append `{parent: parent_key, name, status, due, note: "同步自 Notion"}` to `journal_carry_items`. They are already in the cache; no op. With PM enabled, they become PM subtasks at the next end-of-day plan.

- **Step 5｜Write, replay, deferred inputs**
  - Run `notion_sync.py apply --project-root {project_root} --workday {workday_date} --ops-file -` with the Step 3–4 ops (Step 4.5 applies its own ops right after its gate) (an empty list `[]` when there are none; this also records `last_synced_at`).
  - After every `apply` in this flow (Step 4.5 and Step 5), show each item of the result's `warnings` as `PM 截止日格式無法辨識，已略過：{key}（{value}）`  ← warnings bad_due.
  - Run `notion_sync.py replay --project-root {project_root} --workday {workday_date}`. It runs after pull and reconcile so a replayed write cannot hide an external change.
  - Run `notion_sync.py pending-inputs --project-root {project_root}` (read-only). For each returned input, run [end-sync.md](end-sync.md) Steps 3–7 with it, including its confirmation screen.
  - Only after every returned input reached end-sync Step 6 (`apply` exited 0) or the user chose `略過` for it, run `notion_sync.py clear-inputs --project-root {project_root}`. If any of them stopped early, do not clear; they are offered again at the next start.

- **Step 6｜Return**
  - `summary_line`: `【Notion】已同步` when nothing changed; otherwise `【Notion】處理 {n} 筆差異、新增追蹤 {m} 筆`; add `、PM 更新 {p} 筆` when Step 4.5 applied ops; add `、{f} 筆寫入失敗，已排入下次重試` when any `apply`/`replay` reported `failed`; add the PM warning line from reconcile when present.
  - `status`: `reconciled` when the user answered any gate, else `synced`.
