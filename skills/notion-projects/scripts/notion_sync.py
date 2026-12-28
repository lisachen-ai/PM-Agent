#!/usr/bin/env python3
"""notion-sync CLI: the only entry point that talks to the Notion API.

Prints one line of compact JSON on stdout. Exit codes: 0 ok, 2 config/state
error, 3 Notion/auth/network/unexpected error. Credentials are read only from the
plugin's key file, by this process; no output ever holds a token, home link, key-file
path or traceback. Process environment variables and config-file paths are never used.
"""

import argparse
import json
import os
import pathlib
import sys
from datetime import date, datetime, timezone

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import plugin_config  # noqa: E402  (also puts the plugin's shared modules on sys.path)
import plugin_binding  # noqa: E402
import plugin_pm  # noqa: E402
import pm_connection  # noqa: E402
import pm_hub  # noqa: E402
import pm_secrets  # noqa: E402
import pm_settings  # noqa: E402
from notion_client import NOTION_VERSION, NotionError  # noqa: E402
from notion_props import norm_id, parse_due  # noqa: E402
import hierarchy  # noqa: E402
import ordering  # noqa: E402
import sync_ops  # noqa: E402
import ideas  # noqa: E402
import init_flow  # noqa: E402
import template  # noqa: E402
import template_export  # noqa: E402
from sync_state import (StateCorrupt, load_state, local_items, mutation_lock, new_state,  # noqa: E402
                        save_state)

TOKEN_KEY = "NOTION_TOKEN"
HOME_KEY = "NOTION_HOME_URL"
PLACEHOLDER_PATTERNS = ("YOUR_", "yourname", "example.com", "CHANGEME", "placeholder")



class CliError(Exception):
    def __init__(self, code, message="", exit_code=2):
        self.code = code
        self.message = message
        self.exit_code = exit_code
        super().__init__(code)


def make_client(cfg):
    return plugin_config.make_client(cfg)


def _read_json(path):
    try:
        if path == "-":
            return json.load(sys.stdin)
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (ValueError, OSError):
        raise CliError("bad_input", "input is not valid JSON") from None


def _bound_state(root):
    state = load_state(root)
    if state is None:
        raise CliError("not_bound", "project has no notion.json")
    return state


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _root(args, creating=False):
    """One explicit project folder per command; two different folders, or (unless creating its own
    settings folder) a folder inside another project, fail."""
    given = list(dict.fromkeys(args.project_root))
    if len({str(pathlib.Path(v).resolve()) for v in given}) > 1:
        raise CliError("root_conflict", "give one --project-root")
    root = pathlib.Path(given[0])
    found = None if creating else pm_settings.find_project_root(root)
    if found is not None and found.resolve() != root.resolve():
        raise CliError("root_conflict", "--project-root must be the project's own folder")
    return given[0]


# --- credentials (read here, never printed) -----------------------------------------

def _placeholder(value):
    return any(p.lower() in value.lower() for p in PLACEHOLDER_PATTERNS)


def _credential_state():
    """ready | missing | placeholder | unreadable; reads the key file, reports only the word."""
    try:
        token = pm_secrets.read_secret(pm_secrets.NOTION, TOKEN_KEY)
        home = pm_secrets.read_secret(pm_secrets.NOTION, HOME_KEY)
    except pm_settings.SettingsError:
        return "unreadable"
    if not token or not home:
        return "missing"
    return "placeholder" if _placeholder(token) or _placeholder(home) else "ready"


def _home_page_id():
    state = _credential_state()
    if state != "ready":
        raise CliError("connection_" + state, "run secret-file and fill in both values")
    return init_flow.parse_parent(pm_secrets.read_secret(pm_secrets.NOTION, HOME_KEY))


def _secret_file(args):
    path = pm_secrets.secret_path(pm_secrets.NOTION)
    if not path.exists():  # never overwrites an existing file
        pm_secrets.write_secret(pm_secrets.NOTION, {TOKEN_KEY: "", HOME_KEY: ""})
    if args.print:  # for the user's own terminal only
        print(path)
        return None
    if pm_connection.open_in_editor(path):
        return {"ok": True, "opened": True}
    raise CliError("cannot_open", "run secret-file --print in your own terminal and open that file")


