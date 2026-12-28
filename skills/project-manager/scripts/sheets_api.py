"""Google Sheets access: one client that paces every API call, plus request builders."""
from __future__ import annotations

import time
from pathlib import Path

import gspread
from google.oauth2 import service_account

from pm_constants import API_BACKOFF_BASE, API_MAX_RETRIES, API_MIN_INTERVAL
from sheet_schema import quote_sheet

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]
RATE_LIMITED = 429


class SheetsClient:
    """Every API call goes through `_call`: calls are spaced and HTTP 429 is retried with backoff."""

    min_interval = API_MIN_INTERVAL
    max_retries = API_MAX_RETRIES
    backoff_base = API_BACKOFF_BASE
    _last_call = 0.0
    _sheets = None

    def __init__(self, service_account_path: str, sheet_url: str):
        self.sa_path = str(Path(service_account_path).expanduser())
        self.sheet_url = sheet_url
        self._gc = None
        self._spreadsheet = None

    def _call(self, fn, *args, **kwargs):
        for attempt in range(self.max_retries + 1):
            wait = self._last_call + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                return fn(*args, **kwargs)
            except gspread.exceptions.APIError as e:
                limited = getattr(e.response, "status_code", None) == RATE_LIMITED
                if not limited or attempt == self.max_retries:
                    raise
                time.sleep(self.backoff_base * 2 ** attempt)
            finally:
                self._last_call = time.monotonic()

    def open(self):
        """Authenticate and open the spreadsheet. Call once per command."""
        creds = service_account.Credentials.from_service_account_file(self.sa_path, scopes=SCOPES)
        self._gc = gspread.authorize(creds)
        self._spreadsheet = self._call(self._gc.open_by_url, self.sheet_url)
        return self

    def _metadata(self, refresh: bool = False) -> dict:
        """{worksheet title: sheet metadata (properties, column count, rowGroups)}, from one fetch per client."""
        if self._sheets is None or refresh:
            metadata = self._call(
                self._spreadsheet.fetch_sheet_metadata,
                {"fields": "sheets(properties(sheetId,title,gridProperties(columnCount)),rowGroups(range,depth),conditionalFormats(ranges),protectedRanges(protectedRangeId,description))"},
            )
            self._sheets = {s["properties"]["title"]: s for s in metadata.get("sheets", [])}
        return self._sheets

    def sheet_ids(self, refresh: bool = False) -> dict:
        """{worksheet title: sheetId}, from the cached metadata."""
        return {title: s["properties"]["sheetId"] for title, s in self._metadata(refresh).items()}

    def column_count(self, title: str) -> int:
        """How many columns the worksheet's grid has, from the cached metadata (0 when unknown)."""
        props = self._metadata().get(title, {}).get("properties", {})
        return props.get("gridProperties", {}).get("columnCount", 0)

    def row_groups(self, title: str) -> list:
        """The row groups of one worksheet ([{"range", "depth"}]), from the cached metadata."""
        return self._metadata().get(title, {}).get("rowGroups", [])

    def conditional_rule_count(self, title: str) -> int:
        """How many conditional-format rules the worksheet has, from the cached metadata."""
        return len(self._metadata().get(title, {}).get("conditionalFormats", []))

    def protected_range_ids(self, title: str, description: str) -> list:
        """Ids of the worksheet's protected ranges with exactly this description, from the cached metadata."""
        ranges = self._metadata().get(title, {}).get("protectedRanges", [])
        return [r["protectedRangeId"] for r in ranges if r.get("description") == description and "protectedRangeId" in r]

    def ensure_sheets(self, titles: list) -> dict:
        """Create the missing worksheets in one call; returns {title: sheetId} for all of `titles`."""
        ids = self.sheet_ids()
        missing = [t for t in titles if t not in ids]
        self.created = missing  # which of `titles` this call had to create
        if missing:
            self._call(self._spreadsheet.batch_update, {
                "requests": [{"addSheet": {"properties": {"title": t}}} for t in missing]
            })
            ids = self.sheet_ids(refresh=True)
        return {t: ids[t] for t in titles}

    def batch_read(self, sheet_names: list) -> dict:
        """Read several sheets in one call; a sheet that does not exist reads as []."""
        if not sheet_names:
            return {}
        try:
            return self._read_ranges(sheet_names)
        except gspread.exceptions.APIError:
            present = [n for n in sheet_names if n in self.sheet_ids(refresh=True)]
            values = self._read_ranges(present) if present else {}
            return {n: values.get(n, []) for n in sheet_names}

    def _read_ranges(self, sheet_names: list) -> dict:
        response = self._call(self._spreadsheet.values_batch_get, [quote_sheet(n) for n in sheet_names])
        value_ranges = response.get("valueRanges", [])
        return {
            name: (value_ranges[i] if i < len(value_ranges) else {}).get("values", [])
            for i, name in enumerate(sheet_names)
        }

    def read_formulas(self, sheet_name: str) -> list:
        """One sheet's cells as typed (formulas unevaluated), in one call."""
        response = self._call(self._spreadsheet.values_batch_get, [quote_sheet(sheet_name)],
                              params={"valueRenderOption": "FORMULA"})
        ranges = response.get("valueRanges", [])
        return ranges[0].get("values", []) if ranges else []

    def batch_format(self, requests: list):
        """Send all formatting/chart requests in one batchUpdate."""
        if requests:
            self._call(self._spreadsheet.batch_update, {"requests": requests})

    def multi_sheet_write(self, updates: list, value_input_option: str = "USER_ENTERED"):
        """
        Write every range in ONE API call.
        updates: [{"range": "'Sheet Name'!A1", "values": [[...]]}, ...]
        """
        if updates:
            self._call(self._spreadsheet.values_batch_update, {
                "valueInputOption": value_input_option,
                "data": [{"range": u["range"], "values": u["values"]} for u in updates],
            })


