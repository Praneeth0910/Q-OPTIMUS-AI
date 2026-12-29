from __future__ import annotations

from pathlib import Path

import pytest

from evaluation.dqi_lock import DqiLockUnavailable, dqi_exclusive_lock


def test_dqi_lock_is_exclusive_and_reusable_after_release(tmp_path: Path):
    lock_path = tmp_path / ".runtime" / "dqi-verifier.lock"

    with dqi_exclusive_lock(lock_path):
        with pytest.raises(DqiLockUnavailable, match="Another process owns"):
            with dqi_exclusive_lock(lock_path):
                pass

    with dqi_exclusive_lock(lock_path):
        assert lock_path.is_file()


def test_dqi_lock_rejects_symlinked_lock_path(tmp_path: Path):
    real = tmp_path / "real.lock"
    real.write_text("", encoding="utf-8")
    link = tmp_path / "link.lock"
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("symlinks are unavailable")

    with pytest.raises(ValueError, match="symlink"):
        with dqi_exclusive_lock(link):
            pass
