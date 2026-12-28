"""Load one project's settings, secrets and cache for every project-manager command."""
import json
import os  # noqa: F401 - os, subprocess and sys stay importable here for callers that patch them
import subprocess  # noqa: F401
import sys  # noqa: F401
import time
from pathlib import Path
from typing import Optional

import pm_connection
import pm_secrets
import pm_settings
from sheet_schema import missing_task_headers
from pm_constants import (
    CACHE_TTL_MINUTES,
    DEFAULT_STORY_POINT_SCALE,
    PLACEHOLDER_PATTERNS,
    PROJECT_MESSAGES,
)

SHEET_URL_KEY = "SHEET_URL"
SERVICE_ACCOUNT_KEY = "SERVICE_ACCOUNT_PATH"


class ProjectError(Exception):
    """A setup problem; str() is a fixed zh-TW message holding no path, URL or key."""

    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(message or PROJECT_MESSAGES.get(code, code))


def _is_placeholder(value: str) -> bool:
    return any(p.lower() in value.lower() for p in PLACEHOLDER_PATTERNS)


def _secrets(code: str) -> dict:
    """The two connection values; ProjectError when missing, template text, or key in a cloud folder."""
    try:
        values = {
            key: pm_secrets.read_project_secret(code, key)
            for key in (SHEET_URL_KEY, SERVICE_ACCOUNT_KEY)
        }
    except pm_settings.SettingsError as e:
        raise ProjectError(e.code, str(e)) from None
    if not all(values.values()):
        raise ProjectError("no_secrets")
    if any(_is_placeholder(v) for v in values.values()):
        raise ProjectError("placeholder_secrets")
    values[SERVICE_ACCOUNT_KEY] = str(Path(values[SERVICE_ACCOUNT_KEY]).expanduser())
    if pm_secrets.in_cloud(Path(values[SERVICE_ACCOUNT_KEY])):
        raise ProjectError("key_in_cloud")
    return values


def secrets_ready(code: str) -> bool:
    """True when both connection values are filled in, are not template text, and the key is not in a cloud folder."""
    try:
        values = [
            pm_secrets.read_project_secret(code, key)
            for key in (SHEET_URL_KEY, SERVICE_ACCOUNT_KEY)
        ]
    except pm_settings.SettingsError:
        return False
    if not all(values) or any(_is_placeholder(v) for v in values):
        return False
    return not pm_secrets.in_cloud(Path(values[1]).expanduser())


def create_secret_template(code: str) -> Path:
    """Create the secrets file with empty values; an existing file is never touched."""
    path = pm_secrets.project_secret_path(code)
    if not path.exists():
        try:
            pm_secrets.write_project_secret(code, {SHEET_URL_KEY: "", SERVICE_ACCOUNT_KEY: ""})
        except pm_settings.SettingsError as e:
            raise ProjectError(e.code, str(e)) from None
    return path


def open_in_editor(path: Path) -> bool:
    """Open the file in a text editor; True when the editor started.

    Delegates to the plugin's shared opener (same commands, same silent fallback): the path is
    passed as an argument list and never printed.
    """
    return pm_connection.open_in_editor(path)


def load_project(start: Path, need_sheet: bool = True) -> dict:
    """Everything a command needs about the project found from the folder `start`."""
    try:
        root = pm_settings.find_project_root(Path(start))
        code = pm_settings.get("project_code", start) if root else None
        if not code:
            raise ProjectError("not_set_up")
        pm_secrets.project_secret_path(code)  # rejects a code that cannot name a file
        cfg = {
            "project_root": str(root),
            "project_code": code,
            "project_name": pm_settings.get("project_name", start) or code,
            "members": pm_settings.get("members", start) or [],
            "me": pm_settings.get("me", start),
            # legacy fallback only: the current Sprint lives in 🏃 Sprint 計畫 B1; used when B1 is blank
            "current_sprint": pm_settings.get("current_sprint", start) or 1,
            "story_point_scale": pm_settings.get("story_point_scale", start)
            or list(DEFAULT_STORY_POINT_SCALE),
        }
    except pm_settings.SettingsError as e:
        raise ProjectError(e.code, str(e)) from None
    if need_sheet:
        values = _secrets(code)
        cfg["sheet_url"] = values[SHEET_URL_KEY]
        cfg["service_account_path"] = values[SERVICE_ACCOUNT_KEY]
    return cfg


# --- cache: one JSON file per project code, valid for CACHE_TTL_MINUTES -------------------


def cache_path(code: str) -> Path:
    return pm_settings.global_dir() / "cache" / f"{code}.json"


def is_cache_fresh(path: Path) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < CACHE_TTL_MINUTES * 60


def read_cache(code: str, ignore_ttl: bool = False) -> Optional[dict]:
    """The cached project data, or None when missing, unreadable, or (unless ignore_ttl) older than the TTL."""
    path = cache_path(code)
    if not path.exists() or not (ignore_ttl or is_cache_fresh(path)):
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and missing_task_headers(data.get("tasks") or []):
        return None  # damaged task-list header: never serve it from cache
    return data


def write_cache(code: str, data: dict) -> None:
    if missing_task_headers(data.get("tasks") or []):
        return  # never cache rows whose task-list header is damaged
    pm_settings.write_text_atomic(
        cache_path(code), json.dumps(data, indent=2, ensure_ascii=False), private=True
    )


def clear_cache(code: str) -> None:
    cache_path(code).unlink(missing_ok=True)


def option_value(args: list, flag: str) -> Optional[str]:
    """The value after `flag` in a command's argument list, or None."""
    return next((args[i + 1] for i, a in enumerate(args[:-1]) if a == flag), None)
