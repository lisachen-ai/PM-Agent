"""Read and change the time parts of a work journal. Pure text in, text out; no files."""

import re
from typing import List, Optional, Tuple

TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
START = re.compile(r"^- 開始：(\d{2}:\d{2})\s*$", re.M)
BREAKS_HEADING = "## 中離紀錄"
EMPTY = "（無）"
PENDING = "（待填）"
HEADING = re.compile(r"^### 中離", re.M)
BLOCK = re.compile(
    r"^### 中離 (?:[01]\d|2[0-3]):[0-5]\d\s*\n"
    r"- 離開時間：(\d{2}:\d{2})\s*\n"
    r"- 回歸時間：(\d{2}:\d{2}|" + PENDING + r")[ \t]*$",
    re.M,
)


def valid_time(value: str) -> bool:
    return bool(TIME.fullmatch(value or ""))


def parse_start(text: str) -> Optional[str]:
    found = START.search(text)
    return found.group(1) if found and valid_time(found.group(1)) else None


def parse_breaks(text: str) -> List[Tuple[str, Optional[str]]]:
    return [(leave, None if back == PENDING else back) for leave, back in BLOCK.findall(text)]


def breaks_readable(text: str) -> bool:
    """True when every break heading parsed into valid times; a hand-edited block must not be skipped."""
    pairs = parse_breaks(text)
    times_ok = all(valid_time(a) and (b is None or valid_time(b)) for a, b in pairs)
    if not times_ok or len(pairs) != len(HEADING.findall(text)):
        return False
    sections = re.findall(r"^## 中離紀錄[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if len(sections) > 1:
        return False
    if not sections:
        return not pairs
    body = sections[0]
    if not body.strip() or body.strip() == EMPTY:
        return not pairs
    # Count every nonempty line, including records whose heading was deleted or renamed.
    return not BLOCK.sub("", body).strip()


def has_open_break(text: str) -> bool:
    return any(back is None for _, back in parse_breaks(text))


def _section_end(text: str, heading: str) -> int:
    """Index just after the last non-blank line of the section under heading."""
    start = text.index(heading) + len(heading)
    following = text.find("\n## ", start)
    end = len(text) if following == -1 else following
    return start + len(text[start:end].rstrip())


def add_break(text: str, at: str) -> str:
    block = f"### 中離 {at}\n- 離開時間：{at}\n- 回歸時間：{PENDING}"
    if BREAKS_HEADING not in text:
        text = text.rstrip() + f"\n\n{BREAKS_HEADING}\n{EMPTY}\n"
    start = text.index(BREAKS_HEADING) + len(BREAKS_HEADING)
    end = _section_end(text, BREAKS_HEADING)
    if text[start:end].strip() == EMPTY:
        return text[:start] + "\n" + block + text[end:]
    return text[:end] + "\n\n" + block + text[end:]


def close_break(text: str, at: str) -> Tuple[str, str]:
    """Fill the return time of the newest open break; returns the new text and when it began."""
    open_blocks = [m for m in BLOCK.finditer(text) if m.group(2) == PENDING]
    if not open_blocks:
        raise ValueError("no_open_break")
    last = open_blocks[-1]
    a, b = last.span(2)
    return text[:a] + at + text[b:], last.group(1)


def _minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def work_minutes(start: str, end: str, breaks: List[Tuple[str, Optional[str]]]) -> Tuple[int, int, bool]:
    """Worked minutes, break minutes, and whether an open break was closed at the end time.

    Every time counts as minutes after start (mod 1440), so a day that runs past midnight
    still adds up.
    """
    base = _minutes(start)

    def offset(value: str) -> int:
        return (_minutes(value) - base) % 1440

    span = offset(end)
    spans, closed_open = [], False
    for leave, back in breaks:
        if back is None:
            back, closed_open = end, True
        a, b = min(offset(leave), span), min(offset(back), span)
        if b > a:
            spans.append((a, b))
    # Overlapping breaks count once.
    total, reach = 0, 0
    for a, b in sorted(spans):
        a = max(a, reach)
        if b > a:
            total += b - a
            reach = b
    return max(span - total, 0), total, closed_open


def format_hours(minutes: int) -> Tuple[str, float]:
    return f"{minutes // 60}h {minutes % 60}m", round(minutes / 60 + 1e-9, 1)
