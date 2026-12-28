"""Moves files to the Trash. Nothing in this app deletes a file permanently."""
from __future__ import annotations

import shutil
import subprocess
import sys
import uuid
from pathlib import Path

# Finder does the move, so the file keeps its "Put Back" option in the Trash.
# The path is passed as an argument, never pasted into the script text.
FINDER_SCRIPT = """
on run argv
    set theFile to (POSIX file (item 1 of argv)) as alias
    tell application "Finder" to delete theFile
end run
"""


class TrashError(Exception):
    pass


def move_to_trash(path: str) -> None:
    if sys.platform == "darwin":
        _finder_trash(path)
    else:
        _folder_trash(path)


def _finder_trash(path: str) -> None:
    try:
        # The first run can wait on a macOS permission prompt, hence the long timeout.
        done = subprocess.run(
            ["osascript", "-e", FINDER_SCRIPT, path],
            capture_output=True, text=True, timeout=120,
        )
    except subprocess.TimeoutExpired:
        raise TrashError("Finder did not answer. Look for a permission prompt and try again.")
    if done.returncode != 0:
        if "-1743" in done.stderr:
            raise TrashError(
                "macOS blocked this. In System Preferences > Security & Privacy > Privacy > "
                "Automation, tick Finder under Terminal, then try again."
            )
        raise TrashError(done.stderr.strip() or "Finder could not move this file.")


def _folder_trash(path: str) -> None:
    """Stand-in for systems without Finder: a plain folder in the home directory."""
    target = Path.home() / "desktop-cleaner-trash"
    try:
        target.mkdir(exist_ok=True)
        shutil.move(path, str(target / f"{uuid.uuid4().hex[:8]}-{Path(path).name}"))
    except OSError as e:
        raise TrashError(str(e))