def _check():
    home_id = _home_page_id()
    cfg = plugin_config.load_config(None, require_template=False)
    client = make_client(cfg)
    try:
        client.request("GET", f"/v1/pages/{home_id}")
    except NotionError as e:
        if e.status == 401:
            raise CliError("unauthorized", "the token was rejected", 3) from None
        if e.status in (403, 404):
            raise CliError("home_not_shared", "share the home page with the integration", 3) from None
        raise
    if not all(cfg.get(k) for k in ("projects_ds_id", "tasks_ds_id")):
        return {"ok": True, "template_ready": False}
    projects = sync_ops.list_projects(client, cfg)
    client.request("POST", f"/v1/data_sources/{cfg['tasks_ds_id']}/query", {"page_size": 1})
    result = {"ok": True, "projects": len(projects), "tasks_readable": True}
    if template.load_recipe()["template_version"] > (cfg.get("template_version") or 0):
        result["template_upgrade_available"] = True
    return result


def _status(args):
    result = {"credentials": _credential_state()}
    try:
        cfg = plugin_config.load_config(None, require_template=False)
    except pm_settings.SettingsError as e:
        return dict(result, settings_error=e.code)
    result["template_ready"] = all(cfg.get(k) for k in ("home_page_id", "projects_ds_id", "tasks_ds_id"))
    result["timezone_set"] = bool(cfg.get("timezone"))
    if args.project_root:
        root = _root(args)
        try:
            plugin_config.validate_binding(pathlib.Path(root))
            activation = "bound"
        except pm_settings.SettingsError as e:
            activation = e.code
        try:  # PM readiness means PM's own key file exists, never just that a project code is set
            pm = bool(plugin_binding._pm_established(pm_settings.find_project_root(pathlib.Path(root))))
        except pm_settings.SettingsError:
            pm = False
        result["project"] = {"activation": activation, "pm_established": pm}
    return result


_PLANNERS = {"plan": hierarchy.build_plan, "pm-seed": hierarchy.build_pm_seed, "pm-diff": hierarchy.build_pm_diff}


def _parser():
    p = argparse.ArgumentParser(prog="notion_sync.py")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, *options):
        sp = sub.add_parser(name)
        for opt in options:
            if opt == "--project-root":  # repeating it with different folders is a conflict, not a choice
                sp.add_argument(opt, required=True, action="append")
            else:
                sp.add_argument(opt, required=True)
        return sp

    status = add("status")
    status.add_argument("--project-root", action="append")
    secret = add("secret-file")
    secret.add_argument("--print", action="store_true")
    add("check")
    add("template-export", "--out")
    repair = add("init-repair")
    repair.add_argument("--apply", action="store_true")
    for name in ("init-check", "init-apply"):
        sp = add(name)
        sp.add_argument("--parent")
        if name == "init-apply":
            sp.add_argument("--timezone")
            sp.add_argument("--domains", help="comma-separated domain names; default 工作,接案,個人,生活")
    add("init-sample")
    add("projects")
    add("overview")
    idea_list = add("ideas")
    idea_list.add_argument("--query")
    idea_list.add_argument("--cursor")
    idea_find = add("idea-find")
    find_mode = idea_find.add_mutually_exclusive_group(required=True)
    find_mode.add_argument("--query")
    find_mode.add_argument("--code")
    idea_find.add_argument("--cursor")
    add("idea-candidates", "--input-file")
    add("idea-read", "--page-id")
    add("idea-save", "--input-file")
    idea_icon = add("idea-icons")
    idea_icon.add_argument("--apply", action="store_true")
    idea_icon.add_argument("--page-id", action="append", dest="page_ids")
    setup = add("idea-setup")
    setup_mode = setup.add_mutually_exclusive_group(required=True)
    setup_mode.add_argument("--check", action="store_true")
    setup_mode.add_argument("--apply", action="store_true")
    b = add("bind", "--project-root")
    b.add_argument("--code")
    b.add_argument("--create", action="store_true")
    b.add_argument("--name")
    b.add_argument("--domain")
    b.add_argument("--disable", action="store_true")
    b.add_argument("--icon")
    b.add_argument("--activate", action="store_true")
    bp = add("bind-preview", "--project-root")
    bp_pick = bp.add_mutually_exclusive_group(required=True)
    bp_pick.add_argument("--code")
    bp_pick.add_argument("--page-id")
    ba = add("bind-apply", "--project-root", "--approved-file")
    ba.add_argument("--confirm-rebind", action="store_true")
    ccp = add("code-change-preview", "--project-root", "--code")
    ccp.add_argument("--page-id", help="for a folder with no saved binding yet")
    add("code-change-apply", "--project-root", "--approved-file")
    add("code-resolve", "--project-root", "--code")
    add("pm-requests", "--input-file")
    add("pm-links", "--input-file")
    activate_parser = add("activate", "--project-root")
    activate_parser.add_argument("--code")
    activate_parser.add_argument("--domain")
    activate_parser.add_argument("--icon")
    add("icons")
    suggest = add("icon-suggest")
    suggest.add_argument("--domain", required=True)
    e = add("ensure-order-field")
    e.add_argument("--check", action="store_true")
    add("pull", "--project-root")
    items = add("items", "--project-root")
    items.add_argument("--code")
    items.add_argument("--parent")
    add("pending-inputs", "--project-root")
    add("clear-inputs", "--project-root")
    add("apply", "--project-root", "--workday", "--ops-file")
    add("unwritten", "--project-root", "--workday", "--ops-file")
    add("replay", "--project-root", "--workday")
    add("defer", "--project-root", "--input-file")
    add("parse-due", "--workday")
    add("plan", "--project-root", "--workday", "--input-file")
    add("pm-seed", "--project-root", "--workday", "--input-file")
    add("pm-diff", "--project-root", "--workday", "--input-file")
    add("order-merge", "--project-root", "--input-file")
    return p


