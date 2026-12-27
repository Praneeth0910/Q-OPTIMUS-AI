from __future__ import annotations

from pathlib import Path

import pytest

from evaluation.verifier_adapter import _digest as native_verifier_digest
from evaluation.wsl_verifier_runner import _digest as wsl_verifier_digest


def test_native_and_wsl_verifier_digests_match_for_nested_artifacts(tmp_path: Path):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"angle circuit")
    inputs = artifact / "factorization"
    inputs.mkdir()
    (inputs / "submission.npz").write_bytes(b"factorization payload")

    assert native_verifier_digest(artifact) == wsl_verifier_digest(artifact)


def test_native_and_wsl_verifier_digests_match_for_single_files(tmp_path: Path):
    artifact = tmp_path / "invsqrt.kmb"
    artifact.write_bytes(b"single circuit")
    assert native_verifier_digest(artifact) == wsl_verifier_digest(artifact)


def test_wsl_verifier_digest_rejects_symlinked_directory_entries(tmp_path: Path):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    target = tmp_path / "outside.kmb"
    target.write_bytes(b"outside circuit")
    try:
        (artifact / "angle_k_0.kmb").symlink_to(target)
    except OSError:
        pytest.skip("symlinks are unavailable")
    with pytest.raises(ValueError, match="symlink"):
        wsl_verifier_digest(artifact)
