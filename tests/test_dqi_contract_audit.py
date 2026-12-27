from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts.audit_dqi_contract import (
    DqiContractAuditError,
    _safe_local_file,
    audit_dqi_contract,
    write_json_atomic,
)


def _assets(tmp_path: Path, *, verifier_text: str, reference_text: str):
    verifier = tmp_path / "verifiers/dqi/verify_submission_dqi.py"
    reference = tmp_path / "verifiers/dqi/dqi_reference_circuit.py"
    verifier.parent.mkdir(parents=True)
    verifier.write_text(verifier_text, encoding="utf-8")
    reference.write_text(reference_text, encoding="utf-8")
    expected = {
        "verifiers/dqi/verify_submission_dqi.py": {
            "sha256": hashlib.sha256(verifier.read_bytes()).hexdigest(),
            "role": "official DQI verifier",
        },
        "verifiers/dqi/dqi_reference_circuit.py": {
            "sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
            "role": "official DQI reference circuit builder",
        },
    }
    return expected, verifier, reference


VERIFIER = """
S_i = sum_j e_j alpha^{(i+1) j}
popcount(e_j & M_j)
DEFAULT_M = 4095
DEFAULT_N = 70
DEFAULT_DEGREE = 12
DEFAULT_NUM_SHOTS = 400 * 256
DEFAULT_LOG2_DELTA = -128.0
"""
REFERENCE = """
class ProosAndZalkaDecoder:
    pass
def build_syndrome_decoding_mbuc():
    pass
"""


def test_asset_audit_passes_hashes_and_source_contract_markers(tmp_path):
    expected, _, _ = _assets(
        tmp_path,
        verifier_text=VERIFIER,
        reference_text=REFERENCE,
    )
    report = audit_dqi_contract(tmp_path, expected_files=expected)

    assert report["status"] == "PASS"
    assert report["all_hashes_match"] is True
    assert report["all_contract_markers_present"] is True
    assert report["source_contract_markers"]["verifier"][
        "S_i = sum_j e_j alpha^{(i+1) j}"
    ] is True


def test_asset_audit_reports_hash_mismatch(tmp_path):
    expected, verifier, _ = _assets(
        tmp_path,
        verifier_text=VERIFIER,
        reference_text=REFERENCE,
    )
    verifier.write_text(VERIFIER + "\n# altered", encoding="utf-8")
    report = audit_dqi_contract(tmp_path, expected_files=expected)

    assert report["status"] == "MISMATCH"
    assert report["all_hashes_match"] is False


def test_asset_audit_reports_missing_contract_marker(tmp_path):
    expected, _, reference = _assets(
        tmp_path,
        verifier_text=VERIFIER,
        reference_text=REFERENCE,
    )
    reference.write_text("class OtherDecoder: pass", encoding="utf-8")
    expected["verifiers/dqi/dqi_reference_circuit.py"]["sha256"] = (
        hashlib.sha256(reference.read_bytes()).hexdigest()
    )
    report = audit_dqi_contract(tmp_path, expected_files=expected)

    assert report["all_hashes_match"] is True
    assert report["all_contract_markers_present"] is False
    assert report["status"] == "MISMATCH"


def test_audit_requires_local_competition_asset_root(tmp_path):
    with pytest.raises(FileNotFoundError, match="asset root is missing"):
        audit_dqi_contract(tmp_path / "missing")


def test_local_file_resolver_rejects_traversal_and_missing_files(tmp_path):
    with pytest.raises(DqiContractAuditError, match="escapes"):
        _safe_local_file(tmp_path, "../outside.py")
    with pytest.raises(FileNotFoundError):
        _safe_local_file(tmp_path, "missing.py")


def test_json_receipt_is_atomic_and_valid(tmp_path):
    destination = tmp_path / "nested" / "audit.json"
    write_json_atomic(destination, {"status": "PASS"})
    assert json.loads(destination.read_text(encoding="utf-8")) == {
        "status": "PASS"
    }
    assert destination.read_text(encoding="utf-8").endswith("\n")
    assert not list(destination.parent.glob(".audit.json.*"))


def test_local_file_resolver_rejects_symlinked_asset(tmp_path):
    root = tmp_path / "assets"
    (root / "verifiers/dqi").mkdir(parents=True)
    external = tmp_path / "external.py"
    external.write_text("not an official verifier", encoding="utf-8")
    link = root / "verifiers/dqi/verify_submission_dqi.py"
    try:
        link.symlink_to(external)
    except OSError:
        pytest.skip("symlinks are unavailable")
    with pytest.raises(DqiContractAuditError, match="symlink"):
        _safe_local_file(root, "verifiers/dqi/verify_submission_dqi.py")
