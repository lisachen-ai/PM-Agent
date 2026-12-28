# scripts/pm_dashboard_charts.py
"""Build dashboard values and Sheets API addChart requests."""
from pm_constants import (
    DASHBOARD_SHEET, EPIC_TYPE, PERCENT_ONE_DECIMAL_FORMAT, SPRINT_SHEET, STATUS_BLOCKED, STATUS_DONE, TASK_STATUSES,
)
from pm_formulas import NOT_EPIC, TASK_ROWS, completion_pct, current_sprint_ref, log_col, member_done_sp, task_col
from sheet_schema import literal_sheet_text

DASHBOARD_ROWS = 140
DASHBOARD_COLS = 13

STATUS_DATA_ROW = 60
EPIC_DATA_ROW = 70
MEMBER_DATA_ROW = 95
DAILY_HOURS_ROW = 112
DAILY_DONE_SP_ROW = 112
MAX_EPICS = 20
MAX_DAILY_ROWS = 30


def _anchor(sheet_id, row, col, width=420, height=300):
    return {
        "overlayPosition": {
            "anchorCell": {"sheetId": sheet_id, "rowIndex": row, "columnIndex": col},
            "offsetXPixels": 0,
            "offsetYPixels": 0,
            "widthPixels": width,
            "heightPixels": height,
        }
    }


def _blank_dashboard_rows(rows: int = DASHBOARD_ROWS, cols: int = DASHBOARD_COLS) -> list:
    return [["" for _ in range(cols)] for _ in range(rows)]


def _set_row(rows: list, row_num: int, values: list) -> None:
    row = rows[row_num - 1]
    for idx, value in enumerate(values):
        if idx < len(row):
            row[idx] = value