def make_cell_format_request(sheet_id, start_row, end_row, start_col, end_col,
                              bg_color=None, bold=False, text_color=None) -> dict:
    """Build a repeatCell batchUpdate request (0-based row/col indices, end is exclusive).
    Only fields that are explicitly set are included in the fields mask."""
    fmt = {}
    field_parts = []
    if bg_color:
        fmt["backgroundColor"] = bg_color
        field_parts.append("backgroundColor")
    if bold or text_color:
        tf = {}
        if bold:
            tf["bold"] = True
        if text_color:
            tf["foregroundColor"] = text_color
        fmt["textFormat"] = tf
        field_parts.append("textFormat")
    fields_str = "userEnteredFormat(" + ",".join(field_parts) + ")" if field_parts else "userEnteredFormat"
    return {
        "repeatCell": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": start_row,
                "endRowIndex": end_row,
                "startColumnIndex": start_col,
                "endColumnIndex": end_col,
            },
            "cell": {"userEnteredFormat": fmt},
            "fields": fields_str,
        }
    }


def make_border_request(sheet_id, start_row, end_row, style="SOLID_MEDIUM",
                        color=None) -> dict:
    """Build updateBorders request for bottom border of a row range."""
    border_color = color or {"red": 0.6, "green": 0.6, "blue": 0.6}
    border = {"style": style, "color": border_color}
    return {
        "updateBorders": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": start_row,
                "endRowIndex": end_row,
            },
            "bottom": border,
            "innerHorizontal": {"style": "SOLID", "color": border_color},
        }
    }


def make_all_borders_request(sheet_id, start_row, end_row,
                              start_col, end_col,
                              style="SOLID", color=None) -> dict:
    """Build updateBorders request covering all borders (outer + inner) for a cell range."""
    border_color = color or {"red": 0.0, "green": 0.0, "blue": 0.0}
    border = {"style": style, "color": border_color}
    return {
        "updateBorders": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": start_row,
                "endRowIndex": end_row,
                "startColumnIndex": start_col,
                "endColumnIndex": end_col,
            },
            "top":             border,
            "bottom":          border,
            "left":            border,
            "right":           border,
            "innerHorizontal": border,
            "innerVertical":   border,
        }
    }


def make_column_width_request(sheet_id, col_index, width_px) -> dict:
    """Build updateDimensionProperties request for column width."""
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sheet_id,
                "dimension": "COLUMNS",
                "startIndex": col_index,
                "endIndex": col_index + 1,
            },
            "properties": {"pixelSize": width_px},
            "fields": "pixelSize",
        }
    }


def make_freeze_request(sheet_id, row_count=1) -> dict:
    """Freeze top N rows."""
    return {
        "updateSheetProperties": {
            "properties": {
                "sheetId": sheet_id,
                "gridProperties": {"frozenRowCount": row_count},
            },
            "fields": "gridProperties.frozenRowCount",
        }
    }


def make_dimension_group_request(sheet_id: int, start_index: int, end_index: int) -> dict:
    """Build addDimensionGroup request for collapsible row grouping (0-based indices, end exclusive)."""
    return {
        "addDimensionGroup": {
            "range": {
                "sheetId": sheet_id,
                "dimension": "ROWS",
                "startIndex": start_index,
                "endIndex": end_index,
            },
        }
    }


def make_delete_group_requests(groups: list) -> list:
    """deleteDimensionGroup requests for existing row groups, deepest first."""
    ordered = sorted(groups, key=lambda g: g.get("depth", 1), reverse=True)
    return [{"deleteDimensionGroup": {"range": g["range"]}} for g in ordered]


