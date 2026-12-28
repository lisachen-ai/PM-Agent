# Review the last checkpoint

Read-only: never create, close or change a workday, and never write any file in this flow.

- **Step 1｜Locate the project**
  - Run `{skill}/scripts/context.py` (without `--create`).
  - `project_root` is null → say no project records were found here and ask which folder to look in; rerun with `--start FOLDER`.
  - `error` in the output → show its `message` and stop.

- **Step 2｜Workday status (optional)**
  - `workday` is null → skip this step.
  - `workday.date` equals `today` and `workday.status` is `active` → mention that today's workday is open and since `started_at`.
  - `workday.date` is earlier than `today` and `workday.status` is `active` → mention that the workday of that date was never closed, with its `started_at`.

- **Step 3｜Find the latest handoff**
  - `latest_handoff` is null → say there is no saved progress yet and offer to save one now; stop.
  - Read only `latest_handoff` and `{progress_dir}/index.md`. Read older handoffs only when the user asks.
  - Use only the newest row of `index.md`; never show the full table.
  - `index.md` missing or unreadable → summarize from the handoff alone and say the index was not found.

- **Step 4｜Summarize, conclusion first**
  1. The newest index row: where to resume.
  2. From the handoff, in this order: 任務目標, 核心理念, 必遵守原則, 現在到哪 (with blockers), 下次第一步, 邊界／不能碰. Skip sections that are absent.

  ```text
  📋 {project_name} 上次進度（{handoff date}）

  任務目標：...

  核心理念：
  - ...

  必遵守原則：
  - ...

  現在到哪：
  - ...

  下次第一步：
  - ...

  ---
  📅 最新一筆紀錄：{日期}｜{本次完成摘要}｜{下次重點}
  ```
