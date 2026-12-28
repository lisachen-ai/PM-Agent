"""Read-only export of a live 個人指揮中心 into a workspace-independent recipe.

Maintainer tool: run after deliberately changing the live template, review the
diff of scripts/template.json, and bump template_version.
"""
import re
from urllib.parse import unquote

import template
from notion_client import list_views

DS_KEYS = ("projects", "tasks")
_FORMULA_TOKEN = re.compile(r"\{\{notion:block_property:([^}]*)\}\}")
_DB_TAG = re.compile(r'<database url="[^"]*/p/([0-9A-Za-z-]+)"[^>]*inline="(true|false)"[^>]*>.*?</database>')
_PAGE_TAG = re.compile(r'<page url="[^"]*/p/([0-9A-Za-z-]+)"[^>]*>(.*?)</page>')
_BLOCK_COLOR = re.compile(r'^(?P<text>(?!#|<|- |\d+\. ).+?) \{color="(?P<color>[a-z_]+)"\}$', re.M)
_ID_KEYS = ("property", "property_id", "date_property_id", "end_date_property_id")
_DROP_KEYS = ("property_name", "date_property_name", "end_date_property_name")
_VIEW_DROP = ("object", "id", "parent", "url", "request_id", "data_source_id", "created_time",
              "last_edited_time", "created_by", "last_edited_by", "dashboard_view_id")


class ExportError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def _nid(value):
    return (value or "").replace("-", "").lower()


def _plain(rich):
    return "".join(r.get("plain_text", "") for r in rich or [])


def _formula(expression, ids):
    """Replace property tokens with prop("名稱"); IDs may contain ':' so try the longest prefix first."""
    def swap(m):
        parts = m.group(1).split(":")
        for end in range(len(parts), 0, -1):
            pid = unquote(":".join(parts[:end]))
            if pid in ids:
                return f'prop("{ids[pid]}")'
        raise ExportError("formula_unresolved", m.group(1))
    out = _FORMULA_TOKEN.sub(swap, expression)
    if "{{notion:" in out:
        raise ExportError("formula_unresolved", "unrecognized token")
    return out


def _property(name, prop, ids, ds_key_of, emitted):
    kind = prop["type"]
    out = {"name": name, "type": kind}
    if kind in ("select", "multi_select"):
        out["options"] = [{"name": o["name"], "color": o.get("color", "default")}
                          for o in prop[kind].get("options", [])]
    elif kind == "number":
        out["format"] = prop["number"].get("format", "number")
    elif kind == "formula":
        out["expression"] = _formula(prop["formula"]["expression"], ids)
    elif kind == "rollup":
        r = prop["rollup"]
        out.update(relation=r["relation_property_name"], target_property=r["rollup_property_name"],
                   function=r["function"])
    elif kind == "relation":
        rel = prop["relation"]
        target = ds_key_of.get(_nid(rel["data_source_id"]))
        if target is None:
            raise ExportError("relation_outside_template", name)
        synced = (rel.get("dual_property") or {}).get("synced_property_name")
        if synced and (target, synced) in emitted:
            return {"name": name, "type": "relation_reverse", "of": synced}
        out.update(target=target)
        if synced:
            out["dual"] = synced
    return out


def _symbolize(node, ids, keyed_by_id=False):
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if keyed_by_id:
                if k not in ids:
                    raise ExportError("view_property_unresolved", k)
                out["@prop:" + ids[k]] = _symbolize(v, ids)
                continue
            if k == "quick_filters" and isinstance(v, dict):
                out[k] = _symbolize(v, ids, keyed_by_id=True)
                continue
            if k in _DROP_KEYS:
                continue
            if k in _ID_KEYS and isinstance(v, str):
                if v not in ids:
                    raise ExportError("view_property_unresolved", v)
                out[k] = "@prop:" + ids[v]
            else:
                out[k] = _symbolize(v, ids)
        return out
    if isinstance(node, list):
        return [_symbolize(x, ids) for x in node]
    return node


