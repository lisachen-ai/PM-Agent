# Reconcile

#### Purpose
- This file is the only definition of how work-journal (J), project-manager (P), and Notion (N) statuses are compared, how the user is asked, and which option is recommended.
- start-sync and end-sync call this file; they never restate these rules.

#### Inputs
- A list of triples, one per task or sub-item: `{key, J, P, N, n_changed_externally}`; a sub-item's `key` is `{parent_key} ▸ {name}` and it also carries `parent_key`, `name`, `pm_subtask_id`.
  - `J`, `P`, `N` are internal keys from [status-map.md](status-map.md), or `null` when the source has no value.
  - `J` source: in start mode, the previous journal's `## 今日工作項目`; in end mode, the items work-journal confirmed at the close. When the task is absent from that journal, use the task's cached `status` in the state.
  - `J` for a sub-item: the journal row with the same `parent` and `name`; else the sub-item's cached `status`.
  - `P` source: the `pm` result from start-sync Step 1 (`pm.py tasks --json --with-epics --start {project_root}`); a task matched by `pm_task_id` in `pm.tasks`, a sub-item by `pm_subtask_id` in `pm.subtasks`. `P` is `null` when PM is not enabled, there is no id, or the PM status is unknown.
  - `N` and `n_changed_externally`: from the `pull` result. A key in `changed` → `N` = its `current`, `n_changed_externally` = true. A key in `unresolved` → `N` = its `current`, `n_changed_externally` = false. A sub-item in `sub_changed` → `N` = its `current`, true. A sub-item only in `sub_changed_pm` → `N` = its cached status, false. Otherwise `N` = the cached `status`, false.
- PM-enabled parents (tasks with `pm_task_id`) never enter the triples: PM is authoritative for them. When such a parent is in `changed` and `P` is not null, return `{"op":"set_parent","key":"{key}","status":<P>}` as a `pm_revert` item to the caller instead of applying it; start-sync Step 4.5 lists it under 變更 and applies it only when the user answers `y` at G6. `P` null (PM read failed) → no op.

#### Steps

- **Step 1｜Read PM once**
  - Only when PM is enabled: use the caller's `pm` result; run `pm.py tasks --json --with-epics --start {project_root}` only when the caller has none.
  - If it fails or prints invalid JSON: set every `P` to `null` and add this line to the result summary: `PM 狀態讀取失敗，本次未比對 PM`.

- **Step 2｜Find mismatches**
  - For each triple, compare only non-null values.
  - Mark a task as mismatched when two non-null values differ.
  - A task with `n_changed_externally` true and no mismatch (the user changed Notion to match the journal) → add op `{"op":"set_status","key":"{key}","status":"{N}"}` (for a sub-item `{"op":"set_sub","parent_key","name","status":"{N}"}`) without asking, so the cache stops reporting it as changed. Skip every other matching task silently.

- **Step 3｜Pick the recommended option per task**
  - If `n_changed_externally` is true and `N` differs from another value → recommend `3`（以 Notion 為準）. The user's own Notion edit counts as new progress.
  - Otherwise → recommend `1`（以 journal 為準）; if `J` is null, recommend `2`（以 PM 為準）.

- **Step 4｜Ask once for all mismatches**
  - Show one prompt for all mismatched tasks. Never ask task by task in separate turns.
  - PM-enabled layout:
    ```text
    ⚠️ 狀態不一致（{n} 筆）
    1) {key}：journal={J}｜PM={P}｜Notion={N}　建議：{option}
    2) ...
    選項：1. 以 journal 為準　2. 以 PM 為準　3. 以 Notion 為準　4. 這次先不處理
    回覆格式：「全部 1」「全部照建議」或「1:3, 2:1」
    ```
  - PM-disabled layout: omit `｜PM=`, and offer only options `1`, `3`, `4`.
  - Show statuses to the user with zh-TW labels: `todo`=待辦, `doing`=進行中, `blocked`=阻塞, `done`=完成, `null`=—.

- **Step 5｜Produce decisions**
  - Output `decisions: [{key, winner: journal|pm|notion|skip, target_status}]`.
  - `skip` → `target_status: null`; no status write for that task; add op `{"op":"unresolve","key":"{key}"}` so the next sync compares it again even without a new edit.
  - Any other decision → add op `{"op":"resolve","key":"{key}"}`.

- **Step 6｜Execute right after the user answers**
  - The user's answer in Step 4 is the confirmation for these writes; do not ask again later.
  - Notion: add op `{"op":"set_status","key":"{key}","status":"{target_status}"}` for each non-skip decision where `target_status` differs from `N` or from the cached `status`; for a sub-item use `{"op":"set_sub","parent_key","name","status":"{target_status}"}`.
    - Sending it when only the cache differs (the user changed Notion) keeps the state in step and writes 完成日 on a first move to done.
  - Sub-item `skip` → no op and no `unresolve`; the cache keeps its old status, so the next `pull` reports it again.
  - Run all ops from Steps 5–6 in one call: `python3 {skill_dir}/scripts/notion_sync.py apply --project-root {project_root} --workday {workday_date} --ops-file -` with the ops JSON list on stdin.
  - PM writes: for each decision where PM is enabled and `P != target_status`, collect `{"id": pm_task_id or pm_subtask_id, "status": <PM status for target_status>}` and run once: `pm.py update '<json list>' --start {project_root}`. If it fails, report `PM 狀態未更新：{ids}` and continue.
  - Journal fixes: for each decision where `J != target_status`, return `{name, parent, status: target_status}` to the caller; `name` is the task key (top-level, `parent: null`) or the sub-item's own `name` with its `parent_key`. The caller decides where to write it (start: today's journal via `journal_carry_items`; end: `journal_status_fixes`). This file never writes a journal.
