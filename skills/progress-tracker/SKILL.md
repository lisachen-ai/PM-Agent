---
name: progress-tracker
description: Saves where a project stands so any AI can pick it up later, and shows the last saved state. Keeps a handoff snapshot, a decision log and a progress index for each project inside the project folder. Works without starting a workday. Use when the user, in any language or wording, wants to save progress, write a handoff before switching chat, AI or computer, record why something was decided, or see where the work stopped and continue it. Examples - cp, checkpoint, 存進度, 存 checkpoint, 記錄現況, handoff, 下次繼續, 換 AI, 切換 Codex, 開新對話, 看上次進度, 從上次繼續, 目前狀態, 現在到哪了, save progress, where did we stop. Not for starting, pausing or ending a workday.
---

# Progress Tracker

Save a short, structured handoff for the current project so the next conversation, on any AI tool, starts from the right place. Read it back in under a minute.

## Global constraints

- Reply in the user's language. Write record files with the Chinese headings and labels of the templates.
- Write everything to the user in plain words. Never show internal step labels or names (e.g. `Step 6: write journal.`), internal codes, commands, or JSON keys; say what they mean for the user instead. Paths and prompts the references tell you to show stay as written.
- Write only inside `progress_dir` from `context.py`: `handoff_YYYY-MM-DD.md`, `daily_log.md`, and `index.md` when `hub` is null. It is the project's `.pm-agent/progress/`, or the project's own sub-folder of the hub when `hub` is not null; then the hub index is written only by `context.py --index-status`.
- When `hub` is not null, or `context.py` returns an `error` code listed in [hub](../work-journal/references/hub.md#script-errors), follow that file. Never write another project's records. The Save flow's last step hands off to this plugin's work-journal-todo skill when it is installed; that skill, not this one, writes the journal.
- Ask before creating `.pm-agent/` in a folder that has none. Never treat the user's home folder as a project.
- Never write keys, tokens, passwords, personal data or paths outside the project into any record. Write file paths relative to the project root.
- Never edit or delete earlier entries of `daily_log.md`, or earlier rows of the project's own `index.md`. Only today's handoff, and in hub mode this project's one index row, may be replaced.
- Take paths, project name, time and git state from `context.py`. Never compute them yourself.
- Leave starting, pausing and ending a workday to this plugin's work-journal skill; workday status is optional here.

## Commands

`{skill}` is this skill's folder. Use any Python 3.9+ command (`python3`, `python` or `py -3`).

- Context: `{skill}/scripts/context.py [--start FOLDER] [--create]` → one JSON object: `project_root`, `progress_dir`, `project_name`, `now`, `today`, `timezone_used`, `latest_handoff`, `git`, `workday`, `hub`, `warnings`; in hub mode also `project_code` and `index_file`; `error` and `message` on failure.
- Hub index row: `{skill}/scripts/context.py --index-status TEXT --updated-by TEXT` → replaces this project's one row in the hub index.
- Set up a project: `{skill}/../../shared/pm_settings.py init-project --start FOLDER`

No Python → say the records cannot be located safely without it, and stop.

## Choose the flow

| The user wants to | Flow | Read first |
|---|---|---|
| Save progress, write a handoff, record decisions | Save | [checkpoint](references/checkpoint.md), then [decision-log](references/decision-log.md) at its Step 5 |
| See the last state, continue earlier work | Review | [review](references/review.md) |

Templates for the Save flow: [handoff](templates/handoff.md), [daily-log entry](templates/daily-log-entry.md), [index](templates/index.md).

Unclear → ask once: 「要存目前的進度，還是看上次的進度？」

## Before you reply

- Did every file this skill wrote go into `progress_dir`, and nowhere else?
- Is every decision written with its reason?
- Is there no secret, personal data or outside path in what you wrote?
