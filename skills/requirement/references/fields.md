# Fields

Goal: every document has the same shape, and someone who missed the discussion reads it the same way.

## Contents

- [Marks](#marks)
- [Writing rules](#writing-rules)
- [IDs](#ids)
- [Fixed options](#fixed-options)
- [PRD](#prd)
- [User flow](#user-flow)
- [Acceptance list](#acceptance-list)

## Marks

| Mark | Meaning |
|---|---|
| 一定要清楚 | never 待釐清; the PRD cannot be confirmed without it |
| 必填 | one sentence is enough; unknown → 「待釐清 Q-xx」, never blank |
| 必問 | rows, or 「無（已確認）」 only after the user says there is none, or 「待釐清 Q-xx」; write the last two as a line of text, not a row |
| 有才填 | nothing → 「無」 |
| AI | you fill it |

## Writing rules

- Keep all headings, columns and their order.
- Write each fact once and point to it by ID elsewhere; 摘要 is the only repeat.
- Name people as department plus role, not by personal name or contact.
- Put 「AI 建議」 in the cell, after the content. Remove it once the user agrees. An option column (優先順序, 類型 …) cannot hold the mark: put it in a text cell of the same row.
- Goals are results, not functions. Pains are problems, not missing solutions.
- 不做: the function does not exist this time. A rule: it exists but is limited.

## IDs

P pain, G goal, US story, R rule, A assumption, RK risk, Q question, D decision, S reference, UF flow, AC acceptance: two digits, e.g. `P-01`. Never reuse one. A removed item is noted in 決策紀錄, linked to an item that still exists.

## Fixed options

<!-- check_docs.py reads the same values; a test compares them. -->

- PRD 狀態：草稿／已確認
- 依據：客戶說明／數據／訪談觀察
- 角色類型：使用者／決策者／受影響者
- 優先順序：必做／應做／可做
- 範圍決定：這次做／之後做／不做
- 規則類型：業務規則／法規／時程／相容性／資安與個資／跨部門配合／其他
- 風險類型：風險／假設
- 風險影響：高／中／低
- 待釐清狀態：未回答／帶著往下／已回答
- 資料類別：客戶需求／會議記錄／現有資料／設計與 prototype／規格／法規與標準／其他
- 誰可看：客戶可看／僅內部
- 流程狀態：草稿／已確認
- 驗收文件狀態：草稿／清單已確認／驗收完成
- 驗收類型：正常／例外／權限或限制
- 驗收結果：未驗／通過／沒過

## PRD

| Chapter | Field | Meaning | Mark |
|---|---|---|---|
| 0 文件資訊 | 文件負責人 | department and role | 必填 |
| 0 | 版本／更新日期, 文件狀態 | starts 0.1 and 草稿; 已確認 sets version 1.0 | AI |
| 0 | 摘要 | up to 3 sentences: whose problem, what is made, what success is | AI |
| 0 | 確認日期 | the day the user confirmed; cleared when the PRD goes back to 草稿 | AI |
| 1 客戶背景與現況 | 客戶與業務 | what the client does, for whom | 必填 |
| 1 | 現在怎麼做 | today's way from start to end, with tools | 必填 |
| 1 | 為什麼現在做 | the trigger | 必填 |
| 1 | 試過的方法 | what was tried and why it fell short | 有才填 |
| 2 痛點 | 誰, 問題, 依據 | who meets what, at which step; how we know | 一定要清楚 |
| 2 | 影響 | time, money, errors, experience | 必填 |
| 3 目標與成功指標 | 目標, 對應痛點 | the wanted result; P IDs | 一定要清楚 |
| 3 | 現在數字, 目標數字, 怎麼量 | real numbers only | 必填 |
| 4 使用者與利害關係人 | 角色, 部門或單位, 類型 | one row per role | 必填 |
| 4 | 需要什麼 | one sentence | 有才填 |
| 5 使用者故事 | groups | one `###` per usage scenario (e.g. 初始化, 每次使用, 學習閉環), named with the user; last group 其他 if needed; IDs run on across groups | 必填 |
| 5 | 身為, 我想, 以便 | a chapter 4 role; who, in this scenario, wants what and why; no screens or technology; no stage tag in the cell | 必填 |
| 5 | 對應, 優先順序 | P or G IDs. 必做: no goal without it. 應做: has a workaround. 可做: first to drop | 必填 |
| 5 | 完成方向 | one sentence on when it is achieved; no test details | 必填 |
| 6 範圍 | groups | same `###` names as chapter 5; may add 其他 for deliverables with no story (repo, README) | 必填 |
| 6 | `####` 這次做, 之後做, 不做 | inside each group, one `####` and its own table per decision; leave out a decision with no rows | 必填 |
| 6 | 這次做: 項目, 對應故事 | 項目: a feature or deliverable, not the story's words; one row may serve several stories; US IDs, or 無 for a deliverable with no story; every story in some 這次做 row; a story not done now leaves chapter 5 | 必填 |
| 6 | 之後做, 不做: 項目, 原因 | 必問 each: rows in some group, or a line under the chapter heading 「之後做：無（已確認）」／「不做：待釐清 Q-xx」 | 必問 |
| 7 規則與限制 | 類型, 內容, 適用故事 | only rules that change the direction; US IDs or 全部 | 必問 |
| 8 假設與風險 | 類型, 內容, 影響, 處理方式, 影響編號 | unproven, or may go wrong; 假設 → A, 風險 → RK | 有才填 |
| 9 待釐清 | 問題, 影響編號, 誰回答, 期限, 狀態, 答案 | what is unknown; 影響編號 names an existing ID | 有才填 |
| 10 決策紀錄 | 日期, 決定, 原因, 影響編號 | important choices | 有才填 |
| 11 參考資料 | 類別, 名稱, 連結, 提供者, 日期, 誰可看 | `prd.md → ## Reference materials` | 有才填 |

## User flow

| Block | Field | Meaning | Mark |
|---|---|---|---|
| 文件資訊 | 來源 | PRD version, spec, or 「使用者口述，無 PRD」 | 必填 |
| 文件資訊 | 狀態, 更新日期, 確認者 | | AI |
| 流程總表 | 故事或任務, 流程, 不畫的原因 | US ID or task name; UF ID or 「不畫」 | 必填 |
| each flow | 主要角色, 起點 | who acts; what starts it | 必填 |
| each flow | 對應故事, 其他角色, 前提 | US IDs or 無 | 有才填 |
| each flow | 例外: 情況, 系統回應, 使用者下一步 | | 有才填 |
| 待釐清 | same columns as PRD chapter 9 | only when there is no PRD; otherwise write to the PRD and put 「無」 | 有才填 |

## Acceptance list

| Block | Field | Meaning | Mark |
|---|---|---|---|
| 文件資訊 | 依據 | spec name and version, who confirmed it when; else 「草稿，規格未確認」 | 必填 |
| 文件資訊 | 清單確認者, G5 確認者 | who agrees the list; who accepts the result | 必填 |
| 文件資訊 | 狀態, 更新日期 | | AI |
| 清單 | 對應 | US, UF or R ID, or a function name | 必填 |
| 清單 | 類型, 情況, 動作, 預期結果 | one check per row; a reader can tell pass from fail | 必填 |
| 清單 | 結果, 證據 | starts 未驗; no evidence → stays 未驗 | at G5 |
| 待釐清 | as in the user flow | | 有才填 |
