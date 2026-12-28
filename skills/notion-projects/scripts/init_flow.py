"""First-time setup: check the parent page, build or repair the template."""
import copy
import json
import os
import re
import time
from urllib.parse import unquote

import template
from icons import IDEA_ICON, pick_icon
from notion_client import NOTION_VERSION, NotionError, list_views
from notion_props import NOTION_TO_PRIORITY, NOTION_TO_STATUS, _text, project_props, task_props


class InitError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


# --- parent page -------------------------------------------------------------

_UUID = re.compile(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}(?![0-9a-f])")
_PAGE_TAG = re.compile(r'<page url="[^"]*/p/([0-9A-Za-z-]+)"[^>]*>(.*?)</page>')
_DB_TAG = re.compile(r'<database url="[^"]*/p/([0-9A-Za-z-]+)"[^>]*?inline="(true|false)"'
                     r'[^>]*?data-source-url="collection://([0-9A-Za-z-]+)"[^>]*>(.*?)</database>')


def parse_parent(value):
    """Accept a page URL (any slug/query) or a page ID; return 32 lowercase hex characters."""
    text = (value or "").strip().lower().split("?")[0].split("#")[0]
    found = _UUID.findall(text)
    if not found:
        raise InitError("invalid_parent", "paste the page link or its 32-character ID")
    return found[-1].replace("-", "")


def _nid(value):
    return (value or "").replace("-", "").lower()


def _markdown(client, page_id):
    return client.request("GET", f"/v1/pages/{page_id}/markdown").get("markdown") or ""


def _child_pages(markdown):
    return [(_nid(pid), title) for pid, title in _PAGE_TAG.findall(markdown)]


def _child_databases(markdown):
    return [(_nid(db), inline == "true", _nid(ds), title) for db, inline, ds, title in _DB_TAG.findall(markdown)]


def _page_title(page):
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "title":
            return "".join(t.get("plain_text", "") for t in prop.get("title", []))
    return ""


def _template_found(client, parent_id, recipe, markdown=None):
    md = _markdown(client, parent_id) if markdown is None else markdown
    titles = {d["title"] for d in recipe["data_sources"].values()}
    return any(not inline and title in titles for _, inline, _, title in _child_databases(md))


def check_parent(client, parent_id, recipe, *, progress_path=None):
    """Read-only: can we reach the parent page, and is a template already there?"""
    try:
        page = client.request("GET", f"/v1/pages/{parent_id}")
    except NotionError as e:
        if e.status == 401:
            raise InitError("unauthorized", "token rejected; redo the token step") from None
        if e.status in (403, 404):
            raise InitError("parent_not_shared", "share the page with the integration") from None
        raise
    markdown = _markdown(client, parent_id)
    result = {"ok": True, "parent_title": _page_title(page),
            "parent_has_content": bool(markdown.strip()),
            "template_found": _template_found(client, parent_id, recipe, markdown),
            "preview": {"home": recipe["home"]["title"],
                        "databases": [d["title"] for d in recipe["data_sources"].values()],
                        "properties": {k: len(v["properties"]) for k, v in recipe["data_sources"].items()},
                        "views": len(recipe["views"]), "guide_page": recipe.get("guide_page", {}).get("title"),
                        "sample_default": bool(recipe.get("sample"))}}
    if progress_path and os.path.exists(progress_path):
        with open(progress_path, encoding="utf-8") as f:
            started = json.load(f).get("parent")
        result["resume_available"] = {"parent": started, "same_parent": started == parent_id,
                                      "progress_file": progress_path}
    return result


# --- build -------------------------------------------------------------------

def _simple_schema(prop):
    kind = prop["type"]
    if kind in ("select", "multi_select"):
        return {"type": kind, kind: {"options": [{"name": o["name"], "color": o.get("color", "default")}
                                                 for o in prop["options"]]}}
    if kind == "number":
        return {"type": "number", "number": {"format": prop.get("format", "number")}}
    return {"type": kind, kind: {}}


