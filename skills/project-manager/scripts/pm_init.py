"""
Initialises a new project: validates config, creates 7 Google Sheets worksheets.
Usage: python3 pm.py init [--start FOLDER]
Prints {"written", "not_written", "error"}.
"""
from pm_constants import (
    DASHBOARD_SHEET, GANTT_SHEET, MEMBER_SHEET, SPRINT_SHEET, SUBTASK_SHEET, TASK_SHEET, WORK_LOG_SHEET,
    STATUS_BLOCKED, STATUS_DONE, STATUS_IN_PROGRESS, STATUS_REVIEW, STATUS_TODO,
    DATE_HEADERS, DATE_NUMBER_FORMAT, GANTT_FIXED_HEADERS, SUBTASK_HEADERS, SUBTASK_STATUSES, TASK_STATUSES, WORK_LOG_HEADERS,
)
from pm_config import ProjectError
from pm_dashboard_charts import (
    build_dashboard_chart_requests,
    build_dashboard_format_requests,
    EPIC_DATA_ROW,
    MAX_EPICS,
    build_dashboard_value_update,
)
from pm_format_members import build_member_rows, member_format_requests
from pm_format_sprint import page_values, sprint_format_requests
from pm_write import Step, run_steps
from sheets_api import SheetsClient, make_cell_format_request

REQUIRED_FIELDS = ["project_name", "sheet_url", "service_account_path"]


def validate_config(cfg: dict) -> list:
    """Error codes (see PROJECT_MESSAGES) for what is missing, one per cause; [] when ready."""
    errors = ["not_set_up"] if any(f not in cfg for f in REQUIRED_FIELDS) else []
    if not cfg.get("members"):
        errors.append("members_not_set")
    if not cfg.get("me"):
        errors.append("me_not_set")
    return errors


def build_sheet_headers(gantt_num_weeks: int = 8) -> dict:
    fixed = list(GANTT_FIXED_HEADERS)
    week_cols = [f"W{i+1}" for i in range(gantt_num_weeks)]
    return {
        DASHBOARD_SHEET: [
            "專案名稱", "當前 Sprint", "Sprint 目標", "整體進度%",
            "完成任務數", "總任務數", "完成 SP", "總 SP", "阻塞任務數", "最後更新"
        ],
        SPRINT_SHEET: [],  # written by pm_format_sprint.page_values
        TASK_SHEET: [
            "ID", "Parent ID", "Type", "Title", "Assignee", "甲方", "Status",
            "Story Points", "Sprint", "Start Date", "Due Date", "Notes", "Blocked By",
            "Actual End Date"
        ],
        GANTT_SHEET: fixed + week_cols,
        WORK_LOG_SHEET: WORK_LOG_HEADERS,
        SUBTASK_SHEET: SUBTASK_HEADERS,
        MEMBER_SHEET: [
            "Name", "Role", "預期貢獻%（手動）", "實際貢獻%（自動）",
            "完成 SP", "完成任務數", "備注", "總工時數", "工時貢獻比例", "工時累計截至"
        ],
    }


def build_status_validation_request(sheet_id: int, num_rows: int = 1000) -> dict:
    """Return a setDataValidation request for the Status column (G = index 6)."""
    statuses = TASK_STATUSES
    return {
        "setDataValidation": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": 1,        # skip header
                "endRowIndex": num_rows,
                "startColumnIndex": 6,     # G = Status (after 甲方 at F)
                "endColumnIndex": 7,
            },
            "rule": {
                "condition": {
                    "type": "ONE_OF_LIST",
                    "values": [{"userEnteredValue": s} for s in statuses],
                },
                "showCustomUi": True,
                "strict": True,
            },
        }
    }


def build_subtask_status_validation_request(sheet_id: int, num_rows: int = 1000) -> dict:
    """Return a setDataValidation request for 🔧 子任務清單 Status column (F = index 5)."""
    statuses = SUBTASK_STATUSES
    return {
        "setDataValidation": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": 1,        # skip header
                "endRowIndex": num_rows,
                "startColumnIndex": 5,     # F = Status
                "endColumnIndex": 6,
            },
            "rule": {
                "condition": {
                    "type": "ONE_OF_LIST",
                    "values": [{"userEnteredValue": s} for s in statuses],
                },
                "showCustomUi": True,
                "strict": True,
            },
        }
    }


