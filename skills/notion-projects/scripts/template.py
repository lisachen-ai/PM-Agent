"""Template recipe: load, validate, and order the 個人指揮中心 schema."""
import copy
import json
import pathlib
import re

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
DEFAULT_RECIPE = SCRIPT_DIR / "template.json"

# Types Notion accepts in the initial schema of a new database (no dependencies).
SIMPLE_TYPES = {"title", "rich_text", "select", "multi_select", "date", "number", "checkbox",
                "url", "last_edited_time", "created_time"}
DERIVED_TYPES = {"relation", "relation_reverse", "rollup", "formula"}
_PROP_REF = re.compile(r'(\.?)prop\("([^"]+)"\)')


class TemplateError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def load_recipe(path=DEFAULT_RECIPE):
    recipe = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    validate(recipe)
    return recipe


def with_domains(recipe, domains):
    """Return an isolated configured recipe; leave the packaged template untouched."""
    from ideas import allowed_domains, UNCLASSIFIED
    selected = allowed_domains({"domains": domains})
    result = copy.deepcopy(recipe)
    prop = props_of(result, "projects")["領域"]
    existing = {v["name"]: v for v in prop["options"]}
    prop["options"] = [copy.deepcopy(existing.get(v, {"name": v, "color": "default"}))
                       for v in (*selected, UNCLASSIFIED)]
    sample = result.get("sample")
    if sample and sample["project"]["domain"] not in selected:  # defaults absent: keep the sample usable
        sample["project"]["domain"] = selected[0]
    return result


def props_of(recipe, ds):
    return {p["name"]: p for p in recipe["data_sources"][ds]["properties"]}


def forward_of(recipe, ds, name):
    """For a relation_reverse property, return (owner_ds, owner_name)."""
    rev = props_of(recipe, ds)[name]
    for owner_ds in recipe["data_sources"]:
        owner = props_of(recipe, owner_ds).get(rev["of"])
        if owner and owner["type"] == "relation" and owner["target"] == ds and owner.get("dual") == name:
            return owner_ds, owner["name"]
    raise TemplateError("unknown_relation", f"{ds}.{name}")


def relation_target(recipe, ds, name):
    """Data source key a relation property (forward or reverse) points at."""
    prop = props_of(recipe, ds).get(name)
    if not prop or prop["type"] not in ("relation", "relation_reverse"):
        raise TemplateError("unknown_relation", f"{ds}.{name}")
    if prop["type"] == "relation":
        return prop["target"]
    return forward_of(recipe, ds, name)[0]


def _deps(recipe, ds, prop):
    kind = prop["type"]
    if kind in SIMPLE_TYPES:
        return []
    if kind == "relation":
        if prop.get("target") not in recipe["data_sources"]:
            raise TemplateError("unknown_data_source", f"{ds}.{prop['name']}")
        return []
    if kind == "relation_reverse":
        return [forward_of(recipe, ds, prop["name"])]
    if kind == "rollup":
        target_ds = relation_target(recipe, ds, prop["relation"])
        if prop["target_property"] not in props_of(recipe, target_ds):
            raise TemplateError("unknown_property", f"{target_ds}.{prop['target_property']}")
        return [(ds, prop["relation"]), (target_ds, prop["target_property"])]
    if kind == "formula":
        own = props_of(recipe, ds)
        deps, chained = [], []
        for dot, name in _PROP_REF.findall(prop["expression"]):
            (chained if dot else deps).append(name)
        for name in deps:
            if name not in own:
                raise TemplateError("unknown_property", f"{ds}.{name}")
        targets = {relation_target(recipe, ds, n) for n in deps
                   if own[n]["type"] in ("relation", "relation_reverse")}
        out = [(ds, n) for n in deps]
        for name in chained:
            hit = [t for t in sorted(targets) if name in props_of(recipe, t)]
            if not hit:
                raise TemplateError("unknown_property", f"chained {name}")
            out.append((hit[0], name))
        return out
    raise TemplateError("unknown_type", f"{ds}.{prop['name']}: {kind}")


def validate(recipe):
    for key in ("template_version", "data_sources"):
        if key not in recipe:
            raise TemplateError("missing_key", key)
    for ds, spec in recipe["data_sources"].items():
        names = [p["name"] for p in spec["properties"]]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise TemplateError("duplicate_property", f"{ds}: {sorted(dupes)}")
        if sum(p["type"] == "title" for p in spec["properties"]) != 1:
            raise TemplateError("title_count", ds)
    creation_order(recipe)


