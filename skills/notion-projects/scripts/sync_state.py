"""Portable project state with atomic replacement and optimistic revisions."""

import json
import os
import pathlib
import tempfile
from contextlib import contextmanager


class StateCorrupt(Exception):
    pass


def state_path(project_root):
    return pathlib.Path(project_root) / ".pm-agent" / "notion" / "state.json"


def new_state(project_code, project_page_id, project_name=None):
    return {
        "enabled": True,
        "revision": 0,
        "project_code": project_code,
        "project_page_id": project_page_id,
        "project_name": project_name,
        "last_synced_at": None,
        "tasks": [],
        "pending": [],
        "unresolved": [],
        "ignored_pages": [],
        "project_log_date": None,
    }


def load_state(project_root):
    path = state_path(project_root)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise StateCorrupt("state_corrupt") from None
    if not isinstance(data, dict):
        raise StateCorrupt("state_corrupt")
    return data


@contextmanager
def _exclusive(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise StateCorrupt("mutation_locked") from None
    try:
        os.close(fd)
        yield
    finally:
        path.unlink()


@contextmanager
def mutation_lock(root):
    """Hold across one command, never across a human confirmation wait."""
    with _exclusive(state_path(root).parent / "mutation.lock"):
        yield


def save_state(project_root, state):
    path = state_path(project_root)
    with _exclusive(path.parent / "state.lock"):
        previous = load_state(project_root)
        revision = previous.get("revision", 0) if previous else 0
        if state.get("revision", 0) != revision:
            raise StateCorrupt("stale_state")
        updated = dict(state, revision=revision + 1)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(updated, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        state["revision"] = updated["revision"]


def find_task(state, name):
    wanted = name.strip().casefold()
    for task in state.get("tasks", []):
        names = [task.get("key", "")] + list(task.get("aliases", []))
        if any(n.strip().casefold() == wanted for n in names):
            return task
    return None


def find_in_project(state, name, project, src=None):
    """Parent or task with this name (key, display name, or alias) inside one project only. `src`: a PM source's
    own items; without it another source's items never match (they are cached under the binding's project)."""
    wanted = name.strip().casefold()
    src = src or state.get("project_code")
    for t in state.get("tasks", []):
        if t.get("project") != project or pm_src(t, state) != src:
            continue
        names = [t.get("key", ""), t.get("name", "")] + list(t.get("aliases", []))
        if any((n or "").strip().casefold() == wanted for n in names):
            return t
    return None


def find_sub(task, name):
    """Cached sub-item of one task by name; a current name wins over another item's earlier name (alias)."""
    wanted = (name or "").strip().casefold()
    entries = task.get("subitems") or []
    for names in (lambda e: [e["name"]], lambda e: e.get("aliases") or []):
        for e in entries:
            if any((n or "").strip().casefold() == wanted for n in names(e)):
                return e
    return None


def unique_key(state, name, owner, also_taken=()):
    """Cache key for a new top-level item: its name, or `name（owner）` when another project already uses it."""
    taken = {k.strip().casefold() for k in [t["key"] for t in state.get("tasks", [])] + list(also_taken)}
    return name if name.strip().casefold() not in taken else f"{name}（{owner or '綁定專案'}）"


# --- PM sources (design §4 多 PM 來源): identity is (source project code, PM ID) ---
# A missing `pm_source` means the binding's own code, so old single-source state reads unchanged.

def pm_src(item, state):
    """Source project code of a PM-linked op, cache entry, or PM row."""
    return (item or {}).get("pm_source") or state.get("project_code")


def tag_src(item, state, src):
    """Mark `item` with its source only when that is not the binding itself (single-source output unchanged)."""
    if src and src != state.get("project_code"):
        item["pm_source"] = src
    return item


def is_foreign(task, state):
    """A cached task of another PM source: kept under the binding's project, but not one of its own items."""
    return pm_src(task, state) != state.get("project_code")


def epic_key(state, src, epic_id):
    """`pm_epics` key: the bare Epic ID for the binding's own source, `{source}/{Epic ID}` for another one."""
    return epic_id if not src or src == state.get("project_code") else f"{src}/{epic_id}"


def pm_seeded(state, src):
    if not src or src == state.get("project_code"):
        return bool(state.get("pm_seeded_at"))
    return src in (state.get("pm_sources_seeded") or {})


def project_page_ids(state):
    """The bound project plus every Epic project and sub-project."""
    ids = [state["project_page_id"]]
    ids += [e["project_page_id"] for e in (state.get("pm_epics") or {}).values() if e.get("project_page_id")]
    ids += [e["project_page_id"] for e in (state.get("sub_projects") or {}).values() if e.get("project_page_id")]
    return ids


def resolve_project(state, name, code=None):
    """(sub-project key or None for the bound project, page id); None when unknown.

    A real code wins and name is then ignored; "", "—", "-" or None mean no code.
    """
    c = (code or "").strip().casefold()
    if c not in ("", "—", "-"):
        if c == (state.get("project_code") or "").strip().casefold():
            return None, state["project_page_id"]
        for key, e in (state.get("sub_projects") or {}).items():
            if c == (e.get("code") or "").strip().casefold():
                return key, e["project_page_id"]
        return None
    wanted = (name or "").strip().casefold()
    if wanted in ("", "—", "-"):
        return None, state["project_page_id"]
    if wanted in {a.strip().casefold() for a in [state.get("project_name") or ""] + list(state.get("project_aliases") or [])} - {""}:
        return None, state["project_page_id"]
    for key, e in (state.get("sub_projects") or {}).items():
        if wanted in {n.strip().casefold() for n in [key] + list(e.get("aliases") or [])}:
            return key, e["project_page_id"]
    return None


def _display(task):
    return task.get("name") or task["key"]


def _max_order(entries):
    return max([e["order"] for e in entries if isinstance(e.get("order"), int)], default=0)


def pm_items(state, src):
    """{PM Task ID: parent view} of one PM source's cached tasks, done items included; never calls Notion."""
    return {t["pm_task_id"]: _parent_view(t, with_done=True) for t in state.get("tasks", [])
            if t.get("pm_task_id") and pm_src(t, state) == src}


def local_items(state, code=None, parent=None, with_done=False):
    """Read-only view of one project's cached items for journal alignment; never calls Notion.

    Without a code: the folder's Notion projects ({name, code}, bound project first). With a code: names are
    listed for open (not done) items only, unless `with_done`; max orders count every cached item, done ones
    included, so a new journal row can take max + 1 without colliding with any Notion number.
    """
    if code is None:
        if state is None or not state.get("enabled", True):
            return {"bound": False, "projects": []}
        projects = [{"name": state.get("project_name"), "code": state.get("project_code")}]
        projects += [{"name": e.get("name") or k, "code": e.get("code")}
                     for k, e in (state.get("sub_projects") or {}).items() if e.get("code")]
        return {"bound": True, "projects": projects}
    usable = state is not None and state.get("enabled", True) and (code or "").strip()
    found = resolve_project(state, None, code) if usable else None
    if found is None:
        return {"bound": False, "code": code}
    project = found[0]
    name = state.get("project_name") if project is None else (state["sub_projects"][project].get("name") or project)
    tasks = [t for t in state.get("tasks", []) if t.get("project") == project]
    # Another source's PM Tasks are numbered by their own sheet; its other items share this page's numbering.
    numbered = [t for t in tasks if not (is_foreign(t, state) and t.get("pm_task_id"))]
    tasks = [t for t in tasks if not is_foreign(t, state)]
    out = {"bound": True, "project": name, "code": code, "max_order": _max_order(numbered)}
    if parent is None:
        out["parents"] = [_parent_view(t, with_done) for t in tasks if with_done or t.get("status") != "done"]
        return out
    wanted = parent.strip().casefold()
    task = next((t for t in tasks
                 if wanted in {n.strip().casefold() for n in [_display(t), t["key"]] + list(t.get("aliases") or [])}),
                None)
    if task is None:
        out["parent"] = {"name": parent, "found": False, "order": None, "max_sub_order": 0, "subitems": []}
        return out
    out["parent"] = dict(_parent_view(task), found=True)
    return out


def _parent_view(task, with_done=False):
    subs = []
    for e in task.get("subitems") or []:
        if e.get("status") == "done" and not with_done:
            continue
        item = {"name": e["name"], "order": e.get("order"), "status": e.get("status"), "due": e.get("due")}
        if e.get("priority"):
            item["priority"] = e["priority"]
        if e.get("aliases"):
            item["aliases"] = list(e["aliases"])
        subs.append(item)
    view = {"name": _display(task), "order": task.get("order"), "status": task.get("status"), "due": task.get("due")}
    for k in ("priority", "aliases"):
        if task.get(k):
            view[k] = task[k] if k == "priority" else list(task[k])
    return dict(view, max_sub_order=_max_order(task.get("subitems") or []), subitems=subs)
