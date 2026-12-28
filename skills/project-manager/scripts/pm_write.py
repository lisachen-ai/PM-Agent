"""Run a command's Sheets writes in order and report which sheets were written.

Every write command builds a list of `Step`s and passes it to `run_steps`. The first exception stops
the run; the result names the sheets already written and the ones that were not, and carries a fixed
error code (zh-TW message in pm_constants.PROJECT_MESSAGES), never the exception text.
"""
import json
from typing import Callable, List, NamedTuple, Optional

import gspread
import requests
from google.auth.exceptions import GoogleAuthError

from pm_constants import PROJECT_MESSAGES
from sheet_schema import a1_col, literal_sheet_text, quote_sheet

SHEET_ERRORS = (gspread.exceptions.GSpreadException, GoogleAuthError, requests.exceptions.RequestException)


class Step(NamedTuple):
    """One write call. `sheets` are the sheets it completes; `error` replaces a Sheets-error code when set."""

    sheets: List[str]
    run: Callable[[], object]
    error: Optional[str] = None


def error_code(exc: BaseException) -> str:
    """A fixed code for an exception, chosen by its class; the exception text is never shown."""
    code = getattr(exc, "code", None)  # ProjectError
    if isinstance(code, str) and code in PROJECT_MESSAGES:
        return code
    if isinstance(exc, SHEET_ERRORS):
        return "sheet_error"  # network or API problem
    if isinstance(exc, json.JSONDecodeError):
        return "bad_input"
    if isinstance(exc, ValueError) and str(exc) in PROJECT_MESSAGES:
        return str(exc)  # a module reports a known input problem as ValueError(<code>)
    if isinstance(exc, OSError):
        return "file_error"  # local file problem
    return "run_failed"


def _unique(names: list) -> list:
    return list(dict.fromkeys(names))


def run_steps(steps: list) -> dict:
    """{"written": [...], "not_written": [...], "error": code | None, "message"?}; stops at the first failure."""
    written = []
    for i, step in enumerate(steps):
        try:
            step.run()
        except Exception as exc:  # noqa: BLE001 - every failure is reported by code only
            code = error_code(exc)
            if step.error and code == "sheet_error":
                code = step.error
            pending = [s for later in steps[i:] for s in later.sheets if s not in written]
            return failed(code, written, _unique(pending))
        written = _unique(written + step.sheets)
    return {"written": written, "not_written": [], "error": None}


def failed(code: str, written: list, not_written: list) -> dict:
    """The result of a run that stopped with `code`."""
    return {"written": written, "not_written": not_written, "error": code, "message": PROJECT_MESSAGES[code]}


def _text(value) -> str:
    return "" if value is None else str(value)


def diff_payload(sheet: str, headers: list, before: list, after: list, *, literal_text: bool = False) -> list:
    """The writes that turn `before` into `after` (both full sheet values, header row first): one
    {"sheet", "range", "values"} per changed cell of the rows present in both (by position, compared as
    text, a missing cell counts as ""), plus one append range for the rows of `after` beyond `before`.
    Enable `literal_text` only for data-only rows, after comparing their unencoded values."""
    payload = []
    for r in range(1, min(len(before), len(after))):
        old, new = before[r], after[r]
        for c in range(max(len(old), len(new), len(headers))):
            old_v = _text(old[c]) if c < len(old) else ""
            new_v = new[c] if c < len(new) else ""
            if old_v != _text(new_v):
                payload.append({"sheet": sheet, "range": f"{quote_sheet(sheet)}!{a1_col(c + 1)}{r + 1}",
                                "values": [[new_v]]})
    if len(after) > len(before):
        payload.append({"sheet": sheet, "range": f"{quote_sheet(sheet)}!A{len(before) + 1}",
                        "values": after[len(before):]})
    if literal_text:
        for update in payload:
            update["values"] = [[literal_sheet_text(value) for value in row] for row in update["values"]]
    return payload
