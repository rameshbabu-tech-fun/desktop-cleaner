"""What the app needs to know about this computer: its details, its folders and its wording."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"

MACOS_NAMES = {
    "11": "Big Sur", "12": "Monterey", "13": "Ventura", "14": "Sonoma", "15": "Sequoia", "26": "Tahoe",
}
FIRST_WINDOWS_11_BUILD = 22000

# Windows can move these folders, for example into OneDrive, and records where they are here.
SHELL_FOLDERS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
SHELL_FOLDERS = {
    "Desktop": "Desktop",
    "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "Documents": "Personal",
    "Pictures": "My Pictures",
    "Videos": "My Video",
    "Music": "My Music",
}


def home() -> Path:
    return Path.home().resolve()


def protected_folder() -> Path:
    """Where apps keep their own data. It is never scanned."""
    return home() / ("AppData" if IS_WINDOWS else "Library")


def is_inside(path: Path, folder: Path) -> bool:
    """Compares the real folders on disk, so other spellings such as ~/library count too."""
    for candidate in (path, *path.parents):
        try:
            if os.path.samefile(candidate, folder):
                return True
        except OSError:
            continue
    return False


def common_folders() -> List[Dict[str, str]]:
    found = []
    for name in ("Desktop", "Downloads", "Documents", "Pictures", "Videos" if IS_WINDOWS else "Movies", "Music"):
        path = home() / name
        if IS_WINDOWS:
            moved = _registry("HKEY_CURRENT_USER", SHELL_FOLDERS_KEY, SHELL_FOLDERS[name])
            if moved:
                path = Path(os.path.expandvars(str(moved)))
        if path.is_dir() and is_inside(path, home()):
            found.append({"name": name, "path": str(path)})
    return found


def words() -> Dict[str, str]:
    """Names that differ between systems, for the page to show."""
    return {
        "trash": "Recycle Bin" if IS_WINDOWS else "Trash",
        "reveal": "Show in File Explorer" if IS_WINDOWS else "Show in Finder",
        "example": str(home() / "Documents" / "Old photos"),
        "unreadable": (
            "If macOS asked about folder access, allow it for Terminal in System Preferences > "
            "Security & Privacy > Files and Folders." if IS_MAC else ""
        ),
    }


def reveal(path: str) -> None:
    """Opens the file's folder with the file selected."""
    if IS_MAC:
        subprocess.run(["open", "-R", path], check=False)
    elif IS_WINDOWS:
        # Explorer needs this exact quoting. A Windows path can't contain a quote itself.
        subprocess.Popen(f'explorer.exe /select,"{path}"')
    else:
        raise OSError("Showing a file in its folder works on macOS and Windows only.")


def details() -> List[Dict[str, str]]:
    """Facts for the top of the page. Anything that can't be read is left out."""
    rows = [
        ("Computer", _computer_name),
        ("System", _system),
        ("Processor", _processor),
        ("Memory", _memory),
        ("Free space", _free_space),
    ]
    found = []
    for label, read in rows:
        value = _try(read)
        if value:
            found.append({"label": label, "value": value})
    return found


def _try(read: Callable[[], Optional[str]]) -> Optional[str]:
    try:
        return read()
    except Exception:  # a missing detail must never stop the app
        return None


def _run(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, timeout=5, check=True).stdout.strip()


def _registry(root: str, key: str, name: str) -> Any:
    import winreg

    try:
        with winreg.OpenKey(getattr(winreg, root), key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except OSError:
        return None


def _computer_name() -> str:
    if IS_MAC:
        return _try(lambda: _run("scutil", "--get", "ComputerName")) or platform.node()
    return platform.node()


def _system() -> str:
    if IS_MAC:
        return macos_label(_run("sw_vers", "-productVersion"))
    if IS_WINDOWS:
        version = sys.getwindowsversion()
        key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        return windows_label(
            _registry("HKEY_LOCAL_MACHINE", key, "ProductName") or "Windows",
            _registry("HKEY_LOCAL_MACHINE", key, "DisplayVersion") or "",
            version.build,
            is_server=version.product_type != 1,
        )
    return f"{platform.system()} {platform.release()}"


def macos_label(version: str) -> str:
    name = MACOS_NAMES.get(version.split(".")[0])
    return f"macOS {name} {version}" if name else f"macOS {version}"


def windows_label(product: str, release: str, build: int, is_server: bool) -> str:
    # Windows 11 still calls itself "Windows 10" in the registry. The build number tells them apart.
    if not is_server and build >= FIRST_WINDOWS_11_BUILD:
        product = product.replace("Windows 10", "Windows 11")
    return " ".join(part for part in (product, release, f"(build {build})") if part)


def _processor() -> str:
    if IS_MAC:
        name = _run("sysctl", "-n", "machdep.cpu.brand_string")
    elif IS_WINDOWS:
        name = _registry(
            "HKEY_LOCAL_MACHINE", r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"
        ) or platform.processor()
    else:
        name = platform.machine()
    return " ".join(name.replace("(R)", "").replace("(TM)", "").split())


def _memory() -> str:
    if IS_MAC:
        size = int(_run("sysctl", "-n", "hw.memsize"))
    elif IS_WINDOWS:
        size = _windows_memory()
    else:
        size = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return f"{round(size / 1024 ** 3)} GB"


def _windows_memory() -> int:
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong)
            for name in ("total", "available", "total_page", "available_page",
                         "total_virtual", "available_virtual", "available_extended")
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("Memory size is not available")
    return status.total


def _free_space() -> str:
    usage = shutil.disk_usage(home())
    return f"{usage.free / 1e9:.0f} GB of {usage.total / 1e9:.0f} GB"
