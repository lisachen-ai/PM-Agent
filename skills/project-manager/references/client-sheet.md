# Client schedule

Make an .xlsx schedule of the tasks the client acts on. Two steps: mark the client's tasks, then export.

- **Step 1｜list candidates**
  - `pm.py tag-client list --start {project root}` prints `[{"task_id", "title"}]`: tasks whose 甲方 column is blank and whose title suggests the client acts.
  - Empty list → ask the user which task IDs are the client's, if any.
- **Step 2｜ask**
  - Show the candidates in Traditional Chinese and ask which ones to mark as 甲方 tasks. Never mark any on your own.
- **Step 3｜confirm and mark**
  - Show the [confirmation screen](confirm-write.md): the 甲方 column of 📋 任務列表 gets `Y` for the chosen tasks.
  - After `y`, run `pm.py tag-client apply --ids TK-3,TK-8 --start {project root}`. It prints `{"tagged": N}`. An unknown ID writes nothing.
  - Tasks already marked need no step; skip to Step 4.
- **Step 4｜export**
  - `pm.py client-sheet --start {project root}` reads the Sheet and writes a local file `exports/client-schedule-YYYY-MM-DD.xlsx` under the project root. It changes nothing in the Sheet. A task finished before its due date gets 「提前完成」 in 調整說明; planned dates stay as in 📋 任務列表.
  - Tell the user the file path relative to the project, as the command prints it.
  - It needs openpyxl (in `requirements.txt`). Failure messages come from the command; show them as they are.