def _export_cfg(cfg):
    return cfg


def _template_export(client, cfg, out):
    """Read-only: regenerate the recipe; keep hand-authored sample, manual steps, and version."""
    recipe = template_export.export(client, _export_cfg(cfg))
    skipped = recipe.pop("skipped_views")
    path = pathlib.Path(out)
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8"))
        for key in ("template_version", "sample", "manual_steps", "manual_view_step"):
            if key in previous:
                recipe[key] = previous[key]
    path.write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {"out": str(path), "template_version": recipe["template_version"],
            "properties": {k: len(v["properties"]) for k, v in recipe["data_sources"].items()},
            "views": len(recipe["views"]), "skipped_views": skipped}


def _init(args):
    """Runs before any template exists: the parent comes from --parent or the saved home link."""
    if args.cmd == "init-apply":  # an unknown time zone stops here, before any client or Notion call
        zone = plugin_config.confirmed_timezone(args.timezone)
        if "needs" in zone:
            raise CliError("needs_timezone", "ask the user for their time zone, then pass --timezone")
    parent = init_flow.parse_parent(args.parent) if args.parent else _home_page_id()
    client = make_client({"notion_version": NOTION_VERSION})
    if args.cmd == "init-check":
        return dict(init_flow.check_parent(client, parent, template.load_recipe(),
                                           progress_path=str(plugin_config.init_progress_path())), parent_id=parent)
    domains = ([d for d in (args.domains or "").split(",") if d]
               or pm_settings.get("notion.domains", pm_settings.global_dir()))
    return plugin_config.build_template(client, parent, timezone_answer=args.timezone, domains=domains)


def _select_in_settings(root, page_id):
    """An activated project is the one the settings name; binding an Idea leaves this unset until activation."""
    if norm_id(pm_settings.get("notion_project_id", pathlib.Path(root))) != norm_id(page_id):
        pm_settings.put_many("notion-projects", "project", {"notion_project_id": page_id}, pathlib.Path(root))


def _code_mismatch(root, state):
    """code_mismatch_pending when the saved state and the folder settings name different project codes
    (e.g. a code change stopped between its two writes): this folder's Notion sync waits until the user
    picks one code and `code-resolve` writes it; the journal goes on. Never guessed or overwritten here."""
    settings_code = pm_settings.get("project_code", pathlib.Path(root))
    state_code = state.get("project_code")
    if not isinstance(settings_code, str) or not settings_code or settings_code == state_code:
        return None
    return {"status": "code_mismatch_pending", "state_code": state_code, "settings_code": settings_code,
            "choices": [state_code, settings_code], "journal": "continue",
            "next_action": "ask_user_then_code_resolve"}


