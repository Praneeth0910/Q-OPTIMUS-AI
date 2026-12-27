"""Fail-closed assembly of the official three-task Kaggle ZIP.

This module validates provenance metadata and artifact structure. It does not
run the competition verifiers and does not cryptographically authenticate a
receipt; callers must only create manifests from actual official verifier runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

import numpy as np


TASKS = ("INVSQRT", "DQI", "DFTHCSOS")
REQUIRED_DFTHCSOS_ARRAYS = (
    "U",
    "W",
    "H2_I",
    "H1_I",
    "Hsym_lower",
    "tree_edges",
)
ANGLE_PATTERN = re.compile(r"^angle_k_(\d+)\.(kmb|kmx)$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class PortfolioBuildError(ValueError):
    """Raised when candidate evidence or package structure is invalid."""


@dataclass(frozen=True)
class CandidateManifest:
    """Evidence receipt for one candidate, tied to the bytes being packaged."""

    benchmark_id: str
    candidate_id: str
    artifact_path: Path
    artifact_sha256: str
    verification_status: str
    official_run: bool
    full_run: bool
    verifier_sha256: str
    verifier_version: str
    verifier_exit_code: int
    official_score: float
    verified_shots: int
    angle_qubit_counts: tuple[int, ...] = ()
    command: tuple[str, ...] = ()
    verification_parameters: Mapping[str, Any] | None = None
    resource_metrics: Mapping[str, Any] | None = None
    source_revision: str | None = None

    @classmethod
    def from_dict(
        cls, data: Mapping[str, Any], *, base_dir: Path
    ) -> "CandidateManifest":
        required = (
            "benchmark_id",
            "candidate_id",
            "artifact_path",
            "artifact_sha256",
            "verification_status",
            "official_run",
            "full_run",
            "verifier_sha256",
            "verifier_version",
            "verifier_exit_code",
            "official_score",
            "verified_shots",
        )
        missing = [key for key in required if key not in data]
        if missing:
            raise PortfolioBuildError(
                f"Candidate manifest missing required fields: {', '.join(missing)}"
            )

        artifact_path = Path(str(data["artifact_path"])).expanduser()
        if not artifact_path.is_absolute():
            artifact_path = base_dir / artifact_path

        try:
            angle_counts = tuple(int(value) for value in data.get("angle_qubit_counts", []))
            return cls(
                benchmark_id=str(data["benchmark_id"]).upper(),
                candidate_id=str(data["candidate_id"]),
                artifact_path=artifact_path,
                artifact_sha256=str(data["artifact_sha256"]).lower(),
                verification_status=str(data["verification_status"]).upper(),
                official_run=data["official_run"] is True,
                full_run=data["full_run"] is True,
                verifier_sha256=str(data["verifier_sha256"]).lower(),
                verifier_version=str(data["verifier_version"]),
                verifier_exit_code=int(data["verifier_exit_code"]),
                official_score=float(data["official_score"]),
                verified_shots=int(data["verified_shots"]),
                angle_qubit_counts=angle_counts,
                command=tuple(str(part) for part in data.get("command", [])),
                verification_parameters=data.get("verification_parameters", {}),
                resource_metrics=data.get("resource_metrics", {}),
                source_revision=(
                    str(data["source_revision"])
                    if data.get("source_revision") is not None
                    else None
                ),
            )
        except (TypeError, ValueError) as exc:
            raise PortfolioBuildError(
                f"Candidate manifest contains invalid field types: {exc}"
            ) from exc

    def validate_receipt(self, expected_benchmark: str) -> None:
        if self.benchmark_id != expected_benchmark:
            raise PortfolioBuildError(
                f"Expected {expected_benchmark}, received {self.benchmark_id}"
            )
        if not self.candidate_id.strip():
            raise PortfolioBuildError("candidate_id must not be empty")
        if self.verification_status != "PASS":
            raise PortfolioBuildError(
                f"{self.candidate_id} is not verifier-PASS "
                f"(status={self.verification_status})"
            )
        if not self.official_run or not self.full_run:
            raise PortfolioBuildError(
                f"{self.candidate_id} is not a full official verifier run"
            )
        if self.verifier_exit_code != 0:
            raise PortfolioBuildError("Official verifier exit code must be zero")
        if not SHA256_PATTERN.fullmatch(self.artifact_sha256):
            raise PortfolioBuildError("artifact_sha256 must be a 64-character SHA-256")
        if not SHA256_PATTERN.fullmatch(self.verifier_sha256):
            raise PortfolioBuildError("verifier_sha256 must be a 64-character SHA-256")
        if not self.verifier_version.strip():
            raise PortfolioBuildError("verifier_version must not be empty")
        if not math.isfinite(self.official_score) or self.official_score <= 0:
            raise PortfolioBuildError("official_score must be finite and positive")
        if self.verified_shots <= 0:
            raise PortfolioBuildError("verified_shots must be positive")


@dataclass(frozen=True)
class PortfolioBuildResult:
    archive_path: Path
    archive_sha256: str
    archive_members: tuple[str, ...]
    candidate_ids: Mapping[str, str]
    task_costs: Mapping[str, float]
    aggregate_score: float | None
    report_path: Path


def _reject_symlink_components(path: Path, *, label: str) -> Path:
    """Return an absolute lexical path, rejecting traversal and symlink components."""
    raw = Path(path).expanduser()
    if ".." in raw.parts:
        raise PortfolioBuildError(f"{label} path must not contain parent traversal: {raw}")
    absolute = Path(os.path.abspath(raw))
    for component in (absolute, *absolute.parents):
        if component.is_symlink():
            raise PortfolioBuildError(f"{label} path contains a symlink: {component}")
    return absolute


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Atomically replace a JSON report without following an existing symlink."""
    path = _reject_symlink_components(path, label="JSON report")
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