def build_dashboard_values(config: dict) -> list:
    """Return a rectangular chart-first dashboard payload for A1:M140."""
    task_id = task_col("ID")
    title = task_col("Title")
    parent_id = task_col("Parent ID")
    assignee = task_col("Assignee")
    status = task_col("Status")
    sp = task_col("Story Points")
    due = task_col("Due Date")
    actual = task_col("Actual End Date")
    blocked = task_col("Blocked By")
    log_date = log_col("日期")
    log_member = log_col("成員")
    log_hours = log_col("工時")
    handover = log_col("交代事項")

    type_col = task_col("Type")
    task_filter = f"({task_id}<>\"\")*({task_id}<>\"ID\")*({type_col}<>\"{EPIC_TYPE}\")"
    done_sp = f"SUMIFS({sp},{status},\"{STATUS_DONE}\",{NOT_EPIC},{TASK_ROWS})"
    total_sp = f"SUMIFS({sp},{NOT_EPIC},{TASK_ROWS})"
    total_hours = f"SUM({log_hours})"

    rows = _blank_dashboard_rows()

    _set_row(rows, 1, ["📊 專案圖表監控", "", literal_sheet_text(config.get("project_name", "")), "", current_sprint_cell_formula()])
    _set_row(rows, 3, ["專案完成率（依點數）", "Done SP / Total SP", "總工時", "SP / hr", "Blocked", "逾期"])
    _set_row(rows, 4, [
        f"={completion_pct(NOT_EPIC)}",
        f"={done_sp}&\" / \"&{total_sp}",
        f"=ROUND({total_hours},1)",
        f"=IFERROR(ROUND({done_sp}/{total_hours},2),0)",
        f"=COUNTIFS({status},\"{STATUS_BLOCKED}\",{NOT_EPIC})",
        f"=SUMPRODUCT({task_filter}*({status}<>\"{STATUS_DONE}\")*({due}<>\"\")*({due}<TODAY()))",
    ])

    _set_row(rows, 7, ["任務狀態分布", "", "", "", "", "", "", "Epic 完成度"])
    _set_row(rows, 22, ["成員工時 vs 完成 SP", "", "", "", "", "", "", "每日工時趨勢"])
    _set_row(rows, 37, ["逾期任務", "", "", "", "", "", "", "每日完成 SP 趨勢"])
    _set_row(rows, 38, [
        f"=IFERROR(FILTER({{ {task_id},{title},{assignee},{due} }},{task_filter}*({status}<>\"{STATUS_DONE}\")*({due}<>\"\")*({due}<TODAY())),\"無逾期任務\")",
        "", "", "", "", "", "",
        f"=IFERROR(FILTER({{ {task_id},{title},{assignee},{blocked} }},{task_filter}*({status}=\"{STATUS_BLOCKED}\")),\"無 Blocked 任務\")",
    ])
    _set_row(rows, 52, ["近期交辦"])
    _set_row(rows, 53, [
        f"=IFERROR(QUERY({{ {log_date},{log_member},{handover} }},\"select Col1, Col2, Col3 where Col3 is not null order by Col1 desc limit 5\",0),\"無近期交辦\")",
    ])

    _set_row(rows, STATUS_DATA_ROW, ["狀態", "數量"])
    for offset, status_name in enumerate(TASK_STATUSES, start=1):
        _set_row(rows, STATUS_DATA_ROW + offset, [
            status_name,
            f"=COUNTIFS({status},\"{status_name}\",{NOT_EPIC})",
        ])

    _set_row(rows, EPIC_DATA_ROW, ["Epic", "完成率%"])
    for idx in range(MAX_EPICS):
        row_num = EPIC_DATA_ROW + 1 + idx
        epic_cell = f"A{row_num}"
        _set_row(rows, row_num, [
            epic_list_formula(idx + 1),
            f"=IF({epic_cell}=\"\",\"\",ROUND({completion_pct(f'{parent_id},{epic_cell}')}*100,1))",
        ])

    _set_row(rows, MEMBER_DATA_ROW, ["成員", "總工時", "完成 SP"])
    for idx, member in enumerate(config.get("members", []), start=1):
        name = member.get("name", member) if isinstance(member, dict) else member
        name_cell = f"A{MEMBER_DATA_ROW + idx}"
        _set_row(rows, MEMBER_DATA_ROW + idx, [
            literal_sheet_text(name),
            f"=SUMIF({log_member},{name_cell},{log_hours})",
            f"={member_done_sp(name_cell)}",
        ])

    _set_row(rows, DAILY_HOURS_ROW, [
        f"=IFERROR(QUERY({{ {log_date},{log_hours} }},\"select Col1, sum(Col2) where Col1 is not null group by Col1 order by Col1 label sum(Col2) '工時'\",0),{{\"日期\",\"工時\"}})",
        "", "", "",
        f"=IFERROR(QUERY({{ {actual},{sp},{status},{type_col} }},\"select Col1, sum(Col2) where Col3 = 'Done' and Col4 <> 'Epic' and Col1 is not null group by Col1 order by Col1 label sum(Col2) '完成 SP'\",0),{{\"日期\",\"完成 SP\"}})",
    ])
    return rows


def current_sprint_cell_formula() -> str:
    """E1: the title reads the current Sprint from the Sprint page's B1."""
    return f"=\"Current Sprint \"&'{SPRINT_SHEET}'!$B$1"


def epic_list_formula(k: int) -> str:
    """The k-th (1-based) Epic with tasks in the current Sprint, or blank."""
    parent_id, sprint, type_col = task_col("Parent ID"), task_col("Sprint"), task_col("Type")
    return (f"=IFERROR(INDEX(UNIQUE(FILTER({parent_id},{sprint}={current_sprint_ref()},"
            f"{type_col}<>\"Epic\",{parent_id}<>\"\")),{k}),\"\")")


def dashboard_sprint_updates() -> list:
    """Value updates that make the dashboard follow the Sprint page's B1 (E1 and the Epic list, A71..A90)."""
    first = EPIC_DATA_ROW + 1
    return [
        {"sheet": DASHBOARD_SHEET, "range": f"'{DASHBOARD_SHEET}'!E1", "values": [[current_sprint_cell_formula()]]},
        {"sheet": DASHBOARD_SHEET, "range": f"'{DASHBOARD_SHEET}'!A{first}",
         "values": [[epic_list_formula(k)] for k in range(1, MAX_EPICS + 1)]},
    ]


