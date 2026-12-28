# PRD

Goal: agree on the problem first, then on the direction. How to build and how to test come later.

## Steps

1. No file → copy `../templates/prd.md` to `docs/prd.md`. For style, see [the example](../templates/prd-example.md); copy its form, never its content.
2. Register what the user gave in [Reference materials](#reference-materials).
3. Ask as in `asking.md`, saving each answer. In round 1, propose the usage scenarios (for example 初始化, 每次使用, 學習閉環) that will group the stories and the scope.
4. Draft every chapter, then review with `review.md`. The draft's main points go in the reply; name the file.
5. Ask the user to confirm, as in `review.md → ## Ask for confirmation`. No user flow is needed first.

Keep version, date, 摘要 and 文件狀態 current at every change. Before confirmation the version counts up from 0.1; confirmation makes it 1.0.

## Stories and scope

- Group both chapters by the same usage scenarios, one `###` each; use 其他 last for what fits no scenario.
- A story says who, in this scenario, wants what and why.
- In each scope group, split 這次做, 之後做 and 不做 into their own `####` tables. A row says what is delivered (a feature or a deliverable). Do not copy the story's sentence; one row may serve several stories.

## Reference materials

- Add a row for each brief, meeting note, attachment, existing system or form, spec or prototype, whenever one appears. Ask for a missing link in passing, never as one of the questions.
- 連結: a URL, a path inside the project, or 「對話提供，無連結」. Never a personal computer path or a URL with a key or password.
- 誰可看: unsure → 僅內部. When the user wants to show or send the PRD to the client, run `--gate share`: replace the link of every 僅內部 row with 「內部保存」; a sensitive name → delete the row.
- A listed link is not a read link. Use as evidence only what you opened or the user told you.
