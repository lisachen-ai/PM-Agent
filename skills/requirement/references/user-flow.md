# User flow

Goal: show how a user finishes a core task, and find the branches nobody mentioned.

## Steps

1. No file → copy `../templates/user-flow.md` to `docs/user-flow.md`. Form: [the example](../templates/user-flow-example.md).
2. List the core tasks in 流程總表: every 必做 story when there is a PRD. Draw a task that has a decision or a hand-over; otherwise write 「不畫」 and why.
3. Ask one round (`asking.md`) in this shape, then draw:
   - Show a text sketch per core task: 5–8 numbered steps built from the PRD or what the user said.
   - Hang each question on the step where the path is unclear, as one concrete situation, e.g. 「4. 送出報價 ← 客戶要改金額時：重出一份，還是在原單上改？」. At most 3 questions in total.
   - The user's corrections to the sketch are the round. Then draw one chart per task, about 5–12 boxes. Split a longer one.
   - 「先產出」 → skip the sketch and draw.
4. Review with `review.md`, checker `--gate flow`, and ask the user to confirm the flow. Confirmed → 狀態 已確認, fill 確認者.
5. Ask once 「要做 prototype 嗎？」; yes → `preferred-skills.md`.

## Drawing

- Heading `## UF-01 名稱`: a verb and a result.
- Start with `flowchart TD`. One arrow per line.
- Start and end `([文字])`; user action `[角色：動作]`; system response `[[系統：回應]]`; decision `{問題？}`.
- Label every line that leaves a decision: `D -- 是 --> E`.
- Every path ends or returns to an earlier step, failures too.
- No APIs, databases or servers.

## Findings that touch the PRD

| The flow changes | Do |
|---|---|
| step details | keep them in the flow |
| an important rule | ask, then change the PRD rule |
| a goal or the scope | ask, then `SKILL.md → ## When a goal or the scope changes` |