class _Builder:
    def __init__(self, client, recipe, parent_id, progress_path):
        self.c, self.r, self.parent = client, recipe, parent_id
        self.progress_path = progress_path
        self.resuming = bool(progress_path) and os.path.exists(progress_path)
        state = {"parent": parent_id, "items": {}}
        if self.resuming:
            with open(progress_path, encoding="utf-8") as f:
                state = json.load(f)
            if state.get("parent") != parent_id:
                raise InitError("progress_mismatch", "an unfinished init for another parent page exists")
        self.items = state["items"]
        self.unsupported = []
        self.schema_done = False
        self.counts = {"created": 0, "existing": 0}
        self.live = {}   # data source key -> live properties, kept current by schema()
        self.rows = {}   # data source key -> {title: page id}, read once per data source
        self.allow_rename = True  # build only: repair never renames a user's property

    def save(self):
        if not self.progress_path:
            return
        os.makedirs(os.path.dirname(self.progress_path) or ".", exist_ok=True)
        with open(self.progress_path, "w", encoding="utf-8") as f:
            json.dump({"parent": self.parent, "items": self.items}, f, ensure_ascii=False)

    def record(self, key, value):
        self.items[key] = value
        self.save()

    def run_step(self, key, find, create):
        """Create once. On resume, look for an item a lost response may have created."""
        if key in self.items:
            return self.items[key]
        found = find() if self.resuming else None
        self.counts["existing" if found is not None else "created"] += 1
        value = found if found is not None else create()
        self.record(key, value)
        return value

    # pages and databases
    def home(self):
        """The shared page itself is the home. Its title is never changed; an icon is added only if it has none."""
        self.items.setdefault("home", self.parent)
        icon = self.r["home"].get("icon")
        if icon:
            def create():
                page = self.c.request("GET", f"/v1/pages/{self.parent}")
                if not page.get("icon"):
                    self.c.request("PATCH", f"/v1/pages/{self.parent}", {"icon": icon})
                return True
            self.run_step("home.icon", lambda: None, create)
        return self.parent

    def markdown_block(self, index, text):
        home = self.items["home"]
        first_line = text.strip().split("\n")[0]
        self.run_step(f"home.block.{index}",
                      lambda: True if first_line and first_line in _markdown(self.c, home) else None,
                      lambda: bool(self.c.request("PATCH", f"/v1/pages/{home}/markdown", {
                          "type": "insert_content", "insert_content": {"content": text},
                          "markdown_version": "v2"})))

    def database(self, key):
        spec = self.r["data_sources"][key]
        home = self.items["home"]

        def find():
            for db, inline, ds, title in _child_databases(_markdown(self.c, home)):
                if not inline and title == spec["title"]:
                    return {"database_id": db, "data_source_id": ds}
            return None

        def create():
            props = {p["name"]: _simple_schema(p) for p in spec["properties"] if p["type"] in template.SIMPLE_TYPES}
            body = {"parent": {"type": "page_id", "page_id": home}, "title": _text(spec["title"]),
                    "is_inline": False, "initial_data_source": {"properties": props}}
            if spec.get("description"):
                body["description"] = _text(spec["description"])
            if spec.get("icon"):
                body["icon"] = spec["icon"]
            out = self.c.request("POST", "/v1/databases", body)
            return {"database_id": out["id"], "data_source_id": out["data_sources"][0]["id"]}
        return self.run_step(f"db.{key}", find, create)

    def ds_id(self, key):
        return self.items[f"db.{key}"]["data_source_id"]

    def guide_page(self):
        guide = self.r.get("guide_page")
        if not guide:
            return
        home = self.items["home"]
        self.run_step(
            "guide_page",
            lambda: next((pid for pid, t in _child_pages(_markdown(self.c, home)) if t == guide["title"]), None),
            lambda: self.c.request("POST", "/v1/pages", {
                "parent": {"type": "page_id", "page_id": home}, "properties": {"title": {"title": _text(guide["title"])}},
                "markdown": guide["markdown"], "markdown_version": "v2"})["id"])

    # schema
    def schema(self):
        if self.schema_done:
            return
        for key in self.r["data_sources"]:
            self.database(key)
        live = self.live
        live.update({k: self.c.request("GET", f"/v1/data_sources/{self.ds_id(k)}")["properties"]
                     for k in self.r["data_sources"]})
        for ds, name in template.creation_order(self.r):
            prop = template.props_of(self.r, ds)[name]
            kind = prop["type"]
            if kind in template.SIMPLE_TYPES or name in live[ds]:
                continue
            if kind == "relation_reverse":
                self._ensure_reverse(ds, name, live)
                continue
            if kind == "relation":
                conf = {"type": "relation", "relation": {"data_source_id": self.ds_id(prop["target"]),
                                                         "dual_property": {"synced_property_name": prop["dual"]}}}
            elif kind == "rollup":
                conf = {"type": "rollup", "rollup": {"function": prop["function"],
                                                     "relation_property_name": prop["relation"],
                                                     "rollup_property_name": prop["target_property"]}}
            else:
                conf = {"type": "formula", "formula": {"expression": prop["expression"]}}
            patched = self.c.request("PATCH", f"/v1/data_sources/{self.ds_id(ds)}", {"properties": {name: conf}})
            live[ds] = patched.get("properties") or \
                self.c.request("GET", f"/v1/data_sources/{self.ds_id(ds)}")["properties"]
            if kind == "relation":  # the dual property lands on the target; read it back once
                target = prop["target"]
                live[target] = self.c.request("GET", f"/v1/data_sources/{self.ds_id(target)}")["properties"]
        self.schema_done = True

    def _ensure_reverse(self, ds, name, live):
        owner_ds, owner = template.forward_of(self.r, ds, name)
        if name in live[ds] or not self.allow_rename:
            return
        for actual, p in live[ds].items():
            rel = p.get("relation") or {}
            if (p.get("type") == "relation" and _nid(rel.get("data_source_id")) == _nid(self.ds_id(owner_ds))
                    and (rel.get("dual_property") or {}).get("synced_property_name") == owner
                    and actual not in template.props_of(self.r, ds)):
                self.c.request("PATCH", f"/v1/data_sources/{self.ds_id(ds)}", {"properties": {actual: {"name": name}}})
                live[ds][name] = live[ds].pop(actual)
                return
        raise InitError("reverse_relation_missing", f"{ds}.{name}")

    # views
    def _live_ids(self, key):
        return {name: unquote(p["id"]) for name, p in self.live[key].items()}

    def _resolve(self, node, ids):
        if isinstance(node, dict):
            return {self._resolve(k, ids): self._resolve(v, ids) for k, v in node.items()}
        if isinstance(node, list):
            return [self._resolve(v, ids) for v in node]
        if isinstance(node, str) and node.startswith("@prop:"):
            return ids[node[len("@prop:"):]]
        return node

    def view(self, spec):
        self.schema()
        key = f"view.{spec['name']}"
        ds = spec["data_source"]

        def find():
            return next((v["id"] for v in list_views(self.c, self.ds_id(ds)) if v.get("name") == spec["name"]), None)

        def create():
            ids = self._live_ids(ds)
            extra = {k: v for k, v in spec.items() if k not in ("name", "data_source", "placement")}
            body = {"data_source_id": self.ds_id(ds), "name": spec["name"], **self._resolve(extra, ids)}
            if spec["placement"] == "home":
                body["create_database"] = {"parent": {"type": "page_id", "page_id": self.items["home"]},
                                           "show_data_source_title": False}
            else:
                body["database_id"] = self.items[f"db.{ds}"]["database_id"]
            try:
                return self.c.request("POST", "/v1/views", body)["id"]
            except NotionError as e:
                if e.status != 400:
                    raise
                self.unsupported.append({"view": spec["name"], "error": e.code})
                return {"unsupported": e.code}
        value = self.run_step(key, find, create)
        if isinstance(value, dict) and "unsupported" in value and \
                not any(u["view"] == spec["name"] for u in self.unsupported):
            self.unsupported.append({"view": spec["name"], "error": value["unsupported"]})

    # sample
    def _find_row(self, ds_key, title_prop, name):
        if ds_key not in self.rows:
            found, body = {}, {"page_size": 100}
            while True:
                page = self.c.request("POST", f"/v1/data_sources/{self.ds_id(ds_key)}/query", body)
                for row in page.get("results", []):
                    title = (row.get("properties") or {}).get(title_prop, {}).get("title", [])
                    found.setdefault("".join(t.get("plain_text") or t.get("text", {}).get("content", "")
                                             for t in title), row["id"])
                if not page.get("has_more"):
                    break
                body = {"page_size": 100, "start_cursor": page["next_cursor"]}
            self.rows[ds_key] = found
        return self.rows[ds_key].get(name)

    def _row(self, key, ds_key, title_prop, name, props, icon=None):
        def create():
            body = {"parent": {"type": "data_source_id", "data_source_id": self.ds_id(ds_key)}, "properties": props}
            if icon:
                body["icon"] = {"type": "emoji", "emoji": icon}
            return self.c.request("POST", "/v1/pages", body)["id"]
        return self.run_step(key, lambda: self._find_row(ds_key, title_prop, name), create)

    def sample(self):
        spec = self.r.get("sample")
        if not spec:
            return
        p = spec["project"]
        project = self._row("sample.project", "projects", "專案名稱", p["name"], project_props(
            name=p["name"], code=p["code"], domain=p["domain"], project_status=p["status"], latest=p.get("latest")),
            icon=pick_icon(p["domain"], set()))
        for i, task in enumerate(spec["tasks"]):
            parent = self._row(f"sample.task.{i}", "tasks", "任務名稱", task["name"], task_props(
                name=task["name"], project_page_id=project, status=NOTION_TO_STATUS[task["status"]],
                priority=NOTION_TO_PRIORITY.get(task.get("priority")), source="手動", order=i + 1))
            for j, child in enumerate(task.get("children", [])):
                self._row(f"sample.task.{i}.{j}", "tasks", "任務名稱", child["name"], task_props(
                    name=child["name"], parent_page_id=parent, status=NOTION_TO_STATUS[child["status"]], source="手動",
                    order=j + 1))
        for k, idea in enumerate(spec.get("ideas", [])):
            props = project_props(name=idea["name"], code=idea["code"], domain=idea["domain"],
                                  project_status=idea["status"], summary=idea["summary"], scope=idea["scope"])
            self._row(f"sample.idea.{k}", "projects", "專案名稱", idea["name"], props, icon=IDEA_ICON)


