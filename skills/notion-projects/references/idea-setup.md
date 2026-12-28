# Idea Setup

Run `python3 {skill_dir}/scripts/notion_sync.py idea-setup --check` to inspect the existing project schema without mutation. Show the required additions: rich-text `構想摘要`, rich-text `範圍摘要`, select option `構想中` in `專案狀態`, and select option `未分類` in `領域`. Preserve all existing options and record values. Do not overwrite incompatible property types or reclassify existing projects.

Inspect the configured home page and its current views. Present one setup preview including `💡 Idea 構想區`, referencing the existing project data source and filtering `專案狀態 = 構想中`. Exclude ideas from execution-focused views while preserving all-project lookup and binding selectors. Identify exact target views before changing filters; combine an exclusion with existing filters instead of replacing them.

Ask `確認新增這些欄位、狀態與主頁構想區嗎？（確認／修改／取消）`. After approval run `idea-setup --apply` for schema changes, then create the linked home view with the supported Notion Views API. Use the configured data source; do not create a second source database. Inspect current official [create-view documentation](https://developers.notion.com/reference/create-view) for the placement schema, and verify the returned view's data source, name, and filter before reporting success.

If the workspace lacks API support or permission, guide the owner to create a linked database view on the home page, select the existing project database, name it `💡 Idea 構想區`, and filter `專案狀態` to `構想中`. Verify the result before reporting complete. Do not substitute a copied database or a static list.

Keep the normal capture/sync flow script-only. One-time layout setup may use a dedicated script via the existing Notion client after an explicit setup preview; never expose credentials. Report schema setup and linked-view setup separately when only one succeeds. Never retry a timed-out view creation until the home page has been inspected for an already-created view.

Future template versions are added through `init-repair` ([init.md](init.md)); this reference covers only the original Idea additions.
