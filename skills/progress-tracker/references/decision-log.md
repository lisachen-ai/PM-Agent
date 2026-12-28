# Decision log rules

`daily_log.md` keeps decision reasoning so it can later become project rules, reusable cross-project rules, or a milestone review. Write only durable knowledge; leave task progress and one-off results to the handoff.

#### Pick entries

- Infer candidates from the conversation yourself. Ask the user only when nothing can be inferred.
- Classify each candidate by signal strength:
  - **Strong decision** (one is enough): a conclusion the user confirmed, content the user edited into its final form, a project architecture or flow the user confirmed, a change direction the user confirmed, an explicit discussion of a reusable rule.
  - **Strong problem or pitfall** (one is enough): the user corrected a wrong judgment by the AI; a workflow gap that can repeat; an overwrite or routing error; a wrong order of steps; frustration tied to a recurring behavior; a negative boundary such as 「不要把 X 當成 Y」.
  - **Medium observation** (needs two or more, unless the user names it): a repeated preference, a stable project trait, a pattern that works but is not confirmed, a user choice that hints at a future rule.
  - **Not a signal**: one-off tasks, environment failures.
- Keep a candidate only when all three are yes:
  1. Will it change how an AI acts in the future?
  2. Will it stay valid over time?
  3. Is it a concrete event, not general knowledge someone could look up?

#### Choose the entry type

- 決定 → tells a future AI which approach, architecture, flow, direction or rule to follow.
- 問題／坑 → tells a future AI which repeatable failure, workflow gap, order mistake or false equivalence to avoid.
- 觀察 → a reusable background pattern that shapes judgment but does not yet command an action.

#### Write each field

- Write the first field of every type (問題 or 現象) at the level of the task class, workflow pattern, architecture choice or judgment mode it applies to. Never write the literal step where it happened.
- 決定 must keep 為什麼這樣解. Omit 重要原則或限制 only when there is none.
- Prefix each 決定 with `［{專案}］` when the day's work spans two or more projects.
- Omit 觀察 when there is none.

Good: 「採用三份檔案分開記錄：交接、決策原因、每日活動各自分開，讓接手、追原因、看活動互不干擾。」
Not a decision-log entry: 「跑 grep 找到 12 筆。」「今天有三個待辦。」
