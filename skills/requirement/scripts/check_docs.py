"""Check the format of a PRD, user flow or acceptance list. Read-only; it cannot judge content.

check_docs.py --file FILE --gate confirm    PRD before the user confirms it
check_docs.py --file FILE --gate share      PRD before it goes to the client
check_docs.py --file FILE --gate pending    PRD questions that still need an answer
check_docs.py --file FILE --gate flow       user flow        [--prd FILE]
check_docs.py --file FILE --gate list|g5    acceptance list  [--prd FILE] [--flow FILE]
Prints one JSON line. Exit 0 = nothing blocks, 1 = something blocks, 2 = a file is unreadable.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set

from doc_parser import Part, Row, Table, diagram_problems, parse

PRD_CHAPTERS = (
    "文件資訊", "客戶背景與現況", "痛點", "目標與成功指標", "使用者與利害關係人", "使用者故事",
    "範圍", "規則與限制", "假設與風險", "待釐清", "決策紀錄", "參考資料",
)
OPTIONS = {
    "PRD 狀態": ("草稿", "已確認"),
    "依據": ("客戶說明", "數據", "訪談觀察"),
    "角色類型": ("使用者", "決策者", "受影響者"),
    "優先順序": ("必做", "應做", "可做"),
    "範圍決定": ("這次做", "之後做", "不做"),
    "規則類型": ("業務規則", "法規", "時程", "相容性", "資安與個資", "跨部門配合", "其他"),
    "風險類型": ("風險", "假設"),
    "風險影響": ("高", "中", "低"),
    "待釐清狀態": ("未回答", "帶著往下", "已回答"),
    "資料類別": ("客戶需求", "會議記錄", "現有資料", "設計與 prototype", "規格", "法規與標準", "其他"),
    "誰可看": ("客戶可看", "僅內部"),
    "流程狀態": ("草稿", "已確認"),
    "驗收文件狀態": ("草稿", "清單已確認", "驗收完成"),
    "驗收類型": ("正常", "例外", "權限或限制"),
    "驗收結果": ("未驗", "通過", "沒過"),
}
NONE = "無"
ASKED_NONE = "無（已確認）"
OPEN = "待釐清"
SUGGESTION = "AI 建議"
NOT_DRAWN = "不畫"
KEPT_INSIDE = "內部保存"
SPEC_OPEN = "規格未確認"
PRD_GATES = ("confirm", "share")
DO_NOW = "這次做"
LATER_AND_NOT = ("之後做", "不做")

MESSAGES = {
    "missing_section": "缺少這一章", "section_order": "章節順序不對", "missing_field": "缺少這個欄位",
    "empty_required": "必填沒有內容；不知道請寫「待釐清 Q-編號」", "core_unclear": "痛點和目標一定要清楚，不能帶著往下",
    "not_asked": "必問的項目還沒問過", "bad_option": "填了不在選項內的值", "bad_id": "編號格式不對",
    "duplicate_id": "編號重複", "broken_link": "編號沒有連到正確的項目",
    "not_carried": "這題還沒回答；要帶著往下，需要使用者同意", "not_filled_back": "這題已有答案，還沒填回來",
    "unconfirmed_suggestion": "AI 建議還沒確認", "private_path": "連結含個人電腦路徑或金鑰",
    "missing_reference_link": "參考資料沒有連結說明", "internal_link": "給客戶前要移除僅內部的連結",
    "status_ahead": "文件狀態超前，還沒確認", "not_grouped": "要依情境分成小表，故事和範圍的情境名稱要一致",
    "flow_missing": "沒有流程，也沒寫不畫的原因", "flow_format": "流程圖格式不對",
    "not_verified": "驗收還沒通過，或沒有證據", "spec_unconfirmed": "依據的規格還沒確認", "open_question": "還沒回答",
}
REMIND = ("open_question", "spec_unconfirmed")

_ID = re.compile(r"(?:P|G|US|R|UF|A|RK|Q|D|S|AC)-\d{2}")
_PRIVATE = re.compile(
    r"/Users/|/home/|[A-Za-z]:\\|^~|^file:|[?&#](?:[\w-]*token|[\w-]*key|password|pwd|secret|sig|signature)=|//[^/@\s]+:[^/@\s]+@",
    re.IGNORECASE)


def blank(value: Optional[str]) -> bool:
    return value is None or value in ("", NONE, "—", "-")


def split(value: str) -> List[str]:
    return [v for v in re.split(r"[、,，;；/\s]+", value) if v and v != NONE]


def ids_in(text: Optional[str], *prefixes: str) -> Optional[Set[str]]:
    """IDs a document defines, or None when there is no document."""
    if text is None:
        return None
    found: Set[str] = set()
    for chapter in parse(text):
        for part in [chapter] + chapter.subs:
            found.add(part.title.split()[0])
            found |= {r["編號"] for t in part.tables if "編號" in t.header for r in t.rows}
    return {i for i in found if _ID.fullmatch(i) and i.split("-")[0] in prefixes}


class Checker:
    """Rules shared by the three documents."""

    def __init__(self, text: str):
        self.issues: List[Dict[str, str]] = []
        self.chapters = parse(text)
        self.by_title = {c.title: c for c in self.chapters}
        self.ids: Set[str] = set()
        self.links: List[tuple] = []
        self.open_fields: List[tuple] = []

    def add(self, code: str, where: str) -> None:
        level = "remind" if code in REMIND else "block"
        issue = {"level": level, "code": code, "where": where, "message": MESSAGES[code]}
        if issue not in self.issues:
            self.issues.append(issue)

    def chapter(self, title: str) -> Part:
        return self.by_title.get(title) or Part(title)

    def require_chapters(self, *titles: str) -> None:
        for title in titles:
            if title not in self.by_title:
                self.add("missing_section", title)

    def is_open(self, value: Optional[str], where: str) -> bool:
        """True for 「待釐清 Q-xx」; the question is checked later."""
        if not value or not value.startswith(OPEN):
            return False
        targets = split(value[len(OPEN):])
        if not targets:
            self.add("broken_link", where)
        for target in targets:
            self.links.append((target, where, ("Q",)))
            self.open_fields.append((target, where))
        return True

    def need(self, value: Optional[str], where: str) -> None:
        if not self.is_open(value, where) and blank(value):
            self.add("empty_required", where)

    def core(self, value: Optional[str], where: str) -> None:
        if blank(value) or (value or "").startswith(OPEN):
            self.add("core_unclear", where)

    def option(self, name: str, value: Optional[str], where: str) -> None:
        if value is None or self.is_open(value, where):
            return
        if value not in OPTIONS[name]:
            self.add("empty_required" if blank(value) else "bad_option", where)

    def define(self, value: str, prefix: str) -> None:
        if not _ID.fullmatch(value) or value.split("-")[0] != prefix:
            self.add("bad_id", value or prefix)
        elif value in self.ids:
            self.add("duplicate_id", value)
        self.ids.add(value)

    def link(self, value: str, where: str, *prefixes: str) -> List[str]:
        if self.is_open(value, where):
            return []
        targets = split(value)
        if not targets:
            self.add("broken_link", where)
        self.links += [(t, where, prefixes) for t in targets]
        return targets

    def fields(self, part: Part, required: tuple, optional: tuple = ()) -> None:
        for name in required + optional:
            value = part.field(name)
            if value is None:
                self.add("missing_field", f"{part.title} {name}")
            elif name in required:
                self.need(value, f"{part.title} {name}")

    def rows(self, part: Part, *columns: str) -> List[Row]:
        table = part.table(*columns)
        if table:
            return [r for r in table.rows if r[columns[0]] not in (NONE, ASKED_NONE)]
        if not any(t in (NONE, ASKED_NONE) or t.startswith(OPEN) for t in part.text):
            best = max(part.tables, key=lambda t: len(set(columns) & set(t.header)), default=Table([]))
            for column in columns:
                if column not in best.header:
                    self.add("missing_field", f"{part.title} {column}")
        return []

    def items(self, title: str, prefixes: tuple, *columns: str) -> List[Row]:
        return self.items_in(self.chapter(title), prefixes, *columns)

    def items_in(self, part: Part, prefixes: tuple, *columns: str) -> List[Row]:
        rows = self.rows(part, "編號", *columns)
        for row in rows:
            prefix = row["編號"].split("-")[0]
            self.define(row["編號"], prefix if prefix in prefixes else prefixes[0])
        return rows

    def must_ask(self, part: Part, rows: List[Row]) -> None:
        """Rows, 「無（已確認）」 or an open question; a plain 無 means nobody asked."""
        answered = any(t == ASKED_NONE or self.is_open(t, part.title) for t in part.text)
        in_table = any(ASKED_NONE in r.values() for t in part.tables for r in t.rows)
        if not (rows or answered or in_table):
            self.add("not_asked", part.title)

    def suggestions(self) -> None:
        for part in self.chapters:
            if any(SUGGESTION in value for value in part.values()):
                self.add("unconfirmed_suggestion", part.title)

    def check_links(self, known: Set[str], skip: Set[str]) -> None:
        for target, where, prefixes in self.links:
            prefix = target.split("-")[0]
            if prefix in skip and _ID.fullmatch(target):
                continue
            if target not in known or (prefixes and prefix not in prefixes):
                self.add("broken_link", f"{where} {target}")

    def questions(self) -> List[Row]:
        rows = self.items("待釐清", ("Q",), "問題", "影響編號", "誰回答", "期限", "狀態", "答案")
        self.status = {r["編號"]: r["狀態"] for r in rows}
        for row in rows:
            self.option("待釐清狀態", row["狀態"], row["編號"])
            if row["狀態"] != "已回答":
                self.add("open_question", row["編號"])
            else:
                self.need(row["答案"], f"{row['編號']} 答案")
        return rows

    def answers_filled_back(self) -> None:
        codes = {"未回答": "not_carried", "已回答": "not_filled_back"}
        for question, where in self.open_fields:
            code = codes.get(self.status.get(question, ""))
            if code:
                self.add(code, f"{where} {question}")


class PrdChecker(Checker):
    def run(self, gate: str) -> None:
        self.require_chapters(*PRD_CHAPTERS)
        present = [c.title for c in self.chapters if c.title in PRD_CHAPTERS]
        if present != sorted(present, key=PRD_CHAPTERS.index):
            self.add("section_order", "、".join(present))
        self.basics()
        self.problem()
        self.people()
        self.stories()
        self.scope()
        self.rules()
        self.registers()
        self.references(gate)
        self.check_links(self.ids, set())
        self.answers_filled_back()
        self.suggestions()

    def basics(self) -> None:
        info = self.chapter("文件資訊")
        self.fields(info, ("文件負責人",), ("版本／更新日期", "文件狀態", "確認日期"))
        self.option("PRD 狀態", info.field("文件狀態"), "文件狀態")
        if info.field("文件狀態") == "已確認" and info.field("確認日期") is not None:
            self.need(info.field("確認日期"), "確認日期")
        summary = next((t for t in info.text if t.startswith("**摘要**")), "")
        self.need(re.sub(r"^\*\*摘要\*\*[：:]?\s*", "", summary), "摘要")
        self.fields(self.chapter("客戶背景與現況"), ("客戶與業務", "現在怎麼做", "為什麼現在做"), ("試過的方法",))

    def problem(self) -> None:
        pains = self.items("痛點", ("P",), "誰", "問題", "影響", "依據")
        for row in pains:
            for name in ("誰", "問題", "依據"):
                self.core(row[name], f"{row['編號']} {name}")
            self.option("依據", row["依據"] if not blank(row["依據"]) else None, f"{row['編號']} 依據")
            self.need(row["影響"], f"{row['編號']} 影響")
        goals = self.items("目標與成功指標", ("G",), "目標", "對應痛點", "現在數字", "目標數字", "怎麼量")
        for row in goals:
            for name in ("目標", "對應痛點"):
                self.core(row[name], f"{row['編號']} {name}")
            if not blank(row["對應痛點"]):
                self.link(row["對應痛點"], row["編號"], "P")
            for name in ("現在數字", "目標數字", "怎麼量"):
                self.need(row[name], f"{row['編號']} {name}")
        for title, rows in (("痛點", pains), ("目標與成功指標", goals)):
            if not rows:
                self.add("core_unclear", title)

    def people(self) -> None:
        title = "使用者與利害關係人"
        rows = self.rows(self.chapter(title), "角色", "部門或單位", "類型", "需要什麼")
        if not rows:
            self.add("empty_required", title)
        self.roles = {r["角色"] for r in rows}
        for row in rows:
            for name in ("角色", "部門或單位"):
                self.need(row[name], f"{title} {row['角色'] or name}")
            self.option("角色類型", row["類型"], f"{row['角色']} 類型")

    def stories(self) -> None:
        chapter = self.chapter("使用者故事")
        groups = [s for s in chapter.subs if s.tables]
        if not groups and (chapter.tables or chapter.title in self.by_title):
            self.add("not_grouped", "使用者故事")
        rows: List[Row] = []
        for group in groups:
            rows += self.items_in(group, ("US",), "身為", "我想", "以便", "對應", "優先順序", "完成方向")
        if not rows:
            self.add("empty_required", "使用者故事")
        for row in rows:
            for name in ("身為", "我想", "以便", "完成方向"):
                self.need(row[name], f"{row['編號']} {name}")
            if not blank(row["身為"]) and not row["身為"].startswith(OPEN) and row["身為"] not in self.roles:
                self.add("broken_link", f"{row['編號']} 身為")
            self.link(row["對應"], row["編號"], "P", "G")
            self.option("優先順序", row["優先順序"], f"{row['編號']} 優先順序")
        self.story_ids = [r["編號"] for r in rows]
        self.story_groups = [g.title for g in groups]

    def scope(self) -> None:
        """### scenario → #### 這次做／之後做／不做, each its own table."""
        chapter = self.chapter("範圍")
        groups = {s.title: s for s in chapter.subs}
        for title in self.story_groups:
            if title not in groups:
                self.add("not_grouped", f"範圍 {title}")
        scoped: Set[str] = set()
        decided: Set[str] = set()
        lines = list(chapter.text)
        for title, group in groups.items():
            lines += group.text
            if group.tables or not group.subs:
                self.add("not_grouped", f"範圍 {title}")
            for part in group.subs:
                lines += part.text
                where = f"{title} {part.title}"
                self.option("範圍決定", part.title, where)
                column = "對應故事" if part.title == DO_NOW else "原因"
                rows = self.rows(part, "項目", column)
                if rows:
                    decided.add(part.title)
                for row in rows:
                    if part.title != DO_NOW:
                        self.need(row[column], f"{where} {row['項目']}")
                    elif row[column] != NONE:
                        scoped |= set(self.link(row[column], f"{where} {row['項目']}", "US"))
        for word in LATER_AND_NOT:
            said = [line.split("：", 1)[1].strip() for line in lines if line.startswith(word + "：")]
            asked = any(v == ASKED_NONE or self.is_open(v, f"範圍 {word}") for v in said)
            if word not in decided and not asked:
                self.add("not_asked", f"範圍 {word}")
        for story in self.story_ids:
            if story not in scoped:
                self.add("broken_link", f"{story} 不在這次做")

    def rules(self) -> None:
        part = self.chapter("規則與限制")
        rows = self.items(part.title, ("R",), "類型", "內容", "適用故事")
        self.must_ask(part, rows)
        for row in rows:
            self.option("規則類型", row["類型"], row["編號"])
            self.need(row["內容"], row["編號"])
            if row["適用故事"] != "全部":
                self.link(row["適用故事"], row["編號"], "US")

    def registers(self) -> None:
        for row in self.items("假設與風險", ("RK", "A"), "類型", "內容", "影響", "處理方式", "影響編號"):
            self.option("風險類型", row["類型"], row["編號"])
            self.option("風險影響", row["影響"], row["編號"])
            self.link(row["影響編號"], row["編號"])
        for row in self.questions():
            self.link(row["影響編號"], row["編號"])
        for row in self.items("決策紀錄", ("D",), "日期", "決定", "原因", "影響編號"):
            self.link(row["影響編號"], row["編號"])

    def references(self, gate: str) -> None:
        for row in self.items("參考資料", ("S",), "類別", "名稱", "連結", "提供者", "日期", "誰可看"):
            self.option("資料類別", row["類別"], row["編號"])
            self.option("誰可看", row["誰可看"], row["編號"])
            if blank(row["連結"]):
                self.add("missing_reference_link", row["編號"])
            if _PRIVATE.search(row["連結"].strip("`<> ")):
                self.add("private_path", row["編號"])
            if gate == "share" and row["誰可看"] == "僅內部" and row["連結"] != KEPT_INSIDE:
                self.add("internal_link", row["編號"])


