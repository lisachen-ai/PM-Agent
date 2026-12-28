# scripts/pm_format_gantt.py
"""Build Gantt chart rows and formatting requests."""
from datetime import date, timedelta
from pm_constants import (DATE_NUMBER_FORMAT, EPIC_TYPE, GANTT_FIXED_HEADERS, STATUS_DONE, STATUS_IN_PROGRESS,
                          TASK_FIELD_HEADERS, TASK_STATUSES)
from sheets_api import (make_cell_format_request, make_column_width_request,
                        make_conditional_rule_request, make_freeze_request, make_dimension_group_request,
                        make_all_borders_request, make_number_format_request)
from pm_formulas import completion_pct, task_col, task_lookup
from pm_init import STATUS_COLORS
from pm_colors import get_member_color, get_ep_dark
from sheet_schema import group_by_epic, safe_date

GANTT_FIXED_COLS = len(GANTT_FIXED_HEADERS)
MIN_WEEKS = 8
BUFFER_DAYS = 14

_GREEN_DONE        = {"red": 0.20, "green": 0.66, "blue": 0.33}
_RED_LATE          = {"red": 0.92, "green": 0.26, "blue": 0.21}
_BLUE_IP           = {"red": 0.26, "green": 0.52, "blue": 0.96}
_ORANGE_OD         = {"red": 1.00, "green": 0.43, "blue": 0.00}
_GRAY_TODO         = {"red": 0.88, "green": 0.88, "blue": 0.88}
_WHITE             = {"red": 1.00, "green": 1.00, "blue": 1.00}
_LIGHT_GREEN_ACTUAL = {"red": 0.83, "green": 0.93, "blue": 0.85}  # actual completion range
_GRAY_ASSIGNEE    = {"red": 0.7, "green": 0.7, "blue": 0.7}  # pm_colors._GRAY: no member rule matched
_LIGHT_RED_LATE    = {"red": 0.97, "green": 0.84, "blue": 0.85}  # actual end > planned end


def compute_week_ranges(start: date, num_weeks: int) -> list:
    """Return list of (week_start, week_end) tuples."""
    return [
        (start + timedelta(weeks=i), start + timedelta(weeks=i, days=6))
        for i in range(num_weeks)
    ]


def task_week_fill(task_start: date, task_due: date, week_ranges: list) -> list:
    """Return list of bool: True if task date range overlaps with each week."""
    return [
        not (task_due < ws or task_start > we)
        for ws, we in week_ranges
    ]