def _code_resolve(args, root):
    """Write the code the user picked: the state's code goes to the settings; the settings' code needs the
    Notion pages changed, so it goes through code-change-preview."""
    with mutation_lock(root):
        state = _bound_state(root)
        mismatch = _code_mismatch(root, state)
        chosen = (args.code or "").strip()
        if mismatch is None:
            return {"status": "no_mismatch", "project_code": state.get("project_code")}
        if chosen == mismatch["settings_code"]:
            return {"status": "needs_code_change", "code": chosen, "next_action": "code_change_preview"}
        if chosen != mismatch["state_code"]:
            raise CliError("code_not_offered", "pick one of the two codes shown")
        if plugin_binding._pm_established(pathlib.Path(root)):
            raise plugin_binding.BindingError("pm_code_established")
        if not pm_secrets.valid_project_code(chosen):
            raise plugin_binding.BindingError("unsafe_code")
        pm_settings.put_many("notion-projects", "project", {"project_code": chosen}, pathlib.Path(root))
        return {"status": "resolved", "project_code": chosen}


def _sync(args, root):
    """pull / apply / replay: one locked read, mutate, save; a frozen or unselected binding stops first."""
    state = load_state(root)
    if state is None:
        raise CliError("not_bound", "project has no notion.json")
    if not state.get("enabled", True):
        return {"status": "disabled"}
    mismatch = _code_mismatch(root, state)
    if mismatch is not None:
        return mismatch
    with mutation_lock(root):
        try:
            _, state = plugin_config.validate_binding(pathlib.Path(root))
        except pm_settings.SettingsError as e:
            if e.code == "disabled":
                return {"status": "disabled"}
            raise
        cfg = plugin_config.load_config(pathlib.Path(root))
        client = make_client(cfg)
        if args.cmd == "pull":
            result = sync_ops.pull(client, cfg, state)
            save_state(root, state)  # sub-item cache rebuilt from Notion; no Notion write
            return result
        ops = _read_json(args.ops_file) if args.cmd == "apply" else None
        try:
            if args.cmd == "apply":
                result = sync_ops.apply(client, cfg, state, ops, args.workday)
            else:
                result = sync_ops.replay(client, cfg, state, args.workday)
            state["last_synced_at"] = _now()
        finally:
            save_state(root, state)  # keep cache of writes that already reached Notion
        return result


def _local_mutation(args, root):
    with mutation_lock(root):
        state = _bound_state(root)
        if args.cmd == "defer":
            state.setdefault("pending", []).append({"deferred_end_input": _read_json(args.input_file)})
            save_state(root, state)
            return {"deferred": True}
        state["pending"] = [p for p in state.get("pending", []) if "deferred_end_input" not in p]
        save_state(root, state)
        return {"cleared": True}


def _activate(args, root):
    with mutation_lock(root):
        state = _bound_state(root)
        if not state.get("enabled", True):
            raise CliError("disabled", "project synchronization is disabled")
        cfg = plugin_config.load_config(pathlib.Path(root))
        client = make_client(cfg)
        code = (args.code or "").strip()
        if code and code != state.get("project_code"):
            # Another project (e.g. an idea started as a sub-project here): notion.json is not changed.
            found = ideas.find_projects(client, cfg, code=code)
            if found["match"] == "none":
                raise CliError("code_not_found", f"no project with code {code}")
            if found["match"] == "ambiguous":
                raise CliError("code_ambiguous", f"more than one project has code {code}")
            page_id = found["items"][0]["page_id"]
            result = ideas.activate(client, cfg, page_id, domain=args.domain, icon=args.icon)
            return dict(result, code=code, name=result.get("name") or found["items"][0]["name"], page_id=page_id)
        result = ideas.activate(client, cfg, state["project_page_id"], domain=args.domain, icon=args.icon)
        if state.get("domain") != result["domain"]:
            state["domain"] = result["domain"]
            save_state(root, state)
        _select_in_settings(root, state["project_page_id"])
        return dict(result, code=state.get("project_code"), name=result.get("name") or state.get("project_name"),
                    page_id=state["project_page_id"])


def _selected(client, cfg, code=None, page_id=None):
    matches = [p for p in sync_ops.list_projects(client, cfg)
               if (p["code"] == code if code else norm_id(p["page_id"]) == norm_id(page_id))]
    if len(matches) != 1:
        raise CliError("code_not_unique", "expected exactly one project")
    p = matches[0]
    return {"page_id": p["page_id"], "code": p["code"], "name": p["name"], "status": p["project_status"]}


def _bind_preview(args, root):
    cfg = plugin_config.load_config(pathlib.Path(root))
    client = make_client(cfg)
    return plugin_binding.preview_binding(pathlib.Path(root), _selected(client, cfg, args.code, args.page_id),
                                          own_folder=True)


