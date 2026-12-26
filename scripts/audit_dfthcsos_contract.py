"""Audit local DFTHCSOS competition assets and scoring-contract fingerprints.

The verifier package and its data are downloaded from Kaggle by the owner.
This script validates the local bytes and source markers; it never downloads,
copies, edits, or commits official competition files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG

EXPECTED_FILES: dict[str, dict[str, str]] = {
    "verifiers/dfthcsos/verify.py": {
        "sha256": "0775be7a528922367caebe9e4d051d6199811f1aefeaa4b793eaaa4621b8ec9d",
        "role": "official DFTHCSOS verifier",
    },
    "verifiers/dfthcsos/SCORING_README.md": {
        "sha256": "c2228569f96e58e118419bc32be2be9e33d6abffb8117cb0b91e1fc25b2a0230",
        "role": "official DFTHCSOS scoring contract",
    },
    "verifiers/dfthcsos/FeMoCo76o113e.fixed_shifts.npz": {
        "sha256": "7b7facf63fe35a9d9d3d00787ffdb700c863fa845fe4724d7f7c54778151cd87",
        "role": "official fixed symmetry shifts",
    },
    "verifiers/dfthcsos/FeMoCo76o113e.fcidump": {
        "sha256": "e5a48af746fd075026dec9e8f5df2d363802a121e8c53af9a0b984bde695e1bd",
        "role": "official FeMoCo reference integrals",
    },
    "verifiers/dfthcsos/scoreinfra/__init__.py": {
        "sha256": "be90e0d503d5c20dcac0102af638b9a4ccad0341daa5baa5d49216a259e4516f",
        "role": "official DFTHCSOS score infrastructure package",
    },
    "verifiers/dfthcsos/scoreinfra/circuits.py": {
        "sha256": "fc027b52fdcebe14404f403a089122485d097ed65d03e6d989623d620b1ab68c",
        "role": "official ANGLE circuit contract and simulator adapter",
    },
    "verifiers/dfthcsos/scoreinfra/costs_prepare.py": {
        "sha256": "7f1e190c42fc5325f3e6689fbbef51f95b0cb12f1c828cda92b6c088e72206da",
        "role": "official state-preparation analytic cost model",
    },
    "verifiers/dfthcsos/scoreinfra/dfthc_math.py": {
        "sha256": "ae82898d47a7a86b96378fb906e0f8a9f46003065cf19c7c09952a123b5b5af8",
        "role": "official DFTHC numerical metric implementation",
    },
    "verifiers/dfthcsos/scoreinfra/reference.py": {
        "sha256": "a2d5a63191d655729e29f0fde1e85fe4630bf896a91a63bb894d8d7daf71ed39",
        "role": "official DFTHCSOS system and input loader",
    },
    "verifiers/dfthcsos/example_submission/angle_k_reference_circuit.py": {
        "sha256": "8daccdca69f2d718b0176cd9281803df84a988ea5ac6c167fbb02e461ac2b371",
        "role": "official ANGLE reference circuit builder",
    },
    "verifiers/LICENSE.txt": {
        "sha256": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        "role": "official competition data license",
    },
}

CONTRACT_MARKERS: dict[str, tuple[str, ...]] = {
    "verifiers/dfthcsos/verify.py": (
        "score = lambda_eff * T_total * Q_total",
        "ERROR_1_THRESHOLD = 0.020",
        "ERROR_2_THRESHOLD = 0.020",
        "LAMBDA_FLOOR = 49.0",
        "E_GAP_FLOOR = 3.914898",
        "QUBIT_CAP = 128",
        "KEEP_BITS = 10",
        "def evaluate_words(",
        "def resource_costs(",
        "def score_from_metrics(",
        "def heuristic_costs(",
    ),
    "verifiers/dfthcsos/SCORING_README.md": (
        "submitted",
        "are ignored",
        "Lambda > 49.0",
        "E_gap > 3.914898",
        "angle_k_0.kmb",
        "tree_edges",
    ),
    "verifiers/dfthcsos/scoreinfra/reference.py": (
        "ORBITALS = 76",
        "ELECTRONS = 113",
        "BASELINE_SHAPE = (65, 60, 60)",
        "FCIDUMP_BYTES = 128128348",
        "FCIDUMP_SHA256 =",
        "FIXED_SHIFTS_SHA256 =",
        "def check_fcidump(",
        "def load_fixed_shifts(",
    ),
    "verifiers/dfthcsos/scoreinfra/dfthc_math.py": (
        "def reconstruct_x(",
        "def lambda_h2(",
        "def evaluate_dfthc_angle_words(",
        "lambda_eff",
    ),
    "verifiers/dfthcsos/scoreinfra/costs_prepare.py": (
        "class SpinFreeData_V1",
        "def outer_state_prep(",
        "def inner_state_prep(",
        "def givens_rotations(",
        "def outer_state_prep_qubit_cost(",
        "def inner_state_prep_qubit_cost(",
    ),
    "verifiers/dfthcsos/scoreinfra/circuits.py": (
        'SELECTION_REGISTER = "selection"',
        "def register_layout(",
        "def recover_words_from_circuits(",
        "def submission_sha256(",
        "def circuit_costs(",
        "no phase",
    ),
    "verifiers/dfthcsos/example_submission/angle_k_reference_circuit.py": (
        "def batch_deltas(",
        "def build_angle_k_circuit(",
        "def build_angle_k_family(",
        "delta[0] = batch[0]",
        "delta[k] = batch[k] XOR batch[k-1]",
    ),
}


class DfthcsosContractAuditError(RuntimeError):
    """Raised when local DFTHCSOS assets cannot be audited safely."""


def _sha256(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 24):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _safe_local_file(root: Path, relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute():
        raise DfthcsosContractAuditError(
            f"Expected asset path must be relative: {relative_path}"
        )
    root_resolved = root.resolve()
    candidate = root / relative
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise DfthcsosContractAuditError(
                f"Refusing official asset symlink: {current}"
            )
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise DfthcsosContractAuditError(
            f"Asset path escapes the official root: {relative_path}"
        ) from exc
    if not resolved.is_file():
        raise FileNotFoundError(
            f"Required local competition asset is missing: {resolved}"
        )
    return resolved


def _manifest_index(manifest_path: Path) -> dict[str, dict[str, Any]] | None:
    if not manifest_path.is_file():
        return None
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DfthcsosContractAuditError(
            f"Asset manifest is invalid: {manifest_path}: {exc}"
        ) from exc
    records = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        raise DfthcsosContractAuditError(
            "Asset manifest must contain a files array"
        )
    index = {}
    for record in records:
        if isinstance(record, dict) and isinstance(record.get("path"), str):
            index[record["path"]] = record
    return index


def audit_dfthcsos_contract(
    official_root: Path | None = None,
    *,
    expected_files: Mapping[str, Mapping[str, str]] = EXPECTED_FILES,
    contract_markers: Mapping[str, tuple[str, ...]] = CONTRACT_MARKERS,
) -> dict[str, Any]:
    """Compare DFTHCSOS local assets with pinned hashes and contract markers."""
    raw_root = official_root or Path(
        os.environ.get("Q_OPTIMUS_OFFICIAL_ROOT", str(DEFAULT_OFFICIAL_ROOT))
    )
    root = raw_root.expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(
            f"Official competition asset root is missing: {root}. "
            "Run python scripts/fetch_competition_assets.py first."
        )

    manifest_path = root / ".asset-manifest.json"
    manifest_index = _manifest_index(manifest_path)
    file_records: dict[str, dict[str, Any]] = {}
    contents: dict[str, str] = {}
    all_hashes_match = True
    manifest_matches = True

    for relative_path, metadata in expected_files.items():
        path = _safe_local_file(root, relative_path)
        actual_hash, actual_size = _sha256(path)
        expected_hash = metadata["sha256"].lower()
        hash_matches = actual_hash == expected_hash
        all_hashes_match &= hash_matches

        manifest_record = (
            manifest_index.get(relative_path) if manifest_index is not None else None
        )
        manifest_hash_matches = (
            manifest_record is not None
            and manifest_record.get("sha256") == actual_hash
            and manifest_record.get("size_bytes") == actual_size
        )
        if manifest_index is not None:
            manifest_matches &= manifest_hash_matches

        file_records[relative_path] = {
            "role": metadata["role"],
            "path": str(path),
            "expected_sha256": expected_hash,
            "actual_sha256": actual_hash,
            "hash_matches": hash_matches,
            "size_bytes": actual_size,
            "asset_manifest_entry_present": manifest_record is not None,
            "asset_manifest_hash_and_size_match": manifest_hash_matches,
        }

    for relative_path in contract_markers:
        path = _safe_local_file(root, relative_path)
        try:
            contents[relative_path] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise DfthcsosContractAuditError(
                f"Contract source is not UTF-8 text: {relative_path}"
            ) from exc

    marker_records: dict[str, dict[str, bool]] = {}
    for relative_path, markers in contract_markers.items():
        source_text = contents[relative_path]
        marker_records[relative_path] = {
            marker: marker in source_text for marker in markers
        }
    all_markers_present = all(
        marker_found
        for source_markers in marker_records.values()
        for marker_found in source_markers.values()
    )

    asset_manifest_sha256 = (
        _sha256(manifest_path)[0] if manifest_path.is_file() else None
    )
    status = (
        "PASS"
        if all_hashes_match
        and all_markers_present
        and (manifest_index is None or manifest_matches)
        else "MISMATCH"
    )
    return {
        "schema_version": 1,
        "audit": "DFTHCSOS official contract and asset fingerprint",
        "competition": COMPETITION_SLUG,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "official_asset_root": str(root),
        "public_mirror": "https://github.com/qarena-ai/dfthcsos",
        "public_mirror_claim": (
            "The mirror README and manifest identify these verifier and data files "
            "as copies of the official competition package."
        ),
        "asset_manifest_sha256": asset_manifest_sha256,
        "asset_manifest_present": manifest_index is not None,
        "asset_manifest_matches_audited_files": (
            manifest_matches if manifest_index is not None else None
        ),
        "files": file_records,
        "source_contract_markers": marker_records,
        "all_hashes_match": all_hashes_match,
        "all_contract_markers_present": all_markers_present,
        "status": status,
        "notes": [
            "The audit checks local byte identity and selected source markers only.",
            "It does not execute KickMix or the official DFTHCSOS verifier.",
            "The sample directory's circuit/factorization hashes are audited separately by the baseline and portfolio receipt tools.",
        ],
    }


def write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    """Write the audit receipt atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-root", type=Path, default=None)
    parser.add_argument(
        "--output",
        type=Path,
        default=REPOSITORY_ROOT / ".runtime" / "dfthcsos-contract-audit.json",
    )
    args = parser.parse_args(argv)
    try:
        report = audit_dfthcsos_contract(args.official_root)
        output = args.output.expanduser().resolve()
        write_json_atomic(output, report)
    except (OSError, ValueError, DfthcsosContractAuditError, KeyError) as exc:
        print(f"DFTHCSOS contract audit failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"Receipt: {output}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
