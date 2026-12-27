"""Audit local DQI competition assets against published official fingerprints.

The audit reads the owner's fetched competition assets. It never downloads,
copies, edits, or commits verifier/reference files.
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

EXPECTED_FILES = {
    "verifiers/dqi/verify_submission_dqi.py": {
        "sha256": "f14274bc0943fb9769ddb01131be6063191a15009fe1caf1d4bdd9fd25194e65",
        "role": "official DQI verifier",
    },
    "verifiers/dqi/dqi_reference_circuit.py": {
        "sha256": "2b8e1b80a806157c333a7e308eaf2499ee09de499efbc05875202c327959959e",
        "role": "official DQI reference circuit builder",
    },
}

VERIFIER_CONTRACT_MARKERS = (
    "S_i = sum_j e_j alpha^{(i+1) j}",
    "popcount(e_j & M_j)",
    "DEFAULT_M = 4095",
    "DEFAULT_N = 70",
    "DEFAULT_DEGREE = 12",
    "DEFAULT_NUM_SHOTS = 400 * 256",
    "DEFAULT_LOG2_DELTA = -128.0",
)

REFERENCE_CONTRACT_MARKERS = (
    "class ProosAndZalkaDecoder",
    "build_syndrome_decoding_mbuc",
)


class DqiContractAuditError(RuntimeError):
    """Raised when local DQI assets do not match the pinned official contract."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_local_file(root: Path, relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute():
        raise DqiContractAuditError(
            f"Expected asset path must be relative: {relative_path}"
        )
    root_resolved = root.resolve()
    candidate = root / relative
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise DqiContractAuditError(f"Refusing DQI asset symlink: {current}")
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise DqiContractAuditError(
            f"Asset path escapes the official root: {relative_path}"
        ) from exc
    if not resolved.is_file():
        raise FileNotFoundError(f"Required local competition asset is missing: {resolved}")
    return resolved


def audit_dqi_contract(
    official_root: Path | None = None,
    *,
    expected_files: Mapping[str, Mapping[str, str]] = EXPECTED_FILES,
    verifier_markers: tuple[str, ...] = VERIFIER_CONTRACT_MARKERS,
    reference_markers: tuple[str, ...] = REFERENCE_CONTRACT_MARKERS,
) -> dict[str, Any]:
    """Check DQI file hashes and source-level contract fingerprints."""
    raw_root = official_root or Path(
        os.environ.get("Q_OPTIMUS_OFFICIAL_ROOT", str(DEFAULT_OFFICIAL_ROOT))
    )
    root = raw_root.expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(
            f"Official competition asset root is missing: {root}. "
            "Run python scripts/fetch_competition_assets.py first."
        )

    file_records: dict[str, dict[str, Any]] = {}
    contents: dict[str, str] = {}
    for relative_path, metadata in expected_files.items():
        path = _safe_local_file(root, relative_path)
        actual_hash = _sha256(path)
        expected_hash = metadata["sha256"].lower()
        file_records[relative_path] = {
            "role": metadata["role"],
            "path": str(path),
            "expected_sha256": expected_hash,
            "actual_sha256": actual_hash,
            "hash_matches": actual_hash == expected_hash,
            "size_bytes": path.stat().st_size,
        }
        try:
            contents[relative_path] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise DqiContractAuditError(
                f"DQI source file is not UTF-8 text: {relative_path}"
            ) from exc

    verifier_path = next(
        (name for name, meta in expected_files.items() if meta["role"] == "official DQI verifier"),
        "verifiers/dqi/verify_submission_dqi.py",
    )
    reference_path = next(
        (
            name for name, meta in expected_files.items()
            if "reference circuit" in meta["role"]
        ),
        "verifiers/dqi/dqi_reference_circuit.py",
    )
    source_markers = {
        "verifier": {
            marker: marker in contents[verifier_path]
            for marker in verifier_markers
        },
        "reference_builder": {
            marker: marker in contents[reference_path]
            for marker in reference_markers
        },
    }
    hashes_match = all(item["hash_matches"] for item in file_records.values())
    markers_match = all(
        matches
        for group in source_markers.values()
        for matches in group.values()
    )

    manifest_path = root / ".asset-manifest.json"
    asset_manifest_sha256 = (
        _sha256(manifest_path) if manifest_path.is_file() else None
    )
    return {
        "schema_version": 1,
        "audit": "DQI official contract and asset fingerprint",
        "competition": COMPETITION_SLUG,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "official_asset_root": str(root),
        "public_mirror": "https://github.com/qarena-ai/dqi",
        "public_mirror_claim": (
            "The mirror README identifies its DQI verifier and reference helper "
            "as the official competition files and publishes their SHA-256 hashes."
        ),
        "asset_manifest_sha256": asset_manifest_sha256,
        "files": file_records,
        "source_contract_markers": source_markers,
        "all_hashes_match": hashes_match,
        "all_contract_markers_present": markers_match,
        "status": "PASS" if hashes_match and markers_match else "MISMATCH",
        "notes": [
            "This audit verifies local source identity and selected contract markers only.",
            "It does not run the DQI verifier or prove any candidate circuit.",
            "The source mirror fingerprints should be rechecked against the official Kaggle asset bundle if its version changes.",
        ],
    }


def write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    """Write an audit receipt atomically."""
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
        default=REPOSITORY_ROOT / ".runtime" / "dqi-contract-audit.json",
    )
    args = parser.parse_args(argv)
    try:
        report = audit_dqi_contract(args.official_root)
        output = args.output.expanduser().resolve()
        write_json_atomic(output, report)
    except (OSError, ValueError, DqiContractAuditError, KeyError) as exc:
        print(f"DQI contract audit failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"Receipt: {output}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
