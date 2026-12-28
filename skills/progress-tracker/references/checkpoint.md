# Save a checkpoint

Write one handoff snapshot, add decision-log entries, add one index row, then bring today's todo list up to date.

- **Step 1｜Locate the project**
  - Run `{skill}/scripts/context.py --create`.
  - `hub` is not null → apply [hub](../../work-journal/references/hub.md) to every later step.
  - `project_root` is null → name the folder you would use (the current folder, or the one the user names) and ask once whether to set it up there.
    - Yes → run `{skill}/../../shared/pm_settings.py init-project --start FOLDER`.
      - Output has `error` → show its `message`, ask the user to name another folder, and stop.
      - Otherwise → run `context.py --create --start FOLDER` again.
    - No → stop; write nothing.
  - `error` in the output → show its `message` and stop.
  - `warnings` is not empty → tell the user the settings file could not be read, so the folder name and local time were used; continue.
  - Use `progress_dir`, `project_name`, `now`, `today` and `git` from the output. Do not compute time or paths yourself.

- **Step 2｜Collect the handoff fields**
  - Infer each field from the conversation. Ask only for what cannot be inferred.

    | Field | Rule | Source |
    |---|---|---|
    | 任務目標 | required | user input or conversation |
    | 核心理念 | only when the user agreed to the project's purpose, core architecture, operating model or semantic framework | conversation |
    | 必遵守原則 | only when the user explicitly requires a rule, repeats a constraint, or corrects a scope or deployment boundary | conversation |
    | 現在到哪 | required; the step, feature or file the work reached | conversation |
    | 相關檔案 | required; key paths only, relative to `project_root`; never list the progress records themselves | conversation |
    | Git | `git` from Step 1; omit the line when `git` is null, and omit `branch` or `commit` when that one is null | script |
    | 目前阻塞點 | only when something is blocked | conversation; open items in today's journal when `workday.journal_file` is present |
    | 下次第一步 | required; ask once; an action, not a direction | user confirmation |
    | 討論議題 | only for unresolved discussion threads | conversation |
    | 邊界／不能碰 | optional; omit the section when empty | conversation |

  - Fill 環境 with the AI tool you are running in, and ts with `now`.
  - Write a field only when all three are yes:
    1. Would the next AI start from the wrong place without it?
    2. Is it the current state of this work, not general knowledge?
    3. Can it be said clearly in one sentence?
  - 核心理念: write only purpose or core architecture; no execution constraints, deployment boundaries or task rules. Keep only the latest confirmed version.
  - 必遵守原則: write each rule as an imperative command.

- **Step 3｜Shape the content**
  - Keep the so-what of every decision: scope of the problem, chosen approach, key constraint, and reason. Keep confirmed flow details compactly; never reduce them to a bare conclusion.
  - Today's journal is the file at `workday.journal_file`. Skip the next two rules when it is absent or unreadable.
  - Work spans two or more projects (the 專案 column of today's journal) → split 任務目標, 現在到哪 and 下次第一步 into `### {專案}` sub-sections in the same file.
  - Today's journal has a 序 column → name work items `{序} {項目}` (e.g. `1.2 欄位設計`) in 序 order. Never invent numbers.
  - The session reviewed a spec for blind spots → for each blind spot write the confirmed resolution (trigger and chosen approach), links to dependent items or follow-up tasks, and the status: 「需更新文字」 (decision made, document outdated) or 「待決策」 (no direction yet). Use 「待決策」 only for truly open choices.

- **Step 4｜Write the handoff**
  - Overwrite `{progress_dir}/handoff_{today}.md` using [handoff template](../templates/handoff.md).
  - Omit every line whose value is empty, and every section left with no lines.

- **Step 5｜Write the decision log**
  - Follow [decision-log](decision-log.md) to pick entries; skip this step when there are none.
  - Insert into `{progress_dir}/daily_log.md` using [entry template](../templates/daily-log-entry.md). Newest date block at the top; newest time at the top of its date block. Create the date block when missing; create the file when missing.
  - End every time entry with its own `---` line, also when another entry of the same date follows.
  - Never edit or delete earlier entries.

- **Step 6｜Add the index row**
  - `hub` is not null → run `context.py --index-status "{25–35 字：動作 + 結論}" --updated-by "{the AI tool you run in}"` instead of the rest of this step. It rewrites only this project's row. `error` → treat it as a failed write.
  - Append one row to `{progress_dir}/index.md`; create it with the header from [index template](../templates/index.md) when missing.
  - 25–35 Chinese characters per cell, action plus conclusion, e.g. 「完成 {主題} 確認，結論：{決定}」, 「討論 {議題}，決定採用 {方案}」.
  - Never edit or delete earlier rows.

- **If a write fails** (Steps 4–6)
  - Stop at the failed file. Name it relative to `project_root`, say which files were already written, and change nothing else.
  - Do not retry in another folder.

- **Step 6.5｜Update today's todo list**
  - Called from work-journal's close → skip; the close updates the list itself.
  - `{skill}/../work-journal-todo/` is missing → skip silently.
  - Otherwise run it with `caller = checkpoint` and keep the line it returns. When no workday is open today, or work-journal is not installed, it returns nothing; carry on.

- **Step 7｜Reply**

  ```text
  ✅ 進度已記錄（{now}）

  - 交接紀錄：{handoff path}
  - 決策紀錄：{daily_log path}   ← 只有寫入時才列
  - 進度總表：{index path}
  - {todo line from Step 6.5}   ← 只有回傳時才列

  下次說「看上次進度」就能接著做。
  ```

  - Show paths relative to `project_root`.