def local_questions(checker: Checker) -> None:
    """待釐清 of a user flow or acceptance list; the table is optional there."""
    checker.status = {}
    if checker.chapter("待釐清").tables:
        checker.questions()


class FlowChecker(Checker):
    def run(self, prd: Optional[str]) -> None:
        self.require_chapters("文件資訊", "流程總表", "待釐清")
        info = self.chapter("文件資訊")
        self.fields(info, ("來源",), ("狀態", "更新日期", "確認者"))
        self.option("流程狀態", info.field("狀態"), "狀態")
        for part in self.chapters:
            if part.title.startswith("UF"):
                self.flow(part)
        listed = self.rows(self.chapter("流程總表"), "故事或任務", "流程", "不畫的原因")
        if not listed:
            self.add("flow_missing", "流程總表")
        for row in listed:
            self.name_or_id(row["故事或任務"], "流程總表")
            if row["流程"] == NOT_DRAWN or blank(row["流程"]):
                if blank(row["流程"]) or blank(row["不畫的原因"]):
                    self.add("flow_missing", row["故事或任務"])
            else:
                self.link(row["流程"], row["故事或任務"], "UF")
        local_questions(self)
        known = ids_in(prd, "US", "Q")
        self.check_links(self.ids | (known or set()), {"US", "Q"} if known is None else set())
        self.suggestions()

    def name_or_id(self, value: str, where: str) -> None:
        for target in split(value):
            if _ID.fullmatch(target):
                self.links.append((target, where, ("US", "UF", "R")))

    def flow(self, part: Part) -> None:
        name = part.title.split()[0]
        self.define(name, "UF")
        self.fields(part, ("主要角色", "起點"), ("對應故事", "其他角色", "前提"))
        self.name_or_id(part.field("對應故事") or "", name)
        if len(part.diagrams) != 1:
            self.add("flow_format", name)
        for lines in part.diagrams:
            for problem in diagram_problems(lines):
                self.add("flow_format", f"{name} {problem}")