def gantt_span(tasks: list) -> tuple:
    """(first day, number of weeks) for the chart: from the earliest start to the latest due or
    actual end, plus two weeks, never fewer than MIN_WEEKS."""
    starts = [d for t in tasks for d in [safe_date(t.get("Start Date", ""))] if d]
    ends = [d for t in tasks for key in ("Due Date", "Actual End Date") for d in [safe_date(t.get(key, ""))] if d]
    start = min(starts) if starts else date.today()
    latest = max(ends) if ends else start
    total_days = (latest - start).days + BUFFER_DAYS
    return start, max(MIN_WEEKS, (total_days + 6) // 7)


def _lookup(header: str, id_col: str, sheet_row: int) -> str:
    return "=" + task_lookup(header, f"${id_col}{sheet_row}")


def _week_formula(sheet_row: int, week_start: date) -> str:
    """One LET formula per week cell; markers as the old Python chart drew them:
    ◉ planned and actual range both cover the week, ● planned only, ▶ actual only (a Done task with an
    Actual End), "" otherwise. A blank start or due draws nothing."""
    y, m, d = week_start.year, week_start.month, week_start.day
    r = sheet_row

    def day(ref: str) -> str:
        return f'LET(x,{ref},IF(ISNUMBER(x),x,IFERROR(DATEVALUE(x),"")))'

    return (
        f'=LET(s,{day(task_lookup("Start Date", f"$C{r}"))},d,{day(f"$I{r}")},a,{day(f"$J{r}")},w,DATE({y},{m},{d}),'
        f'p,AND(ISNUMBER(s),ISNUMBER(d),s<=w+6,d>=w),'
        f'q,AND(ISNUMBER(s),ISNUMBER(d),$G{r}="{STATUS_DONE}",ISNUMBER(a),s<=w+6,a>=w),'
        f'IF(AND(p,q),"◉",IF(p,"●",IF(q,"▶",""))))'
    )


def _row(sheet_row: int, ep_id: str, task_id: str, task_type: str, week_ranges: list) -> list:
    """One chart row: A/C/F static, everything else a formula over 📋 任務列表."""
    is_epic = task_type == EPIC_TYPE
    r = sheet_row
    return [
        ep_id,                                                     # A: EP ID
        _lookup("Title", "A", r) if ep_id else "",  # B: EP title
        task_id,                                                   # C: ID
        _lookup("Title", "C", r),                                  # D
        _lookup("Assignee", "C", r),                               # E
        task_type,                                                 # F
        _lookup("Status", "C", r),                                 # G
        "=" + completion_pct(f'{task_col("Parent ID")},$C{r}') if is_epic else "",  # H
        _lookup("Due Date", "C", r),                               # I
        _lookup("Actual End Date", "C", r),                        # J
    ] + [_week_formula(r, ws) for ws, _ in week_ranges]


def build_gantt_rows(tasks: list, start_date: date, num_weeks: int) -> tuple:
    """
    Returns (rows, week_headers, ep_row_map).

    Row cols: EP ID, EP Title, ID, Title, Assignee, Type, Status, EP 完成率, Planned End, Actual End, W1..Wn.
    Only A, C and F are static; every other cell is a formula over 📋 任務列表 (see _row / _week_formula).
    EP rows are section headers; TK rows list the Epic's children; orphan tasks come last.
    ep_row_map: {ep_id: (ep_data_index, tk_start_data_index, tk_end_data_index)}
    """
    week_ranges = compute_week_ranges(start_date, num_weeks)
    week_headers = [
        f"W{i+1}\n{ws.strftime('%m/%d')}~{we.strftime('%m/%d')}"
        for i, (ws, we) in enumerate(week_ranges)
    ]

    def field(t: dict, key: str, header: str, default: str = "") -> str:
        return t.get(key, t.get(header, default))

    groups, orphans = group_by_epic(tasks, lambda t, key: field(t, key, TASK_FIELD_HEADERS[key]))

    rows, ep_row_map = [], {}
    for ep, children in groups:
        ep_id = field(ep, "id", "ID")
        rows.append(_row(len(rows) + 2, ep_id, ep_id, EPIC_TYPE, week_ranges))
        ep_idx = len(rows) - 1
        for child in children:
            rows.append(_row(len(rows) + 2, ep_id, field(child, "id", "ID"), field(child, "type", "Type", "Task"), week_ranges))
        ep_row_map[ep_id] = (ep_idx, ep_idx + 1, len(rows))

    for t in orphans:
        rows.append(_row(len(rows) + 2, "", field(t, "id", "ID"), field(t, "type", "Type", "Task"), week_ranges))

    return rows, week_headers, ep_row_map


def build_gantt_group_requests(ep_row_map: dict, sheet_id: int) -> list:
    """
    Build addDimensionGroup requests for collapsible TK rows under each EP.
    Converts 0-based data indices to 0-based sheet row indices (add 1 for header).
    """
    requests = []
    for ep_id, (ep_idx, tk_start, tk_end) in ep_row_map.items():
        if tk_start < tk_end:
            # Sheet row index = data index + 1 (header is sheet row 0)
            requests.append(make_dimension_group_request(
                sheet_id,
                start_index=tk_start + 1,
                end_index=tk_end + 1,
            ))
    return requests


def _custom_rule(sheet_id, first_row, last_row, start_col, end_col, formula, color, index, text_color=None) -> dict:
    return make_conditional_rule_request(sheet_id, first_row, last_row, start_col, end_col,
                                         "CUSTOM_FORMULA", formula, color, index=index, text_color=text_color)


def _conditional_rules(rows: list, members: list, sheet_id: int, num_weeks: int) -> list:
    """The chart's colours as conditional-format rules, in priority order (a lower index wins).
    Status column by value; Assignee by member; Actual End red when later than Due; week cells by marker
    plus status, due and actual end. EP rows keep their static dark fill (the week rules skip them)."""
    last = len(rows) + 1  # exclusive end row index of the data
    rules = []

    def add(make):
        rules.append(make(len(rules)))

    for status in TASK_STATUSES:
        add(lambda i, status=status: make_conditional_rule_request(
            sheet_id, 1, last, 6, 7, "TEXT_EQ", status, STATUS_COLORS.get(status, _WHITE), index=i))
    for member in members:
        name = member.get("name", "")
        if name:
            add(lambda i, name=name: make_conditional_rule_request(
                sheet_id, 1, last, 4, 5, "TEXT_STARTS_WITH", name, get_member_color(members, name),
                index=i, text_color=_WHITE))
    add(lambda i: _custom_rule(sheet_id, 1, last, 4, 5, f'=$F2<>"{EPIC_TYPE}"', _GRAY_ASSIGNEE, i, _WHITE))  # blank / not a member
    add(lambda i: _custom_rule(sheet_id, 1, last, 9, 10, '=AND($J2<>"",$I2<>"",$J2>$I2)', _LIGHT_RED_LATE, i))

    first_week, end_week = GANTT_FIXED_COLS, GANTT_FIXED_COLS + num_weeks
    not_epic = f'$F2<>"{EPIC_TYPE}"'
    done, planned, actual = f'$G2="{STATUS_DONE}"', 'K2="●"', '$J2<>""'
    week_rules = [
        (f'OR(K2="◉",K2="▶")', _LIGHT_GREEN_ACTUAL),                                   # actual completion range
        (f'{planned},{done},{actual}', _GRAY_TODO),                                    # planned range, actual differs
        (f'{planned},{done}', _GREEN_DONE),                                            # done, no actual end recorded
        (f'{planned},$G2="{STATUS_IN_PROGRESS}",$I2<>"",$I2<TODAY()', _ORANGE_OD),     # overdue
        (f'{planned},$G2="{STATUS_IN_PROGRESS}"', _BLUE_IP),
        (planned, _GRAY_TODO),                                                         # todo and the rest
    ]
    for condition, color in week_rules:
        add(lambda i, condition=condition, color=color: _custom_rule(
            sheet_id, 1, last, first_week, end_week, f"=AND({not_epic},{condition})", color, i))
    return rules


def build_gantt_format_requests(rows: list, members: list, sheet_id: int, num_weeks: int) -> list:
    """Build formatting: header, widths, EP dark rows, number formats, conditional-format colours, grid."""
    requests = []
    requests.append(make_freeze_request(sheet_id, row_count=1))

    # Column widths: EP ID(60), EP Title(160), ID(60), Title(180), Assignee(80),
    #               Type(55), Status(90), EP 完成率(70), Planned End(90), Actual End(90), weeks(75)
    col_widths = [60, 160, 60, 180, 80, 55, 90, 70, 90, 90] + [75] * num_weeks
    for ci, w in enumerate(col_widths):
        requests.append(make_column_width_request(sheet_id, ci, w))

    # Header row
    requests.append(make_cell_format_request(
        sheet_id, 0, 1, 0, GANTT_FIXED_COLS + num_weeks,
        bg_color={"red": 0.2, "green": 0.2, "blue": 0.2},
        bold=True, text_color=_WHITE,
    ))

    last = len(rows) + 1
    requests.append(make_number_format_request(sheet_id, 1, last, 7, 8, "PERCENT", "0%"))
    requests.append(make_number_format_request(sheet_id, 1, last, 8, 10, "DATE", DATE_NUMBER_FORMAT))

    ep_idx = 0
    for row_i, row in enumerate(rows, start=1):  # row_i is the 0-based sheet row index (row 0 = header)
        if (row[5] if len(row) > 5 else "") == EPIC_TYPE:
            requests.append(make_cell_format_request(
                sheet_id, row_i, row_i + 1, 0, GANTT_FIXED_COLS + num_weeks,
                bg_color=get_ep_dark(ep_idx), bold=True, text_color=_WHITE,
            ))
            ep_idx += 1

    requests += _conditional_rules(rows, members, sheet_id, num_weeks)

    # Black grid lines covering the entire table (header + data rows)
    requests.append(make_all_borders_request(
        sheet_id, 0, last, 0, GANTT_FIXED_COLS + num_weeks,
        style="SOLID", color={"red": 0.0, "green": 0.0, "blue": 0.0},
    ))
    return requests
