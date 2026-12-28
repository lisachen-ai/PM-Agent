# The user's preferred skills

Goal: the user keeps their own tools for prototypes and development, without choosing from zero each time.

Keys: `default_skills.prototype` and `default_skills.development`, chosen separately.

## Steps

1. Read the saved choice: `pm_settings.py get --key default_skills.prototype`

| Saved | Do |
|---|---|
| a skill available now | ask 「上次用 X，這次也用嗎？」 |
| a skill not available | say so, then offer the list |
| nothing | offer the list |

2. The list: fitting skills in this session, plus 「其他」 and 「跳過」. Nothing fits → say so and offer only those two.
3. After a new choice, ask 「只用這次，還是設為預設？」. Only for 預設:
   `pm_settings.py put --owner requirement --scope global --key default_skills.prototype --value-json '"skill-name"'`
4. Call it with the document paths only: no keys, no private settings. For development, add:

```
需求以 docs/ 內的文件為準，已確認的內容不要重問。
技術流程、規格和實作由你負責。
需求做不到或互相矛盾時，停下來回報編號和原因，不要自行改需求。
```

5. A prototype is done → register it in the PRD's 參考資料 if there is a PRD. Remind once: after the internal spec is confirmed, come back to Clara for acceptance.

The command prints `error` → show its `message`, use the choice this time only, and continue. Never edit the settings file by hand.
