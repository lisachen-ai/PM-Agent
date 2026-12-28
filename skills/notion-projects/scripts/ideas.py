"""Bounded idea discovery and explicit, scoped project-page operations."""

import hashlib
import json
import re

from icons import IDEA_ICON, has_icon, icon_of, pick_icon
from notion_client import NotionError
from notion_props import SCOPE, SUMMARY, _plain, norm_id, project_props, read_project

IDEA_STATUS = "構想中"
UNCLASSIFIED = "未分類"
DOMAINS = ("工作", "接案", "個人", "生活")
CODE_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TEXT_LIMIT = 200
PRD_START = "## Idea PRD"
PRD_END = "## End Idea PRD"
_SAFE_PAGE_ID = re.compile(r"[A-Za-z0-9-]+")  # letters, digits and dashes only: nothing that changes a URL path


class IdeaError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def allowed_domains(cfg):
    values = cfg.get("domains", DOMAINS)
    if (not isinstance(values, (list, tuple)) or not values
            or any(not isinstance(v, str) or not v.strip() or v != v.strip()
                   or v == UNCLASSIFIED for v in values) or len(set(values)) != len(values)):
        raise IdeaError("invalid_domains")
    return tuple(values)


def _project(client, cfg, page_id):
    if not isinstance(page_id, str) or not _SAFE_PAGE_ID.fullmatch(page_id):  # it goes into the URL path
        raise IdeaError("invalid_page_id")
    p = client.get_page(page_id)
    parent = p.get("parent") or {}
    if norm_id(parent.get("data_source_id")) != norm_id(cfg["projects_ds_id"]):
        raise IdeaError("wrong_database")
    if p.get("in_trash") or p.get("archived"):
        raise IdeaError("project_unavailable")
    return p


def _compact(page, *, scope=False):
    p = read_project(page)
    summary = _plain(page.get("properties", {}).get(SUMMARY))
    out = {"page_id": p["page_id"], "name": p["name"][:TEXT_LIMIT],
           "status": p["project_status"], "summary": summary[:TEXT_LIMIT],
           "truncated": len(summary) > TEXT_LIMIT or len(p["name"]) > TEXT_LIMIT,
           "summary_missing": not bool(summary)}
    if scope:
        value = _plain(page.get("properties", {}).get(SCOPE))
        out.update(scope=value[:TEXT_LIMIT], scope_truncated=len(value) > TEXT_LIMIT, domain=p["domain"])
    return out


def list_ideas(client, cfg, *, query=None, cursor=None, limit=10):
    if not isinstance(limit, int) or not 1 <= limit <= 10:
        raise IdeaError("invalid_limit")
    filt = {"property": "專案狀態", "select": {"equals": IDEA_STATUS}}
    if query:
        if not isinstance(query, str) or len(query) > TEXT_LIMIT:
            raise IdeaError("invalid_query")
        filt = {"and": [filt, {"or": [
            {"property": "專案名稱", "title": {"contains": query}},
            {"property": SUMMARY, "rich_text": {"contains": query}},
        ]}]}
    result = client.query_data_source_page(
        cfg["projects_ds_id"], filter=filt,
        properties=["專案名稱", "專案狀態", SUMMARY], page_size=limit,
        cursor=cursor, sorts=[{"timestamp": "created_time", "direction": "descending"}])
    return {"items": [_compact(p) for p in result.get("results", [])[:limit]],
            "has_more": bool(result.get("has_more")), "next_cursor": result.get("next_cursor"),
            "coverage": "retrieved_candidates_only"}


def candidate_details(client, cfg, page_ids):
    if not isinstance(page_ids, list) or not 1 <= len(page_ids) <= 3:
        raise IdeaError("candidate_limit")
    return [_compact(_project(client, cfg, pid), scope=True) for pid in page_ids]