def load_candidate_manifest(path: Path) -> CandidateManifest:
    """Load a manifest; relative artifact paths resolve beside the manifest."""
    path = _reject_symlink_components(path, label="Candidate manifest")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PortfolioBuildError(f"Cannot read candidate manifest {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise PortfolioBuildError("Candidate manifest must be a JSON object")
    return CandidateManifest.from_dict(raw, base_dir=path.parent)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_directory(path: Path) -> str:
    """Hash a directory unambiguously using relative names and length prefixes."""
    digest = hashlib.sha256()
    entries = [path, *path.rglob("*")]
    for item in entries:
        if item.is_symlink():
            raise PortfolioBuildError(f"Symlinks are not allowed: {item}")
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


def _artifact_hash(path: Path) -> str:
    path = _reject_symlink_components(path, label="Candidate artifact")
    if path.is_file():
        return _hash_file(path)
    if path.is_dir():
        return _hash_directory(path)
    raise PortfolioBuildError(f"Artifact does not exist or is not a file/directory: {path}")


def _safe_candidate_file(path: Path, root: Path) -> None:
    path = _reject_symlink_components(path, label="Candidate file")
    root = _reject_symlink_components(root, label="Candidate directory")
    if path.is_symlink() or not path.is_file():
        raise PortfolioBuildError(f"Expected regular, non-symlink file: {path}")
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
    except ValueError as exc:
        raise PortfolioBuildError(f"Candidate file escapes artifact root: {path}") from exc


def _validate_scalar_candidate(manifest: CandidateManifest) -> list[tuple[Path, str]]:
    artifact = manifest.artifact_path
    if not artifact.is_file():
        raise PortfolioBuildError(
            f"{manifest.benchmark_id} artifact must be one .kmb or .kmx file"
        )
    if artifact.suffix not in {".kmb", ".kmx"}:
        raise PortfolioBuildError("Scalar task artifacts must use lowercase .kmb or .kmx")
    if artifact.stat().st_size <= 0:
        raise PortfolioBuildError(f"Candidate artifact is empty: {artifact}")
    return [(artifact, f"{manifest.benchmark_id.lower()}{artifact.suffix.lower()}")]


def _validate_dfthcsos_candidate(
    manifest: CandidateManifest,
) -> list[tuple[Path, str]]:
    root = _reject_symlink_components(
        manifest.artifact_path, label="DFTHCSOS artifact directory"
    )
    if not root.is_dir() or root.is_symlink():
        raise PortfolioBuildError("DFTHCSOS artifact_path must be a directory")

    npz_path = root / "submission.npz"
    _safe_candidate_file(npz_path, root)
    if npz_path.stat().st_size <= 0:
        raise PortfolioBuildError("submission.npz is empty")

    try:
        # Match the official loader: duplicate ZIP members are ambiguous and rejected.
        with zipfile.ZipFile(npz_path) as npz_archive:
            npz_names = npz_archive.namelist()
        if len(npz_names) != len(set(npz_names)):
            raise PortfolioBuildError("submission.npz contains duplicate archive entries")

        with np.load(npz_path, allow_pickle=False) as arrays:
            available = set(arrays.files)
            missing = sorted(set(REQUIRED_DFTHCSOS_ARRAYS) - available)
            if missing:
                raise PortfolioBuildError(
                    f"submission.npz missing arrays: {', '.join(missing)}"
                )
            values = {name: arrays[name] for name in REQUIRED_DFTHCSOS_ARRAYS}
            for name in ("U", "W", "H2_I", "H1_I", "Hsym_lower"):
                value = values[name]
                if value.size == 0:
                    raise PortfolioBuildError(f"submission.npz array {name} is empty")
                if value.dtype.hasobject or not (
                    np.issubdtype(value.dtype, np.floating)
                    or np.issubdtype(value.dtype, np.integer)
                ):
                    raise PortfolioBuildError(
                        f"submission.npz array {name} must use a real numeric, non-object dtype"
                    )
                if not np.isfinite(value).all():
                    raise PortfolioBuildError(
                        f"submission.npz array {name} contains NaN or infinity"
                    )

            U, W, H2_I = values["U"], values["W"], values["H2_I"]
            if U.ndim != 3 or W.ndim != 3:
                raise PortfolioBuildError(
                    "submission.npz U and W must have shapes (R, B, 76) and (R, B, C)"
                )
            if U.shape[-1] != 76:
                raise PortfolioBuildError(
                    f"submission.npz U must have 76 orbitals in its last dimension, got {U.shape}"
                )
            if U.shape[:2] != W.shape[:2]:
                raise PortfolioBuildError(
                    "submission.npz U and W must share the same (R, B) leading dimensions"
                )
            rank_r, bases_b, copies_c = W.shape
            if min(rank_r, bases_b, copies_c) <= 0:
                raise PortfolioBuildError("submission.npz factorization dimensions must be positive")
            if H2_I.shape != (rank_r, copies_c):
                raise PortfolioBuildError(
                    f"submission.npz H2_I must have shape (R, C) = {(rank_r, copies_c)}, got {H2_I.shape}"
                )
            if values["H1_I"].size != 1:
                raise PortfolioBuildError("submission.npz H1_I must contain exactly one scalar")
            if values["Hsym_lower"].shape != (2926,):
                raise PortfolioBuildError(
                    f"submission.npz Hsym_lower must have shape (2926,), got {values['Hsym_lower'].shape}"
                )

            tree_edges = values["tree_edges"]
            if tree_edges.dtype.hasobject or not np.issubdtype(
                tree_edges.dtype, np.integer
            ):
                raise PortfolioBuildError("submission.npz tree_edges must use an integer dtype")
            if tree_edges.shape != (75, 2):
                raise PortfolioBuildError(
                    f"submission.npz tree_edges must have shape (75, 2), got {tree_edges.shape}"
                )
    except (OSError, ValueError, EOFError, zipfile.BadZipFile) as exc:
        if isinstance(exc, PortfolioBuildError):
            raise
        raise PortfolioBuildError(f"Cannot safely read submission.npz: {exc}") from exc

    circuits: dict[int, Path] = {}
    for child in root.iterdir():
        if child.name == "submission.npz":
            continue
        match = ANGLE_PATTERN.fullmatch(child.name)
        if not match:
            raise PortfolioBuildError(
                f"Unexpected item in DFTHCSOS artifact directory: {child.name}"
            )
        index = int(match.group(1))
        if index in circuits:
            raise PortfolioBuildError(
                f"Duplicate ANGLE circuit index {index} (.kmb/.kmx collision)"
            )
        _safe_candidate_file(child, root)
        if child.stat().st_size <= 0:
            raise PortfolioBuildError(f"ANGLE circuit is empty: {child.name}")
        circuits[index] = child

    if not circuits:
        raise PortfolioBuildError("DFTHCSOS must contain at least one ANGLE circuit")
    indices = sorted(circuits)
    expected = list(range(len(indices)))
    if indices != expected:
        raise PortfolioBuildError(
            f"ANGLE circuit indices must be contiguous from zero; found {indices}"
        )

    if len(manifest.angle_qubit_counts) != len(indices):
        raise PortfolioBuildError(
            "angle_qubit_counts must contain one verifier-measured width per ANGLE circuit"
        )
    if any(
        isinstance(width, bool) or not isinstance(width, int) or width <= 0 or width > 128
        for width in manifest.angle_qubit_counts
    ):
        raise PortfolioBuildError(
            "Every ANGLE circuit must have a verifier-measured integer width in [1, 128]"
        )

    outputs = [(circuits[index], f"dfthcsos/{circuits[index].name}") for index in indices]
    outputs.append((npz_path, "dfthcsos/submission.npz"))
    return outputs


def _validate_candidate(
    manifest: CandidateManifest, expected_benchmark: str
) -> list[tuple[Path, str]]:
    manifest.validate_receipt(expected_benchmark)
    artifact = manifest.artifact_path.expanduser()
    if not artifact.exists():
        raise PortfolioBuildError(f"Artifact path does not exist: {artifact}")
    actual_hash = _artifact_hash(artifact)
    if actual_hash != manifest.artifact_sha256:
        raise PortfolioBuildError(
            f"Artifact SHA-256 mismatch for {manifest.candidate_id}: "
            f"manifest={manifest.artifact_sha256}, actual={actual_hash}"
        )
    if expected_benchmark == "DFTHCSOS":
        return _validate_dfthcsos_candidate(manifest)
    return _validate_scalar_candidate(manifest)


def _validate_reference_costs(
    reference_costs: Mapping[str, float] | None,
) -> dict[str, float] | None:
    if reference_costs is None:
        return None
    if not isinstance(reference_costs, Mapping):
        raise PortfolioBuildError("reference_costs must be a mapping")
    normalized: dict[str, float] = {}
    for key, value in reference_costs.items():
        if not isinstance(key, str):
            raise PortfolioBuildError("reference_costs keys must be benchmark names")
        task = key.upper()
        if task in normalized:
            raise PortfolioBuildError(f"Duplicate reference cost for {task}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PortfolioBuildError(f"Reference cost for {task} must be numeric")
        numeric = float(value)
        if not math.isfinite(numeric) or numeric <= 0:
            raise PortfolioBuildError("All reference costs must be finite and positive")
        normalized[task] = numeric
    if set(normalized) != set(TASKS):
        raise PortfolioBuildError(
            "reference_costs must provide exactly INVSQRT, DQI, and DFTHCSOS"
        )
    return normalized


def _aggregate_score(
    costs: Mapping[str, float], reference_costs: Mapping[str, float]
) -> float:
    log_ratios = [
        math.log(reference_costs[task] / costs[task]) for task in TASKS
    ]
    return math.exp(sum(log_ratios) / len(log_ratios))


def assemble_submission(
    candidates: Mapping[str, CandidateManifest],
    output_path: Path,
    *,
    reference_costs: Mapping[str, float] | None = None,
    overwrite: bool = False,
) -> PortfolioBuildResult:
    """Build deterministic submission.zip from three full official PASS receipts.

    The verifier receipt is provenance metadata, not a cryptographic signature.
    This function checks the declared evidence and byte hashes but does not
    execute or authenticate the official verifier.
    """
    if not isinstance(candidates, Mapping):
        raise PortfolioBuildError("candidates must be a mapping")
    normalized: dict[str, CandidateManifest] = {}
    for key, value in candidates.items():
        if not isinstance(key, str):
            raise PortfolioBuildError("Candidate task keys must be benchmark names")
        task = key.upper()
        if task in normalized:
            raise PortfolioBuildError(f"Duplicate candidate for {task}")
        normalized[task] = value
    if set(normalized) != set(TASKS):
        missing = sorted(set(TASKS) - set(normalized))
        extra = sorted(set(normalized) - set(TASKS))
        raise PortfolioBuildError(
            f"Exactly three candidates required; missing={missing}, extra={extra}"
        )

    # Validate reference costs before creating directories or staging any files.
    normalized_references = _validate_reference_costs(reference_costs)

    members: list[tuple[Path, str]] = []
    manifests: dict[str, CandidateManifest] = {}
    for task in TASKS:
        manifest = normalized[task]
        members.extend(_validate_candidate(manifest, task))
        manifests[task] = manifest

    destinations = [name for _, name in members]
    if len(destinations) != len(set(destinations)):
        raise PortfolioBuildError("Two candidate files map to the same ZIP member")

    requested_output_path = _reject_symlink_components(
        Path(output_path), label="Portfolio output"
    )
    if requested_output_path.is_symlink():
        raise PortfolioBuildError("Output archive must not be a symlink")
    output_path = requested_output_path
    report_path = output_path.with_suffix(output_path.suffix + ".manifest.json")
    _reject_symlink_components(report_path, label="Portfolio report")
    if report_path.is_symlink():
        raise PortfolioBuildError("Portfolio report must not be a symlink")
    if output_path.exists() and not overwrite:
        raise FileExistsError(
            f"Refusing to overwrite existing portfolio: {output_path}"
        )
    if report_path.exists() and not overwrite:
        raise FileExistsError(
            f"Refusing to overwrite existing portfolio report: {report_path}"
        )

    # Avoid writing the archive inside an input directory: doing so would mutate
    # the content whose hash was just checked. Check before mkdir to avoid changing
    # a candidate if the caller accidentally chooses a nested output path.
    for task, manifest in manifests.items():
        source = manifest.artifact_path.resolve()
        try:
            output_path.parent.resolve().relative_to(source)
        except ValueError:
            continue
        raise PortfolioBuildError(
            f"Output directory must be outside the {task} candidate artifact"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)

    staging_fd, staging_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.", suffix=".tmp", dir=output_path.parent
    )
    os.close(staging_fd)
    staging_path = Path(staging_name)
    try:
        # Store entries without recompression and fix timestamps for reproducibility.
        with zipfile.ZipFile(staging_path, "w") as archive:
            for source, destination in sorted(members, key=lambda pair: pair[1]):
                relative = PurePosixPath(destination)
                if relative.is_absolute() or ".." in relative.parts:
                    raise PortfolioBuildError(f"Unsafe ZIP member: {destination}")
                info = zipfile.ZipInfo(destination, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED
                info.external_attr = 0o100644 << 16
                with source.open("rb") as source_handle, archive.open(info, "w") as target_handle:
                    shutil.copyfileobj(source_handle, target_handle, length=1024 * 1024)

        # Re-hash all source artifacts after copying. This detects changes during
        # packaging and prevents a mutated source from being promoted silently.
        for task, manifest in manifests.items():
            if _artifact_hash(manifest.artifact_path) != manifest.artifact_sha256:
                raise PortfolioBuildError(
                    f"{task} artifact changed while the portfolio was being built"
                )

        with zipfile.ZipFile(staging_path, "r") as archive:
            bad_member = archive.testzip()
            if bad_member is not None:
                raise PortfolioBuildError(f"ZIP CRC validation failed: {bad_member}")
            actual_members = tuple(sorted(archive.namelist()))
            if actual_members != tuple(sorted(destinations)):
                raise PortfolioBuildError(
                    "Final ZIP members do not match validated candidate files"
                )

        archive_hash = _hash_file(staging_path)
        os.replace(staging_path, output_path)
    except Exception:
        staging_path.unlink(missing_ok=True)
        raise

    costs = {task: manifests[task].official_score for task in TASKS}
    aggregate = (
        _aggregate_score(costs, normalized_references)
        if normalized_references is not None
        else None
    )
    report = {
        "schema_version": 1,
        "archive": output_path.name,
        "archive_sha256": archive_hash,
        "members": list(sorted(destinations)),
        "built_at": datetime.now(timezone.utc).isoformat(),
        "candidates": {
            task: {
                "candidate_id": manifests[task].candidate_id,
                "artifact_sha256": manifests[task].artifact_sha256,
                "verifier_sha256": manifests[task].verifier_sha256,
                "verifier_version": manifests[task].verifier_version,
                "official_score": manifests[task].official_score,
                "verified_shots": manifests[task].verified_shots,
                "source_revision": manifests[task].source_revision,
            }
            for task in TASKS
        },
        "reference_costs": normalized_references,
        "aggregate_geometric_mean_score": aggregate,
        "evidence_note": (
            "Verifier receipts are provenance metadata checked by the packager; "
            "they are not cryptographic signatures. The official verifier must "
            "be run independently before creating a PASS receipt."
        ),
    }
    _atomic_json(report_path, report)

    return PortfolioBuildResult(
        archive_path=output_path,
        archive_sha256=archive_hash,
        archive_members=tuple(sorted(destinations)),
        candidate_ids={task: manifests[task].candidate_id for task in TASKS},
        task_costs=costs,
        aggregate_score=aggregate,
        report_path=report_path,
    )


def _manifest_argument(value: str) -> CandidateManifest:
    return load_candidate_manifest(Path(value))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a Kaggle portfolio ZIP from three official PASS receipts."
    )
    parser.add_argument("--invsqrt-manifest", required=True)
    parser.add_argument("--dqi-manifest", required=True)
    parser.add_argument("--dfthcsos-manifest", required=True)
    parser.add_argument("--output", type=Path, default=Path("submission.zip"))
    parser.add_argument("--reference-cost-invsqrt", type=float)
    parser.add_argument("--reference-cost-dqi", type=float)
    parser.add_argument("--reference-cost-dfthcsos", type=float)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)

    candidates = {
        "INVSQRT": _manifest_argument(args.invsqrt_manifest),
        "DQI": _manifest_argument(args.dqi_manifest),
        "DFTHCSOS": _manifest_argument(args.dfthcsos_manifest),
    }
    reference_values = (
        args.reference_cost_invsqrt,
        args.reference_cost_dqi,
        args.reference_cost_dfthcsos,
    )
    references = None
    if any(value is not None for value in reference_values):
        if any(value is None for value in reference_values):
            parser.error("Provide all three --reference-cost-* values or none")
        references = {
            "INVSQRT": args.reference_cost_invsqrt,
            "DQI": args.reference_cost_dqi,
            "DFTHCSOS": args.reference_cost_dfthcsos,
        }

    result = assemble_submission(
        candidates,
        args.output,
        reference_costs=references,
        overwrite=args.overwrite,
    )
    print(
        json.dumps(
            {
                "archive_path": str(result.archive_path),
                "archive_sha256": result.archive_sha256,
                "archive_members": result.archive_members,
                "candidate_ids": result.candidate_ids,
                "task_costs": result.task_costs,
                "aggregate_score": result.aggregate_score,
                "report_path": str(result.report_path),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
