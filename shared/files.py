"""File-queue conventions shared by both bots.

The downloads folder is the queue. Only top-level regular files that pass
`is_ready_candidate` belong to the publisher; subfolders (`.staging`, `_failed`)
and temporary names are never touched by it.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

PART_SUFFIX = ".part"
STAGING_DIR_NAME = ".staging"
FAILED_DIR_NAME = "_failed"

TEMP_SUFFIXES = frozenset(
    {PART_SUFFIX, ".tmp", ".temp", ".crdownload", ".download", ".partial", ".ytdl"}
)
IGNORED_NAMES = frozenset({"desktop.ini", "thumbs.db", ".ds_store"})

_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE = re.compile(r"\s+")


def is_hidden(path: Path) -> bool:
    if path.name.startswith((".", "~")):
        return True
    try:
        attrs = getattr(path.stat(), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0))


def is_temp_name(name: str) -> bool:
    lower = name.lower()
    return lower in IGNORED_NAMES or any(lower.endswith(s) for s in TEMP_SUFFIXES)


def is_ready_candidate(path: Path) -> bool:
    """True for files the publisher is allowed to pick up."""
    return path.is_file() and not is_temp_name(path.name) and not is_hidden(path)


def sanitize_filename(name: str, default: str = "file", max_length: int = 150) -> str:
    """Make `name` safe for NTFS: no reserved chars/names, no trailing dots."""
    name = _INVALID_CHARS.sub("_", name)
    name = _WHITESPACE.sub(" ", name).strip(" .").lstrip("~")
    if not name:
        name = default

    stem, dot, suffix = name.rpartition(".")
    if not dot or not stem or len(suffix) > 10 or " " in suffix:
        stem, suffix = name, ""
    else:
        suffix = "." + suffix

    if stem.split(".")[0].upper() in _WINDOWS_RESERVED:
        stem = "_" + stem
    stem = stem[: max(1, max_length - len(suffix))].rstrip(" .") or default
    return stem + suffix


def reserve_path(directory: Path, filename: str) -> tuple[Path, Path]:
    """Pick a free final name in `directory` and claim it.

    The claim is the `<final>.part` file, created exclusively, so concurrent
    downloads never end up with the same final name. Returns `(final, part)`;
    the caller writes into `part` and then calls `promote(part, final)`.
    """
    directory.mkdir(parents=True, exist_ok=True)
    stem, suffix = os.path.splitext(filename)
    for i in range(10_000):
        name = filename if i == 0 else f"{stem} ({i}){suffix}"
        final = directory / name
        part = directory / (name + PART_SUFFIX)
        if final.exists():
            continue
        try:
            part.open("xb").close()
        except FileExistsError:
            continue
        return final, part
    raise RuntimeError(f"Could not find a free name for {filename}")


def promote(part: Path, final: Path) -> None:
    """Atomically expose a finished download to the publisher."""
    os.replace(part, final)


def unique_destination(directory: Path, filename: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stem, suffix = os.path.splitext(filename)
    candidate = directory / filename
    i = 1
    while candidate.exists():
        candidate = directory / f"{stem} ({i}){suffix}"
        i += 1
    return candidate


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"