class AcceptanceChecker(FlowChecker):
    def run(self, gate: str, prd: Optional[str], flow: Optional[str]) -> None:  # type: ignore[override]
        self.require_chapters("文件資訊", "清單", "待釐清")
        info = self.chapter("文件資訊")
        self.fields(info, ("依據", "清單確認者", "G5 確認者"), ("狀態", "更新日期"))
        status = info.field("狀態")
        self.option("驗收文件狀態", status, "狀態")
        rows = self.items("清單", ("AC",), "對應", "類型", "情況", "動作", "預期結果", "結果", "證據")
        if not rows:
            self.add("empty_required", "清單")
        for row in rows:
            self.name_or_id(row["對應"], row["編號"])
            self.option("驗收類型", row["類型"], row["編號"])
            for name in ("對應", "情況", "動作", "預期結果"):
                self.need(row[name], f"{row['編號']} {name}")
            self.option("驗收結果", row["結果"], row["編號"])
            unproven = row["結果"] != "通過" or blank(row["證據"])
            if unproven and (gate == "g5" or status == "驗收完成"):
                self.add("not_verified", row["編號"])
        if SPEC_OPEN in (info.field("依據") or ""):
            self.add("spec_unconfirmed", "依據")
            if status != "草稿":
                self.add("status_ahead", "依據")
        local_questions(self)
        stories, flows = ids_in(prd, "US", "R", "Q"), ids_in(flow, "UF")
        skip = ({"US", "R", "Q"} if stories is None else set()) | ({"UF"} if flows is None else set())
        self.check_links(self.ids | (stories or set()) | (flows or set()), skip)
        self.suggestions()


