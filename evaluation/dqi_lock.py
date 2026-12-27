"""Cross-process exclusive lock for memory-intensive DQI verifier runs."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


class DqiLockUnavailable(RuntimeError):
    """Raised when another process already owns the DQI verifier lock."""


def _lock_path(path: Path) -> Path:
    raw = Path(path).expanduser()
    if ".." in raw.parts:
        raise ValueError(f"DQI lock path must not contain parent traversal: {raw}")
    absolute = Path(os.path.abspath(raw))
    for component in (absolute, *absolute.parents):
        if component.is_symlink():
            raise ValueError(f"DQI lock path contains a symlink: {component}")
    return absolute


@contextmanager
def dqi_exclusive_lock(path: Path) -> Iterator[None]:
    """Acquire a non-blocking advisory lock, released even if verification fails.

    The lock file is deliberately retained after release. Deleting a lock file
    can split concurrent processes across different inodes and defeat locking.
    """
    lock_file = _lock_path(path)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
    locked = False
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"\0")
            os.lseek(descriptor, 0, os.SEEK_SET)
            try:
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise DqiLockUnavailable(
                    f"Another process owns the DQI verifier lock: {lock_file}"
                ) from exc
        else:
            import fcntl

            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise DqiLockUnavailable(
                    f"Another process owns the DQI verifier lock: {lock_file}"
                ) from exc
        locked = True
        os.ftruncate(descriptor, 0)
        os.write(descriptor, f"pid={os.getpid()}\n".encode("ascii"))
        os.fsync(descriptor)
        yield
    finally:
        if locked:
            if os.name == "nt":
                import msvcrt

                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


__all__ = ["DqiLockUnavailable", "dqi_exclusive_lock"]