def make_clear_format_request(sheet_id: int, start_row: int, end_row: int, end_col: int) -> dict:
    """Reset colours, text style and borders of a block (0-based rows, end exclusive); values and number formats stay."""
    return {
        "updateCells": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": start_row,
                "endRowIndex": end_row,
                "startColumnIndex": 0,
                "endColumnIndex": end_col,
            },
            "fields": "userEnteredFormat(backgroundColor,textFormat,borders)",
        }
    }


def make_delete_rows_request(sheet_id: int, start_row: int, end_row: int) -> dict:
    """deleteDimension request that removes whole rows (0-based, end exclusive)."""
    return {
        "deleteDimension": {
            "range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": start_row, "endIndex": end_row}
        }
    }


def make_clear_columns_request(sheet_id: int, start_col: int, end_col: int) -> dict:
    """Blank the values, colours, text style and borders of whole columns (0-based, end exclusive)."""
    return {
        "updateCells": {
            "range": {"sheetId": sheet_id, "startColumnIndex": start_col, "endColumnIndex": end_col},
            "fields": "userEnteredValue,userEnteredFormat(backgroundColor,textFormat,borders)",
        }
    }


def make_clear_validation_request(sheet_id: int, start_row: int, col: int) -> dict:
    """Remove the data validation of one column from `start_row` (0-based) down; a column without one is unchanged."""
    return {
        "setDataValidation": {
            "range": {"sheetId": sheet_id, "startRowIndex": start_row, "startColumnIndex": col, "endColumnIndex": col + 1},
        }
    }


def make_delete_conditional_rules_requests(sheet_id: int, count: int) -> list:
    """deleteConditionalFormatRule requests for `count` rules, highest index first so none shifts."""
    return [{"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": i}} for i in reversed(range(count))]


def _grid_range(sheet_id, start_row, end_row, start_col, end_col) -> dict:
    """GridRange; a None end is left out so the range runs open-ended."""
    rng = {"sheetId": sheet_id, "startRowIndex": start_row, "startColumnIndex": start_col}
    if end_row is not None:
        rng["endRowIndex"] = end_row
    if end_col is not None:
        rng["endColumnIndex"] = end_col
    return {k: v for k, v in rng.items()}


def make_number_format_request(sheet_id, start_row, end_row, start_col, end_col, number_type, pattern) -> dict:
    """repeatCell that sets only the number format of a range (0-based; a None end is open-ended)."""
    return {
        "repeatCell": {
            "range": _grid_range(sheet_id, start_row, end_row, start_col, end_col),
            "cell": {"userEnteredFormat": {"numberFormat": {"type": number_type, "pattern": pattern}}},
            "fields": "userEnteredFormat.numberFormat",
        }
    }


def make_list_validation_request(sheet_id, start_row, end_row, start_col, end_col, values, strict=True) -> dict:
    """setDataValidation dropdown (ONE_OF_LIST) over a range."""
    return {
        "setDataValidation": {
            "range": _grid_range(sheet_id, start_row, end_row, start_col, end_col),
            "rule": {
                "condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": str(v)} for v in values]},
                "showCustomUi": True,
                "strict": strict,
            },
        }
    }


def make_conditional_rule_request(sheet_id, start_row, end_row, start_col, end_col,
                                  condition_type, condition_value, bg_color, bold=False, index=0,
                                  text_color=None) -> dict:
    """addConditionalFormatRule with one condition (e.g. CUSTOM_FORMULA / TEXT_EQ) and a background colour."""
    fmt = {"backgroundColor": bg_color}
    if bold or text_color:
        fmt["textFormat"] = {**({"bold": True} if bold else {}), **({"foregroundColor": text_color} if text_color else {})}
    return {
        "addConditionalFormatRule": {
            "rule": {
                "ranges": [_grid_range(sheet_id, start_row, end_row, start_col, end_col)],
                "booleanRule": {
                    "condition": {"type": condition_type, "values": [{"userEnteredValue": condition_value}]},
                    "format": fmt,
                },
            },
            "index": index,
        }
    }


def make_note_request(sheet_id, row, col, note) -> dict:
    """updateCells that sets the note of one cell (0-based row and column)."""
    return {
        "updateCells": {
            "range": _grid_range(sheet_id, row, row + 1, col, col + 1),
            "rows": [{"values": [{"note": note}]}],
            "fields": "note",
        }
    }


def make_delete_protected_range_requests(ids: list) -> list:
    """deleteProtectedRange requests for the given protected-range ids."""
    return [{"deleteProtectedRange": {"protectedRangeId": i}} for i in ids]


def make_protect_warning_request(sheet_id, start_row, end_row, start_col, end_col, description) -> dict:
    """addProtectedRange that only warns before an edit (0-based; a None end is open-ended)."""
    return {
        "addProtectedRange": {
            "protectedRange": {
                "range": _grid_range(sheet_id, start_row, end_row, start_col, end_col),
                "description": description,
                "warningOnly": True,
            }
        }
    }
