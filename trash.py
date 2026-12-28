"""Moves files to the Trash or the Recycle Bin. Nothing in this app deletes a file permanently."""
from __future__ import annotations

import os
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

# Values from the Windows file operation API.
DRIVE_FIXED = 3
FO_DELETE = 3
FOF_SILENT = 0x4
FOF_NOCONFIRMATION = 0x10
FOF_ALLOWUNDO = 0x40  # this is what sends the file to the Recycle Bin
FOF_WANTNUKEWARNING = 0x4000  # if the file is too big for the bin, Windows asks before deleting
ERROR_SHARING_VIOLATION = 32


class TrashError(Exception):
    pass


def move_to_trash(path: str) -> None:
    if sys.platform == "darwin":
        _finder_trash(path)
    elif sys.platform == "win32":
        _recycle(path)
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


def _recycle(path: str) -> None:
    """Asks Windows to move the file to the Recycle Bin, the same way File Explorer does."""
    import ctypes
    from ctypes import wintypes

    class Operation(ctypes.Structure):
        if ctypes.sizeof(ctypes.c_void_p) == 4:
            _pack_ = 1  # 32-bit Windows lays this structure out without gaps
        _fields_ = [
            ("window", wintypes.HWND), ("action", wintypes.UINT),
            ("source", ctypes.c_void_p), ("target", ctypes.c_void_p),
            ("flags", ctypes.c_ushort), ("aborted", wintypes.BOOL),
            ("mappings", ctypes.c_void_p), ("title", ctypes.c_void_p),
        ]

    # Network and removable drives have no Recycle Bin, so Windows would delete for good there.
    drive = os.path.splitdrive(path)[0] + "\\"
    if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) != DRIVE_FIXED:
        raise TrashError("This drive has no Recycle Bin, so the file was left alone.")

    # Windows expects a list of paths, each ending in a null, with one more null at the end.
    source = ctypes.create_unicode_buffer(path + "\0")
    operation = Operation(
        action=FO_DELETE,
        source=ctypes.cast(source, ctypes.c_void_p),
        flags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_WANTNUKEWARNING | FOF_SILENT,
    )
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if code == ERROR_SHARING_VIOLATION:
        raise TrashError("Another program is using this file. Close it and try again.")
    if code != 0 or operation.aborted or os.path.lexists(path):
        raise TrashError(f"Windows did not move this file (code {code}).")


def _folder_trash(path: str) -> None:
    """Stand-in for systems without Finder or a Recycle Bin: a plain folder in the home directory."""
    target = Path.home() / "desktop-cleaner-trash"
    try:
        target.mkdir(exist_ok=True)
        shutil.move(path, str(target / f"{uuid.uuid4().hex[:8]}-{Path(path).name}"))
    except OSError as e:
        raise TrashError(str(e))