def build_dashboard_value_update(config: dict) -> dict:
    return {"range": f"'{DASHBOARD_SHEET}'!A1", "values": build_dashboard_values(config)}


def make_pie_chart_request(sheet_id, anchor_row, anchor_col,
                            domain_range, series_range, title="") -> dict:
    """Build addChart request for a pie chart."""
    return {
        "addChart": {
            "chart": {
                "spec": {
                    "title": title,
                    "pieChart": {
                        "legendPosition": "RIGHT_LEGEND",
                        "domain": {"sourceRange": {"sources": [domain_range]}},
                        "series": {"sourceRange": {"sources": [series_range]}},
                        "threeDimensional": False,
                    },
                },
                "position": _anchor(sheet_id, anchor_row, anchor_col),
            }
        }
    }


def make_bar_chart_request(sheet_id, anchor_row, anchor_col,
                            domain_range, series_ranges, title="") -> dict:
    """Build addChart request for a bar chart."""
    series = [
        {"series": {"sourceRange": {"sources": [r]}}, "targetAxis": "BOTTOM_AXIS"}
        for r in series_ranges
    ]
    return {
        "addChart": {
            "chart": {
                "spec": {
                    "title": title,
                    "basicChart": {
                        "chartType": "BAR",
                        "legendPosition": "BOTTOM_LEGEND",
                        "axis": [
                            {"position": "BOTTOM_AXIS"},
                            {"position": "LEFT_AXIS"},
                        ],
                        "domains": [{"domain": {"sourceRange": {"sources": [domain_range]}}}],
                        "series": series,
                        "headerCount": 1,
                    },
                },
                "position": _anchor(sheet_id, anchor_row, anchor_col),
            }
        }
    }


def make_line_chart_request(sheet_id, anchor_row, anchor_col,
                             domain_range, series_range, title="") -> dict:
    """Build addChart request for a line chart."""
    return {
        "addChart": {
            "chart": {
                "spec": {
                    "title": title,
                    "basicChart": {
                        "chartType": "LINE",
                        "legendPosition": "BOTTOM_LEGEND",
                        "axis": [
                            {"position": "BOTTOM_AXIS"},
                            {"position": "LEFT_AXIS"},
                        ],
                        "domains": [{"domain": {"sourceRange": {"sources": [domain_range]}}}],
                        "series": [
                            {"series": {"sourceRange": {"sources": [series_range]}},
                             "targetAxis": "LEFT_AXIS"}
                        ],
                        "headerCount": 1,
                    },
                },
                "position": _anchor(sheet_id, anchor_row, anchor_col),
            }
        }
    }


def _range(sheet_id, start_row, end_row, start_col, end_col) -> dict:
    return {
        "sheetId": sheet_id,
        "startRowIndex": start_row,
        "endRowIndex": end_row,
        "startColumnIndex": start_col,
        "endColumnIndex": end_col,
    }


