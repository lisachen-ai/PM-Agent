"""Dated log sections in a page body, via the Notion markdown endpoint.

A section is a `### \\[YYYY-MM-DD\\]` heading followed by `- ` bullet lines.
New days are inserted at the start of the page; a same-day rerun replaces
that day's section in place (update_content), never the whole page.
"""

import re

_ESCAPE = re.compile(r"([\\`*_\[\]<])")


def section_header(date_str):
    return f"### \\[{date_str}\\]"


def _escape(text):
    return _ESCAPE.sub(r"\\\1", text)


def _render(date_str, lines):
    flat = [" ".join(line.split("\n")) for line in lines]
    return "\n".join([section_header(date_str)] + [f"- {_escape(line)}" for line in flat])


def _find_section(markdown, date_str):
    header_re = re.compile(r"^### \\?\[" + re.escape(date_str) + r"\\?\]\s*$")
    lines = markdown.split("\n")
    for start, line in enumerate(lines):
        if header_re.match(line):
            end = start + 1
            while end < len(lines) and lines[end].startswith("- "):
                end += 1
            block = lines[start:end]
            while block and not block[-1].strip():
                block.pop()
            return "\n".join(block)
    return None


def upsert_dated_section(client, page_id, date_str, lines, known_absent=False):
    """Insert or replace one day's section.

    known_absent=True means the caller's cache says this page has no section for
    date_str yet, so the page body is not read before inserting.
    """
    new = _render(date_str, lines)
    existing = None if known_absent else _find_section(client.get_markdown(page_id), date_str)
    if existing is None:
        client.patch_markdown(page_id, {
            "type": "insert_content",
            "insert_content": {"content": new, "position": {"type": "start"}},
        })
        return "inserted"
    client.patch_markdown(page_id, {
        "type": "update_content",
        "update_content": {"content_updates": [{"old_str": existing, "new_str": new}]},
    })
    return "replaced"
