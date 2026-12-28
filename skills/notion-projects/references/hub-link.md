# Link a Hub Project to Notion

Run this only when work-journal's hub mode asks for it. Linked means the project's code is a `sub_projects` entry of the hub's own binding, so its journal rows sync to Notion as a project without PM. This is the only place this rule is written; work-journal only calls it.

#### Input
```text
hub_link_input:
  project_root: {hub_root}      # the hub's binding; never the project's own folder
  project_code: {code}          # the registry's code; match it whole, never change it
  name: {registry name}
  timing: tool_on | before_sync # tool_on = the user just asked to use Notion; before_sync = a start or close sync is about to run
```
- Only projects with the detail sheet off come here. A project with the detail sheet on gets one Notion project per Epic from PM; never link its code.

#### Steps
- **Step 1｜Already linked? (local, no network)**
  - Run `python3 {skill_dir}/scripts/notion_sync.py items --project-root {project_root}`.
  - `projects` has an entry whose `code` equals `project_code` → return `linked`. Ask nothing, write nothing.
- **Step 2｜Find the code in Notion**
  - Run `notion_sync.py idea-find --code "{project_code}"`.
  - Exit 3, or any other failure → return `unreachable`. Write nothing. A result that may or may not have been written is retried from Step 1, so a page is never created twice.
- **Step 3｜Act on the match**

| `idea-find` | Do | Ask |
|---|---|---|
| `none` | `apply` op `{"op":"create_sub_project","name":"{name}","code":"{project_code}"}`. Result `errors` `code_exists` → go back to Step 1 (someone created it meanwhile). Done → return `created`. | No: the user asking for Notion is the confirmation. |
| `unique`, status `構想中` | Read its 領域 and icon with `idea-candidates` as in [ideas.md](ideas.md) `Start an idea` Step 1, show that reference's Step 4 (G3) screen, then run its Step 5 (`activate --code`, then `adopt_project`) with `--project-root {project_root}`. Done → `activated`. `取消` → `cancelled`. | Yes: 確認／修改／取消 |
| `unique`, any other status | Ask `Notion 上已有「{name}」（{project_code}｜{status}），要連到中控嗎？（沿用／取消）`. `沿用` → op `{"op":"adopt_project","name":"{idea-find item name}","project_page_id":"{its page_id}","code":"{project_code}","icon":"{icon}"}` (`icon` from `notion_sync.py projects` for that code; null when none). Never change its status, 領域 or emoji. Done → `adopted`. `取消` → `cancelled`. | Yes: 沿用／取消 |
| `ambiguous` | List each duplicate page (`{name}｜{status}`). Pick none, create none → `duplicate`. | No |

- After `created`, `activated` or `adopted`, re-read with Step 1. The code is still missing → return `unreachable` and say the link is not finished.

#### Output
```text
hub_link_result: linked | created | activated | adopted | cancelled | duplicate | unreachable
summary_line: "【Notion】…"
```
- `created`: `【Notion】已建立「{name}」（{project_code}）並連到中控`. `activated` / `adopted`: `【Notion】已把「{name}」（{project_code}）連到中控`. `cancelled`: `【Notion】{name} 沒有連到 Notion`. `duplicate`: `【Notion】Notion 上有多個代號「{project_code}」的專案，請先在 Notion 處理重複，這次沒有連結`. `unreachable`: `【Notion】暫時連不上 Notion，{name} 稍後再連`.
- Only `linked`, `created`, `activated` and `adopted` count as linked. The caller decides what an unlinked result means for its switch and rows.
- A project that used Notion first and later turns on its detail sheet: its sub-project and items stay in Notion as they are; never move, delete or change them.
