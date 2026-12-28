# Several PM Sources (hub mode)

Read this only when the caller's input has `pm_sources`, even an empty list (hub mode with no detail sheet read this round). One Notion binding then serves several project-manager detail sheets. Without `pm_sources`, follow start-sync and end-sync exactly as written.

#### Identity rule
- A PM Epic, Task, or Subtask ID is unique only inside its own project. `EP-1` or `TK-1` may exist in two sources and are different items.
- Identify every PM item by source project code + PM ID. The script stores and matches by this pair. Never merge two sources' items because their IDs or titles match.
- An Epic's Notion project code is `{source project_code}-{epic_id}`. A source whose code equals the binding's own code keeps today's codes.

#### Input
```text
pm_sources: [{project_code, project_root, pm}]
```
- `project_code`: the source project's code. `project_root`: the folder whose project-manager sheet this is. `pm`: that folder's `pm.py tasks --json --with-epics` result.
- The caller decides which sources to pass and fetches their `pm`. Never run `pm.py tasks` yourself in hub mode.
- Wherever start-sync or end-sync says to send `"pm": pm` to `notion_sync.py`, send `"pm_sources": [{project_code, pm}, …]` instead. For `pm-seed` and `pm-diff`, stdin is the object `{"pm_sources": [...]}`, which replaces the bare `pm` object.
- A result with `error: bad_input` means a source has no valid code, or two sources share one code. Tell the user `PM 來源設定有誤（代號缺少或重複），這次不同步 PM`, then skip every PM step.

#### Start sync (Step 1 and Step 4.5)
- Ignore start-sync's `pm_seeded_at` checks. Always run `pm-diff` in Step 1 and `pm-seed` in Step 4.5, both with the same `pm_sources`.
  - `pm-diff` plans only the sources that already had their first import.
  - `pm-seed` plans only the sources that have not had their first import yet.
  - Each result lists the sources it did not plan in `skipped`.
- A source in `pm-seed`'s plan, meaning one not imported yet, gets the G5 first-import screen. Title it with each new project's own name. The other sources get the G6 update screen.
- Ask both screens in the same turn when both have content. Apply the confirmed ops in one `apply`.
- A journal carry row under a source's Epic: `project_code` = `{source}-{epic_id}`. See start-sync's "Project name and code of returned rows".

#### End sync (Steps 3, 4 and 6)
- `plan` routes each journal row by its whole 專案代號. The code must equal exactly one existing code: a source's own code, or an Epic code that source already has in this binding. Never split a code at `-` to guess its source. For example, `app-web` is not source `app`.
- Each row's whole code gives one of three results:
  1. A source's own code or one of its Epic codes → the row follows PM, as above.
  2. The binding's own code when the binding is not a source (for example the hub), or a sub-project without a PM source → the row syncs to Notion only, exactly as end-sync does without PM. No PM write, no question.
  3. No match, or more than one match → notice `unknown_code`. Ask end-sync's unknown-code question, with its hub-mode option 3. The row is not synced this time.
- An Epic added to a source's sheet today has no Notion project yet, so its rows would come back as `unknown_code`. Before the first `plan`: a today or tomorrow row whose whole code equals `{source}-{epic_id}` for an Epic in that source's `pm`, and that Epic is in Step 1's `pm-diff` `screen.new` or in `pm-seed`'s plan → first run start-sync Step 4.5 for those sources (G5 for a source not imported yet, G6 otherwise) and `apply` what the user confirms. The user chooses `略過` → leave those rows out of the plan input, ask nothing about them, and show `這幾列的 Epic 還沒建到 Notion，這次不同步：{name}` on the Step 5 screen.
- Notice `pm_source_unknown` means a row has no code, so it cannot be matched and is not synced. Ask nothing. On the Step 5 screen, show `這幾列沒有專案代號，這次不同步：{name}`.
- Every `pm_writes` item, and every `order_fills` and `tomorrow_order` entry of a PM row, carries `pm_source`. Match them to journal rows by `pm_source` + parent + name. An entry without `pm_source` is a Notion-only row: match it by 專案 + parent + name.
- Step 4's project summaries: every `project_log` and `set_latest` op with an `epic_id` also takes `"pm_source": "{source}"`, because Epic IDs repeat across sources. Without it the op fails as `unknown_task`. The hub itself and a `sub_project` take no `pm_source`.
- Run `pm-requests` with `{"pm_new": <subtasks_new>, "pm_sources": <the same list>}`.
  - It matches each child only inside its own source.
  - Each `create` item carries `pm_source`.
  - An `ambiguous` item with `reason: unknown_pm_source` is not created.
- Group the PM writes by `pm_source`. Run each group with `--start {that source's project_root}`, one group at a time: `subtasks preview` / `apply`, then `update`. Write that group's items file to `{that source's project_root}/.pm-agent/notion/pm-subtasks.json`. Each group gets its own PM preview and approval.
- A failure in one source never stops the others. Report it as `PM 未更新（{source}）：{ids}`.
- Run `pm-links` once with all groups' results. Each `completed` entry must carry its source's request IDs. Pass every group's `completed` list joined into one `result.completed`.
