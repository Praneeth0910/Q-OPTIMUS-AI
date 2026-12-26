from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.run_official_baselines import (
    _asset_relative_path,
    _atomic_json,
    _verifier_path,
    artifact_sha256,
    run_baseline_audit,
)


def test_directory_hash_is_deterministic_and_tracks_relative_names(tmp_path: Path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "a.kmb").write_bytes(b"circuit")
    (second / "a.kmb").write_bytes(b"circuit")
    assert artifact_sha256(first) == artifact_sha256(second)
    (second / "b.kmb").write_bytes(b"additional")
    assert artifact_sha256(first) != artifact_sha256(second)


def test_directory_hash_rejects_empty_directory(tmp_path: Path):
    with pytest.raises(ValueError, match="empty"):
        artifact_sha256(tmp_path)


def test_directory_hash_rejects_symlink(tmp_path: Path):
    root = tmp_path / "artifact"
    root.mkdir()
    target = tmp_path / "outside.kmb"
    target.write_bytes(b"not part of artifact")
    try:
        (root / "linked.kmb").symlink_to(target)
    except OSError:
        pytest.skip("symlinks are unavailable")
    with pytest.raises(ValueError, match="symlink"):
        artifact_sha256(root)


def test_reference_path_is_confined_to_competition_asset_tree(tmp_path: Path):
    assert _asset_relative_path(
        "data/google-verifiable-quantum-circuit-compilation/sample_submission/invsqrt.kmb"
    ) == Path("sample_submission/invsqrt.kmb")
    with pytest.raises(ValueError, match="must be under"):
        _asset_relative_path("../../outside.kmb")


def test_verifier_path_is_confined_to_official_root(tmp_path: Path):
    root = tmp_path / "official"
    path = _verifier_path(
        "official/verifiers/invsqrt/verify_submission_invsqrt.py", root
    )
    assert path == root / "verifiers/invsqrt/verify_submission_invsqrt.py"
    with pytest.raises(ValueError, match="escapes"):
        _verifier_path("official/../../outside.py", root)


def test_receipt_is_written_atomically_as_valid_json(tmp_path: Path):
    destination = tmp_path / "nested" / "receipt.json"
    _atomic_json(destination, {"all_passed": True, "count": 3})
    assert json.loads(destination.read_text(encoding="utf-8")) == {
        "all_passed": True,
        "count": 3,
    }
    assert destination.read_text(encoding="utf-8").endswith(chr(10))
    assert not list(destination.parent.glob("*.tmp"))


def test_audit_fails_before_execution_when_assets_are_missing(tmp_path: Path):
    class NeverRun:
        def run(self, _request):
            raise AssertionError("verifier must not run without official assets")

    with pytest.raises(FileNotFoundError, match="asset root is missing"):
        run_baseline_audit(official_root=tmp_path / "missing", adapter=NeverRun())
