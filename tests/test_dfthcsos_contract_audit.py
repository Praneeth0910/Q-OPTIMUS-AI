from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts.audit_dfthcsos_contract import (
    DfthcsosContractAuditError,
    _safe_local_file,
    audit_dfthcsos_contract,
    write_json_atomic,
)


def _make_assets(root: Path, files: dict[str, str]):
    expected = {}
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        raw = path.read_bytes()
        expected[relative] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "role": relative,
        }
    return expected


def test_audit_accepts_matching_files_and_contract_markers(tmp_path):
    sources = {
        "verifiers/dfthcsos/verify.py": "score = lambda_eff * T_total * Q_total\nQUBIT_CAP = 128\n",
        "verifiers/dfthcsos/SCORING_README.md": "H1_I and Hsym_lower are ignored\n",
        "verifiers/dfthcsos/scoreinfra/reference.py": "BASELINE_SHAPE = (65, 60, 60)\n",
    }
    expected = _make_assets(tmp_path, sources)
    markers = {
        path: tuple(text.strip().splitlines())
        for path, text in sources.items()
    }
    report = audit_dfthcsos_contract(
        tmp_path,
        expected_files=expected,
        contract_markers=markers,
    )

    assert report["status"] == "PASS"
    assert report["all_hashes_match"] is True
    assert report["all_contract_markers_present"] is True
    assert report["asset_manifest_present"] is False


def test_asset_manifest_must_bind_hash_and_size_of_audited_files(tmp_path):
    sources = {
        "verifiers/dfthcsos/verify.py": "score = lambda_eff * T_total * Q_total\n",
    }
    expected = _make_assets(tmp_path, sources)
    source_path = tmp_path / "verifiers/dfthcsos/verify.py"
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    (tmp_path / ".asset-manifest.json").write_text(
        json.dumps({
            "files": [{
                "path": "verifiers/dfthcsos/verify.py",
                "sha256": digest,
                "size_bytes": source_path.stat().st_size,
            }]
        }),
        encoding="utf-8",
    )
    report = audit_dfthcsos_contract(
        tmp_path,
        expected_files=expected,
        contract_markers={
            "verifiers/dfthcsos/verify.py": (
                "score = lambda_eff * T_total * Q_total",
            )
        },
    )
    assert report["status"] == "PASS"
    assert report["asset_manifest_matches_audited_files"] is True


def test_audit_reports_hash_mismatch(tmp_path):
    sources = {
        "verifiers/dfthcsos/verify.py": "score = lambda_eff * T_total * Q_total\n",
    }
    expected = _make_assets(tmp_path, sources)
    (tmp_path / "verifiers/dfthcsos/verify.py").write_text(
        "modified source\n", encoding="utf-8"
    )
    report = audit_dfthcsos_contract(
        tmp_path,
        expected_files=expected,
        contract_markers={},
    )
    assert report["status"] == "MISMATCH"
    assert report["all_hashes_match"] is False


def test_audit_reports_missing_contract_marker(tmp_path):
    sources = {
        "verifiers/dfthcsos/verify.py": "score = lambda_eff * T_total * Q_total\n",
    }
    expected = _make_assets(tmp_path, sources)
    report = audit_dfthcsos_contract(
        tmp_path,
        expected_files=expected,
        contract_markers={
            "verifiers/dfthcsos/verify.py": (
                "score = lambda_eff * T_total * Q_total",
                "QUBIT_CAP = 128",
            )
        },
    )
    assert report["all_hashes_match"] is True
    assert report["all_contract_markers_present"] is False
    assert report["status"] == "MISMATCH"


def test_local_file_resolver_rejects_traversal_and_symlinks(tmp_path):
    with pytest.raises(DfthcsosContractAuditError, match="escapes"):
        _safe_local_file(tmp_path, "../outside.py")
    root = tmp_path / "assets"
    (root / "verifiers/dfthcsos").mkdir(parents=True)
    external = tmp_path / "outside.py"
    external.write_text("external\n", encoding="utf-8")
    link = root / "verifiers/dfthcsos/verify.py"
    try:
        link.symlink_to(external)
    except OSError:
        pytest.skip("symlinks are unavailable")
    with pytest.raises(DfthcsosContractAuditError, match="symlink"):
        _safe_local_file(root, "verifiers/dfthcsos/verify.py")


def test_audit_requires_official_asset_root(tmp_path):
    with pytest.raises(FileNotFoundError, match="asset root is missing"):
        audit_dfthcsos_contract(tmp_path / "missing")


def test_json_receipt_is_atomic(tmp_path):
    destination = tmp_path / "nested" / "audit.json"
    write_json_atomic(destination, {"status": "PASS"})
    assert json.loads(destination.read_text(encoding="utf-8")) == {
        "status": "PASS"
    }
    assert destination.read_text(encoding="utf-8").endswith("\n")
    assert not list(destination.parent.glob(".audit.json.*"))