def _write_config(config_path, cfg, now):
    if os.path.exists(config_path):
        os.replace(config_path, f"{config_path}.bak-{now}")
    tmp = config_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, config_path)


def build(client, recipe, parent_id, *, progress_path, config_path, env_file, timezone, now, persist_config=None):
    """Create the whole template under parent_id; resumable through progress_path."""
    b = _Builder(client, recipe, parent_id, progress_path)
    if not b.resuming and _template_found(client, parent_id, recipe):
        raise InitError("template_exists", "this page already holds a template; use init-repair")
    b.save()
    b.home()
    for i, block in enumerate(recipe["home"]["blocks"]):
        if "markdown" in block:
            b.markdown_block(i, block["markdown"])
        elif "database" in block:
            b.database(block["database"])
        elif "view" in block:
            b.view(next(v for v in recipe["views"] if v["name"] == block["view"]))
        elif "guide_page" in block:
            b.guide_page()
    b.schema()
    for spec in recipe["views"]:
        if spec["placement"] == "database":
            b.view(spec)
    steps = copy.deepcopy(recipe.get("manual_steps", []))
    view_step = recipe.get("manual_view_step")
    if b.unsupported and not view_step:
        raise InitError("recipe_invalid", "template.json has no manual_view_step")
    for n, item in enumerate(b.unsupported, 1):
        steps.append({"id": f"V{n}", "view": item["view"], "title": view_step["title"].format(view=item["view"]),
                      "text": view_step["text"].format(view=item["view"])})
    created = dict(b.items)
    cfg = {"env_file": env_file, "home_page_id": b.items["home"], "projects_ds_id": b.ds_id("projects"),
           "tasks_ds_id": b.ds_id("tasks"), "timezone": timezone, "notion_version": NOTION_VERSION,
           "template_version": recipe["template_version"]}
    if persist_config is not None:
        cfg.pop("env_file", None)
        persist_config(cfg)
    else:  # retained fixture compatibility; generic CLI supplies the callback
        _write_config(config_path, cfg, now)
    os.remove(progress_path)
    created["ds.projects"], created["ds.tasks"] = b.ds_id("projects"), b.ds_id("tasks")
    return {"created": created, "manual_steps": steps, "unsupported_view_settings": b.unsupported,
            "config_written": True, "next": "manual_steps"}


