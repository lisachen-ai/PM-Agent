# Init — build or repair the Notion template

Build the 個人指揮中心 template from zero under the home page the user names in their connection file, or add what an existing template is missing. Every command runs `python3 {skill_dir}/scripts/notion_sync.py …`. The recipe is [../scripts/template.json](../scripts/template.json); the user-facing steps are in [manual-setup.md](manual-setup.md).

#### Constraints
- The token and the home-page link live only in the user's connection file. The script opens it (`secret-file`) and reads it (`check`, `init-check`, `init-apply`); you never read, print, or ask for either value or the file's path. Never run `secret-file --print`; only the user may run it in their own terminal.
- If the user pastes a token or the home-page link into the chat, do not use it. For a token say `這個 token 已經出現在對話裡，請到 Notion integration 頁面重新產生一組，再填進連線檔。`; for a link say `請把連結填進連線檔的 NOTION_HOME_URL，不用貼在對話裡。` Then continue at Step 2.
- Never delete or overwrite anything in Notion. Repair only adds; conflicts and user additions are reported, never changed.
- Show each manual step from [manual-setup.md](manual-setup.md) verbatim, one at a time, and wait for `好了` (or `填好了` for step B) before the next.
- Run `init-apply`, `init-repair --apply`, and `init-sample` only after the user approves the screen that lists them in this turn.

#### Steps

- **Step 0｜Route** — run `status` (no network).
  - `settings_error` → report `Notion 設定檔讀不到（{settings_error}），請先修正，原檔不會被改動。` and stop.
  - `credentials` is `missing`, `placeholder`, or `unreadable` → Step 1.
  - `credentials: ready` → run `check`.
    - `template_ready: false` → Step 4.
    - Succeeds with a template → run `init-repair` (read-only) and go to Step 6.
    - `unauthorized` → Step 2. `home_not_shared` → Step 3.
    - `object_not_found` → the configured databases are gone or no longer shared: say `設定檔指到的 Notion 資料庫找不到了，可能被刪除或取消分享。` and ask whether to re-share them or start a new template on a new home page (Step 2).
- **Step 1｜Integration** — show manual step A. Wait for `好了`.
- **Step 2｜Connection file** — run `secret-file`.
  - `{"ok": true, "opened": true}` → show manual step B. Wait for `填好了`.
  - `cannot_open` → show manual step B with its `cannot_open` lines instead. Wait for `填好了`.
- **Step 3｜Share** — show manual step C. Wait for `好了`, then run `check`.
  - `connection_missing` / `connection_placeholder` → back to Step 2 (a value is still empty or a sample).
  - `unauthorized` → say `金鑰被 Notion 拒絕，請重新複製 integration 的金鑰填進連線檔。` and go back to Step 2.
  - `home_not_shared` → say `首頁還沒分享給 integration，或連結填錯了。` and repeat step C.
  - Success → Step 4.
- **Step 4｜Check the home page** — run `init-check` (it reads the home page from the connection file).
  - `invalid_parent` → say `連線檔裡的首頁連結格式不對，請重新從 Notion 複製連結填進 NOTION_HOME_URL。` and go back to Step 2.
  - `parent_not_shared` → back to Step 3.
  - `resume_available.same_parent: true` → an earlier build on this page stopped midway. Say `上次在這個頁面的建立沒有完成，我會從中斷處接著做，不會重複建立。` and go to Step 5 (the build resumes; the screen asks only `要接著建立嗎？（確認／取消）`).
  - `resume_available.same_parent: false` → an unfinished build belongs to another page. Say `另一個頁面還有沒建完的模板。建議先把連線檔的首頁改回那一頁、把它建完；如果確定不要了，請自己刪掉 {progress_file} 再繼續。` Never delete the progress file yourself. Stop until the user decides.
  - `template_found: true` (and no `resume_available`) → do not build. Say `這個頁面底下已經有模板了。要用它的話，請在原本設定好的電腦上處理；要重新建立，請把連線檔的首頁換成一頁新的空白頁。` and go back to Step 2.
