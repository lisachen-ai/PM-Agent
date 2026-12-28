# Plan and build the task list

Turn the user's documents and answers into Epics, tasks and owners, then write them to the Sheet. Nothing is written until the whole plan is approved.

## Rules for every proposal

- Each proposal (Epics, then tasks, then assignment) carries two lines for every item: 理由 (why this item, why this owner) and 不確定處 (what the AI could not tell, or 「無」).
- Show one layer, then wait for a yes before the next layer. Never show the full tree at once.
- Owners come only from the saved members (`{skill}/../../shared/pm_settings.py get --key members --start {project root}`). Never invent a person.

## Flow

- **Step 1｜read the sources**
  - Read the PRD or the project documents the user names, and the current tasks if the Sheet already has some (`pm.py tasks --json --with-epics --start {project root}`).
  - Adding tasks to a plan that already has tasks → check `work_calendar` (`{skill}/../../shared/pm_settings.py get --key work_calendar --start {project root}`). Saved → reuse it as [adjust](adjust.md) Step 2 does, with no new questions. Not saved → ask the calendar questions of Step 3 and run Step 3b before proposing any date.
  - Do not scan other folders or any memory store.
- **Step 2｜show what you understood**
  - In Traditional Chinese: what the project is, what is done, what is not planned yet. Ask 「這樣理解對嗎？(y / 請修正)」.
- **Step 3｜kickoff questions, in one message**
  - Sprint size, start and end dates, how certain the requirements are, known risks, definition of done.
  - Also, in the same message: where the project team works (country, and region when holidays differ by region), whether to skip that place's public holidays, and whether to skip Saturdays and Sundays. Never assume a country; a place the user already named → confirm it instead of asking.
- **Step 3b｜non-working days** (after the user answered Step 3)
  - Run `pm.py calendar --country <ISO code> --from YYYY-MM-DD --to YYYY-MM-DD [--subdiv <code>] [--no-holidays] [--no-weekends] --start {project root}` for the project's date range. It prints `{"ok": true, "excluded": [{"date", "name"}]}`.
  - Save the answers: `{skill}/../../shared/pm_settings.py put --owner project-manager --scope project --key work_calendar --value-json '{"country": "JP", "subdiv": null, "skip_holidays": true, "skip_weekends": true}' --start {project root}`.
  - Show the excluded dates (date and name) and add 「補班日（週末上班）不在資料裡，請自行確認」. Wait for a yes.
  - Error `bad_country` → show `message` and ask for another country code, or skip weekends only.
  - Every start and due date you propose later avoids the excluded dates.
- **Step 4｜propose layer by layer**
  - Number every item yourself; the user never numbers. Show each ID on every proposal and on the confirmation screen.
    - Epics are `EP-<n>` and tasks `TK-<n>`, each kind counted on its own, starting after the highest ID of that kind already in the Sheet (from Step 1), or at 1 on an empty Sheet. Never reuse an ID.
    - Epics take numbers in the order you propose them. Tasks take consecutive numbers grouped by Epic in that order, and by start date inside an Epic.
  - **4a** Epics (large features). Wait for a yes.
  - **4b** Tasks of each confirmed Epic, with story points from the project's scale and a start and due date. Wait for a yes.
    - The first time story points appear in this conversation, open with one sentence: 點數是任務的相對大小與難度，不是時數，刻度用 {the saved `story_point_scale`, default 1、2、3、5、8}；實際花的時數叫「工作量」，記在 📝 工作日誌.
  - **4c** Adjust scope and timeline with the user if asked.
- **Step 5｜dependency analysis, then assignment**
  - Show parallel tracks, blockers and the critical path. Mark any dependency you cannot read from the documents as 不確定 and ask.
  - Propose owners from the members, with 理由 and 不確定處. Wait for a yes.
- **Step 6｜confirm and write**
  - Show the [confirmation screen](confirm-write.md): the rows added to 📋 任務列表, each with its ID, the EPs each sprint gains in 🏃 Sprint 計畫, and the Gantt chart rows drawn in 📈 甘特圖.
  - After `y`, write with:

    `pm.py plan '<tasks_json>' --start {project root}`

  - `tasks_json` is one argument: a JSON list of items such as `{"id": "EP-1", "parent_id": "", "type": "Epic", "title": "...", "assignee": "...", "story_points": 0, "start_date": "YYYY-MM-DD", "due_date": "YYYY-MM-DD"}` and `{"id": "TK-1", "parent_id": "EP-1", "type": "Task", "title": "...", "assignee": "...", "story_points": 3, "start_date": "YYYY-MM-DD", "due_date": "YYYY-MM-DD", "sprint": 1}`. Every item, Epic or task, needs the `"id"` shown on the confirmation screen. A task has `"type": "Task"` and `"parent_id"` set to its Epic. Every item that is not an Epic needs `"sprint"` (a whole number, 1 or more); tasks of many sprints go in one call. Optional keys: `status`, `notes`, `blocked_by` (one text value naming IDs of this plan or the Sheet, such as `"TK-1"` or `"TK-1, TK-3"`; never a JSON list). Quote the argument the way the user's shell needs.
  - It writes 📋 任務列表 and 🏃 Sprint 計畫 in one call, then the task-list formatting, then redraws 📈 甘特圖 (new rows always redraw it).
  - It prints `{"ok", "written", "not_written", "error", "sync_lines"}`. Success → say how many Epics and tasks were added, and show `sync_lines` under 🏃 Sprint 計畫. Failure → report as in [confirm-write](confirm-write.md).
  - Error `sprint_format_unknown` → nothing was written. Ask the user to clear or rename 🏃 Sprint 計畫, then retry.
  - Error `bad_ids` → nothing was written, and `message` names each item to fix (missing, malformed, repeated or already-used ID; a parent Epic or Blocked By ID that exists nowhere). IDs are your job, so do not ask the user:
    - Renumber by the Step 4 rules, keep every task's confirmed Epic and blockers and change only the IDs, update `parent_id` and `blocked_by` to the new IDs, and run `pm.py plan` once more.
    - Then report the result as usual and add one line naming the IDs that differ from the confirmation screen.
    - Only if the fix would change anything other than IDs (a title, owner, date, sprint, or which Epic or blocker the user confirmed) → show the confirmation screen again instead.
  - The current sprint is the cell B1 of 🏃 Sprint 計畫 (a new Sheet starts at 1). Never ask to change it here.
- **Step 7｜offer the next step**
  - Tell the user how to see today's tasks: [tracking](tracking.md).
