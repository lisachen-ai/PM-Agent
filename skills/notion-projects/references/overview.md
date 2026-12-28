# All Projects Overview

#### Goal
- Show where every open project stands in one read.
- Show execution projects by default; exclude `構想中` and `結案`. For ideas use [ideas.md](ideas.md); for an explicit all-status lookup use `projects` and include status. Do not hide ideas from binding selectors.
- Read-only. Never write to Notion, PM, or any journal in this flow.

#### Steps

- **Step 1｜Read**
  - Run `python3 {skill_dir}/scripts/notion_sync.py overview`. It works in any folder, bound or not, and needs no journal; never start a workday or create a journal here.
  - Exit 2 with a setup code (`connection_*`, `settings_error`, template not built) → say `Notion 還沒設定完成，要先設定嗎？（設定／取消）`; 設定 → [init.md](init.md). Stop.
  - Run `python3 {skill_dir}/../../shared/pm_settings.py get --key notion.home_page_id` for the 首頁 line; omit that line when the value is empty.
  - Exit 3 → say `此環境無法連線 Notion`. Stop.

- **Step 2｜Show**
  - Order: projects with `blocked` > 0 first, then `進行中` and `規劃中`, then `暫停`. Convert `progress` to a whole percent; show `—` when it is null.
  ```text
  📋 全部專案（{today}）
  🔴 {icon} {name}｜{domain}｜進度 {pct}%｜阻塞 {blocked}
     最新：{latest}
  🟢 {icon} {name}｜{domain}｜進度 {pct}%
     最新：{latest}
  ⏸ {icon} {name}｜{domain}｜暫停中
  首頁：https://www.notion.so/{home_page_id without dashes}
  ```
  - Omit the `最新：` line when `latest` is empty; omit `{icon}` when it is null.