def create_sample(client, cfg, recipe):
    """Add the sample project after the manual settings; safe to rerun (rows are matched by name)."""
    b = _Builder(client, recipe, None, None)
    b.resuming = True
    for key in ("projects", "tasks"):
        b.items[f"db.{key}"] = {"data_source_id": cfg[f"{key}_ds_id"]}
    b.sample()
    return dict(b.counts)


# --- repair ------------------------------------------------------------------

def _live(client, cfg, recipe):
    ds_ids = {"projects": cfg["projects_ds_id"], "tasks": cfg["tasks_ds_id"]}
    sources = {k: client.request("GET", f"/v1/data_sources/{v}") for k, v in ds_ids.items()}
    views = {k: [v.get("name") for v in list_views(client, ds_id)] for k, ds_id in ds_ids.items()}
    return ds_ids, sources, views


def repair(client, cfg, recipe, *, apply=False, config_path=None, persist_config=None):
    """Report missing/conflicts/extra. With apply, add only what is missing; never change or delete."""
    ds_ids, sources, views = _live(client, cfg, recipe)
    found = template.diff(recipe, {k: v["properties"] for k, v in sources.items()}, views)
    result = dict(found, template_version=recipe["template_version"], config_version=cfg.get("template_version", 0))
    if not apply:
        return result
    b = _Builder(client, recipe, None, None)
    b.allow_rename = False
    b.items["home"] = cfg["home_page_id"]
    for key, ds_id in ds_ids.items():
        b.items[f"db.{key}"] = {"database_id": sources[key]["parent"]["database_id"], "data_source_id": ds_id}
    applied = []
    try:
        missing_props = {(m["ds"], m["name"]) for m in found["missing"] if m["kind"] == "property"}
        for ds, name in template.creation_order(recipe):
            prop = template.props_of(recipe, ds)[name]
            if (ds, name) in missing_props and prop["type"] in template.SIMPLE_TYPES:
                client.request("PATCH", f"/v1/data_sources/{ds_ids[ds]}", {"properties": {name: _simple_schema(prop)}})
                applied.append(f"{ds}.{name}")
        wanted_options = {}
        for item in found["missing"]:
            if item["kind"] == "option":
                name, value = item["name"].split("=", 1)
                wanted_options.setdefault((item["ds"], name), []).append(value)
        for (ds, name), values in wanted_options.items():
            prop = template.props_of(recipe, ds)[name]
            live = client.request("GET", f"/v1/data_sources/{ds_ids[ds]}")["properties"][name]
            options = [{k: o[k] for k in ("id", "name", "color") if k in o}  # keep every existing option by id
                       for o in (live.get(prop["type"]) or {}).get("options", [])]
            options += [{"name": o["name"], "color": o.get("color", "default")} for o in prop["options"] if o["name"] in values]
            client.request("PATCH", f"/v1/data_sources/{ds_ids[ds]}",
                           {"properties": {name: {"type": prop["type"], prop["type"]: {"options": options}}}})
            applied += [f"{ds}.{name}={v}" for v in values]
        b.schema()
        applied += [f"{ds}.{n}" for ds, n in missing_props
                    if template.props_of(recipe, ds)[n]["type"] not in template.SIMPLE_TYPES]
        for item in found["missing"]:
            if item["kind"] == "view":
                b.view(next(v for v in recipe["views"] if v["name"] == item["name"] and v["data_source"] == item["ds"]))
                applied.append(f"view.{item['name']}")
    except NotionError as e:
        result.update(applied=sorted(applied), unsupported_view_settings=b.unsupported, error=e.code)
        return result
    _, sources, views = _live(client, cfg, recipe)
    after = template.diff(recipe, {k: v["properties"] for k, v in sources.items()}, views)
    result.update(applied=sorted(applied), unsupported_view_settings=b.unsupported,
                  remaining={"missing": after["missing"], "conflicts": after["conflicts"]})
    if (config_path or persist_config is not None) and not after["missing"] and not after["conflicts"] \
            and cfg.get("template_version") != recipe["template_version"]:
        updated = dict(cfg, template_version=recipe["template_version"])
        if persist_config is not None:
            persist_config(updated)
        else:
            _write_config(config_path, updated, time.strftime("%Y%m%d-%H%M%S"))
        result["config_version"] = recipe["template_version"]
    return result
