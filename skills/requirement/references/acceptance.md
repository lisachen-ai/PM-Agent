# Acceptance

Goal: the client can tell pass from fail. Engineering tests are not part of this.

## Write

1. Recommend whether a file is needed, then let the user decide whether and when. Already stated in the request → do not ask.
   - Small project → the PRD's 完成方向, or a list in the conversation. Say that a list in the conversation is not kept for later conversations.
   - Several people check it, or a record is needed → a file.
2. File → copy `../templates/acceptance.md` to `docs/acceptance.md`. Form: [the example](../templates/acceptance-example.md).
3. Which spec is this based on, and who confirmed it when? Only the user can tell. Not confirmed → 依據 「草稿，規格未確認」 and 狀態 stays 草稿. A prototype is not a confirmed spec.
4. Ask one round (`asking.md`), then write. Cover the normal case; add exceptions and limits only when they exist. 「要快」 → 「3 個步驟內完成」, and only with a number the user gave or marked 「AI 建議」.
5. Review with `review.md`, checker `--gate list`, and ask for confirmation of the list. Confirmed → 狀態 清單已確認.

## Check (G5, after the build)

1. Go through every row. Check it yourself only if you can; otherwise ask the user to try it and report.
2. Record 結果 and 證據 (what was seen, a file name). The code looking right is not evidence.
3. Run `--gate g5`. 沒過 → list them for the developers. A row that turns out wrong is a requirement change: ask the user.
4. All passed and the G5 confirmers agreed, as told by the user → 狀態 驗收完成.

No list exists → offer to write one from the PRD's 完成方向 or the spec first.
