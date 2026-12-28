"""Read the Markdown documents: chapters, tables, plain text and diagrams."""

import re
from typing import Dict, List, Optional

Row = Dict[str, str]

_CHAPTER = re.compile(r"##\s+(?:\d+\.\s+)?(.+?)\s*$")
_SUB = re.compile(r"###\s+(.+?)\s*$")
_SUBSUB = re.compile(r"####\s+(.+?)\s*$")
_FENCE = re.compile(r"\s*(```|~~~)")
_ARROW = re.compile(r"\s*(?:--\s*(?P<text>[^->|][^>]*?)\s*-->|-->\s*(?:\|(?P<pipe>[^|]*)\|)?)\s*")
_NODE_NAME = re.compile(r"\s*(\w+)")


class Table:
    def __init__(self, header: List[str]):
        self.header = header
        self.rows: List[Row] = []


class Part:
    """A chapter or a sub-chapter."""

    def __init__(self, title: str):
        self.title = title
        self.tables: List[Table] = []
        self.text: List[str] = []
        self.diagrams: List[List[str]] = []
        self.subs: List["Part"] = []

    def table(self, *columns: str) -> Optional[Table]:
        return next((t for t in self.tables if set(columns) <= set(t.header)), None)

    def field(self, name: str) -> Optional[str]:
        table = self.table("項目", "內容")
        return next((r["內容"] for r in table.rows if r["項目"] == name), None) if table else None

    def values(self) -> List[str]:
        own = [v for t in self.tables for r in t.rows for v in r.values()] + self.text
        return own + [v for sub in self.subs for v in sub.values()]


def _cells(line: str) -> List[str]:
    """Split a table row on |, but not on \\| or on one inside `code`."""
    body = line.strip()[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells, current = [], ""
    for token in re.findall(r"\\.|`[^`]*`|.", body):
        if token == "|":
            cells.append(current.strip())
            current = ""
        else:
            current += token
    return cells + [current.strip()]


def parse(text: str) -> List[Part]:
    chapters: List[Part] = []
    part: Optional[Part] = None
    header: Optional[List[str]] = None
    table: Optional[Table] = None
    diagram: Optional[List[str]] = None
    in_fence = False
    for line in text.lstrip("﻿").splitlines():
        if _FENCE.match(line):
            in_fence, diagram = not in_fence, None
            if in_fence and part and line.strip().lower().endswith("mermaid"):
                diagram = []
                part.diagrams.append(diagram)
            continue
        if in_fence:
            if diagram is not None:
                diagram.append(line)
            continue
        chapter, sub, subsub = _CHAPTER.match(line), _SUB.match(line), _SUBSUB.match(line)
        if subsub and chapters and chapters[-1].subs:
            part = Part(subsub.group(1))
            chapters[-1].subs[-1].subs.append(part)
        elif chapter:
            part = Part(chapter.group(1))
            chapters.append(part)
        elif sub and chapters:
            part = Part(sub.group(1))
            chapters[-1].subs.append(part)
        if not line.strip().startswith("|"):
            header = table = None
            if part and line.strip() and not line.startswith("#"):
                part.text.append(line.strip())
            continue
        if part is None:
            continue
        cells = _cells(line)
        if header is None:
            header = cells
        elif table is None:  # the |---| line
            table = Table(header)
            part.tables.append(table)
        else:
            cells += [""] * (len(header) - len(cells))
            if any(cells):
                table.rows.append(dict(zip(header, cells)))
    return chapters


def _node(line: str, start: int):
    """(name, opening bracket, end) of the box at start, or None."""
    name = _NODE_NAME.match(line, start)
    if not name:
        return None
    end = name.end()
    for opening, closing in (("([", "])"), ("[[", "]]"), ("[", "]"), ("{", "}")):
        if line.startswith(opening, end):
            close = line.find(closing, end + len(opening))
            return (name.group(1), opening, close + len(closing)) if close > 0 else None
    return name.group(1), "", end


def diagram_problems(lines: List[str]) -> List[str]:
    """Lines or boxes that break the drawing rules."""
    lines = [l.strip() for l in lines if l.strip() and not l.strip().startswith("%%")]
    problems = [] if lines and lines[0] == "flowchart TD" else ["flowchart TD"]
    shapes: Dict[str, str] = {}
    out: Dict[str, List[str]] = {}
    reached = set()
    for line in lines[1:]:
        position, previous, label = 0, None, ""
        while True:
            node = _node(line, position)
            if not node:
                problems.append(line)
                break
            name, shape, position = node
            if shape:
                shapes[name] = shape
            out.setdefault(name, [])
            if previous is not None:
                out[previous].append(label)
                reached.add(name)
            arrow = _ARROW.match(line, position)
            if not arrow:
                if line[position:].strip():
                    problems.append(line)
                break
            previous, label = name, (arrow.group("text") or arrow.group("pipe") or "").strip()
            position = arrow.end()
    for name, labels in out.items():
        shape = shapes.get(name, "")
        unlabelled = shape == "{" and (len(labels) < 2 or not all(labels))
        loose = (not labels or name not in reached) and shape != "(["
        if not shape or unlabelled or loose:
            problems.append(name)
    if lines[1:] and not any(not labels for labels in out.values()):
        problems.append("沒有結束")
    return problems if out else problems + ["沒有內容"]
