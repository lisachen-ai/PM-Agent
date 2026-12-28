# Start the workday

Check for an unclosed day, show a short briefing, then create today's journal.

Steps: 1 locate · 2 unclosed day · 3 today's journal exists · 4 journal rows · 5 detail sheet · 6 Notion · 7 today's to-dos · 8 create the journal

- **Step 1｜Locate the project and note the time**
  - Run `{skill}/scripts/workday.py status`.
  - Keep the time part of `now` as the start time. Use it in Step 8, even if the talk takes a while.
  - `project_root` is null (no hub and no project here yet) → run **Set up the hub** below, then **Register this folder**, then run `status` again.
  - `hub_offer` is true (an old project with its own records, no hub yet) → ask once: 「要改用中控資料夾，把這個專案和其他專案的紀錄集中在一起嗎？舊紀錄會留在原處不搬。不要的話照原本方式記在這個專案裡，之後不再問。」
    - Yes → **Set up the hub**, then **Register this folder**, then run `status` again.
    - No → run `{skill}/../../shared/pm_settings.py put --owner work-journal --scope project --key hub_opt_out --value-json true` and continue with this output.
  - `error` is `unregistered` → **Register this folder**, then run `status` again.
  - Any other `error` → show its `message` and stop.
  - `hub` is not null → apply [hub](hub.md) to every later step and to the integration checks.
  - **Set up the hub**
    - Ask: 「這台電腦還沒有中控資料夾。要把所有專案的日誌和進度放在哪個資料夾？之後所有專案的紀錄追蹤都會存在這裡。請用一個專門的資料夾，不要用專案資料夾本身。」
    - The user names a folder → run `{skill}/../../shared/pm_hub.py init --hub FOLDER --start {current folder}`.
      - `error` → show its `message`, ask once for another folder, and run `init` again; a second `error` → stop.
    - The user declines → stop. Write nothing.
  - **Register this folder**
    - Run `{skill}/../../shared/pm_hub.py detect` and show: 「要把這個資料夾登錄到中控嗎？代號：{project_code}｜名稱：{name}｜位置：{root_path}｜Git：{有／無}。Notion 和詳細表先不開，之後可以再開。」
    - `worktree_of` is not null → ask instead: 「這是 {worktree_of} 的另一個工作資料夾嗎？」 Yes → run `pm_hub.py add-worktree --code {worktree_of} --path {root_path}`.
    - `project_code` is null, or `conflicts` holds `bad_code` or `code_taken` → ask the user for a code (letters, digits, `_` or `-`; not `hub`) and show the line again with it.
    - `conflicts` holds `root_is_hub` or `root_taken` → say 「這個資料夾不能登錄成專案（它是中控資料夾，或已經登錄給別的專案）。」 and stop.
    - The user confirms (they may change the code or name) → run `{skill}/../../shared/pm_hub.py register --code CODE --name NAME --root {root_path}`. `error` → show its `message` and stop.
    - The user declines:
      - `own_settings` is true → run the `hub_opt_out` command above and continue the old way: run `status --start {root_path}` and use it.
      - Otherwise → stop. Write nothing.
  - `warnings` holds `state_corrupt` → say the workday state file is damaged and was left unchanged. Stop.
  - Resolve optional tools using [handoffs: Enabled integrations](handoffs.md#enabled-integrations), before choosing table ownership or showing any integration section.

- **Step 2｜An earlier day was never closed**
  - Skip this step when `stale` is false.
  - Show this exactly, filling in the date (MM/DD) and `started_at` from `state`:

    ```text
    {MM/DD}（{started_at} 開工）還沒收工。
    1. 回到那天的對話說「收工」（推薦：內容最完整），收完再回來說「開工」
    2. 在這裡補收工（只能用日誌和 git 整理，內容較少）
    3. 先看上次進度
    ```

  - Choice 1 → stop. Never tell the user how to reopen a conversation in any specific AI tool.
  - Choice 2 → run [end](end.md) as a late close, then continue at Step 3. What it saved is already in the files Step 7 reads.
  - Choice 3 → follow `{skill}/../progress-tracker/SKILL.md`, Review flow. Then show the menu again; today cannot start while that day is open.

- **Step 3｜Today's journal already exists**
  - `today_journal` is not null → say 「今日日誌已存在，開始時間：HH:MM」. Never overwrite it. This is a **same-day start**: run the same steps; today's journal is the source (show the statuses the briefing gives), and no row is written unless the user asks for it.

- **Step 4｜Get the journal rows for the syncs**
  - Run `{skill}/scripts/workday.py briefing --rows` once and keep its output: `codes`, `journal_items`, `tomorrow_todos`, `legacy`. Never open the earlier journal, a handoff or a decision log during the start.
  - `day` is null → there is no earlier journal. Continue.
  - `error` → show its `message`, skip Step 6's Notion sync (never sync with missing rows), add 「日誌的項目讀不到，這次不同步 Notion」 to 【要先處理】, and continue.

- **Step 5｜Detail sheet**
  - Hub mode → run steps 1–2 of [hub: Workday across projects](hub.md#workday-across-projects) instead of this step.
  - Enabled → read the sheet once and ask for today's standup, following [handoffs: detail sheet](handoffs.md#project-manager-detail-sheet). Write no rows here; Step 7 picks my tasks from that read.
  - `detail_sheet` is null, no settings warning, the project-manager folder exists, and `pm.py status --start {project root}` returns `connected: true`:
    - Ask once: 「這個專案要用詳細專案管理表追蹤任務嗎？」
    - Save the answer with `{skill}/../../shared/pm_settings.py put --owner work-journal --scope project --key detail_sheet --value-json true|false`.
    - Update the activation result from the saved answer. Yes → run the enabled branch above in this start; no → keep the detail sheet silent.
  - Activation unknown → keep it unknown, preserve known table values and continue without detail-sheet calls or the opt-in question.
  - Otherwise → keep it disabled and silent. Do not ask.

- **Step 6｜Notion**
  - Hub mode → run step 3 of [hub: Workday across projects](hub.md#workday-across-projects) instead of this step.
  - Follow the activation result and warnings from [handoffs](handoffs.md#enabled-integrations). Enabled and available → run its start-of-day sync.

- **Step 7｜Today's to-dos**
  - After Steps 5 and 6, run `{skill}/scripts/workday.py briefing` once. Add `--sheet-failed {code},{code}` for each project whose detail sheet could not be read.
  - Show exactly this and nothing else, following [journal-rules: Items from briefing](journal-rules.md#items-from-briefing). Leave out every empty part:

    ```text
    【今天待辦】{MM/DD}

    {專案}（{專案代號}）
      ▶ 昨天確認的
      - {序} {任務}
        - {序} {子任務}｜{狀態}[（{階段}）]｜{到期}
          目標：…
          從這裡開始：…
          注意：…
      ➕ 補上
      - {序} {沒有子任務的任務}｜{狀態}[（{階段}）]｜{到期}
      已完成 {done} 項

    ⛔ 等待中
    - {專案代號} {序} {項目}｜{原因}

    ⏳ 之後：{later} 項，收工時再排

    【要先處理】
    - …

    有 {N} 項急件昨天沒排到，已列入今天，不做請告訴我。
    今天有要新增或調整的項目嗎？
    ```

  - Project blocks: `projects`, in the given order. ▶ = `tasks`, ➕ = `added` (overdue, due today or due tomorrow, and not listed yesterday), both with their `children`. 到期 = `due_text`. 目標／從這裡開始／注意 are indented one level below their item.
  - ⛔ = `waiting`: 原因 = its `note`; no `note`, or only 「同步自 …」 → 「還沒寫原因」. ⏳ = the `later` count only, never names.
  - N = the number of items in all `added` lists; 0 → leave the 急件 line out.
  - **Same-day start**: ▶ reads 「今天的清單」; ➕ reads 「急件，不在今天的清單」, and the 急件 line reads 「有 {N} 項急件不在今天的清單，要加進來嗎？」, because nothing is written. A project with `sheet_read_at` adds 「（詳細表 {sheet_read_at} 讀取）」 after its code.
  - 目標／從這裡開始／注意: for items whose `detail` is true, at most one line each, in your own short words.
    - 目標 from `context.goal`; 從這裡開始 from `context.next`; 注意 from `context.limits`, `context.decisions` and the item's `note`.
    - `context` is about the whole project: use a part only where it is about that item. No basis → leave the line out. Never invent one, and never write the same line under two items.
  - 【要先處理】, one line each: every `attention` text; a detail-sheet or Notion sync that failed, was deferred or left rows out; handovers addressed to me whose task is not shown above. Never repeat something an `attention` text already says. A sync that went well gets no line.
  - No project and no earlier journal → say 「首次記錄，無上次資料。」 and use `git_log` as a hint of recent work. No project otherwise → say 「昨天沒有排今天的項目，也沒有急件。」 and still show ⛔ and ⏳.
  - The user asks for all items → show the project's full open list from `python {skill}/../notion-projects/scripts/notion_sync.py items --project-root {project_root} --code {專案代號}`; with a detail sheet, from Step 5's read.
  - `error` → show its `message`, list Step 4's `tomorrow_todos` and the `journal_items` that are not done in the same layout without 目標／從這裡開始／注意, and go on with the start. The rows to write are then those `tomorrow_todos`. Never fall back to reading the files one by one.

- **Step 8｜Create today's journal**
  - Run `{skill}/scripts/workday.py start --at {start time from Step 1}`.
  - `error` → show its `message` and stop.
  - Add rows to `## 今日工作項目` (rules in [journal-rules](journal-rules.md)):
    - the briefing's `rows_to_write` as given (empty on a same-day start), with the user's changes: an item they dropped is not written, a changed one is written as they said. `parent` null → 母項目 「—」; `status` → 狀態, with 更新時間 empty. It also holds the ⛔ items with a reason and the ⛔ and ⏳ items that only the journal keeps; write them too, or they are lost tomorrow. They are not part of today's list;
    - items the user just added; one that Notion or the sheet already has takes its name, 序 and due date, a new one is numbered by [journal-rules: 序](journal-rules.md#序-order-inside-its-parent);
    - of Notion's carried items, only those the user accepted as new in this start and that are not blocked. Other carried items are already grouped by the briefing; add no row for them.
  - A row whose full path (專案代號 + 母項目 + 項目) is already in today's journal or already added here is never added again.
  - The first added row replaces the template's empty row. Write all opening rows of a new journal in one edit.
  - Same-day start → apply Notion's order fixes to the rows already there. Leave the 狀態 and 更新時間 cells empty for items not yet started.
  - Write the briefing's `evidence_rows` into `## 依據文件`, replacing `（無）`. Never list a 母項目 + 路徑 pair twice. Today's journal has no such section (made before this version) → add it directly after the 今日工作項目 table.
  - Never call `{skill}/../work-journal-todo/` here; nothing has been done yet today.
  - Adding the rows fails → name the file (relative to the project) and say the day is open but those rows were not written; list them so the user can keep them.
  - `reopened` is true → say the time since the earlier close was recorded as a break.
  - Reply: 「✅ 已開工 {started_at}｜日誌：{journal_file}」
