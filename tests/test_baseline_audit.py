from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.run_official_baselines import (
    _asset_relative_path,
    _atomic_json,
    _resolve_official_asset,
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
        run_baseline_audit(
            official_root=tmp_path / "missing",
            adapter=NeverRun(),
            authorized=True,
        )


def test_directory_hash_frames_file_boundaries(tmp_path: Path):
    combined = tmp_path / "combined"
    split = tmp_path / "split"
    combined.mkdir()
    split.mkdir()
    (combined / "a").write_bytes(b"alpha\\x00b\\x00beta")
    (split / "a").write_bytes(b"alpha")
    (split / "b").write_bytes(b"beta")
    assert artifact_sha256(combined) != artifact_sha256(split)


def test_file_hash_rejects_top_level_symlink(tmp_path: Path):
    target = tmp_path / "target.kmb"
    target.write_bytes(b"candidate")
    link = tmp_path / "candidate.kmb"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks are unavailable")
    with pytest.raises(ValueError, match="symlink"):
        artifact_sha256(link)


def test_reference_path_rejects_traversal_after_competition_prefix():
    with pytest.raises(ValueError, match="parent traversal"):
        _asset_relative_path(
            "data/google-verifiable-quantum-circuit-compilation/../../outside.kmb"
        )


def test_reference_path_rejects_windows_absolute_and_backslash_paths():
    with pytest.raises(ValueError, match="relative"):
        _asset_relative_path(
            "C:/data/google-verifiable-quantum-circuit-compilation/ref.kmb"
        )
    with pytest.raises(ValueError, match="POSIX-style"):
        _asset_relative_path(
            r"data\\google-verifiable-quantum-circuit-compilation\\ref.kmb"
        )


def test_official_asset_resolution_rejects_symlink_components(tmp_path: Path):
    root = tmp_path / "official"
    verifier_dir = root / "verifiers"
    verifier_dir.mkdir(parents=True)
    outside = tmp_path / "outside.py"
    outside.write_text("print('not official')", encoding="utf-8")
    try:
        (verifier_dir / "verify.py").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are unavailable")
    with pytest.raises(ValueError, match="symlink"):
        _resolve_official_asset(root, Path("verifiers/verify.py"), label="Verifier")


def test_baseline_audit_requires_explicit_api_authorization(tmp_path: Path):
    with pytest.raises(PermissionError, match="authorized=True"):
        run_baseline_audit(official_root=tmp_path / "missing")