def _writable(markdown):
    """Turn read-only block colors on plain paragraphs into inline spans Notion accepts on write."""
    out = _BLOCK_COLOR.sub(lambda m: f'<span color="{m.group("color")}">{m.group("text")}</span>', markdown)
    if '{color="' in out:
        raise ExportError("unwritable_markdown", "block color on a non-paragraph line")
    return out


def _home_blocks(markdown, db_key, linked_view, guide_id):
    blocks, text = [], []

    def flush():
        chunk = "\n".join(text).strip("\n")
        if chunk:
            blocks.append({"markdown": _writable(chunk)})
        text.clear()

    for line in markdown.split("\n"):
        db = _DB_TAG.search(line)
        page = _PAGE_TAG.search(line)
        if db:
            flush()
            key = _nid(db.group(1))
            if db.group(2) == "false" and key in db_key:
                blocks.append({"database": db_key[key]})
            elif key in linked_view:
                blocks.append({"view": linked_view[key]})
        elif page and _nid(page.group(1)) == guide_id:
            flush()
            blocks.append({"guide_page": True})
        elif line.strip() != "<empty-block/>":
            text.append(line)
    flush()
    return blocks


def export(client, cfg):
    ds_ids = {"projects": cfg["projects_ds_id"], "tasks": cfg["tasks_ds_id"]}
    ds_key_of = {_nid(v): k for k, v in ds_ids.items()}
    live = {k: client.get_data_source(v) for k, v in ds_ids.items()}
    ids = {k: {unquote(p["id"]): n for n, p in live[k]["properties"].items()} for k in DS_KEYS}
    any_ids = {**ids["tasks"], **ids["projects"]}  # chained formulas may reference the other data source
    recipe = {"template_version": 1, "data_sources": {}}
    db_key, emitted = {}, set()
    for key in DS_KEYS:
        db_id = live[key]["parent"]["database_id"]
        db = client.request("GET", f"/v1/databases/{db_id}")
        db_key[_nid(db_id)] = key
        props = live[key]["properties"]
        names = sorted(props, key=lambda n: props[n]["type"] != "title")
        out_props = []
        for name in names:
            out_props.append(_property(name, props[name], {**any_ids, **ids[key]}, ds_key_of, emitted))
            emitted.add((key, name))
        recipe["data_sources"][key] = {"title": _plain(db.get("title")), "description": _plain(db.get("description")),
                                       "icon": db.get("icon"), "properties": out_props}

    home_id = _nid(cfg["home_page_id"])
    views, linked_view, skipped = [], {}, []
    for key in DS_KEYS:
        for view in list_views(client, ds_ids[key]):
            parent_db = _nid(view["parent"].get("database_id"))
            if parent_db in db_key:
                placement = "database"
            else:
                holder = client.request("GET", f"/v1/databases/{view['parent']['database_id']}")
                if _nid(holder.get("parent", {}).get("page_id")) != home_id:
                    skipped.append(view["name"])
                    continue
                placement = "home"
                linked_view[parent_db] = view["name"]
            body = {k: v for k, v in view.items() if k not in _VIEW_DROP and v not in (None, [])}
            body = _symbolize(body, ids[key])
            views.append({"name": body.pop("name"), "data_source": key, "placement": placement, **body})
    recipe["views"] = views
    recipe["skipped_views"] = skipped

    home = client.get_page(cfg["home_page_id"])
    markdown = client.get_markdown(cfg["home_page_id"])
    guide = next((m for m in _PAGE_TAG.finditer(markdown)), None)
    guide_id = _nid(guide.group(1)) if guide else None
    recipe["home"] = {"title": _plain(home["properties"]["title"]["title"]), "icon": home.get("icon"),
                      "blocks": _home_blocks(markdown, db_key, linked_view, guide_id)}
    if guide:
        recipe["guide_page"] = {"title": guide.group(2), "markdown": _writable(client.get_markdown(guide.group(1)))}
    template.validate(recipe)
    return recipe