def _bind_apply(args, root):
    approved = dict(_read_json(args.approved_file), confirm_rebind=bool(args.confirm_rebind))
    pm_settings.init_project(pathlib.Path(root))  # the folder owns its settings before anything is written
    with mutation_lock(root):
        cfg = plugin_config.load_config(pathlib.Path(root))
        return plugin_binding.apply_binding(pathlib.Path(root), approved, make_client(cfg), cfg)


def _code_change(args, root):
    cfg = plugin_config.load_config(pathlib.Path(root))
    client = make_client(cfg)
    if args.cmd == "code-change-preview":
        if args.page_id and load_state(root) is None:
            return plugin_binding.preview_page_code_change(client, cfg, args.page_id, args.code, root=root)
        return plugin_binding.preview_code_change(client, cfg, _bound_state(root), args.code, root=root)
    approved = _read_json(args.approved_file)
    with mutation_lock(root):  # resumes a half-done change, so it does not go through validate_binding
        if approved.get("transient"):  # no saved binding: update the page by ID, then rerun binding
            return plugin_binding.apply_page_code_change(client, cfg, root, approved)
        return plugin_binding.apply_code_change(client, cfg, root, approved)


def _bind(args, root):
    pm_settings.init_project(pathlib.Path(root))
    with mutation_lock(root):
        existing = load_state(root)
        if existing is not None and existing.get("enabled", True):
            raise CliError("already_bound", "project already has notion.json")
        if args.disable:
            save_state(root, {"enabled": False, "revision": (existing or {}).get("revision", 0)})
            pm_settings.put_many("notion-projects", "project", {"notion_project_id": ""}, pathlib.Path(root))
            return {"enabled": False}
        if not args.code:
            raise CliError("missing_code", "--code is required")
        cfg = plugin_config.load_config(pathlib.Path(root))
        client = make_client(cfg)
        if args.create:
            if not (args.name and args.domain):
                raise CliError("missing_name_or_domain", "--create needs --name and --domain")
            if args.domain not in ideas.allowed_domains(cfg):
                raise CliError("invalid_activation_domain", "active projects require a concrete domain")
            page_id, icon = sync_ops.create_project(client, cfg, args.code, args.name, args.domain, args.icon)
            name, status = args.name, "進行中"
        else:
            page_id, icon, name = sync_ops.bind_existing_named(client, cfg, args.code, args.icon,
                                                                activating=args.activate)
            status = _selected(client, cfg, page_id=page_id)["status"]
        preview = plugin_binding.preview_binding(pathlib.Path(root), {"page_id": page_id, "code": args.code,
                                                                      "name": name, "status": status})
        if preview["status"] != "ok":
            raise CliError(preview["status"], "binding refused; see bind-preview")
        if args.create:  # just created and checked unique; the listing may not show it yet
            state = new_state(args.code, page_id, name)
            state["revision"] = (existing or {}).get("revision", 0)
            save_state(root, state)
            for change in preview["changes"]:
                if change["target"] == "settings":
                    pm_settings.put_many("notion-projects", "project", change["set"], pathlib.Path(root))
        else:
            plugin_binding.apply_binding(pathlib.Path(root), preview, client, cfg)
        result = {"project_code": args.code, "project_page_id": page_id, "icon": icon}
        if args.activate:
            try:
                result.update(ideas.activate(client, cfg, page_id, domain=args.domain, icon=args.icon))
                state = load_state(root)
                state["domain"] = result["domain"]
                save_state(root, state)
                _select_in_settings(root, page_id)
            except (NotionError, ideas.IdeaError) as exc:
                result.update(status="partial", binding_saved=True, activated=False,
                              error=exc.code, next_action="review_then_activate_bound_project")
        return result


