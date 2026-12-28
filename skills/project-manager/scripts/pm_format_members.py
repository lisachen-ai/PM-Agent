# scripts/pm_format_members.py
"""Build 成員 & 貢獻度 sheet rows with live COUNTIF/SUMIF formulas."""
from pm_constants import (
    EXPECTED_PCT_NOTE, PERCENT_FORMAT, PERCENT_ONE_DECIMAL_FORMAT, STATUS_DONE,
)
from pm_formulas import NOT_EPIC, log_col, member_done_count, member_done_sp, task_col
from sheets_api import make_note_request, make_number_format_request
from sheet_schema import literal_sheet_text


def build_member_rows(members: list) -> list:
    """
    Return rows for 成員 & 貢獻度 with live formulas referencing 📋 任務列表.

    Row structure (10 cols):
      Name | Role | 預期貢獻%(manual) | 實際貢獻%(formula) | 完成SP(formula) | 完成任務數(formula) | 備注 | 總工時數(Python) | 工時貢獻比例(Python) | 工時累計截至(Python)
    """
    status_col = task_col("Status")
    log_date_col, log_member_col, log_hours_col = log_col("日期"), log_col("成員"), log_col("工時")
    done_total = f'COUNTIFS({status_col},"{STATUS_DONE}",{NOT_EPIC})'
    rows = []
    for i, m in enumerate(members):
        r = i + 2  # 1-indexed sheet row (row 1 = header)
        actual_pct = f'=IF({done_total}=0,"",F{r}/{done_total})'
        done_sp = f"={member_done_sp(f'A{r}')}"
        done_tasks = f"={member_done_count(f'A{r}')}"
        rows.append([
            literal_sheet_text(m["name"]),
            literal_sheet_text(m.get("role", "")),
            "",           # 預期貢獻% — manual
            actual_pct,
            done_sp,
            done_tasks,
            "",           # 備注
            f"=SUMIF({log_member_col},A{r},{log_hours_col})",                                      # 總工時數
            f'=IF(SUM(H$2:H$100)=0,"",H{r}/SUM(H$2:H$100))',                                      # 工時貢獻比例
            f"=IFERROR(TEXT(MAXIFS({log_date_col},{log_member_col},A{r}),\"yyyy-mm-dd\"),\"\")",  # 工時累計截至
        ])
    return rows


def member_format_requests(sheet_id: int) -> list:
    """Percent formats for 實際貢獻% (D) and 工時貢獻比例 (I), and the note on 預期貢獻% (C1)."""
    return [
        make_number_format_request(sheet_id, 1, None, 3, 4, "PERCENT", PERCENT_FORMAT),
        make_number_format_request(sheet_id, 1, None, 8, 9, "PERCENT", PERCENT_ONE_DECIMAL_FORMAT),
        make_note_request(sheet_id, 0, 2, EXPECTED_PCT_NOTE),
    ]
