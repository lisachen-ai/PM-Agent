# Manual setup steps (user-facing)

Show each block verbatim, one at a time, and wait for `好了` (`填好了` for B) before the next. These are the steps the Notion API cannot do for the user. Step D items come from the init result's `manual_steps`.

#### A. 建立 Notion integration
```
1. 用瀏覽器打開 https://www.notion.so/profile/integrations
2. 按「New integration」（新增整合）。
3. 名稱填「notion-projects」，選擇你要用的工作區，類型選「Internal」。
4. 在「Capabilities」勾選：Read content、Update content、Insert content。
5. 儲存。先不要複製金鑰，下一步再處理。
完成後回覆「好了」。
```

#### B. 填連線檔（金鑰和首頁連結）
```
剛剛已經用文字編輯器幫你打開「Notion 連線檔」。這個檔案只存在你的電腦，我不會讀它，也不會請你把內容貼到對話裡。
1. 在 integration 頁面找到「Internal Integration Secret」，按「Show」再按「Copy」，貼在 NOTION_TOKEN= 的後面。
2. 在 Notion 左側欄按「New page」（新增頁面），開一頁空白頁，標題建議取「專案管理系統」。
   這一頁會直接變成你的首頁：兩個資料庫、專案總覽、今日焦點都會建在這一頁裡。
3. 在這一頁按右上角「Share」（分享）→「Copy link」（複製連結），貼在 NOTION_HOME_URL= 的後面。
4. 存檔，關掉編輯器。
完成後回覆「填好了」。不要把金鑰或連結貼到對話裡。
```
- `cannot_open` 時改顯示：
```
編輯器沒有自動打開。請照下面的說明，在你自己的終端機（另開一個視窗）找到連線檔，用文字編輯器打開，照上面 1–4 填好：
{message}
完成後回覆「填好了」。
```
  - `{message}` = the `cannot_open` result's `message`, shown exactly as printed; you never run it yourself.

#### C. 把首頁分享給 integration
```
1. 打開剛剛當首頁的那一頁，按右上角「···」→「Connections」（連線）→ 搜尋你剛建立的 integration → 點它並按「Confirm」（確認）。
2. 只分享這一頁就好，不需要分享整個工作區。
完成後回覆「好了」。
```

#### D. 只能在 Notion 畫面設定的項目
Show each `manual_steps` item from the init-apply result as its own message, in order (D1, D2, D3, then any V items), in this shape, and wait for `好了` before the next:
```
【{id}｜{title}】
{text}
完成後回覆「好了」；卡住的話，把畫面截圖給我。
```
After the last item, show:
```
【最後｜清掉多餘的預設視圖（可略過）】
1. 打開「專案資料庫」和「任務資料庫」，上方視圖分頁裡如果有「Default view」（預設檢視），那是 Notion 自動產生的。
2. 在「Default view」上按右鍵 →「Delete view」（刪除視圖）。
完成或想略過，都回覆「好了」。
```

#### E. 刪除範例專案（只有建立了範例時）
```
範例專案「範例專案（可刪除）」是讓你看進度條、阻塞數和子項目怎麼運作的；「範例構想（可刪除）」是讓你看構想長什麼樣子。看完後：
1. 在任務資料庫選取範例專案底下的 7 筆任務（2 個母任務、5 個子項目），按右鍵 → 刪除（Delete）。
2. 在專案資料庫的「範例專案（可刪除）」上按右鍵 → 刪除。
3. 在專案資料庫的「範例構想（可刪除）」上按右鍵 → 刪除（它在首頁的「💡 Idea 構想區」）。
想先留著也可以，之後再刪。完成後回覆「好了」。
```
