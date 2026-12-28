"""Finds duplicate files and big old files. This module only reads; it never changes a file."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from computer import IS_WINDOWS, protected_folder

HEAD_BYTES = 64 * 1024
CHUNK_BYTES = 1024 * 1024

# macOS shows these folders as if they were one file. Removing a piece would break the whole.
PACKAGE_SUFFIXES = {
    ".app", ".bundle", ".framework", ".photoslibrary", ".musiclibrary", ".tvlibrary",
    ".imovielibrary", ".fcpbundle", ".logicx", ".band", ".pages", ".numbers", ".key",
    ".rtfd", ".xcodeproj", ".sparsebundle", ".pvm", ".vmwarevm", ".lproj",
}
# A folder holding one of these is a code project, where identical files are normal.
PROJECT_MARKERS = {
    ".git", "pom.xml", "build.gradle", "build.gradle.kts", "package.json",
    "pyproject.toml", "Cargo.toml", "go.mod",
}
PROJECT_SUFFIXES = {".sln", ".csproj", ".vcxproj"}
SKIPPED_FOLDERS = {"node_modules", "__pycache__", "venv"}
# Set by macOS on files whose content is only in iCloud. Reading one would download it.
SF_DATALESS = 0x40000000
# The Windows equivalents, used by OneDrive: offline, recall on open, recall on data access.
WINDOWS_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000
WINDOWS_HIDDEN_OR_SYSTEM = 0x2 | 0x4
WINDOWS_JUNCTION = 0xA0000003  # a folder that points to another folder

COPY_NAME = re.compile(r"( copy( \d+)?|\s?\(\d+\)|[ _-]\d)$", re.IGNORECASE)


class ScanCancelled(Exception):
    pass


@dataclass(frozen=True)
class FileInfo:
    id: str
    path: str
    size: int
    mtime_ns: int
    inode: int
    device: int
    changed: float  # when the file was last changed or arrived on this disk, whichever is later

    def is_unchanged(self) -> bool:
        """True if the file on disk is still exactly the one that was scanned."""
        try:
            st = os.lstat(self.path)
        except OSError:
            return False
        return (
            stat.S_ISREG(st.st_mode)
            and (st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev)
            == (self.size, self.mtime_ns, self.inode, self.device)
        )


@dataclass
class ScanResult:
    files: Dict[str, FileInfo]
    groups: List[List[str]]  # each group: ids of identical files, the suggested keeper first
    big_old: List[str]
    files_seen: int
    unreadable: int


@dataclass
class Progress:
    phase: str = "Looking through folders"
    files_seen: int = 0
    bytes_done: int = 0
    bytes_total: int = 0


def _is_package(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in PACKAGE_SUFFIXES


def _is_project(names: List[str]) -> bool:
    return any(n in PROJECT_MARKERS or os.path.splitext(n)[1].lower() in PROJECT_SUFFIXES for n in names)


def _is_program_folder(names: List[str]) -> bool:
    """A Windows program that runs from its own folder needs every file in it."""
    return IS_WINDOWS and any(n.lower().endswith(".dll") for n in names)


def _is_hidden(name: str, st: os.stat_result) -> bool:
    return name.startswith(".") or bool(
        getattr(st, "st_file_attributes", 0) & WINDOWS_HIDDEN_OR_SYSTEM
    )


def _is_cloud_only(st: os.stat_result) -> bool:
    return bool(
        getattr(st, "st_flags", 0) & SF_DATALESS
        or getattr(st, "st_file_attributes", 0) & WINDOWS_CLOUD_ONLY
    )


def _created(st: os.stat_result) -> float:
    """When the file arrived on this disk, or 0 where the system doesn't record it."""
    if hasattr(st, "st_birthtime"):
        return st.st_birthtime
    return st.st_ctime if IS_WINDOWS else 0