- **Step 5｜Template screen (H3) and build**
  - Time zone: `status` `timezone_set: true` → show the configured zone. Otherwise get the system local time with `python3 -c "import datetime; print(datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M UTC%z'))"`, show it, and ask the user to name their time zone (e.g. `Asia/Taipei`). Never derive a zone name from the offset yourself.
  - Categories: run `python3 {skill_dir}/../../shared/pm_settings.py get --key notion.domains`. A non-empty list → show it; otherwise show the default `工作、接案、個人、生活`. Always add `未分類` (kept for new ideas; never removed). The user may rename, add, or remove categories here.
  - Show in one screen: the time zone line, the category line, the shared page `{parent_title}` becomes the home (title unchanged), `parent_has_content: true` → `這一頁已經有內容，模板會加在原有內容的後面（可換一頁空白頁）`, two databases with property counts, view count, guide page, and `☑ 範例專案（可刪除，等你做完畫面設定後才建立）`.
  - Ask `確認建立嗎？（確認／修改／不要範例／取消）`. Remember whether the sample stays ticked. 修改 → rebuild this screen with the change and ask again. 取消 → stop, nothing written.
  - 確認 or 不要範例 → `init-apply --timezone "{zone}" --domains "{comma-separated categories without 未分類}"` (omit `--timezone` when it is already set).
  - `needs_timezone` → the zone name was not recognized: ask for it again.
  - `object_not_found` → the page is not shared: back to Step 3. `template_exists` → another template is already on this page: back to Step 2 for a new empty page. `progress_mismatch` → handle as `resume_available.same_parent: false` above.
  - Any other non-zero exit mid-build → report what the error says, then tell the user `已建立的部分有記錄，重跑同一個指令會從中斷處接著做，不會重複建立。` Rerun only after the user agrees.
  - Success → run `check`, report the result, and go to Step 7.
- **Step 6｜Repair (existing template)**
  - Show `missing`, `conflicts`, and `extra` from `init-repair` in plain zh-TW. `extra` items are the user's own additions and stay as they are.
  - Nothing missing → if `config_version` < `template_version`, ask `模板已是最新，要把設定檔標記成第 {template_version} 版嗎？（確認／取消）`; on 確認 run `init-repair --apply`.
  - Something missing → ask `要補上這些缺少的部分嗎？（確認／取消）`; on 確認 run `init-repair --apply`, report `applied` and `remaining`, then go to Step 7 for any new `manual_steps`.
  - The result has `error` → report the items in `applied` as done and the error; rerunning `init-repair --apply` later adds the rest.
  - A conflict `renamed to X` means the user renamed a template field; sync uses the template name, so explain that the field must be renamed back in Notion for sync to work.
  - Conflicts never change automatically; explain each and leave the decision to the user in Notion, then rerun `init-repair` (read-only).
- **Step 7｜Manual settings (H8)** — follow manual step D: one `manual_steps` item per message, in order, waiting for `好了` each time. For a V item, read that view's spec in `scripts/template.json` and explain its type, filter, sort, and grouping one setting at a time in plain zh-TW.
- **Step 8｜Sample** — only if the sample stayed ticked in Step 5 and every D item is done: run `init-sample` (safe to rerun; existing rows are kept as they are, so a rerun never adds 順序 or other fields to an older sample — to see the current sample, delete the old one first). Report `created`, then tell the user `範例專案建好了，打開首頁看看進度條、阻塞數和子項目；「💡 Idea 構想區」也有一筆範例構想。` and show manual step E for later cleanup. Sample not approved → never run `init-sample`.

#### Maintenance
- Any change that adds or renames a Notion field updates `scripts/template.json` and bumps `template_version` in the same change.
- After changing the live template on purpose, regenerate the recipe read-only with `template-export --out scripts/template.json`, review the diff, and bump `template_version`.
