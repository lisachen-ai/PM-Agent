"""The hub's one write lock for shared files: today's journal, the workday state and progress/index.md.

Spec 261211 §6 and §11 C2:
  - one holder at a time; the lock file records code, session, time and a unique token
  - a waiting writer retries for up to WAIT_LIMIT seconds, then reports busy and the holder
  - a lock untouched for TIMEOUT seconds may be taken over, but never while its holder
    process is still running; the takeover is written into the new lock
  - only the token's owner can renew (`check`) or release it, so an old holder that comes
    back after a takeover cannot remove the new lock or keep writing

Scripts hold it in-process with `held()`. Around edit-tool edits the AI runs the CLI:
`acquire` → re-read and edit → `check` before each further edit → `release`.
Prints one JSON object (UTF-8) as a CLI.
"""

import argparse
import contextlib
import json
import os
import secrets
import socket
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pm_hub  # noqa: E402
import pm_settings as ps  # noqa: E402

TIMEOUT = 120  # seconds without renewal before a lock counts as timed out (C2: 2 minutes)
WAIT_LIMIT = 60  # seconds a writer keeps retrying before it reports busy (C2: 1 minute)
RETRY = 1.0
GUARD_TIMEOUT = 10  # a takeover guard older than this was left by a stopped process

MESSAGES = {
    "busy": "共用檔正在被 {code}（{session}）寫入，等了一分鐘還沒好，這次先不寫，請稍後再試",
    "lock_lost": "寫入鎖已經不在你手上（可能逾時被接手），剛才那次寫入要重讀後再確認",
}


class LockError(Exception):
    def __init__(self, code: str, holder: Optional[Dict[str, Any]] = None):
        self.code = code
        self.holder = holder
        super().__init__(MESSAGES[code].format(code=(holder or {}).get("code", "?"),
                                               session=(holder or {}).get("session", "?")))


def lock_file(hub: Path) -> Path:
    return pm_hub.registry_file(hub).parent / "write.lock"


def _guard(hub: Path) -> Path:
    return lock_file(hub).with_name("write.lock.takeover")


def _read(path: Path) -> Optional[Dict[str, Any]]:
    """The lock record; None when there is no lock; {} when it cannot be read."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("token"), str) else {}


def _alive(record: Dict[str, Any]) -> bool:
    """True while the recorded holder process is still running on this computer."""
    pid = record.get("pid")
    if not isinstance(pid, int) or record.get("host") != socket.gethostname():
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists but belongs to someone else
    return True


def _age(path: Path) -> float:
    return time.time() - path.stat().st_mtime


def _place(path: Path, record: Dict[str, Any], replace: bool) -> bool:
    """Write the record in one step; without `replace`, only if no lock exists."""
    tmp = path.with_name(f"{path.name}.{record['token']}")
    tmp.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        if replace:
            os.replace(tmp, path)
            return True
        os.link(tmp, path)  # fails when the lock exists, so only one writer wins
        return True
    except FileExistsError:
        return False
    finally:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()


def _take_over(hub: Path, stale: Dict[str, Any], record: Dict[str, Any]) -> bool:
    """Replace a stopped holder's lock; a guard file makes two takers act one at a time."""
    guard = _guard(hub)
    try:
        fd = os.open(str(guard), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        with contextlib.suppress(FileNotFoundError):
            if _age(guard) > GUARD_TIMEOUT:
                guard.unlink()
        return False
    os.close(fd)
    try:
        current = _read(lock_file(hub))
        if not current or current.get("token") != stale.get("token"):
            return False  # it changed while we looked: start over
        record["taken_over_from"] = {k: stale.get(k) for k in ("code", "session", "acquired_at")}
        return _place(lock_file(hub), record, replace=True)
    finally:
        with contextlib.suppress(FileNotFoundError):
            guard.unlink()


def acquire(hub: Path, code: str, session: str, pid: Optional[int] = None) -> Dict[str, Any]:
    path = lock_file(hub)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + WAIT_LIMIT
    while True:
        record = {"token": secrets.token_hex(16), "code": code, "session": session,
                  "acquired_at": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
                  "pid": pid, "host": socket.gethostname()}
        if _place(path, record, replace=False):
            return record
        current = _read(path)
        try:
            timed_out = current is not None and _age(path) > TIMEOUT
        except FileNotFoundError:
            continue  # released just now
        # An unreadable lock is never forced (§6.3); a live holder is never robbed (C2).
        if timed_out and current and not _alive(current) and _take_over(hub, current, record):
            return record
        if time.monotonic() >= deadline:
            raise LockError("busy", {k: (current or {}).get(k) for k in ("code", "session", "acquired_at")})
        time.sleep(RETRY)


def check(hub: Path, token: str) -> Dict[str, Any]:
    """Confirm the token still owns the lock and renew it."""
    current = _read(lock_file(hub))
    if not current or current.get("token") != token:
        raise LockError("lock_lost")
    os.utime(lock_file(hub))
    return current


def release(hub: Path, token: str) -> Dict[str, Any]:
    current = check(hub, token)
    lock_file(hub).unlink()
    return {"released": current["token"]}


@contextlib.contextmanager
def held(hub: Path, code: str, session: str) -> Iterator[Dict[str, Any]]:
    """Hold the lock while a script re-reads, changes and writes shared files.

    The record carries this process id, so nobody takes the lock over while the script runs.
    """
    record = acquire(hub, code, session, pid=os.getpid())
    try:
        yield record
    finally:
        with contextlib.suppress(LockError, FileNotFoundError):
            release(hub, record["token"])


def hub_lock(start: Path, session: str):
    """`held()` for the hub `start` belongs to; a no-op outside hub mode."""
    identity = pm_hub.resolve(start)
    if identity is None:
        return contextlib.nullcontext()
    return held(Path(identity["hub_root"]), identity["code"], session)


def _wait_from_env() -> None:
    """Tests shorten the wait through PM_AGENT_LOCK_WAIT; the 2-minute timeout never changes."""
    global WAIT_LIMIT, RETRY
    value = os.environ.get("PM_AGENT_LOCK_WAIT")
    if value:
        with contextlib.suppress(ValueError):
            WAIT_LIMIT, RETRY = float(value), min(RETRY, float(value) / 5)


_wait_from_env()


# --- CLI -------------------------------------------------------------------------


def _identity(start: Path) -> Dict[str, Any]:
    identity = pm_hub.resolve(start)
    if identity is None:
        raise pm_hub.HubError("not_hub")
    return identity


def _run(args: argparse.Namespace) -> Dict[str, Any]:
    identity = _identity(Path(args.start))
    hub = Path(identity["hub_root"])
    if args.command == "acquire":
        record = acquire(hub, identity["code"], args.session)
        return {k: record[k] for k in ("token", "code", "session", "acquired_at")}
    if args.command == "check":
        return {k: v for k, v in check(hub, args.token).items() if k in ("code", "session", "acquired_at")}
    return release(hub, args.token)


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="pm_lock.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, option in (("acquire", "--session"), ("check", "--token"), ("release", "--token")):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--start", default=".")
        command.add_argument(option, required=True)
    args = parser.parse_args(argv)
    try:
        result, status = _run(args), 0
    except LockError as e:
        result, status = {"error": e.code, "message": str(e), "holder": e.holder}, 2
    except (pm_hub.HubError, ps.SettingsError) as e:
        result, status = {"error": e.code, "message": str(e)}, 2
    except OSError:
        result, status = {"error": "io", "message": ps.MESSAGES["io"]}, 2
    except Exception as e:  # never let a traceback (which shows the install path) reach the user
        result, status = {"error": "unexpected", "message": type(e).__name__}, 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
