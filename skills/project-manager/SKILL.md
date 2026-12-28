---
name: project-manager
description: Agile project management for small teams (1-8 people), backed by one Google Sheet. Covers five things. (1) Turn a PRD or project documents into a plan and build the Sheet - Epics, tasks, owners, sprint plan, Gantt chart, dashboard. (2) Track the project - standup report, task updates, overdue and blocked alerts. (3) Team workload in hours. (4) Team log and handovers - each day's progress, hours per task, notes for teammates. (5) Batch plan adjustment - change dates, owners or sprints, add or remove tasks in one go. Also builds the client schedule (.xlsx). Use when the user, in any language or wording, asks for 專案管理, 規劃任務, 展開計畫, 站立報告, 任務, 進度, 更新任務, 工作量, 工時, 交辦, 交接, 計畫調整, 延期, 改負責人, 新增成員, 同步 Sprint, 客戶時程表, or says project plan, sprint, standup, task update, workload, handover, reschedule. Workday start and close (上班, 收工) belong to work-journal, which calls this skill when needed.
---

# Project Manager

Manage a small team's project in one Google Sheet. A Python script reads and writes the Sheet; the AI handles the conversation, the plan and the confirmations.

## Commands

`{skill}` is this skill's folder. Use any Python 3.9+ command (`python3`, `python` or `py -3`).

`{skill}/scripts/pm.py <subcommand> --start {project root} [args]`

- Settings are read and written with `{skill}/../../shared/pm_settings.py` (same Python, same `--start`).
- `{project root}` is the folder that holds `.pm-agent/`. Never use the user's home folder. Unknown → ask once.
- Success prints text or JSON. Failure prints `{"ok": false, "error": ..., "message": ...}` and exits 2.
- Write commands (`init`, `plan`, `update`, `eod`, `members apply`, `tag-client apply`, `gantt-refresh`, `adjust apply`, `sync apply`, `current-sprint`) print `{"ok", "written", "not_written", "error"}`, plus `message` on failure.
- On failure, show `message` as it is, report `written` and `not_written` as in [confirm-write](references/confirm-write.md), and stop. Never add a guess about the cause.

| Subcommand | Use | Flow |
|---|---|---|
| `status` | `{"set_up", "connected"}`, no Sheet access | [setup](references/setup.md) |
| `secret-file`, `check`, `members`, `init` | set up the project, change members | [setup](references/setup.md) |
| `plan`, `calendar` | write a confirmed plan to the Sheet; list non-working days | [plan](references/plan.md) |
| `standup`, `update`, `tasks --json [--with-epics] [--mine] [--plan]`, `sync preview\|apply`, `current-sprint [N]` | track the project, sync 🏃 Sprint 計畫, see or set the current sprint | [tracking](references/tracking.md) |
| `adjust preview\|apply --changes-file FILE`, `gantt-refresh` | batch plan adjustment, redraw the Gantt chart | [adjust](references/adjust.md) |
| `eod --entries-file FILE` | record a day's progress and hours | [daily-log](references/daily-log.md) |
| `tag-client`, `client-sheet` | client schedule | [client-sheet](references/client-sheet.md) |

## Global constraints

- Show every Sheet write first and write only after the user confirms. Read [confirm-write](references/confirm-write.md) before any write.
- Never print, read or ask for the Sheet URL, the key-file path or any key content, and never run `secret-file --print`. The user fills the connection file on their own computer.
- Members come from the user as `姓名 - 角色`. Never suggest roles or members.
- Reply to the user in Traditional Chinese. Say 「工作量」 for hours-based load.
- Write everything to the user in plain words. Never show internal step labels or names (e.g. `Step 6: write journal.`), internal codes, commands, or JSON keys; say what they mean for the user instead. Paths and prompts the references tell you to show stay as written.
- Stop at the first error. Say which sheets were written and which were not. No silent retry, no automatic rollback.
- Run `status` first when unsure the project is set up.

## Choose the flow

| The user wants to | Read first |
|---|---|
| Set up a new project, connect the Sheet, add members or change roles | [setup](references/setup.md) |
| Discuss and expand a plan, build the Sheet | [plan](references/plan.md) |
| See today's tasks, standup, overdue or blocked work; mark a task done; see the team's 工作量; sync the Sprint plan (「同步」), ask which sprint is current, or change it | [tracking](references/tracking.md) |
| Record today's progress, hours and handovers | [daily-log](references/daily-log.md) |
| Make the client schedule | [client-sheet](references/client-sheet.md) |
| Change dates, owners or sprints, add or remove tasks | [adjust](references/adjust.md) |

Unclear → ask once which of these the user means.

## Other skills

Other skills reach this skill only through its folder, `{skill}/../project-manager/`, and run only these commands: `status`, `standup`, `tasks --json [--with-epics] [--mine] [--plan]`, `eod --entries-file`, `update`, `adjust preview --changes-file`, and `subtasks preview|apply --items-file` (apply only after the user approves the preview).

## Before you reply

- Did the user confirm every Sheet write you made?
- Is there no URL, path or key in what you showed?
- Did you report written and not-written sheets after any failure?
