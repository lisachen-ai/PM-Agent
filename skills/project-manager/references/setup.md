# Set up a project

One flow from nothing to a built Sheet. Skip any step the project has already passed: run `status` first. Dates in the Sheet are stored as yyyy-mm-dd; `init` sets that number format on every date column.

- `set_up` false → start at Step 1.
- `set_up` only means a project code exists. Also read `members` and `me` with `{skill}/../../shared/pm_settings.py get --key members` / `--key me --start {project root}`. Members empty or `me` unset → start at Step 3.
- `set_up` true, members and `me` saved, `connected` false → start at Step 4.
- Both true → the Sheet may already be built; go to the members section if the user wants to change people.

## First-time setup

- **Step 1｜show the checklist, ask nothing yet**
  - Show this in Traditional Chinese:

    ```
    開始前請先確認：
    □ 1. Google Cloud 專案已建立，並啟用 Google Sheets API 和 Drive API
    □ 2. 已建立服務帳號，並把金鑰 JSON 檔下載到你的電腦（不要放在雲端同步資料夾）
    □ 3. 已建立一份空白的 Google 試算表
    □ 4. 服務帳號的 email 已加入該試算表，權限是「編輯者」

    都完成了嗎？(y / 需要一步步帶我做)
    ```

  - Needs guidance → walk through the four items one at a time. Never ask for a key or a URL.
- **Step 2｜create the project folder settings**
  - Run `{skill}/../../shared/pm_settings.py init-project --start {project root}`.
  - It makes the `.pm-agent/` folder. Never run it for the user's home folder.
- **Step 3｜ask the project details in one message**
  - First run `{skill}/../../shared/pm_settings.py get --key project_code --start {project root}`. A non-empty `value` is the project's shared code (for example set when the folder was bound to Notion): keep it exactly, never ask for or save another code, and leave out question 2 below; say `專案代號沿用「{value}」` above the questions and renumber them 1–3.
  - Ask exactly this, in Traditional Chinese:

    ```
    請一次回答：
    1. 專案名稱？
    2. 專案代號？（英文、數字、- 或 _，例如 shop-app）
    3. 團隊成員？格式：姓名 - 角色（一行一人）
    4. 哪一位是你？
    ```

  - Save the answers:
    - Run `{skill}/../../shared/pm_settings.py put --owner project-manager --scope project --key project_name --value-json "\"名稱\"" --start {project root}`, and the same for `project_code` only when it was asked (no shared code yet).
    - Write the member lines to `.pm-agent/members.txt` as UTF-8, exactly as the user typed them. Never add, remove or reword a member or a role.
    - Run `pm.py members preview --text-file .pm-agent/members.txt --start {project root}` to check the lines. A failure here is a typing problem; show `message` and ask for the corrected lines.
- **Step 4｜connection file**
  - Run `pm.py secret-file --start {project root}`. It opens the user's own connection file (not the Google key file) in their text editor and prints only `{"ok": true, "opened": true}`; it never prints the path.
  - `opened` → tell the user, in Traditional Chinese, that the connection file is open in their editor, then give **the two lines to fill**:
    - `SHEET_URL=` the full Sheet address from the browser's address bar.
    - `SERVICE_ACCOUNT_PATH=` the full path of the Google key file; `~` is allowed; not inside a cloud-synced folder.
    - No spaces around `=`, no quotes. Save the file.
  - `cannot_open` → show `message` exactly as printed (the user runs that line in their own terminal), then give the same two lines to fill.
  - The user asks where the file is → answer with the rule in words, never with a command or by reading anything:
    - Mac and Linux `~/.pm-agent/secrets/<專案代號>.env`; Windows: in File Explorer open 本機 → C: → 使用者 → <帳號>, then `.pm-agent\secrets\<專案代號>.env`. `~` means the user's own folder (the one named after their account). `<專案代號>` is the saved `project_code`.
    - It is in the user folder on this computer: not the disk root, not a cloud folder.
    - `.pm-agent` is a hidden folder: on Mac press Cmd+Shift+. in Finder; on Windows turn on 檢視 → 隱藏的項目 in File Explorer.
  - Never run `secret-file --print`, even when the user asks where the file is: it is for the user's own terminal.
  - Never ask for the values or let the user paste them into the chat. Never open the file yourself.
  - Wait for 「填好了」.
- **Step 5｜test the connection**
  - Run `pm.py check --start {project root}`.
  - Success → continue. Failure → show `message`, run `pm.py secret-file --start {project root}` again to reopen the file for the user to fix, and run `check` again after 「填好了」.
- **Step 6｜save the members** (only while the Sheet is not built yet; once it is built, use the add-a-member section below, which confirms first)
  - Run `pm.py members apply --text-file .pm-agent/members.txt --me "姓名" --start {project root}`.
  - Before the Sheet is built it writes no sheet; it only saves the members and who the user is.
  - It prints `{"ok", "written", "not_written", "error"}`; a failure also carries `message`. Report as in [confirm-write](confirm-write.md).
- **Step 7｜build the Sheet**
  - Show the [confirmation screen](confirm-write.md): all seven sheets will be created in the user's Google Sheet. Name them: 📊 總覽 Dashboard, 🏃 Sprint 計畫, 📋 任務列表, 📈 甘特圖, 📝 工作日誌, 🔧 子任務清單, 👥 成員 & 貢獻度.
  - After `y`, run `pm.py init --start {project root}`. It prints `{"ok", "written", "not_written", "error"}`; a failure also carries `message`. Report as in [confirm-write](confirm-write.md).
- **Step 8｜after a successful `init`**
  - Save `detail_sheet` without asking: run `{skill}/../../shared/pm_settings.py put --owner project-manager --scope project --key detail_sheet --value-json true --start {project root}`. Building the Sheet already answered that question.
  - Run `pm.py tasks --json --start {project root}`.
    - No tasks → say the Sheet is ready and ask 「要現在討論並展開專案計畫嗎？」; yes → [plan](plan.md).
    - Tasks exist → say the Sheet is ready and how to see today's tasks: [tracking](tracking.md).

## Add a member, change a role

- **Step 1｜ask**
  - Ask for the full member list in the same `姓名 - 角色` format, and which one is the user. Start from the saved list: run `{skill}/../../shared/pm_settings.py get --key members --start {project root}` and show it.
- **Step 2｜preview**
  - Write the lines to `.pm-agent/members.txt`. Run `pm.py members preview --text-file .pm-agent/members.txt --start {project root}`.
  - It prints `added`, `role_changed` and `removed`.
  - Adding and removing people in one change is refused (it looks like a rename, and tasks refer to names). Ask the user to do it in two steps.
- **Step 3｜confirm and write**
  - Show the [confirmation screen](confirm-write.md): 👥 成員 & 貢獻度 is rewritten, and the assignee dropdowns of 📋 任務列表 and 📈 甘特圖 change.
  - After `y`, run `pm.py members apply --text-file .pm-agent/members.txt --me "姓名" --start {project root}`.
- Never suggest a role or a member.
