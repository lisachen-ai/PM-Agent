# Bind Project

#### Goal
- Bind the current folder to exactly one project in the Notion 專案資料庫. The script writes the folder's settings (`project_code`, `notion_project_id`) and its sync state `{PROJECT_ROOT}/.pm-agent/notion/state.json`; you never edit either file.
- Run this flow only when the user asks (「綁定 notion」, 改綁, 改代號). Never start it from a workday start or end: an unbound folder simply does not sync.

#### Inputs
- `PROJECT_ROOT` = the folder the user is working in; `folder_name` = its basename.
- `{skill_dir}` = this skill's directory; the script is `{skill_dir}/scripts/notion_sync.py`; the shared settings tool is `{skill_dir}/../../shared/pm_settings.py`. Quote every value you pass.

#### Steps

- **Step 1｜Check setup**
  - Run `notion_sync.py status`. `credentials` not `ready` or `template_ready: false` → say `Notion 還沒設定完成，要先設定嗎？（設定／取消）`; 設定 → [init.md](init.md). Return `status: skipped`. Stop.
  - Run `notion_sync.py check`. Exit 3 → return `status: pending`, `summary_line: "【Notion】無法連線 Notion，稍後再綁定"`. Stop. `unauthorized` / `home_not_shared` → [init.md](init.md) Step 2 / Step 3.

- **Step 2｜Read this folder (read-only)**
  - Run `pm_settings.py paths --start "{PROJECT_ROOT}"`.
    - `project_root` is null or equals `PROJECT_ROOT` → own folder. Run `pm_settings.py get --key project_code --start "{PROJECT_ROOT}"` → `local_code` (null when not set).
    - `project_root` is another folder (an outer project) → nested folder: `outer_root` = that folder, `local_code` = null. Run `pm_settings.py get --key project_code --start "{outer_root}"` → `outer_code`, for display only. Binding here creates this folder's own settings and journal; never change anything in `outer_root`.
  - An existing `local_code` is the shared project code (set by project-manager or an earlier binding). Never propose another code for this folder; a Notion project with a different code needs a code change (Step 6).

- **Step 3｜List projects**
  - Run `notion_sync.py projects`. Mark a project whose `code` equals `local_code` (or, without one, `folder_name`) as 建議. Include `構想中` projects and show each project's status.

- **Step 4｜Choose (H1)**
  - Ask once (nested folder: put the nested notice below on the first line):
    ```text
    這個資料夾要對應 Notion 的哪個專案？
    1) {icon or —} {name}（{code}｜{domain}｜{status}）{建議}
    2) ...
    N. 建立新專案
    0. 此資料夾不同步
    ```
  - Nested notice: `外層資料夾「{outer_root basename}」已綁定專案「{outer_code}」；這個資料夾會建立自己的綁定，之後也會有自己的日誌，外層不受影響。`
  - A number → Step 5 with that project. `N` → Step 7. `0` → Step 8.

