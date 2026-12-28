"""Open a file in the user's text editor, shared by every skill in this plugin."""

import os
import subprocess
import sys
from pathlib import Path


def open_in_editor(path: Path) -> bool:
    """Open the file in a text editor; True when the editor started.

    The path is passed as an argument list (never through a shell) and is never printed:
    the editor's own output is discarded, because error text from `open` or `xdg-open`
    names the file and would reach whoever reads this command's output.
    """
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    try:
        if sys.platform == "darwin":
            return subprocess.run(["open", "-t", str(path)], check=False, **quiet).returncode == 0
        if sys.platform == "win32":
            # Credential files have no default app on Windows; Notepad always exists. Popen does not wait.
            subprocess.Popen(["notepad.exe", str(path)], **quiet)
            return True
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return False
        return subprocess.run(["xdg-open", str(path)], check=False, **quiet).returncode == 0
    except OSError:
        return False
