"""Guard against a double start (otherwise the publisher may post a file twice)."""

from __future__ import annotations

import os
from pathlib import Path


class AlreadyRunning(Exception):
    pass


class SingleInstance:
    """Exclusive file lock for the process lifetime (Windows and POSIX)."""

    def __init__(self, name: str, lock_dir: Path) -> None:
        self._path = lock_dir / f"{name}.lock"
        self._name = name
        self._fh = None

    def __enter__(self) -> SingleInstance:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self._path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            fh.close()
            raise AlreadyRunning(f"Service '{self._name}' is already running") from exc
        self._fh = fh
        return self

    def __exit__(self, *exc) -> None:
        if self._fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt

                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self._fh.close()
                self._fh = None
