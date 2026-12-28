"""Page-ID-safe binding and the one allowed change to existing Notion data: a project code.

Binding writes local state first and shared settings last; it never writes to Notion.
A code change is two steps: preview (reads only) then apply (updates by page ID, only the code).
Callers hold the command lock (sync_state.mutation_lock) around apply.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'shared'))
import pm_secrets
import pm_settings
from ideas import IDEA_STATUS, IdeaError, _project
from notion_client import NotionError
from notion_props import norm_id, project_props, read_project
from sync_state import load_state, new_state, save_state
import sync_ops

_OWNER = 'notion-projects'


class BindingError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _same_page(a, b):
    return norm_id(a) == norm_id(b)


def preview_binding(start, selected: dict, own_folder: bool = False) -> dict:
    """What binding `selected` ({page_id, code, name, status}) would change; reads local files only."""
    start = Path(start)
    root = pm_settings.find_project_root(start)
    outer = None
    if own_folder and root is not None and root.resolve() != start.resolve():
        # Binding creates this folder's own settings and journal; the outer project is only reported.
        outer = {'project_root': str(root), 'project_code': pm_settings.get('project_code', root),
                 'notion_project_id': pm_settings.get('notion_project_id', root)}
        root = None
    local = pm_settings.get('project_code', start) if root else None
    state = load_state(root) if root else None
    notion_code = selected.get('code')
    page_id = selected['page_id']
    out = {'selected': dict(selected), 'status': 'ok', 'local_code': local, 'target_code': None,
           'target_page_id': page_id, 'changes': [], 'requires_rebind': False,
           'outer_binding': outer, 'separate_journal': outer is not None,
           'source': {'state_revision': state.get('revision', 0) if state else None,
                      'settings_code': local,
                      'settings_project_id': pm_settings.get('notion_project_id', start) if root else None}}
    code = local if local else notion_code
    if not pm_secrets.valid_project_code(code):
        # Never auto-normalize: the user picks a new code.
        return dict(out, status='unsafe_code', choices=['choose_new_code'])
    if local and notion_code != local:
        return dict(out, status='code_mismatch', choices=['change_notion_code', 'cancel'])
    out['target_code'] = code
    matches = bool(state) and _same_page(state.get('project_page_id'), page_id) and state.get('project_code') == code
    if not matches:
        out['requires_rebind'] = bool(state) and state.get('enabled', True)
        out['changes'].append({'target': 'state', 'set': {'project_code': code, 'project_page_id': page_id}})
    values = {}
    if not local:
        values['project_code'] = code
    activated = selected.get('status') != IDEA_STATUS  # an Idea is bind-only until it is activated
    if activated and not _same_page(out['source']['settings_project_id'], page_id):
        values['notion_project_id'] = page_id
    if values:
        out['changes'].append({'target': 'settings', 'set': values})
    return out


def _verify_unique_page(client, cfg, code, page_id):
    found = [p for p in sync_ops.list_projects(client, cfg) if p['code'] == code]
    if len(found) != 1:
        raise BindingError('code_not_unique')
    if not _same_page(found[0]['page_id'], page_id):
        raise BindingError('page_changed')


def apply_binding(start, approved: dict, client, cfg: dict) -> dict:
    """Commit exactly the previewed transition; refuses anything stale, unconfirmed or ambiguous."""
    fresh = preview_binding(start, approved.get('selected') or {'page_id': None})
    # The outer-project notice is display-only: once this folder has its own settings it is gone.
    skip = ('confirm_rebind', 'outer_binding', 'separate_journal')
    if {k: v for k, v in approved.items() if k not in skip} != {k: v for k, v in fresh.items() if k not in skip}:
        raise BindingError('approval_stale')
    if fresh['status'] != 'ok':
        raise BindingError(fresh['status'])
    if fresh['requires_rebind'] and not approved.get('confirm_rebind'):
        raise BindingError('rebind_not_confirmed')
    code, page_id = fresh['target_code'], fresh['target_page_id']
    _verify_unique_page(client, cfg, code, page_id)
    root = pm_settings.find_project_root(Path(start)) or pm_settings.init_project(Path(start)).parent
    for change in fresh['changes']:
        if change['target'] == 'state':
            existing = load_state(root)
            state = new_state(code, page_id, fresh['selected'].get('name') or None)
            if existing:
                state['revision'] = existing.get('revision', 0)
                archived = list(existing.get('archived_pending') or [])
                if existing.get('pending'):  # kept locally; never replayed into the new target
                    archived.append({'project_page_id': existing.get('project_page_id'),
                                     'project_code': existing.get('project_code'),
                                     'pending': existing['pending']})
                if archived:
                    state['archived_pending'] = archived
            save_state(root, state)
    for change in fresh['changes']:
        if change['target'] == 'settings':
            pm_settings.put_many(_OWNER, 'project', change['set'], root)
    return {'status': 'bound', 'project_code': code, 'project_page_id': page_id,
            'activated': fresh['selected'].get('status') != IDEA_STATUS}


def _entries(state, old, new):
    yield 'selected', None, state['project_page_id'], old, new
    for epic_id, epic in sorted((state.get('pm_epics') or {}).items()):
        if epic.get('project_page_id') and '/' not in epic_id:  # another PM source's Epic: code not from ours
            yield 'epic', epic_id, epic['project_page_id'], f'{old}-{epic_id}', f'{new}-{epic_id}'


def _pm_established(root):
    """True when settings hold a project code and its PM credential file exists (existence only)."""
    code = pm_settings.get('project_code', root) if root else None
    return pm_secrets.valid_project_code(code) and pm_secrets.project_secret_path(code).exists()


def preview_code_change(client, cfg: dict, state: dict, target_code: str, root=None) -> dict:
    """Pages and local records a code change would touch; makes no write."""
    if not pm_secrets.valid_project_code(target_code):
        raise BindingError('unsafe_code')
    established = _pm_established(root)
    if established and target_code != pm_settings.get('project_code', root):
        raise BindingError('pm_code_established')  # the Notion code may only move TO the PM code
    pending = state.get('code_change')
    if pending and pending['new'] != target_code:
        raise BindingError('code_change_in_progress')
    old = pending['old'] if pending else state['project_code']
    if old == target_code:
        raise BindingError('no_change')
    done = set(pending['done']) if pending else set()
    pages, skipped = [], []
    for role, epic_id, page_id, old_code, new_code in _entries(state, old, target_code):
        try:
            live = read_project(_project(client, cfg, page_id))['code']
        except (NotionError, IdeaError):
            if role == 'selected':
                raise
            live = None
        if live == old_code:
            pages.append({'page_id': page_id, 'old_code': old_code, 'new_code': new_code,
                          'role': role, 'epic_id': epic_id})
        elif live == new_code and page_id in done:
            continue
        elif role == 'selected':
            raise BindingError('page_changed')
        else:
            skipped.append({'page_id': page_id, 'epic_id': epic_id, 'reason': 'code_not_derived'})
    listing = sync_ops.list_projects(client, cfg)
    for page in pages:  # case-folded, like code resolution elsewhere; the page itself never clashes
        if any(p['code'].casefold() == page['new_code'].casefold()
               and not _same_page(p['page_id'], page['page_id']) for p in listing):
            raise BindingError('code_exists')
    return {'kind': 'code_change', 'old_code': old, 'new_code': target_code,
            'selected_page_id': state['project_page_id'], 'state_revision': state.get('revision', 0),
            'pages': pages, 'skipped': skipped,
            'local': [{'where': 'state.project_code', 'from': old, 'to': target_code}]
            + ([] if established else [{'where': 'settings.project_code', 'from': old, 'to': target_code}])}


def preview_page_code_change(client, cfg: dict, page_id, target_code: str, root=None) -> dict:
    """Code change for a page that is not bound yet (a PM-first folder picking a Notion project); no write."""
    code = read_project(_project(client, cfg, page_id))['code']
    state = {'project_code': code, 'project_page_id': page_id, 'revision': 0}
    return dict(preview_code_change(client, cfg, state, target_code, root=root), transient=True)


def apply_page_code_change(client, cfg: dict, root, approved: dict) -> dict:
    """Update the approved page's code by ID only; no state is saved. The caller then reruns binding."""
    fresh = preview_page_code_change(client, cfg, approved.get('selected_page_id'), approved.get('new_code') or '',
                                     root=root)
    if fresh != approved:
        raise BindingError('approval_stale')
    changed = []
    for page in fresh['pages']:
        client.update_page(page['page_id'], properties=project_props(code=page['new_code']))
        if read_project(client.get_page(page['page_id']))['code'] != page['new_code']:
            raise BindingError('update_not_verified')
        changed.append(page['page_id'])
    return {'status': 'changed', 'project_code': fresh['new_code'], 'changed': changed,
            'next_action': 'rerun_bind_preview_then_bind_apply'}


def apply_code_change(client, cfg: dict, root, approved: dict) -> dict:
    """Update the approved pages by page ID (code property only), then local state, then settings."""
    state = load_state(root)
    if state is None:
        raise BindingError('not_bound')
    fresh = preview_code_change(client, cfg, state, approved.get('new_code') or '', root=root)
    if fresh != approved:
        raise BindingError('approval_stale')
    new = fresh['new_code']
    progress = state.setdefault('code_change', {'old': fresh['old_code'], 'new': new, 'done': []})
    save_state(root, state)  # freezes normal sync before the first Notion write
    changed = []
    for page in fresh['pages']:
        client.update_page(page['page_id'], properties=project_props(code=page['new_code']))
        if read_project(client.get_page(page['page_id']))['code'] != page['new_code']:
            raise BindingError('update_not_verified')
        progress['done'].append(page['page_id'])
        changed.append(page['page_id'])
        save_state(root, state)
    state['project_code'] = new
    del state['code_change']
    save_state(root, state)
    if not _pm_established(root):  # never change an established PM code or its key-file lookup
        pm_settings.put_many(_OWNER, 'project', {'project_code': new}, root)
    return {'status': 'changed', 'project_code': new, 'changed': changed, 'skipped': fresh['skipped']}