def check(text: str, gate: str, prd: Optional[str] = None, flow: Optional[str] = None) -> List[Dict[str, str]]:
    if gate in PRD_GATES:
        checker = PrdChecker(text)
        checker.run(gate)
    elif gate == "flow":
        checker = FlowChecker(text)
        checker.run(prd)
    else:
        checker = AcceptanceChecker(text)
        checker.run(gate, prd, flow)
    return checker.issues


def pending(text: str) -> List[Dict[str, str]]:
    table = next((c.table("編號", "問題", "狀態") for c in parse(text) if c.title == "待釐清"), None)
    return [{"id": r["編號"], "question": r["問題"], "status": r["狀態"]}
            for r in (table.rows if table else []) if r["狀態"] not in ("已回答", "", NONE) and r["編號"] != NONE]


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="check_docs.py")
    parser.add_argument("--file", required=True)
    parser.add_argument("--gate", required=True, choices=("confirm", "share", "pending", "flow", "list", "g5"))
    parser.add_argument("--prd")
    parser.add_argument("--flow")
    args = parser.parse_args(argv)
    try:
        text, prd, flow = (Path(p).read_text(encoding="utf-8-sig") if p else None for p in (args.file, args.prd, args.flow))
    except (OSError, UnicodeDecodeError):
        result, status = {"error": "unreadable", "message": "讀不到文件，請確認檔案位置與 UTF-8 編碼"}, 2
    else:
        try:
            if args.gate == "pending":
                result, status = {"pending": pending(text)}, 0
            else:
                issues = check(text, args.gate, prd, flow)
                ok = not any(i["level"] == "block" for i in issues)
                result, status = {"ok": ok, "issues": issues}, 0 if ok else 1
        except Exception as e:  # never let a traceback (which shows the install path) reach the user
            result, status = {"error": "unexpected", "message": type(e).__name__}, 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
