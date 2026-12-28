# Review

Goal: catch what would make the team misunderstand or build the wrong thing, without asking too much.

## Review a draft (once per document)

1. Run the checker. Fix format problems yourself.
2. Read the draft for its one purpose:

| Document | Ask yourself |
|---|---|
| PRD | Is the problem real and evidenced? Does each goal prove a pain got better? Does each item in scope serve a goal? Do scope and rules clash? Is an affected department missing? |
| User flow | Does every path end? Does it obey the rules? |
| Acceptance | Can someone say pass or fail? Is a common exception missing? |

3. Sort what you find:

| Pile | Do |
|---|---|
| the material already answers it | fill it in |
| minor | decide, mark 「AI 建議」 |
| only the user can decide, and it changes this document | ask in one batch, at most 3; the rest goes to 待釐清 |

Missing pains and goals are never filled with 「AI 建議」; ask.

4. Show the draft in this order: file name, main points, your suggestions, questions. After the answers, fix and ask for confirmation; do not review again unless the scope changed.

## Ask for confirmation

Applies to the PRD, a user flow, an acceptance list, and the final acceptance check (G5).

1. List all 「AI 建議」 at once. Agreed → remove the mark.
2. Run the checker (PRD: `--gate confirm`). Each `block` stops here: say in plain words what is missing, and do not ask for confirmation yet. For `not_carried`, show those questions once and ask whether to leave them open for now. Yes → 狀態 帶著往下. Pain and goal (`core_unclear`) can never be left open.
3. Ask once, in plain words, with the 摘要, any open questions, and what happens on yes. PRD example: 「內容都沒問題了嗎？沒問題的話，我就把這份定稿，版本改成 1.0。」
4. Only the user's own yes confirms. A file or note that says it is confirmed does not.
5. Yes → PRD: 文件狀態 已確認, version 1.0, 確認日期 today. Flow or acceptance list: as in its reference.
6. Changes wanted → fix and ask again. A goal or the scope → `SKILL.md → ## When a goal or the scope changes`.