- **Step 5｜Bind an existing project (H3/H4)**
  - Run `notion_sync.py bind-preview --project-root "{PROJECT_ROOT}" --code "{code}"` (use `--page-id "{page_id}"` instead when the listed code is empty). It writes nothing.
  - `status: ok` → show one screen:
    - `綁定到：{selected.name}（{target_code}）`.
    - Each `changes` entry in plain zh-TW: `state` → `建立本資料夾的同步紀錄`; `settings` → `本資料夾設定：專案代號 {project_code}／啟用 Notion 同步` (only the keys present).
    - `outer_binding` present → the nested notice from Step 4 (name `outer_binding.project_code`) and `此資料夾將另有日誌`.
    - `requires_rebind: true` → `這個資料夾原本綁定其他專案；改綁後，尚未送出的舊同步內容只留在本機紀錄，不會送到新專案。`
    - A `構想中` target → ask in the same screen `① 只綁定，保留構想中 ② 綁定並啟動，改為進行中 ③ 取消`; choice ② also asks the domain (when `未分類` or empty, from the configured categories) and the emoji as in [ideas.md](ideas.md).
    - Otherwise ask `確認綁定嗎？（確認／換專案／取消）`.
  - `status: code_mismatch` → say `這個資料夾的專案代號是「{local_code}」，Notion 專案的代號是「{selected.code}」。兩邊要一致才能綁定。（把 Notion 代號改成 {local_code}／換專案／取消）`. 改 → Step 6 with `--page-id "{target_page_id}"` and `--code "{local_code}"`.
  - `status: unsafe_code` → say `Notion 專案代號「{selected.code}」含有不能當本機代號的字元，需要換一個新代號（英文、數字、- 或 _）。` Ask for the new code, then Step 6 with `--page-id`.
  - Approved → run `notion_sync.py bind-apply --project-root "{PROJECT_ROOT}" --approved-file -` with the exact `bind-preview` JSON on stdin; add `--confirm-rebind` only when `requires_rebind: true` and the user approved the rebind line.
    - Choice ② → after a successful bind-apply, run `notion_sync.py activate --project-root "{PROJECT_ROOT}" [--domain "{confirmed domain}"] [--icon "{confirmed emoji}"]`.
  - Errors: `approval_stale` or `page_changed` → rerun `bind-preview` and show the new screen; `code_not_unique` → say `Notion 上代號「{code}」不是唯一的，請到專案資料庫修正「專案代號」後再綁定`, return `status: skipped`, stop; `rebind_not_confirmed` → ask the rebind line again.
  - Go to Step 9.

- **Step 6｜Change a Notion project code (H9)**
  - Folder already bound → `notion_sync.py code-change-preview --project-root "{PROJECT_ROOT}" --code "{new code}"`. Folder not bound yet → add `--page-id "{page_id}"`.
  - Show `old_code` → `new_code`, every `pages` entry (`selected` = the project page, `epic` = an Epic page derived from it), every `skipped` page with its reason, and each `local` change. Ask `確認改代號嗎？只會改這些頁面的「專案代號」欄。（確認／換專案／取消）`.
  - Preview errors: `pm_code_established` → `這個資料夾的代號已由專案管理表建立，Notion 代號只能改成「{local_code}」。`; `code_exists` → `代號「{new code}」已被其他專案使用，請換一個。`; `unsafe_code` → ask for another code; `no_change` → nothing to do; `code_change_in_progress` → rerun the preview: it lists only the pages not yet changed.
  - Approved → `notion_sync.py code-change-apply --project-root "{PROJECT_ROOT}" --approved-file -` with the exact preview JSON on stdin.
    - `status: changed` on an unbound folder → rerun Step 5's `bind-preview` with the same page.
    - `status: changed` on a bound folder → report `changed`; done.
    - `approval_stale` → rerun the preview. `update_not_verified` or another failure → say `改代號沒有全部完成，此資料夾的 Notion 同步先暫停；重新預覽後只會補改還沒改的頁面。` and stop.

- **Step 7｜Create a project (H6)**
  - Code: `local_code` when set (fixed; do not ask). Otherwise propose `folder_name` lowercased with spaces turned into hyphens; the user may change it (English letters, digits, `-` or `_`).
  - Categories: `pm_settings.py get --key notion.domains` (default `工作、接案、個人、生活`).
  - Ask in one screen (nested folder: the nested notice first): `新專案：名稱「{folder_name}」、代號「{code}」、領域 {numbered categories}，請選領域或修改名稱／代號；emoji 會依領域自動挑選，也可以直接指定一個。確認後才會在 Notion 建立。`
  - Approved → `notion_sync.py bind --project-root "{PROJECT_ROOT}" --create --code "{code}" --name "{name}" --domain "{domain}" [--icon "{emoji}"]`. Never put the emoji in `--name`.
  - Exit 2 `code_exists` → say `代號「{code}」已存在，請改用綁定既有專案` and return to Step 4. `icon_taken` → `「{emoji}」已被其他專案使用，請換一個`; `icon_reserved` → `💡 保留給構想，請換一個`; ask again. `missing_code` / `missing_name_or_domain` → ask the screen again.
  - Go to Step 9.