def creation_order(recipe):
    """All (ds, name) pairs: simple ones first, then derived ones in dependency order."""
    nodes, index = [], {}
    for ds, spec in recipe["data_sources"].items():
        for p in spec["properties"]:
            index[(ds, p["name"])] = len(nodes)
            nodes.append((ds, p))
    deps = {}
    for ds, p in nodes:
        found = _deps(recipe, ds, p)
        for d in found:
            if d not in index:
                raise TemplateError("unknown_property", f"{d[0]}.{d[1]}")
        deps[(ds, p["name"])] = set(found) - {(ds, p["name"])}
    simple = [(ds, p["name"]) for ds, p in nodes if p["type"] in SIMPLE_TYPES]
    done, order = set(simple), list(simple)
    pending = [(ds, p["name"]) for ds, p in nodes if p["type"] not in SIMPLE_TYPES]
    while pending:
        ready = next((k for k in pending if deps[k] <= done), None)
        if ready is None:
            raise TemplateError("dependency_cycle", str(pending))
        pending.remove(ready)
        done.add(ready)
        order.append(ready)
    return order


_LIVE_TYPE = {"relation_reverse": "relation"}


def _prop_conflict(prop, live):
    expected = _LIVE_TYPE.get(prop["type"], prop["type"])
    if live.get("type") != expected:
        return f"type {live.get('type')}, expected {expected}"
    if prop["type"] == "formula" and (live.get("formula") or {}).get("expression") != prop["expression"]:
        return "formula changed"
    if prop["type"] == "rollup":
        r = live.get("rollup") or {}
        if (r.get("relation_property_name"), r.get("rollup_property_name"), r.get("function")) != \
                (prop["relation"], prop["target_property"], prop["function"]):
            return "rollup changed"
    return None


def _renamed_reverse(recipe, ds, prop, live):
    """Name of a live relation that is this reverse relation under a user-chosen name, if any."""
    if prop["type"] != "relation_reverse":
        return None
    known = set(props_of(recipe, ds))
    for actual, p in live.items():
        synced = ((p.get("relation") or {}).get("dual_property") or {}).get("synced_property_name")
        if p.get("type") == "relation" and actual not in known and synced == prop["of"]:
            return actual
    return None


def diff(recipe, live_props, live_view_names):
    """Compare a live workspace with the recipe.

    live_props: {ds_key: properties dict from GET data source}
    live_view_names: {ds_key: [view names]}
    Returns {"missing", "conflicts", "extra"}; items are {"kind", "ds", "name", "detail"}.
    """
    missing, conflicts, extra = [], [], []
    for ds, spec in recipe["data_sources"].items():
        live = live_props[ds]
        for prop in spec["properties"]:
            name = prop["name"]
            if name not in live:
                renamed = _renamed_reverse(recipe, ds, prop, live)
                if renamed:
                    conflicts.append({"kind": "property", "ds": ds, "name": name, "detail": f"renamed to {renamed}"})
                else:
                    missing.append({"kind": "property", "ds": ds, "name": name, "detail": prop["type"]})
                continue
            problem = _prop_conflict(prop, live[name])
            if problem:
                conflicts.append({"kind": "property", "ds": ds, "name": name, "detail": problem})
                continue
            if prop["type"] in ("select", "multi_select"):
                have = {o.get("name") for o in (live[name].get(prop["type"]) or {}).get("options", [])}
                for option in prop["options"]:
                    if option["name"] not in have:
                        missing.append({"kind": "option", "ds": ds, "name": f"{name}={option['name']}",
                                        "detail": name})
        known = {p["name"] for p in spec["properties"]}
        renamed = {c["detail"][len("renamed to "):] for c in conflicts
                   if c["ds"] == ds and c["detail"].startswith("renamed to ")}
        extra += [{"kind": "property", "ds": ds, "name": n, "detail": live[n].get("type")}
                  for n in live if n not in known and n not in renamed]
        wanted = [v for v in recipe["views"] if v["data_source"] == ds]
        names = live_view_names.get(ds, [])
        missing += [{"kind": "view", "ds": ds, "name": v["name"], "detail": v["placement"]}
                    for v in wanted if v["name"] not in names]
        extra += [{"kind": "view", "ds": ds, "name": n, "detail": ""}
                  for n in names if n not in {v["name"] for v in wanted}]
    return {"missing": missing, "conflicts": conflicts, "extra": extra}
