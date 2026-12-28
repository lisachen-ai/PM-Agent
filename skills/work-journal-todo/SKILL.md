---
name: work-journal-todo
description: Keeps today's work journal todo list current while work happens, by editing only the journal's 今日工作項目, 明日待辦 and 依據文件 rows, one row at a time, so closing the day never needs conversation logs. Judge by meaning, not keywords - use whenever the user says, in any language or wording, that a work item started, finished, got blocked or moves to tomorrow, or asks to tidy the todo list. Examples - 更新代辦, 這項完成了, 這個搞定了, 審查過了, 卡在權限, 先放著明天弄, update todo, mark done. Also run it on your own, with caller plan-confirmed, right after the user approves a design or implementation plan you just proposed in this conversation (e.g. a reply like 確認，開始做). The work-journal and progress-tracker skills of this plugin call it after a break, after saving progress, and as the first step of closing the day. Never start it on your own when the same message starts, pauses or ends a workday or saves progress (開工, 中離, 收工, 存進度); those flows call it themselves.
---

# Work Journal Todo

Record what this conversation did into today's journal while work happens. The journal holds the todo list and each item's status; detailed progress and handoffs belong to progress-tracker, not here.

## Input

- `caller`: `user` (default), `plan-confirmed` (you run it yourself after a plan approval), `checkpoint` (from progress-tracker), `break` (from work-journal, when the break saved no progress), or `end` (first step of a close in work-journal).
- `day`: only with `caller = end` on a late close, when this conversation is that unclosed day's own conversation. It is that day's date (`state.date`). Otherwise the day is today.

## Global constraints

- Reply in the user's language. Row content follows the journal's Chinese headings.
- Write everything to the user in plain words. Never show internal step labels or names (e.g. `Step 6: write journal.`), internal codes, commands, or JSON keys; say what they mean for the user instead. Paths and prompts the references tell you to show stay as written.
- Write only the target day's journal (today, or `day` on a late close), and inside it only rows of `## 今日工作項目`, `## 明日待辦` and `## 依據文件`.
- Never delete or reorder rows, rewrite the whole file, or touch any other section (時間紀錄, 中離紀錄, 今日工作歸納). Only exception: replace a section's empty template placeholder (an all-blank row or `（無）`) with its first real row.
- Do not ask before writing. Ask one question only when the target row is ambiguous and `caller` is `user` (see [update-rules](references/update-rules.md#ambiguous-target)).
- Use only this conversation and the files below. Never read conversation logs or other sessions' transcripts. Never call the Notion API, run a Notion sync, or call project-manager. The only Notion data you read is the local `items` lookup in [update-rules](references/update-rules.md#notion-alignment), and only when adding a row.
- Take every time from `now`. Never compute or look up the time yourself.
- Never write keys, tokens or personal data. Paths follow [update-rules](references/update-rules.md#依據文件).
- When the status output's `hub` is not null, or it returns an `error` code listed in [hub](../work-journal/references/hub.md#script-errors), follow that file: it replaces `{project_root}` in the `init-project`, `items` and `notion_project_id` commands below with `hub.hub_root`, and the `project_code` setting with `hub.code`. Change only rows of `hub.code`, or rows this conversation added, and make every journal edit inside its [shared write lock](../work-journal/references/hub.md#shared-writes).

## Commands

`{skill}` is this skill's folder. Use any Python 3.9+ command (`python3`, `python` or `py -3`).

- Day status: `{skill}/../work-journal/scripts/workday.py status --git-since {today}` → `project_root`, `journal_dir`, `now`, `today`, `state`, `stale`, `today_journal`, `git_log`, `detail_sheet`, `warnings`. Run it once without `--git-since` first if `today` is not known yet.
- Project code: `{skill}/../../shared/pm_settings.py get --key project_code`.
- Local Notion binding for row ownership: `{skill}/../../shared/pm_settings.py get --key notion_project_id --start {project_root}`. Interpret it through [update-rules](references/update-rules.md#column-values); do not call Notion.
- Cached Notion items (read-only, no network): `{skill}/../notion-projects/scripts/notion_sync.py items --project-root {project_root} [--code {專案代號} [--parent {母項目}]]`. Use it only as [update-rules](references/update-rules.md#notion-alignment) says.
- Keep journals out of git: `{skill}/../../shared/pm_settings.py init-project --start {project_root}`. It only puts back a missing `.pm-agent/.gitignore`; run it before the first write of each run.

`{skill}/../work-journal/` is missing → write nothing and stop. Say 「更新代辦需要搭配 work-journal 一起使用」 only when `caller` is `user`; any other caller gets no line.

## Flow

1. **Find the workday.** Run the status command.
   - `warnings` holds `state_corrupt` → 「開工狀態檔壞了，先說「開工」或「收工」讓 work-journal 處理。」
   - `project_root` is null, `state` is null, or `state.status` is neither `active` nor `ended` → 「今天還沒開工，先說「開工」再更新代辦。」
   - `caller` is `end` and `day` is given (late close from that day's own conversation) → use `{journal_dir}/{day}.md`; it is missing → stop silently. Skip the rest of this step.
   - `stale` is true → 「前一天還沒收工，先說「收工」補完再更新代辦。」
   - `state.date` is today and `state.status` is `ended`:
     - `caller` is `end` (the user is closing today again) → continue.
     - Otherwise → 「今天已收工，不再更新代辦。」
   - `state.date` is earlier than today and the day was closed → same as not started.
   - `state.date` is today and `state.status` is `active` → continue.
   - Continue → use `today_journal`. It is null → same as not started.
   - On a late close, 更新時間 is still the time part of `now`.
   - On a refusal, write nothing and stop. Show the refusal only when `caller` is `user`; for any other caller stop silently and return no line.
2. **Decide the changes.** Read the journal and compare it with what this conversation did. Use `git_log` only as a hint that a stage really finished; never add a row just because a commit exists, and never compare commit by commit. Follow [update-rules](references/update-rules.md).
3. **Write row by row.** Re-read the journal right before writing. If another conversation already changed a target row, keep its change and re-decide only what is still needed. Apply each change as one row replaced or one row inserted.
4. **Reply in one line.**
   - 「已更新代辦：新增 N 項、進行中 N 項、完成 N 項、阻塞 N 項、明日待辦 N 項、依據文件 N 份（{項目名 狀態圖示}, …）」 — keep this part order and drop every zero part. Append 「、待確認 N 項（{候選}）」 when it applies.
     - Count each changed row once: a row added to 今日工作項目 counts only in 新增, whatever its status; 進行中／完成／阻塞 count existing rows whose 狀態 changed to that status; 明日待辦 and 依據文件 count rows added to those sections.
     - In the parentheses list every changed 今日工作項目 and 明日待辦 item by name, each followed by its new status icon when it has one, e.g. 「（第 7 階段：開源準備 🔄, 回歸測試 ✅）」.
   - Nothing changed → 「代辦沒有需要更新的地方」.
   - `caller` is `checkpoint`, `break` or `end` → hand this line back to the caller instead of sending it yourself.