def _pm_sources(raw, normalize):
    """Validated [{"project_code", "pm"}] (design §4 多 PM 來源), or a pm_deferred result when a source's PM
    read is incomplete (normalize=True, the same check a single `pm` gets). An empty list = hub mode with no
    sheet read this round (spec §4.1): every row is routed as without PM."""
    if not isinstance(raw, list):
        raise CliError("bad_input", "pm_sources must be a list")
    out, seen = [], set()
    for s in raw:
        code = s.get("project_code") if isinstance(s, dict) else None
        if (not isinstance(code, str) or not pm_secrets.valid_project_code(code) or code in seen
                or not isinstance(s.get("pm"), dict)):
            raise CliError("bad_input", "each PM source needs its own valid project_code and a pm object")
        seen.add(code)
        pm = s["pm"]
        if normalize:
            n = plugin_pm.normalize_hierarchy(pm)
            if n["status"] != "ok":
                return {"status": "pm_deferred", "reason": "pm_incomplete",
                        "problems": [f"{code}:{x}" for x in n["problems"]]}
            pm = n["pm"]
        out.append({"project_code": code, "pm": pm})
    return out


def _switched_off(root):
    """Codes of the hub's projects that are disabled or have Notion off; the plan never re-ranks their items."""
    if not pm_hub.registry_file(root).exists():
        return []
    return [r["project_code"] for r in pm_hub.load(root) if not (r["enabled"] and r["notion_enabled"])]


def _run(args):
    cmd = args.cmd
    if cmd == "status":
        return _status(args)
    if cmd == "secret-file":
        return _secret_file(args)
    if cmd == "check":
        return _check()
    if cmd in ("init-check", "init-apply"):
        return _init(args)
    if cmd == "parse-due":
        wd = date.fromisoformat(args.workday)
        return [dict(zip(("name", "due"), parse_due(n, wd))) for n in _read_json("-")]
    if cmd in ("pm-requests", "pm-links"):  # pure: PM payloads in, items/ops out; no settings, client or PM file
        data = _read_json(args.input_file)
        if not isinstance(data, dict):
            raise CliError("bad_input", "input must be an object")
        if cmd == "pm-links":
            return {"ops": plugin_pm.link_ops(data.get("pm_new"), data.get("result"))}
        if "pm_sources" in data:
            sources = _pm_sources(data["pm_sources"], normalize=True)
            if isinstance(sources, dict):
                return sources
            return plugin_pm.subtask_requests_multi(data.get("pm_new"), {s["project_code"]: s["pm"] for s in sources})
        pm = plugin_pm.normalize_hierarchy(data.get("pm"))
        if pm["status"] != "ok":
            return {"status": "pm_deferred", "reason": "pm_incomplete", "problems": pm["problems"]}
        return plugin_pm.subtask_requests(data.get("pm_new"), pm["pm"])

    if getattr(args, "project_root", None):
        root = _root(args, creating=cmd in ("bind", "bind-preview", "bind-apply"))
        if cmd == "items":  # read-only, local cache only: needs no config, credential or Notion client
            return local_items(load_state(root), args.code, args.parent)
        if cmd == "pending-inputs":
            state = _bound_state(root)
            return [p["deferred_end_input"] for p in state.get("pending", []) if "deferred_end_input" in p]
        if cmd in _PLANNERS:  # read-only: builds ops from the cache, needs no Notion client
            state = _bound_state(root)
            if not state.get("enabled", True):
                return {"status": "disabled"}
            mismatch = _code_mismatch(root, state)
            if mismatch is not None:
                return mismatch
            inp = _read_json(args.input_file)
            if isinstance(inp, dict) and "pm_sources" in inp:  # several PM sources: one merged plan
                sources = _pm_sources(inp["pm_sources"], normalize=cmd == "plan")
                if isinstance(sources, dict):
                    return sources
                if cmd != "plan":
                    return hierarchy.build_pm_sources(cmd, state, sources, args.workday)
                inp = dict(inp, pm_sources=sources)
            if isinstance(inp, dict) and inp.get("pm") is not None:
                pm = plugin_pm.normalize_hierarchy(inp["pm"])
                if pm["status"] != "ok":  # PM-dependent writes wait; Idea/overview commands are not affected
                    return {"status": "pm_deferred", "reason": "pm_incomplete", "problems": pm["problems"]}
                inp = dict(inp, pm=pm["pm"])
            if cmd == "plan" and isinstance(inp, dict):
                inp = dict(inp, skip_codes=_switched_off(root))
            return _PLANNERS[cmd](state, inp, args.workday)
        if cmd == "unwritten":  # read-only, local cache only
            return {"ops": sync_ops.unwritten(_bound_state(root), _read_json(args.ops_file), args.workday)}
        if cmd == "code-resolve":
            return _code_resolve(args, root)
        if cmd == "order-merge":  # read-only: start sync's confirmed numbering answers -> one op per item
            state = _bound_state(root)
            if not state.get("enabled", True):
                return {"status": "disabled"}
            data = _read_json(args.input_file)
            try:
                return ordering.merge_order_ops(state, data.get("init_ops"), data.get("renumber"), data.get("baseline"))
            except ordering.BaselineMissing as e:
                raise CliError("baseline_missing", "no baseline number for: " + ", ".join(e.names)) from None
        if cmd in ("defer", "clear-inputs"):
            return _local_mutation(args, root)
        if cmd == "bind":
            return _bind(args, root)
        if cmd == "bind-preview":
            return _bind_preview(args, root)
        if cmd == "bind-apply":
            return _bind_apply(args, root)
        if cmd in ("code-change-preview", "code-change-apply"):
            return _code_change(args, root)
        if cmd == "activate":
            return _activate(args, root)
        return _sync(args, root)  # pull, apply, replay

    # Global commands: no project folder; settings and the Notion template are the user's, not a project's.
    cfg = plugin_config.load_config(None)
    client = make_client(cfg)
    if cmd == "ideas":
        return ideas.list_ideas(client, cfg, query=args.query, cursor=args.cursor)
    if cmd == "idea-find":
        return ideas.find_projects(client, cfg, query=args.query, code=args.code, cursor=args.cursor)
    if cmd == "idea-candidates":
        return ideas.candidate_details(client, cfg, _read_json(args.input_file))
    if cmd == "idea-read":
        return ideas.read_idea(client, cfg, args.page_id)
    if cmd == "idea-save":
        return ideas.save_idea(client, cfg, _read_json(args.input_file))
    if cmd == "idea-icons":
        if args.apply and not args.page_ids:
            raise CliError("missing_page_id", "--apply needs at least one --page-id")
        if args.page_ids and not args.apply:
            raise CliError("missing_apply", "--page-id is only used with --apply")
        return ideas.idea_icons(client, cfg, page_ids=args.page_ids if args.apply else None)
    if cmd == "idea-setup":
        return ideas.setup(client, cfg, apply=args.apply)
    if cmd == "init-sample":
        return init_flow.create_sample(client, cfg, template.load_recipe())
    if cmd == "init-repair":
        return plugin_config.repair_template(client, cfg, apply=args.apply)
    if cmd == "template-export":
        return _template_export(client, cfg, args.out)
    if cmd == "projects":
        return sync_ops.list_projects(client, cfg)
    if cmd == "overview":
        return sync_ops.overview(client, cfg)
    if cmd == "icons":
        return sync_ops.missing_icons(client, cfg)
    if cmd == "icon-suggest":
        if args.domain not in ideas.allowed_domains(cfg):
            raise CliError("invalid_domain", "domain is not one of the configured domains")
        return {"domain": args.domain, "suggested": sync_ops.suggest_icon(client, cfg, args.domain)}
    if cmd == "ensure-order-field":
        return sync_ops.ensure_order_field(client, cfg, check=args.check)
    raise CliError("unknown_command", cmd)


