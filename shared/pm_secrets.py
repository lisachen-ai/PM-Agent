"""Key files in {global_dir}/secrets/, read by scripts only.

There is no command that prints a key, and no error message contains one.
Environment variables are never read, so a token set for another tool is not picked up.
"""

import os
import re
from pathlib import Path
from typing import Dict, List, Optional

from pm_settings import SettingsError, global_dir, write_text_atomic

NOTION = "notion"
MESSAGES = {
    "bad_name": "名稱只能用英文、數字、- 和 _，且不能是保留名稱",
    "bad_value": "金鑰內容格式不對，沒有儲存",
    "cloud_folder": "金鑰不能放在雲端同步資料夾",
    "corrupt": "金鑰檔無法讀取，原檔沒有更動",
}
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# File names Windows reserves for devices.
_DEVICES = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])", re.IGNORECASE)
# Folder names that cloud tools use; a folder counts when its name starts with one.
_CLOUD = (
    "cloudstorage", "google drive", "googledrive", "my drive", "我的雲端硬碟",
    "dropbox", "onedrive", "icloud", "mobile documents",
)


def _fail(code: str) -> SettingsError:
    return SettingsError(code, MESSAGES[code])


def in_cloud(path: Path) -> bool:
    path = Path(path)
    folders = path.parts + path.resolve().parts
    return any(folder.lower().startswith(_CLOUD) for folder in folders)


def valid_project_code(code) -> bool:
    """True when code is a safe project code: the same rules a project key file name must follow.

    Exact spelling is kept (case and underscore stay); nothing is normalized.
    """
    return (isinstance(code, str) and bool(_NAME.fullmatch(code))
            and not _DEVICES.fullmatch(code) and code.lower() != NOTION)


def secret_path(name: str) -> Path:
    if not _NAME.fullmatch(name) or _DEVICES.fullmatch(name):
        raise _fail("bad_name")
    return global_dir() / "secrets" / (name + ".env")


def project_secret_path(code: str) -> Path:
    if code.lower() == NOTION:
        raise _fail("bad_name")
    return secret_path(code)


def _lines(path: Path) -> List[str]:
    if not path.exists():
        return []
    try:
        return path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise _fail("corrupt") from None


def _split(line: str):
    """(key, value) for a KEY=VALUE line; (None, None) for comments and blanks."""
    line = line.strip()
    if line.startswith("export "):
        line = line[len("export "):].lstrip()
    if line.startswith("#") or "=" not in line:
        return None, None
    key, _, value = line.partition("=")
    return key.strip(), value.strip()


def _read(path: Path, key: str) -> Optional[str]:
    if in_cloud(path):
        raise _fail("cloud_folder")
    found = dict(_split(line) for line in _lines(path))
    return found.get(key) or None


def _write(path: Path, values: Dict[str, str]) -> None:
    if in_cloud(path):
        raise _fail("cloud_folder")
    for key, value in values.items():
        if not _KEY.fullmatch(key) or len(value.splitlines()) > 1 or value != value.strip():
            raise _fail("bad_value")
    kept = [line for line in _lines(path) if _split(line)[0] not in values]
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(path.parent, 0o700)
    text = "\n".join(kept + [f"{k}={v}" for k, v in values.items()]) + "\n"
    write_text_atomic(path, text, private=True)


def read_secret(name: str, key: str) -> Optional[str]:
    return _read(secret_path(name), key)


def write_secret(name: str, values: Dict[str, str]) -> None:
    _write(secret_path(name), values)


def read_project_secret(code: str, key: str) -> Optional[str]:
    return _read(project_secret_path(code), key)


def write_project_secret(code: str, values: Dict[str, str]) -> None:
    _write(project_secret_path(code), values)
