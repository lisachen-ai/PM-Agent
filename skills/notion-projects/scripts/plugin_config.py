"""Plugin settings adapter. Secret values never enter settings or CLI output."""
from pathlib import Path
import sys
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'shared'))
import pm_settings
import pm_secrets
from notion_client import NotionClient, NOTION_VERSION
from notion_props import norm_id
from sync_state import load_state

DEFAULT_DOMAINS = ['工作', '接案', '個人', '生活']


def load_config(start: Optional[Path], *, require_template: bool = True) -> dict:
    context = Path(start) if start is not None else pm_settings.global_dir()
    cfg = {'notion_version': NOTION_VERSION}
    for name in ('home_page_id', 'projects_ds_id', 'tasks_ds_id', 'template_version'):
        cfg[name] = pm_settings.get('notion.' + name, context)
    cfg['timezone'] = pm_settings.get('timezone', context)
    domains = pm_settings.get('notion.domains', context)
    if domains is not None and not isinstance(domains, list):
        raise pm_settings.SettingsError('bad_value')
    cfg['domains'] = list(DEFAULT_DOMAINS if domains is None else domains)
    if (not cfg['domains'] or any(not isinstance(d, str) or not d.strip() or d != d.strip()
                                  or d == '未分類' for d in cfg['domains'])
            or len(set(cfg['domains'])) != len(cfg['domains'])):
        raise pm_settings.SettingsError('bad_value')
    if require_template and not all(cfg[k] for k in ('home_page_id', 'projects_ds_id', 'tasks_ds_id')):
        raise pm_settings.SettingsError('template_missing')
    return cfg


NEEDS_TIMEZONE = 'needs_timezone_confirmation'
_TEMPLATE_KEYS = ('home_page_id', 'projects_ds_id', 'tasks_ds_id', 'template_version')


def init_progress_path() -> Path:
    """Unfinished-init progress lives with the global settings, never under the skill."""
    return pm_settings.global_dir() / 'notion' / 'init-progress.json'


def save_template_config(cfg: dict) -> None:
    """Persist template IDs, version, timezone and non-default domains in one atomic settings write."""
    values = {'notion.' + k: cfg[k] for k in _TEMPLATE_KEYS if cfg.get(k) is not None}
    if cfg.get('timezone'):
        values['timezone'] = cfg['timezone']
    if cfg.get('domains') is not None and list(cfg['domains']) != DEFAULT_DOMAINS:
        values['notion.domains'] = list(cfg['domains'])
    pm_settings.put_many('notion-projects', 'global', values, pm_settings.global_dir())


def confirmed_timezone(answer: Optional[str] = None) -> dict:
    """The configured zone, else a validated setup answer; never guessed (e.g. from an offset)."""
    configured = pm_settings.get('timezone', pm_settings.global_dir())
    if configured:
        return {'timezone': configured}
    if answer:
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(answer)
            return {'timezone': answer}
        except Exception:
            pass
    return {'needs': NEEDS_TIMEZONE}


def _recipe(domains):
    import template
    recipe = template.load_recipe()
    return template.with_domains(recipe, domains) if domains else recipe


def build_template(client, parent_id: str, *, timezone_answer: Optional[str] = None,
                   domains: Optional[list] = None) -> dict:
    """Build the template with global progress and settings persistence; needs a confirmed zone first."""
    import init_flow
    zone = confirmed_timezone(timezone_answer)
    if 'needs' in zone:
        return zone
    persist = (lambda cfg: save_template_config(dict(cfg, domains=domains))) if domains else save_template_config
    return init_flow.build(client, _recipe(domains), parent_id, progress_path=str(init_progress_path()),
                           config_path=None, env_file=None, timezone=zone['timezone'], now='',
                           persist_config=persist)


def repair_template(client, cfg: dict, *, apply: bool = False) -> dict:
    """Report (or with apply, additively fix) drift against the recipe for the configured domains."""
    import init_flow
    domains = cfg.get('domains')
    return init_flow.repair(client, cfg, _recipe(None if domains == DEFAULT_DOMAINS else domains),
                            apply=apply, persist_config=save_template_config)


def make_client(cfg: dict) -> NotionClient:
    token = pm_secrets.read_secret('notion', 'NOTION_TOKEN')
    if not token:
        raise pm_settings.SettingsError('connection_missing')
    return NotionClient(token, cfg.get('notion_version', NOTION_VERSION))


def validate_binding(start: Path):
    root = pm_settings.find_project_root(Path(start))
    if root is None:
        raise pm_settings.SettingsError('no_project')
    selected = pm_settings.get('notion_project_id', root)
    state = load_state(root)
    if selected is None:
        raise pm_settings.SettingsError('activation_unknown')
    if selected == '':
        raise pm_settings.SettingsError('disabled')
    if state and state.get('code_change'):  # a project-code change is half done: normal sync stays frozen
        raise pm_settings.SettingsError('code_change_incomplete')
    if (not state or norm_id(state.get('project_page_id')) != norm_id(selected)
            or state.get('project_code') != pm_settings.get('project_code', root)
            or not state.get('enabled', True)):
        raise pm_settings.SettingsError('binding_mismatch')
    return root, state