def find_projects(client, cfg, *, query=None, code=None, cursor=None):
    """Bounded cross-status lookup; exact code supports uncertain-create recovery."""
    if bool(query) == bool(code):
        raise IdeaError("provide_query_or_code")
    term = query or code
    if not isinstance(term, str) or len(term) > TEXT_LIMIT:
        raise IdeaError("invalid_query")
    if code:
        filt = {"property": "專案代號", "rich_text": {"equals": code}}
    else:
        filt = {"property": "專案名稱", "title": {"contains": query}}
    result = client.query_data_source_page(
        cfg["projects_ds_id"], filter=filt, properties=["專案名稱", "專案狀態", "專案代號", SUMMARY],
        page_size=2 if code else 10, cursor=None if code else cursor,
        sorts=[{"timestamp": "created_time", "direction": "descending"}])
    rows = result.get("results", [])
    out = {"items": [dict(_compact(p), code=read_project(p)["code"]) for p in rows],
           "has_more": bool(result.get("has_more")), "next_cursor": result.get("next_cursor")}
    if code:
        out["match"] = "ambiguous" if len(rows) > 1 or out["has_more"] else "unique" if rows else "none"
    return out


def activate(client, cfg, page_id, *, domain=None, icon=None):
    page = _project(client, cfg, page_id)
    project = read_project(page)
    status = project["project_status"]
    if status not in (IDEA_STATUS, "進行中"):
        raise IdeaError("activation_status_conflict")
    if domain is not None and domain not in allowed_domains(cfg):
        raise IdeaError("invalid_activation_domain")
    if icon == IDEA_ICON:
        raise IdeaError("icon_reserved")
    current_domain = project["domain"]
    if current_domain in (None, "", UNCLASSIFIED) and domain is None:
        raise IdeaError("activation_domain_required")
    if current_domain not in (None, "", UNCLASSIFIED) and domain is not None and domain != current_domain:
        raise IdeaError("activation_domain_conflict")
    selected_domain = domain if domain is not None else current_domain
    props = project_props(project_status="進行中") if status == IDEA_STATUS else {}
    if current_domain != selected_domain:
        props.update(project_props(domain=selected_domain, project_status="進行中"))
    current_icon = icon_of(page)
    chosen, note = None, None
    if current_icon == IDEA_ICON or not has_icon(page):
        # Local import: sync_ops is the project-list owner and never imports ideas.
        import sync_ops
        used = sync_ops._used([p for p in sync_ops.list_projects(client, cfg) if norm_id(p["page_id"]) != norm_id(page_id)])
        if icon is not None:
            if icon in used:
                raise IdeaError("icon_taken")
            chosen = icon
        else:
            chosen = pick_icon(selected_domain, used)
            if chosen is None:
                note = "pool_exhausted"
    elif icon is not None:
        note = "kept_existing"
    if props or chosen:
        client.update_page(page_id, properties=props or None, icon=chosen)
    after_page = _project(client, cfg, page_id)
    after = read_project(after_page)
    if after["project_status"] != "進行中" or after["domain"] != selected_domain:
        raise IdeaError("activation_verification_failed")
    final_icon = icon_of(after_page)
    if chosen and final_icon != chosen:
        # Status and domain are verified; report the icon gap instead of hiding the activation.
        note = "icon_unverified"
    out = {"activated": True, "project_page_id": page_id, "domain": selected_domain, "icon": final_icon,
           "name": after["name"]}
    if note:
        out["icon_note"] = note
    return out


def idea_icons(client, cfg, *, page_ids=None):
    """Check (read-only) or backfill 💡 on 構想中 pages that have no icon; never touch properties."""
    if page_ids is None:
        rows = client.query_data_source(cfg["projects_ds_id"],
                                        filter={"property": "專案狀態", "select": {"equals": IDEA_STATUS}},
                                        properties=["專案名稱", "專案狀態"])
        return {"missing": [{"page_id": p["page_id"], "name": p["name"]}
                            for row, p in ((r, read_project(r)) for r in rows)
                            if p["project_status"] == IDEA_STATUS and not has_icon(row)]}
    applied, skipped, failed = [], [], []
    for pid in page_ids:
        try:
            page = _project(client, cfg, pid)
        except IdeaError as exc:
            skipped.append({"page_id": pid, "reason": exc.code})
            continue
        except NotionError as exc:
            failed.append({"page_id": pid, "error": exc.code})
            continue
        if has_icon(page):
            skipped.append({"page_id": pid, "reason": "has_icon"})
            continue
        if read_project(page)["project_status"] != IDEA_STATUS:
            skipped.append({"page_id": pid, "reason": "not_idea"})
            continue
        try:
            client.update_page(pid, icon=IDEA_ICON)
        except NotionError as exc:
            write_error = exc.code  # a timeout may still have applied; the re-read decides
        else:
            write_error = None
        try:
            ok = icon_of(_project(client, cfg, pid)) == IDEA_ICON
        except (NotionError, IdeaError) as exc:
            failed.append({"page_id": pid, "error": write_error or exc.code})
            continue
        if not ok and write_error:
            failed.append({"page_id": pid, "error": write_error})
            continue
        (applied.append(pid) if ok else failed.append({"page_id": pid, "error": "verification_failed"}))
    return {"applied": applied, "skipped": skipped, "failed": failed}


