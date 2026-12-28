"""Facts every pm-agent skill needs about "now" and the project's git history.

Shared by progress-tracker and work-journal, so time zone and git rules live in one place.
"""

import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pm_settings as ps


def setting(key: str, start: Path, warnings: List[str]) -> Any:
    """Settings here are nice to have: a broken settings file must not block the caller."""
    try:
        return ps.get(key, start)
    except ps.SettingsError as e:
        if e.code not in warnings:
            warnings.append(e.code)
        return None


def now(start: Path, warnings: List[str]) -> Tuple[datetime, str]:
    name = setting("timezone", start, warnings)
    if name:
        try:
            from zoneinfo import ZoneInfo

            return datetime.now(ZoneInfo(name)), name
        except Exception:  # missing tz database or unknown name
            pass
    return datetime.now(), "local"


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


def _mac_dev_tools_installed() -> bool:
    """Without Apple's developer tools, /usr/bin/git only pops up an install dialog."""
    try:
        return subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def find_git(root: Path) -> Optional[str]:
    """Full path of a real git, never one sitting in the project or the current folder."""
    found = shutil.which("git")
    if not found or _inside(Path(found), root) or _inside(Path(found), Path.cwd()):
        return None
    if sys.platform == "darwin" and found == "/usr/bin/git" and not _mac_dev_tools_installed():
        return None
    return found


def _runner(root: Path):
    """A function that runs one git command in root, or None when the project has no usable repo."""
    git = find_git(root)
    if git is None:
        return None

    def run(*args: str) -> Optional[str]:
        try:
            out = subprocess.run(
                [git, "-C", str(root), *args],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None

    top = run("rev-parse", "--show-toplevel")
    # A repo at the user's home folder (dotfiles) says nothing about this project.
    if top is None or Path(top).resolve() == Path.home().resolve():
        return None
    return run


def git_info(root: Path) -> Optional[Dict[str, Optional[str]]]:
    run = _runner(root)
    if run is None:
        return None
    return {"branch": run("branch", "--show-current"), "commit": run("log", "--oneline", "-1")}


def git_roots(root: Path) -> Tuple[Optional[str], Optional[str]]:
    """(top folder of the checkout at root, top folder of its main repo); both None without git.

    The two differ only inside an extra worktree of another repo.
    """
    run = _runner(root)
    if run is None:
        return None, None
    top = run("rev-parse", "--show-toplevel")
    common = run("rev-parse", "--path-format=absolute", "--git-common-dir")
    main = str(Path(common).resolve().parent) if common else None
    return (str(Path(top).resolve()) if top else None), main


def git_log(root: Path, since: Optional[str], limit: int) -> Optional[List[str]]:
    """One-line commits, newest first: since that day's 00:00, or the last `limit` ones."""
    run = _runner(root)
    if run is None:
        return None
    args = ["log", "--oneline", f"-{limit}"]
    if since:
        args.append(f"--since={since} 00:00")
    out = run(*args)
    return out.splitlines() if out else []
