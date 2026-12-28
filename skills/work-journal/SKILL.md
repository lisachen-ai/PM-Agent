---
name: work-journal
description: Keeps a daily work journal for each project, inside the project folder. It starts the day with a short briefing, records breaks (saving progress on leaving), and closes the day. Closing counts the work hours, confirms the day's items, summary and tomorrow's to-dos once, saves a progress handoff, and marks the day closed. If an earlier day was never closed, it closes that day first. Use when the user, in any language or wording, starts, pauses, resumes or ends a workday. Examples - 上班, 上班了, 開工, 開始工作, 開始上班, start work, 中離, 先離開一下, 暫停工作, 回來了, 我回來了 (back from a break), 下班, 下班了, 收工, 結束工作, 工作結束, end work. Also use, when a hub is in use, if the user wants a registered project managed with the detail sheet (project-manager) or in Notion, or wants that stopped - 這個專案要用詳細表, proj-b 要用 Notion 管理, proj-a 不用詳細表了. Not for saving or reviewing progress without a workday (存進度, 看上次進度); progress-tracker does that.
---

# Work Journal

Keep one journal per day for the current project.

- Times, hours and the workday state come from a script, so they are the same on any AI tool.
- The AI handles the conversation and writes the journal's tables and summary.

## Global constraints

- Reply in the user's language. Write journals with the Chinese headings of [the template](templates/journal.md).
- Take every date, time, work-hour figure and path from `workday.py`. Never compute them yourself.
- Write only in the journal folder `workday.py status` returns (`journal_dir`): the project's `.pm-agent/journal/`, or the hub's when `hub` is not null. Settings change only through the shared settings script (detail sheet, `hub_opt_out`); the hub and its registry change only through `pm_hub.py` as [hub: Registry changes](references/hub.md#registry-changes) says.
- When `hub` is not null, or a script returns an `error` code listed in [hub](references/hub.md#script-errors), follow [hub](references/hub.md).
- Ask before creating `.pm-agent/` in a folder that has none. Never treat the user's home folder as a project.
- Never overwrite an existing journal when the day starts; start only adds its opening rows. Rewrite the whole journal only on close, after the user has confirmed. Rows written by this plugin's work-journal-todo skill, called as the references say, are the exception: that skill writes them during the day without asking.
- Never write another skill's files yourself. Hand data to that skill through its own folder next to this one.
- Resolve optional integrations with [handoffs](references/handoffs.md#enabled-integrations); disabled integrations stay silent. Report an enabled integration's missing skill or failed sync in one line and carry on. For other sibling skills, follow the flow's skip rule. Always finish by marking the day closed.
- Never write keys, tokens, personal data, or paths outside the project into a journal or the state file. Show paths relative to the project. Only exception: the journal's 依據文件 section may hold the full path of a document outside the project.
- Write everything to the user in plain words. Never show internal step labels or names (e.g. `Step 6: write journal.`), internal codes, commands, or JSON keys; say what they mean for the user instead. Paths and prompts the references tell you to show stay as written.

## Commands

`{skill}` is this skill's folder. Use any Python 3.9+ command (`python3`, `python` or `py -3`).

`{skill}/scripts/workday.py <command> [--start FOLDER]` prints one JSON object. On failure it prints `error` and `message`.

| Command | Use |
|---|---|
| `status [--git-since DATE]` | project, folders, `now`, `today`, state, `stale`, journals, handoff and when it was saved, decision log, `detail_sheet`, `git_log`, `hub` (null without a hub), `hub_offer` |
| `start --at HH:MM` | create today's journal and open the day |
| `create-journal --date DATE --at HH:MM` | rebuild a missing journal for an earlier day; never overwrites |
| `briefing [--rows] [--mode end] [--date DATE] [--sheet-failed CODE,CODE]` | read-only, local files only: the journal's rows before a sync (`--rows`), or the items, highlights and rows to write for a start or a close; see [journal-rules: Items from briefing](references/journal-rules.md#items-from-briefing) |
| `break --at HH:MM` / `return --at HH:MM` | record leaving and coming back |
| `hours --date DATE (--end HH:MM \| --unknown)` | work hours of a day |
| `check-task-hours --hours 1.5,2 [--total H]` | per-task hours must not add up to more than the day |
| `end --date DATE --end HH:MM [--late \| --update]` | mark the day closed |
| `sync-claim`, `sync-finish`, `pm-read`, `pm-read-mark` | hub mode only; run them as [hub: Workday across projects](references/hub.md#workday-across-projects) says |

To set up the hub and register projects, follow [start](references/start.md) Step 1; it uses `{skill}/../../shared/pm_hub.py init | detect | register | add-worktree`. Tool switches use `set-tools` and `sync-tools`, as [hub](references/hub.md#tool-switches) says.

No Python → say the journal cannot be kept safely without it, and stop.

## Choose the flow

| The user wants to | Read first |
|---|---|
| Start the day | [start](references/start.md) |
| Step away, or come back from a break | [break](references/break.md) |
| End the day | [end](references/end.md) |
| Use or stop the detail sheet or Notion for a project in a hub | [hub: Tool switches](references/hub.md#tool-switches) |

All three use [journal-rules](references/journal-rules.md) for the tables, and [handoffs](references/handoffs.md) for what goes to other skills.

During the day, `{skill}/../work-journal-todo/` keeps the journal's item tables current. Work-journal calls it only where [break](references/break.md) and [end](references/end.md) say so; the start never calls it.

Unclear → ask once: 「要開工、中離、回來，還是收工？」

## Before you reply

- Did every time and hour figure come from the script?
- Did the user confirm the journal content before you rewrote it on close? (Todo-skill row updates need no confirmation.)
- On a late close, did you leave the closed day's progress files untouched?
- Is there no secret, personal data or outside path in what you wrote?