def setup(client, cfg, *, apply=False):
    """Preview or apply additive schema changes, preserving existing options."""
    schema = client.get_data_source(cfg["projects_ds_id"])
    current = schema.get("properties", {})
    changes = {}
    for key in (SUMMARY, SCOPE):
        if key in current and current[key].get("type") != "rich_text":
            raise IdeaError("schema_conflict")
        if key not in current:
            changes[key] = {"rich_text": {}}
    status = current.get("專案狀態", {})
    if status.get("type") != "select":
        raise IdeaError("schema_conflict")
    options = status.get("select", {}).get("options", [])
    missing_status = not any(o.get("name") == IDEA_STATUS for o in options)
    if missing_status:
        changes["專案狀態"] = {"select": {"options": options + [{"name": IDEA_STATUS, "color": "yellow"}]}}
    domain = current.get("領域", {})
    if domain.get("type") != "select":
        raise IdeaError("schema_conflict")
    domain_options = domain.get("select", {}).get("options", [])
    missing_domain = not any(o.get("name") == UNCLASSIFIED for o in domain_options)
    if missing_domain:
        changes["領域"] = {"select": {"options": domain_options + [{"name": UNCLASSIFIED, "color": "gray"}]}}
    result = {"add_properties": [k for k in (SUMMARY, SCOPE) if k in changes],
              "add_status": missing_status, "add_domain": missing_domain,
              "home_view": "requires_separate_confirmation"}
    if apply:
        if changes:
            client.update_data_source(cfg["projects_ds_id"], changes)
        after = setup(client, cfg)
        if after["add_properties"] or after["add_status"] or after["add_domain"]:
            raise IdeaError("schema_verification_failed")
        result["verified"] = True
    return result


def _prd_section(markdown):
    """Find exact line boundaries, never a broad page replacement."""
    starts = list(re.finditer(r"(?m)^## Idea PRD\s*$", markdown))
    ends = list(re.finditer(r"(?m)^## End Idea PRD\s*$", markdown))
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0].end() >= ends[0].start():
        raise IdeaError("ambiguous_prd_boundaries")
    return markdown[starts[0].start():ends[0].end()].rstrip()


def _same_markdown(a, b):
    """Compare as Notion stores it: empty paragraphs and trailing spaces are dropped."""
    def norm(text):
        return [line.rstrip() for line in (text or "").replace("\r\n", "\n").split("\n") if line.strip()]
    return a is not None and b is not None and norm(a) == norm(b)