def build_gantt_status_validation_request(sheet_id: int, num_rows: int = 1000) -> dict:
    """Return a setDataValidation request for 📈 甘特圖 Status column (G = index 6)."""
    statuses = TASK_STATUSES
    return {
        "setDataValidation": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": 1,
                "endRowIndex": num_rows,
                "startColumnIndex": 6,     # G = Status
                "endColumnIndex": 7,
            },
            "rule": {
                "condition": {
                    "type": "ONE_OF_LIST",
                    "values": [{"userEnteredValue": s} for s in statuses],
                },
                "showCustomUi": True,
                "strict": True,
            },
        }
    }


STATUS_COLORS = {
    # Task / Gantt statuses
    STATUS_TODO: {"red": 0.88, "green": 0.88, "blue": 0.88},  # light grey
    STATUS_IN_PROGRESS: {"red": 0.80, "green": 0.90, "blue": 1.00},  # light blue
    STATUS_REVIEW: {"red": 1.00, "green": 0.95, "blue": 0.80},  # light yellow
    STATUS_DONE: {"red": 0.83, "green": 0.93, "blue": 0.85},  # light green
    STATUS_BLOCKED: {"red": 0.97, "green": 0.84, "blue": 0.85},  # light red
}


def build_conditional_format_requests(sheet_id: int, col_index: int,
                                       statuses: list, num_rows: int = 1000) -> list:
    """Return addConditionalFormatRule requests for each status value in a column."""
    requests = []
    for i, status in enumerate(statuses):
        color = STATUS_COLORS.get(status, {"red": 1, "green": 1, "blue": 1})
        requests.append({
            "addConditionalFormatRule": {
                "rule": {
                    "ranges": [{
                        "sheetId": sheet_id,
                        "startRowIndex": 1,
                        "endRowIndex": num_rows,
                        "startColumnIndex": col_index,
                        "endColumnIndex": col_index + 1,
                    }],
                    "booleanRule": {
                        "condition": {
                            "type": "TEXT_EQ",
                            "values": [{"userEnteredValue": status}],
                        },
                        "format": {"backgroundColor": color},
                    },
                },
                "index": i,
            }
        })
    return requests


def build_assignee_validation_request(sheet_id: int, names: list, num_rows: int = 1000) -> dict:
    """Return a setDataValidation request for the Assignee column (E = index 4) listing the member names.
    strict=False allows comma-separated multi-assignee (e.g. 'Alice, Bob').
    """
    return {
        "setDataValidation": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": 1,
                "endRowIndex": num_rows,
                "startColumnIndex": 4,     # E = Assignee
                "endColumnIndex": 5,
            },
            "rule": {
                "condition": {
                    "type": "ONE_OF_LIST",
                    "values": [{"userEnteredValue": name} for name in names],
                },
                "showCustomUi": True,
                "strict": False,           # False = allows "Alice, Bob" multi-assignee input
            },
        }
    }


HEADER_COLORS = {
    DASHBOARD_SHEET:  {"red": 0.13, "green": 0.29, "blue": 0.53},
    SPRINT_SHEET:     {"red": 0.18, "green": 0.49, "blue": 0.20},
    TASK_SHEET:         {"red": 0.40, "green": 0.13, "blue": 0.53},
    GANTT_SHEET:           {"red": 0.53, "green": 0.28, "blue": 0.06},
    WORK_LOG_SHEET:         {"red": 0.15, "green": 0.35, "blue": 0.45},
    SUBTASK_SHEET:       {"red": 0.35, "green": 0.45, "blue": 0.15},
    MEMBER_SHEET:    {"red": 0.53, "green": 0.10, "blue": 0.20},
}


def date_format_requests(sheet_ids: dict, headers: dict) -> list:
    """repeatCell requests that show every date column (DATE_HEADERS) as yyyy-mm-dd, header row excluded."""
    return [
        {"repeatCell": {
            "range": {"sheetId": sheet_ids[sheet], "startRowIndex": 1,
                      "startColumnIndex": headers[sheet].index(name), "endColumnIndex": headers[sheet].index(name) + 1},
            "cell": {"userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": DATE_NUMBER_FORMAT}}},
            "fields": "userEnteredFormat.numberFormat",
        }}
        for sheet, names in DATE_HEADERS.items()
        for name in names
    ]


