"""Polling-based detection of files that are ready to publish."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from shared.files import is_ready_candidate


def list_candidates(directory: Path) -> list[Path]:
    try:
        return [p for p in directory.iterdir() if is_ready_candidate(p)]
    except FileNotFoundError:
        return []


@dataclass
class _Seen:
    signature: tuple[int, int]  # (size, mtime_ns)
    since: float


class StabilityTracker:
    """Reports a file only after its size and mtime stayed unchanged for `stable_seconds`."""

    def __init__(self, stable_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.stable_seconds = stable_seconds
        self._clock = clock
        self._seen: dict[Path, _Seen] = {}

    def ready(self, paths: Iterable[Path]) -> list[Path]:
        now = self._clock()
        seen: dict[Path, _Seen] = {}
        mtimes: dict[Path, int] = {}
        for path in paths:
            try:
                st = path.stat()
            except OSError:
                continue
            signature = (st.st_size, st.st_mtime_ns)
            previous = self._seen.get(path)
            if previous is not None and previous.signature == signature:
                seen[path] = previous
            else:
                seen[path] = _Seen(signature, now)
            mtimes[path] = st.st_mtime_ns
        self._seen = seen
        stable = [p for p, s in seen.items() if now - s.since >= self.stable_seconds]
        return sorted(stable, key=lambda p: (mtimes[p], p.name))