def build_dashboard_chart_requests(sheet_id: int, config: dict) -> list:
    """Return chart requests for the chart-first Dashboard."""
    member_count = max(1, len(config.get("members", [])))
    return [
        make_bar_chart_request(
            sheet_id, 7, 0,
            _range(sheet_id, STATUS_DATA_ROW - 1, STATUS_DATA_ROW + 5, 0, 1),
            [_range(sheet_id, STATUS_DATA_ROW - 1, STATUS_DATA_ROW + 5, 1, 2)],
            "任務狀態分布",
        ),
        make_bar_chart_request(
            sheet_id, 7, 7,
            _range(sheet_id, EPIC_DATA_ROW - 1, EPIC_DATA_ROW + MAX_EPICS, 0, 1),
            [_range(sheet_id, EPIC_DATA_ROW - 1, EPIC_DATA_ROW + MAX_EPICS, 1, 2)],
            "Epic 完成度",
        ),
        make_bar_chart_request(
            sheet_id, 22, 0,
            _range(sheet_id, MEMBER_DATA_ROW - 1, MEMBER_DATA_ROW + member_count, 0, 1),
            [
                _range(sheet_id, MEMBER_DATA_ROW - 1, MEMBER_DATA_ROW + member_count, 1, 2),
                _range(sheet_id, MEMBER_DATA_ROW - 1, MEMBER_DATA_ROW + member_count, 2, 3),
            ],
            "成員工時 vs 完成 SP",
        ),
        make_line_chart_request(
            sheet_id, 22, 7,
            _range(sheet_id, DAILY_HOURS_ROW - 1, DAILY_HOURS_ROW + MAX_DAILY_ROWS, 0, 1),
            _range(sheet_id, DAILY_HOURS_ROW - 1, DAILY_HOURS_ROW + MAX_DAILY_ROWS, 1, 2),
            "每日工時趨勢",
        ),
        make_line_chart_request(
            sheet_id, 37, 7,
            _range(sheet_id, DAILY_DONE_SP_ROW - 1, DAILY_DONE_SP_ROW + MAX_DAILY_ROWS, 4, 5),
            _range(sheet_id, DAILY_DONE_SP_ROW - 1, DAILY_DONE_SP_ROW + MAX_DAILY_ROWS, 5, 6),
            "每日完成 SP 趨勢",
        ),
    ]


def build_dashboard_format_requests(sheet_id: int) -> list:
    """Return lightweight layout formatting for the dashboard surface."""
    dark = {"red": 0.13, "green": 0.29, "blue": 0.53}
    pale = {"red": 0.90, "green": 0.94, "blue": 0.98}
    requests = [
        {
            "repeatCell": {
                "range": _range(sheet_id, 0, 1, 0, DASHBOARD_COLS),
                "cell": {
                    "userEnteredFormat": {
                        "backgroundColor": dark,
                        "textFormat": {
                            "bold": True,
                            "foregroundColor": {"red": 1.0, "green": 1.0, "blue": 1.0},
                        },
                    }
                },
                "fields": "userEnteredFormat(backgroundColor,textFormat)",
            }
        }
    ]
    for row in (2, 6, 21, 36, 51, STATUS_DATA_ROW - 1, EPIC_DATA_ROW - 1, MEMBER_DATA_ROW - 1):
        requests.append({
            "repeatCell": {
                "range": _range(sheet_id, row, row + 1, 0, DASHBOARD_COLS),
                "cell": {
                    "userEnteredFormat": {
                        "backgroundColor": pale,
                        "textFormat": {"bold": True},
                    }
                },
                "fields": "userEnteredFormat(backgroundColor,textFormat)",
            }
        })
    requests.append({
        "repeatCell": {
            "range": _range(sheet_id, 3, 4, 0, 1),
            "cell": {"userEnteredFormat": {"numberFormat": {"type": "PERCENT", "pattern": PERCENT_ONE_DECIMAL_FORMAT}}},
            "fields": "userEnteredFormat.numberFormat",
        }
    })
    date_format = {
        "numberFormat": {
            "type": "DATE",
            "pattern": "yyyy-mm-dd",
        }
    }
    for start_row, end_row, start_col, end_col in (
        (52, 58, 0, 1),
        (37, 50, 3, 4),
        (DAILY_HOURS_ROW, DAILY_HOURS_ROW + MAX_DAILY_ROWS, 0, 1),
        (DAILY_DONE_SP_ROW, DAILY_DONE_SP_ROW + MAX_DAILY_ROWS, 4, 5),
    ):
        requests.append({
            "repeatCell": {
                "range": _range(sheet_id, start_row, end_row, start_col, end_col),
                "cell": {"userEnteredFormat": date_format},
                "fields": "userEnteredFormat.numberFormat",
            }
        })
    return requests