def scaffold_sheets(client: SheetsClient, config: dict) -> dict:
    """Create the 7 worksheets with headers, seed values, colours and charts. Idempotent.

    Three API calls: create the missing worksheets, one value write, one formatting batch.
    Returns {"written", "not_written", "error"}.
    """
    headers = build_sheet_headers()
    names = [m["name"] for m in config["members"]]
    sid = {}

    member_rows = build_member_rows(config["members"])
    def header_updates() -> list:
        keep_dashboard = old_page["kind"] != "new"  # the seed then writes row 1 around E1 itself
        return [{"range": f"'{name}'!A1", "values": [cols]} for name, cols in headers.items()
                if name != SPRINT_SHEET and not (keep_dashboard and name == DASHBOARD_SHEET)]

    extra = [{"range": f"'{MEMBER_SHEET}'!A2", "values": member_rows}] if member_rows else []
    write_sheets = list(headers)  # shrinks in the first step when the Sprint sheet is left alone
    old_page = {"kind": "new"}

    def new_sprint_sheet() -> bool:
        """An existing Sprint sheet is left alone (re-init must not reset B1 or duplicate its rules)."""
        return SPRINT_SHEET in client.created

    def prepare():
        from pm_sync import page_kind  # pm_sync reaches this module through pm_format_gantt
        sid.update(client.ensure_sheets(list(headers)))
        if not new_sprint_sheet():
            write_sheets.remove(SPRINT_SHEET)
            old_page["kind"] = page_kind(client.batch_read([SPRINT_SHEET])[SPRINT_SHEET])

    def dashboard_updates() -> list:
        """The seed dashboard; E1 and the Epic list stay as they are over an old-format Sprint page (M1)."""
        update = build_dashboard_value_update(config)
        if old_page["kind"] == "new":
            return [update]
        rows, first = update["values"], EPIC_DATA_ROW + 1
        name = f"'{DASHBOARD_SHEET}'"
        return [
            {"range": f"{name}!A1", "values": [rows[0][:4]]},
            {"range": f"{name}!F1", "values": [rows[0][5:]]},
            {"range": f"{name}!A2", "values": rows[1:EPIC_DATA_ROW]},
            {"range": f"{name}!B{first}", "values": [r[1:] for r in rows[EPIC_DATA_ROW:EPIC_DATA_ROW + MAX_EPICS]]},
            {"range": f"{name}!A{first + MAX_EPICS}", "values": rows[EPIC_DATA_ROW + MAX_EPICS:]},
        ]

    def format_requests() -> list:
        header_fmt = [
            make_cell_format_request(
                sid[name], 0, 1, 0, 26,
                bg_color=HEADER_COLORS.get(name, {"red": 0.2, "green": 0.2, "blue": 0.2}),
                bold=True,
                text_color={"red": 1.0, "green": 1.0, "blue": 1.0},
            )
            for name in headers
            if name != SPRINT_SHEET  # its header sits on row 3; sprint_format_requests paints it
        ]
        sprint_fmt = sprint_format_requests(sid[SPRINT_SHEET], [], 0, [1], 0) if new_sprint_sheet() else []
        rules = (
            sprint_fmt +
            [build_status_validation_request(sid[TASK_SHEET]),
               build_assignee_validation_request(sid[TASK_SHEET], names)]
            + build_conditional_format_requests(sid[TASK_SHEET], 6, TASK_STATUSES)
            + [build_gantt_status_validation_request(sid[GANTT_SHEET]),
               build_assignee_validation_request(sid[GANTT_SHEET], names)]
            + build_conditional_format_requests(sid[GANTT_SHEET], 6, TASK_STATUSES)
            + [build_subtask_status_validation_request(sid[SUBTASK_SHEET])]
            + build_conditional_format_requests(sid[SUBTASK_SHEET], 5, SUBTASK_STATUSES)
        )
        dashboard = (build_dashboard_format_requests(sid[DASHBOARD_SHEET])
                     + build_dashboard_chart_requests(sid[DASHBOARD_SHEET], config))
        return (header_fmt + date_format_requests(sid, headers) + rules + dashboard
                + member_format_requests(sid[MEMBER_SHEET]))

    return run_steps([
        Step([], prepare),
        Step(write_sheets, lambda: client.multi_sheet_write(
            header_updates() + dashboard_updates() + extra + ([{"range": f"'{SPRINT_SHEET}'!A1", "values": page_values(1, [])}] if new_sprint_sheet() else []))),
        Step([], lambda: client.batch_format(format_requests()), error="format_failed"),
    ])


def run(cfg: dict, *args) -> dict:
    errors = validate_config(cfg)
    if errors:
        raise ProjectError(errors[0])
    client = SheetsClient(cfg["service_account_path"], cfg["sheet_url"]).open()
    return scaffold_sheets(client, cfg)