def main(argv, environ, stdout, stderr):
    """`environ` is accepted for the old call shape and ignored: no process variable selects a credential."""
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        result, code = _run(args), 0
    except pm_settings.SettingsError as e:
        result, code = {"error": e.code, "message": str(e)}, 2
    except ValueError as e:
        result, code = {"error": "config", "message": type(e).__name__}, 2
    except StateCorrupt as e:
        if str(e) in ("mutation_locked", "stale_state"):
            result = {"error": str(e), "message": "another command is running or the state changed; retry"}
        else:
            result = {"error": "state_corrupt", "message": "notion.json is not valid JSON; fix or delete it"}
        code = 2
    except CliError as e:
        result, code = {"error": e.code, "message": e.message}, e.exit_code
    except (sync_ops.BindError, ideas.IdeaError, plugin_binding.BindingError) as e:
        result, code = {"error": e.code, "message": ""}, 2
    except (template.TemplateError, template_export.ExportError, init_flow.InitError) as e:
        result, code = {"error": e.code, "message": str(e)}, 2
    except NotionError as e:
        result, code = {"error": e.code, "message": str(e)}, 3
    except Exception as e:  # never let a traceback (which may carry headers) reach the terminal
        result, code = {"error": "unexpected", "message": type(e).__name__}, 3
    if result is not None:
        stdout.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ, sys.stdout, sys.stderr))