def _revision(page, markdown):
    raw = json.dumps({"properties": page.get("properties", {}), "markdown": markdown},
                     sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def read_idea(client, cfg, page_id):
    page = _project(client, cfg, page_id)
    markdown = client.get_markdown_checked(page_id)
    section = _prd_section(markdown)
    return {**_compact(page, scope=True), "revision": _revision(page, markdown),
            "prd_markdown": section or "", "page_markdown": markdown,
            "managed_section": section is not None}


def _validate(payload, cfg=None):
    if not isinstance(payload, dict) or payload.get("action") not in ("create", "update"):
        raise IdeaError("invalid_payload")
    for key in ("summary", "scope"):
        if not isinstance(payload.get(key), str) or len(payload[key]) > TEXT_LIMIT:
            raise IdeaError("invalid_summary")
    prd = payload.get("prd_markdown")
    if not isinstance(prd, str) or not prd.strip() or len(prd) > 80000:
        raise IdeaError("invalid_prd")
    if re.search(r"(?m)^## (?:End )?Idea PRD\s*$", prd):
        raise IdeaError("reserved_prd_heading")
    if payload["action"] == "create":
        if not isinstance(payload.get("code"), str) or not CODE_RE.fullmatch(payload["code"]):
            raise IdeaError("invalid_code")
        if not isinstance(payload.get("name"), str) or not payload["name"].strip() or len(payload["name"]) > TEXT_LIMIT:
            raise IdeaError("invalid_name")
        if payload.get("domain", UNCLASSIFIED) not in allowed_domains(cfg or {}) + (UNCLASSIFIED,):
            raise IdeaError("invalid_domain")
    elif not payload.get("page_id") or not payload.get("base_revision"):
        raise IdeaError("missing_revision_or_id")


def save_idea(client, cfg, payload):
    """Execute only the confirmed payload; never infer a merge or change a binding."""
    _validate(payload, cfg)
    completed = []
    created = payload["action"] == "create"
    props = project_props(summary=payload["summary"], scope=payload["scope"])
    if created:
        matches = client.query_data_source_page(
            cfg["projects_ds_id"], filter={"property": "專案代號", "rich_text": {"equals": payload["code"]}},
            properties=["專案名稱", "專案代號"], page_size=2)
        if matches.get("results"):
            raise IdeaError("code_exists")
        props.update(project_props(name=payload["name"], code=payload["code"],
                                   domain=payload.get("domain", UNCLASSIFIED), project_status=IDEA_STATUS))
        try:
            # Fixed 💡 marks the idea stage; activation swaps in a unique domain icon.
            page = client.create_page(cfg["projects_ds_id"], props, icon=IDEA_ICON)
        except NotionError as exc:
            return {"status": "uncertain", "error": exc.code, "code": payload["code"],
                    "completed": [], "next_action": "reconcile_exact_code_before_retry"}
        if not isinstance(page, dict) or not page.get("id"):
            return {"status": "uncertain", "error": "missing_created_page_id", "code": payload["code"],
                    "completed": [], "next_action": "reconcile_exact_code_before_retry"}
        page_id = page["id"]
        completed.append("created")
        # A new page can inherit a database template; read before inserting.
        try:
            page = _project(client, cfg, page_id)
            markdown = client.get_markdown_checked(page_id)
            old_section = _prd_section(markdown)
        except (NotionError, IdeaError) as exc:
            return {"status": "partial", "page_id": page_id, "completed": completed, "error": exc.code}
        if old_section is not None:
            return {"status": "partial", "page_id": page_id, "completed": completed,
                    "error": "template_prd_requires_review"}
    else:
        page_id = payload["page_id"]
        page = _project(client, cfg, page_id)
        markdown = client.get_markdown_checked(page_id)
        if _revision(page, markdown) != payload["base_revision"]:
            raise IdeaError("revision_mismatch")
        old_section = _prd_section(markdown)
    new_section = PRD_START + "\n\n" + payload["prd_markdown"].strip() + "\n\n" + PRD_END
    body_changed = not _same_markdown(old_section, new_section)
    changed_props = {k: v for k, v in props.items()
                     if k in (SUMMARY, SCOPE) and _plain(page.get("properties", {}).get(k)) != payload["summary" if k == SUMMARY else "scope"]}
    try:
        if body_changed:
            if old_section is None:
                client.patch_markdown(page_id, {"type": "insert_content", "insert_content": {
                    "content": new_section, "position": {"type": "start"}}})
            else:
                client.patch_markdown(page_id, {"type": "update_content", "update_content": {
                    "content_updates": [{"old_str": old_section, "new_str": new_section}]}})
            completed.append("prd")
        if changed_props:
            client.update_page(page_id, properties=changed_props)
            completed.append("summaries")
        verified_page = _project(client, cfg, page_id)
        verified_md = client.get_markdown_checked(page_id)
        if not _same_markdown(_prd_section(verified_md), new_section) or any(
            _plain(verified_page.get("properties", {}).get(k)) != payload[v]
            for k, v in ((SUMMARY, "summary"), (SCOPE, "scope"))
        ):
            raise IdeaError("verification_mismatch")
    except (NotionError, IdeaError) as exc:
        return {"status": "partial", "page_id": page_id, "completed": completed,
                "error": exc.code, "next_action": "read_and_review_before_retry"}
    return {"status": "saved" if created or body_changed or changed_props else "unchanged",
            "page_id": page_id, "url": "https://www.notion.so/" + norm_id(page_id),
            "completed": completed}