def scan(
    folders: List[Path],
    min_big_bytes: int,
    min_age_days: int,
    progress: Optional[Progress] = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> ScanResult:
    progress = progress or Progress()
    files, unreadable = _collect(folders, progress, cancelled)

    progress.phase = "Comparing files"
    groups, failed = _find_duplicates(files, progress, cancelled)

    cutoff = time.time() - min_age_days * 86400
    big_old = [f for f in files if f.size >= min_big_bytes and f.changed <= cutoff]
    big_old.sort(key=lambda f: f.size, reverse=True)

    kept = {f.id: f for group in groups for f in group}
    kept.update({f.id: f for f in big_old})
    return ScanResult(
        files=kept,
        groups=[[f.id for f in group] for group in groups],
        big_old=[f.id for f in big_old],
        files_seen=len(files),
        unreadable=unreadable + failed,
    )


def _collect(
    folders: List[Path], progress: Progress, cancelled: Callable[[], bool]
) -> Tuple[List[FileInfo], int]:
    found: List[FileInfo] = []
    # Overlapping folders and hard links lead to the same file on disk, so count it once.
    seen: Set[Tuple[int, int]] = set()
    unreadable = 0
    protected = protected_folder()
    pending = [(folder, True) for folder in folders]

    while pending:
        if cancelled():
            raise ScanCancelled()
        folder, chosen_by_user = pending.pop()
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            unreadable += 1
            continue
        names = [e.name for e in entries]
        if not chosen_by_user and (_is_project(names) or _is_program_folder(names)):
            continue

        for entry in entries:
            try:
                st = os.lstat(entry.path)
                if (
                    _is_hidden(entry.name, st)
                    or stat.S_ISLNK(st.st_mode)
                    or getattr(st, "st_reparse_tag", 0) == WINDOWS_JUNCTION
                ):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if (
                        entry.name not in SKIPPED_FOLDERS
                        and not _is_package(entry.name)
                        and Path(entry.path) != protected
                    ):
                        pending.append((Path(entry.path), False))
                    continue
            except OSError:
                unreadable += 1
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
                continue
            if _is_cloud_only(st):
                continue
            key = (st.st_dev, st.st_ino)
            if key in seen:
                continue
            seen.add(key)
            found.append(
                FileInfo(
                    id=str(len(found) + 1),
                    path=entry.path,
                    size=st.st_size,
                    mtime_ns=st.st_mtime_ns,
                    inode=st.st_ino,
                    device=st.st_dev,
                    changed=max(st.st_mtime, _created(st)),
                )
            )
            progress.files_seen = len(found)
    return found, unreadable


def _find_duplicates(
    files: List[FileInfo], progress: Progress, cancelled: Callable[[], bool]
) -> Tuple[List[List[FileInfo]], int]:
    """Narrow down cheaply: same size, then same first 64 KB, then same full content."""
    failed = 0

    def split(group: List[FileInfo], key: Callable[[FileInfo], str]) -> List[List[FileInfo]]:
        nonlocal failed
        buckets: Dict[str, List[FileInfo]] = {}
        for f in group:
            if cancelled():
                raise ScanCancelled()
            try:
                buckets.setdefault(key(f), []).append(f)
            except OSError:
                failed += 1
        return [b for b in buckets.values() if len(b) > 1]

    by_size: Dict[int, List[FileInfo]] = {}
    for f in files:
        by_size.setdefault(f.size, []).append(f)

    candidates: List[List[FileInfo]] = []
    for group in by_size.values():
        if len(group) > 1:
            candidates.extend(split(group, lambda f: _hash(f.path, HEAD_BYTES)))

    progress.bytes_total = sum(f.size for g in candidates for f in g if f.size > HEAD_BYTES)

    def full_hash(f: FileInfo) -> str:
        def on_bytes(n: int) -> None:
            if cancelled():
                raise ScanCancelled()
            progress.bytes_done += n

        return _hash(f.path, None, on_bytes)

    duplicates: List[List[FileInfo]] = []
    for group in candidates:
        if group[0].size <= HEAD_BYTES:
            duplicates.append(group)  # the first hash already covered the whole file
        else:
            duplicates.extend(split(group, full_hash))

    for group in duplicates:
        group.sort(key=_keeper_rank)
    duplicates.sort(key=lambda g: g[0].size * (len(g) - 1), reverse=True)
    return duplicates, failed


def _keeper_rank(f: FileInfo) -> Tuple[bool, float, int, str]:
    """Prefer keeping a name that doesn't look like a copy, then the oldest file."""
    stem = os.path.splitext(os.path.basename(f.path))[0]
    return (bool(COPY_NAME.search(stem)), f.changed, len(f.path), f.path)


def _hash(path: str, limit: Optional[int], on_bytes: Callable[[int], None] = lambda n: None) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        if limit is not None:
            digest.update(fh.read(limit))
        else:
            while True:
                chunk = fh.read(CHUNK_BYTES)
                if not chunk:
                    break
                digest.update(chunk)
                on_bytes(len(chunk))
    return digest.hexdigest()
