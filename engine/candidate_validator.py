"""Fail-closed structural candidate validation.

Structural validity is only a precondition for invoking the official verifier.
This module never marks a candidate as verified.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np

from benchmarks.registry import get_benchmark


class CandidateStatus(StrEnum):
    GENERATED = "GENERATED"
    STRUCTURALLY_VALID = "STRUCTURALLY_VALID"
    VERIFICATION_PENDING = "VERIFICATION_PENDING"
    VERIFIED_PASS = "VERIFIED_PASS"
    VERIFIED_FAIL = "VERIFIED_FAIL"
    ERROR = "ERROR"
    ARCHIVED = "ARCHIVED"


@dataclass(frozen=True)
class CandidateValidation:
    benchmark_id: str
    candidate_id: str
    status: CandidateStatus
    artifact_sha256: str | None
    errors: tuple[str, ...]


_REQUIRED_DFTHCSOS_ARRAYS = (
    "U",
    "W",
    "H2_I",
    "H1_I",
    "Hsym_lower",
    "tree_edges",
)
_ANGLE_PATTERN = re.compile(r"^angle_k_(\d+)\.(kmb|kmx)$")


def validate_candidate(
    benchmark_id: str,
    candidate_id: str,
    artifact: Path,
) -> CandidateValidation:
    """Validate the artifact container without making verifier claims."""
    benchmark = get_benchmark(benchmark_id)
    artifact = Path(artifact).expanduser()
    errors: list[str] = []

    try:
        if artifact.is_symlink():
            errors.append("Candidate artifact must not be a symlink")
        elif not artifact.exists():
            errors.append(f"Candidate artifact does not exist: {artifact}")
        elif benchmark.benchmark_id == "DFTHCSOS":
            errors.extend(_validate_dfthcsos(artifact))
        else:
            errors.extend(_validate_scalar(artifact))
    except OSError as exc:
        errors.append(f"Unable to inspect candidate artifact: {exc}")

    digest: str | None = None
    if not errors:
        try:
            digest = _directory_hash(artifact) if artifact.is_dir() else _file_hash(artifact)
        except (OSError, ValueError) as exc:
            errors.append(f"Unable to hash candidate artifact: {exc}")

    status = (
        CandidateStatus.STRUCTURALLY_VALID
        if not errors
        else CandidateStatus.ERROR
    )
    return CandidateValidation(
        benchmark.benchmark_id,
        candidate_id,
        status,
        digest,
        tuple(errors),
    )


def _validate_scalar(artifact: Path) -> list[str]:
    errors: list[str] = []
    if not artifact.is_file():
        return ["Scalar task candidate must be a regular .kmb or .kmx file"]
    if artifact.suffix not in {".kmb", ".kmx"}:
        errors.append("Scalar task candidate must use lowercase .kmb or .kmx")
    if artifact.stat().st_size <= 0:
        errors.append("Candidate circuit file is empty")
    return errors


def _validate_dfthcsos(artifact: Path) -> list[str]:
    errors: list[str] = []
    if not artifact.is_dir():
        return ["DFTHCSOS candidate must be a directory"]

    npz_path = artifact / "submission.npz"
    if npz_path.is_symlink():
        errors.append("submission.npz must not be a symlink")
    elif not npz_path.is_file():
        errors.append("Missing required file: submission.npz")
    elif npz_path.stat().st_size <= 0:
        errors.append("submission.npz is empty")
    else:
        errors.extend(_validate_npz(npz_path))

    angle_circuits: dict[int, Path] = {}
    for child in sorted(artifact.iterdir(), key=lambda item: item.name):
        if child.name == "submission.npz":
            continue
        match = _ANGLE_PATTERN.fullmatch(child.name)
        if match is None:
            errors.append(f"Unexpected item in DFTHCSOS candidate directory: {child.name}")
            continue
        index = int(match.group(1))
        if index in angle_circuits:
            errors.append(
                f"Duplicate ANGLE circuit index {index} (.kmb/.kmx collision)"
            )
            continue
        if child.is_symlink() or not child.is_file():
            errors.append(f"ANGLE circuit must be a regular file: {child.name}")
            continue
        if child.stat().st_size <= 0:
            errors.append(f"ANGLE circuit is empty: {child.name}")
            continue
        angle_circuits[index] = child

    if not angle_circuits:
        errors.append("DFTHCSOS candidate must contain at least one ANGLE circuit")
    else:
        indices = sorted(angle_circuits)
        expected = list(range(len(indices)))
        if indices != expected:
            errors.append(
                f"ANGLE circuit indices must be contiguous from zero; found {indices}"
            )

    # Reject nested directories, sockets and symlinks, not just unexpected
    # top-level names. The final packager uses the same regular-file policy.
    for child in artifact.rglob("*"):
        if child.is_symlink():
            errors.append(f"Symlinks are not allowed in DFTHCSOS artifacts: {child}")
            break
        if child.is_dir():
            errors.append(f"Nested directories are not allowed: {child}")
            break
        if not child.is_file():
            errors.append(f"Non-regular filesystem entry is not allowed: {child}")
            break
    return errors


def _validate_npz(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        with np.load(path, allow_pickle=False) as arrays:
            available = set(arrays.files)
            missing = sorted(set(_REQUIRED_DFTHCSOS_ARRAYS) - available)
            if missing:
                return [
                    "submission.npz missing required arrays: " + ", ".join(missing)
                ]
            for name in _REQUIRED_DFTHCSOS_ARRAYS:
                value = arrays[name]
                if value.size == 0:
                    errors.append(f"submission.npz array {name} is empty")
                    continue
                if value.dtype.hasobject or not np.issubdtype(value.dtype, np.number):
                    errors.append(
                        f"submission.npz array {name} must have a numeric, non-object dtype"
                    )
                    continue
                if not np.isfinite(value).all():
                    errors.append(
                        f"submission.npz array {name} contains NaN or infinity"
                    )
    except (OSError, ValueError, EOFError, zipfile.BadZipFile) as exc:
        errors.append(f"Unable to safely read submission.npz: {exc}")
    return errors


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _directory_hash(path: Path) -> str:
    """Canonical directory hash: relative name, byte length, then file content."""
    digest = hashlib.sha256()
    entries = [path, *path.rglob("*")]
    for item in entries:
        if item.is_symlink():
            raise ValueError(f"Symlinks are not allowed: {item}")
    files = sorted(item for item in entries if item.is_file())
    for item in files:
        relative = item.relative_to(path).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(item.stat().st_size.to_bytes(8, "big"))
        with item.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()