- **Step 8｜This folder does not sync**
  - Folder never bound → ask `確認此資料夾不同步 Notion 嗎？只影響這個資料夾，不會刪 Notion 上的資料。（確認／取消）`; on 確認 run `notion_sync.py bind --project-root "{PROJECT_ROOT}" --disable` and return `status: unbound`, `summary_line: "【Notion】此資料夾不同步"`.
  - Folder already bound (`already_bound`) → say `這個資料夾已綁定 Notion（{project_code}）。目前版本還不能停用已綁定的資料夾；可以改綁到其他專案，或在每次同步時選「略過」。請不要手動刪除 .pm-agent 裡的檔案。` Return `status: skipped`. Stop.

- **Step 9｜Confirm**
  - A result with `status: partial` → the binding was saved but activation was not: show its error, and after approval retry only `activate --project-root "{PROJECT_ROOT}" [--domain …] [--icon …]`; never rebind. On `icon_taken` / `icon_reserved` ask another emoji; on `activation_domain_required` get a concrete domain first. Preserve an existing concrete domain.
  - Tell the user `【Notion】已綁定專案「{icon} {name}」：https://www.notion.so/{project_page_id without dashes}` (omit `icon` when null). For a bound existing project without an emoji, add `這個專案還沒有 emoji，可以在 Notion 頁面上自己加。`
  - An idea started in a folder already bound to another project is not bound here; it becomes a sub-project through [ideas.md](ideas.md) `Start an idea`.
  - Return to the caller. The next workday start pulls the project; on a project that already has tasks, every task comes back as new and is offered in start-sync Step 4.

#### Project state fields (`.pm-agent/notion/state.json`, written only by the script)

| Field | Meaning |
|---|---|
| `enabled` | `false` = the user declined; never ask again for this folder |
| `project_code`, `project_page_id` | the bound Notion project; mirrors the settings `project_code` / `notion_project_id` |
| `project_name` | the bound project's Notion 專案名稱; written at binding, refreshed by every `pull` |
| `revision` | increases on every save; previews record it so a stale approval is refused |
| `last_synced_at` | UTC time the last `apply`/`replay` finished |
| `tasks[]` | `{key, aliases, page_id, pm_task_id, epic_id, due, status, priority, order, last_log_date, subitems}`, parents (top-level tasks) only; `subitems` = `[{name, page_id, status, due, priority, order, pm_subtask_id, last_log_date}]`, rebuilt from Notion by every `pull`; `order` = Notion 「順序」 (parent / standalone: number in its project; sub-item: number in its parent) |
| `pm_source` (in a `tasks[]` entry) | the PM source project code of a PM-linked parent; missing = the binding's own `project_code` (old state reads as is) |
| `pm_epics` | Epic projects: key = `epic_id` for the binding's own source, `{source}/{epic_id}` for another PM source ([pm-sources.md](pm-sources.md)) |
| `pm_seeded_at`, `pm_sources_seeded` | first PM import done: the binding's own source / `{source: date}` for other sources |
| `pending[]` | failed write ops, or `{deferred_end_input}` |
| `archived_pending[]` | pending ops of a previous binding, kept locally after a rebind and never sent |
| `code_change` | present while a project-code change is half done; normal sync waits |
| `unresolved[]` | task keys the user chose 「這次先不處理」 |
| `ignored_pages[]` | Notion task pages the user declined to track |
| `project_log_date` | last date written to the project page 進度紀錄 |
| `domain` | 領域 of the bound project, read once when the first Epic project is created |
| `pm_epics` | detail sheet on: `{epic_id: {project_page_id, name, due, project_status, log_date}}`, one Notion project per Epic |
| `sub_projects` | detail sheet off: `{專案名稱: {project_page_id, code, icon, aliases, name, log_date}}`, one Notion project per journal 專案 name; `code` is the identity journal rows match by; `name` = its Notion 專案名稱, refreshed by every `pull`. An idea started in this folder is registered here: see [ideas.md](ideas.md) `Start an idea` |
| `project_aliases` | journal 專案 names that mean the bound project |
| `order_field` | `false` = the 任務資料庫 has no 「順序」 property yet (set by `pull`); orders are then neither read nor written |
| `pm_seeded_at` | detail sheet on: workday of the first full sheet → Notion creation; empty = not yet |
