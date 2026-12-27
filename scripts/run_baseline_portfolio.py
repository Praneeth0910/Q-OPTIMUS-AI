"""Verify and re-package the official three-task baseline portfolio.

This command is an owner-authorized, sequential end-to-end acceptance workflow.
It verifies the exact official sample artifacts, creates evidence receipts,
builds a baseline-only ZIP, extracts that ZIP in an approved repository runtime
directory, and verifies the extracted package again. It never submits to Kaggle.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import zipfile
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Mapping

# Direct execution as python scripts/run_baseline_portfolio.py places the
# scripts/ directory, not the repository root, at sys.path[0].
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(_REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPOSITORY_ROOT))

from benchmarks.registry import list_benchmarks  # noqa: E402
from scripts.fetch_competition_assets import MANIFEST_NAME, REQUIRED_ASSETS  # noqa: E402
from evaluation.dqi_lock import dqi_exclusive_lock  # noqa: E402
from evaluation.verifier_adapter import (  # noqa: E402
    REPOSITORY_ROOT,
    VerificationRequest,
    VerificationResult,
    VerificationStatus,
    VerifierAdapter,
)
from submission.portfolio import (  # noqa: E402
    CandidateManifest,
    assemble_submission,
    load_candidate_manifest,
)
from submission import receipts  # noqa: E402
from submission.receipts import write_candidate_receipt  # noqa: E402

COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG
DEFAULT_OUTPUT_ROOT = REPOSITORY_ROOT / ".runtime" / "baseline-portfolios"


class BaselinePortfolioError(RuntimeError):
    """Raised when the authorized baseline-only portfolio run cannot proceed."""


def _absolute_without_symlinks(path: Path, *, label: str) -> Path:
    raw = Path(path).expanduser()
    if ".." in raw.parts:
        raise ValueError(f"{label} path must not contain parent traversal: {raw}")
    absolute = Path(os.path.abspath(raw))
    for component in (absolute, *absolute.parents):
        if component.is_symlink():
            raise ValueError(f"{label} path contains a symlink: {component}")
    return absolute


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    path = _absolute_without_symlinks(path, label="Baseline report")
    serialized = json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _atomic_text(path: Path, content: str) -> None:
    path = _absolute_without_symlinks(path, label="Verifier log")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _safe_official_relative(reference: str) -> Path:
    if not isinstance(reference, str) or not reference or "\\" in reference:
        raise ValueError("Registered reference must be a POSIX-style repository path")
    posix = PurePosixPath(reference)
    windows = PureWindowsPath(reference)
    prefix = PurePosixPath("data") / COMPETITION_SLUG
    if (
        posix.is_absolute()
        or windows.is_absolute()
        or windows.drive
        or ".." in posix.parts
        or posix.parts[: len(prefix.parts)] != prefix.parts
    ):
        raise ValueError(f"Registered reference escapes the competition asset root: {reference}")
    relative = posix.parts[len(prefix.parts):]
    if not relative:
        raise ValueError(f"Registered reference does not identify an asset: {reference}")
    return Path(*relative)


def _safe_verifier_path(verifier_reference: str, official_root: Path) -> Path:
    if not isinstance(verifier_reference, str) or not verifier_reference:
        raise ValueError("Benchmark registry has no verifier path")
    raw = Path(verifier_reference)
    if raw.is_absolute() or ".." in raw.parts:
        raise ValueError(f"Unsafe verifier path in benchmark registry: {verifier_reference}")
    if raw.parts and raw.parts[0] == "official":
        raw = Path(*raw.parts[1:])
    verifier = _absolute_without_symlinks(
        official_root / raw, label="Official verifier"
    )
    if not verifier.is_file() or verifier.stat().st_size <= 0:
        raise FileNotFoundError(f"Official verifier is missing or empty: {verifier}")
    return verifier


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_revision(repository_root: Path) -> str | None:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repository_root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return completed.stdout.strip() if completed.returncode == 0 else None


def _verify_downloaded_asset_manifest(official_root: Path) -> dict[str, Any]:
    """Verify every file against the Kaggle fetcher's inventory manifest.

    The manifest is a local integrity record created immediately after download;
    it does not independently authenticate Kaggle's publisher or replace license
    and rules review. It does ensure the exact local bundle has not drifted.
    """
    root = _absolute_without_symlinks(official_root, label="Official asset root")
    manifest_path = _absolute_without_symlinks(
        root / MANIFEST_NAME, label="Competition asset manifest"
    )
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Competition asset manifest is missing: {manifest_path}. "
            "Re-fetch the official assets with scripts/fetch_competition_assets.py."
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read competition asset manifest: {exc}") from exc

    if not isinstance(manifest, dict):
        raise ValueError("Competition asset manifest must be a JSON object")
    if manifest.get("schema_version") != 1:
        raise ValueError(
            f"Unsupported competition asset manifest schema: {manifest.get('schema_version')!r}"
        )
    if manifest.get("competition") != COMPETITION_SLUG:
        raise ValueError(
            "Competition asset manifest slug does not match "
            f"{COMPETITION_SLUG!r}"
        )

    required_assets = manifest.get("required_assets")
    if (
        not isinstance(required_assets, list)
        or any(not isinstance(item, str) for item in required_assets)
        or len(required_assets) != len(set(required_assets))
        or set(required_assets) != set(REQUIRED_ASSETS)
    ):
        raise ValueError(
            "Competition asset manifest required_assets does not match the "
            "fetcher's current required-asset contract"
        )

    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Competition asset manifest has no file inventory")

    recorded: dict[str, dict[str, Any]] = {}
    total_bytes = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Competition asset manifest contains a non-object file entry")
        relative_text = entry.get("path")
        size_bytes = entry.get("size_bytes")
        digest = entry.get("sha256")
        if (
            not isinstance(relative_text, str)
            or not relative_text
            or "\\" in relative_text
        ):
            raise ValueError(
                f"Competition asset manifest contains an unsafe path: {relative_text!r}"
            )
        relative_posix = PurePosixPath(relative_text)
        relative_windows = PureWindowsPath(relative_text)
        if (
            relative_posix.is_absolute()
            or relative_windows.is_absolute()
            or relative_windows.drive
            or ".." in relative_posix.parts
            or not relative_posix.parts
            or relative_posix.as_posix() != relative_text
        ):
            raise ValueError(
                f"Competition asset manifest path is not canonical: {relative_text!r}"
            )
        if (
            isinstance(size_bytes, bool)
            or not isinstance(size_bytes, int)
            or size_bytes < 0
        ):
            raise ValueError(
                f"Competition asset manifest has an invalid size for {relative_text}"
            )
        if not isinstance(digest, str) or len(digest) != 64 or any(
            character not in "0123456789abcdef" for character in digest
        ):
            raise ValueError(
                f"Competition asset manifest has an invalid SHA-256 for {relative_text}"
            )
        if relative_text == MANIFEST_NAME or relative_text in recorded:
            raise ValueError(
                f"Competition asset manifest contains a duplicate/reserved path: {relative_text}"
            )

        asset_path = _absolute_without_symlinks(
            root / Path(*relative_posix.parts),
            label=f"Competition asset {relative_text}",
        )
        if not asset_path.is_file():
            raise FileNotFoundError(
                f"Manifest asset is missing or not a regular file: {asset_path}"
            )
        actual_size = asset_path.stat().st_size
        if actual_size != size_bytes:
            raise ValueError(
                f"Competition asset size mismatch for {relative_text}: "
                f"expected {size_bytes}, got {actual_size}"
            )
        actual_digest = _sha256_file(asset_path)
        if actual_digest != digest:
            raise ValueError(
                f"Competition asset SHA-256 mismatch for {relative_text}: "
                f"expected {digest}, got {actual_digest}"
            )
        recorded[relative_text] = entry
        total_bytes += actual_size

    missing_required = sorted(set(REQUIRED_ASSETS) - set(recorded))
    if missing_required:
        raise ValueError(
            "Competition asset manifest omits required files: "
            + ", ".join(missing_required)
        )

    actual_paths: set[str] = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Competition asset bundle contains a symlink: {path}")
        if path.is_file() and path.name != MANIFEST_NAME:
            actual_paths.add(path.relative_to(root).as_posix())

    recorded_paths = set(recorded)
    missing_from_manifest = sorted(actual_paths - recorded_paths)
    missing_from_disk = sorted(recorded_paths - actual_paths)
    if missing_from_manifest or missing_from_disk:
        details = []
        if missing_from_manifest:
            details.append("unlisted files: " + ", ".join(missing_from_manifest[:20]))
        if missing_from_disk:
            details.append("missing files: " + ", ".join(missing_from_disk[:20]))
        raise ValueError(
            "Competition asset bundle does not match its manifest (" + "; ".join(details) + ")"
        )

    return {
        "path": manifest_path,
        "sha256": _sha256_file(manifest_path),
        "file_count": len(recorded),
        "total_bytes": total_bytes,
    }


def _preflight(official_root: Path) -> dict[str, Any]:
    root = _absolute_without_symlinks(official_root, label="Official asset root")
    if not root.is_dir():
        raise FileNotFoundError(
            f"Official asset root is missing: {root}. "
            "Accept the Kaggle competition rules, authenticate Kaggle CLI, then run "
            "scripts/fetch_competition_assets.py."
        )
    asset_manifest = _verify_downloaded_asset_manifest(root)

    kickmix_path = _absolute_without_symlinks(
        Path(os.environ.get("Q_OPTIMUS_KICKMIX_PATH", str(root / "kickmix"))),
        label="KickMix path",
    )
    kickmix_library = kickmix_path / "kickmix.so"
    if not kickmix_library.is_file() or kickmix_library.is_symlink():
        raise FileNotFoundError(
            f"KickMix native library is missing or unsafe: {kickmix_library}"
        )

    benchmarks = []
    for definition in list_benchmarks():
        relative = _safe_official_relative(definition.baseline.reference_artifact)
        artifact = _absolute_without_symlinks(
            root / relative, label=f"{definition.benchmark_id} reference"
        )
        if not artifact.exists():
            raise FileNotFoundError(
                f"{definition.benchmark_id} official sample is missing: {artifact}"
            )
        verifier = _safe_verifier_path(definition.verifier_path, root)
        if artifact.is_file():
            digest = _sha256_file(artifact)
            expected = definition.baseline.reference_sha256
            if expected != digest:
                raise ValueError(
                    f"{definition.benchmark_id} reference hash mismatch: "
                    f"expected {expected}, got {digest}"
                )
        elif artifact.is_dir():
            if definition.benchmark_id != "DFTHCSOS":
                raise IsADirectoryError(
                    f"Only DFTHCSOS may use a directory reference: {artifact}"
                )
            digest = None
        else:
            raise ValueError(f"Reference is not a regular file/directory: {artifact}")
        benchmarks.append(
            {
                "benchmark_id": definition.benchmark_id,
                "artifact": artifact,
                "artifact_sha256": digest,
                "verifier": verifier,
                "verifier_sha256": _sha256_file(verifier),
                "historical_reference_score": definition.baseline.official_score,
            }
        )

    if {item["benchmark_id"] for item in benchmarks} != {
        "INVSQRT", "DQI", "DFTHCSOS"
    }:
        raise BaselinePortfolioError("Registry must contain exactly the three required tasks")

    os.environ["Q_OPTIMUS_OFFICIAL_ROOT"] = str(root)
    os.environ["Q_OPTIMUS_KICKMIX_PATH"] = str(kickmix_path)
    return {
        "official_root": root,
        "asset_manifest": asset_manifest,
        "kickmix_path": kickmix_path,
        "kickmix_library": kickmix_library,
        "kickmix_sha256": _sha256_file(kickmix_library),
        "benchmarks": benchmarks,
    }


def _record_result(
    result: VerificationResult,
    *,
    stage: str,
    artifact: Path,
    log_dir: Path,
) -> dict[str, Any]:
    safe_id = result.benchmark_id.lower()
    stem = f"{stage}-{safe_id}"
    stdout_path = log_dir / f"{stem}.stdout.log"
    stderr_path = log_dir / f"{stem}.stderr.log"
    _atomic_text(stdout_path, result.stdout)
    _atomic_text(stderr_path, result.stderr)
    return {
        "stage": stage,
        "benchmark_id": result.benchmark_id,
        "candidate_id": result.candidate_id,
        "artifact_path": str(artifact),
        "status": result.status.value,
        "official_run": result.official_run,
        "verifier_exit_code": result.verifier_exit_code,
        "official_score": result.official_score,
        "verified_shots": result.verified_shots,
        "artifact_sha256": result.circuit_sha256,
        "verification_parameters": result.verification_parameters,
        "resource_metrics": result.resource_metrics,
        "runtime_seconds": result.runtime_seconds,
        "peak_memory_kb": result.peak_memory_kb,
        "command": list(result.command),
        "error": result.error,
        "stdout_log": str(stdout_path),
        "stderr_log": str(stderr_path),
        "stdout_sha256": hashlib.sha256(result.stdout.encode("utf-8")).hexdigest(),
        "stderr_sha256": hashlib.sha256(result.stderr.encode("utf-8")).hexdigest(),
    }


def _run_one(
    *,
    definition: Any,
    artifact: Path,
    candidate_id: str,
    repository_root: Path,
    timeout_seconds: float,
    use_wsl_runner: bool | None,
    adapter: VerifierAdapter,
    lock_path: Path,
) -> VerificationResult:
    request = VerificationRequest(
        benchmark_id=definition.benchmark_id,
        candidate_id=candidate_id,
        candidate_artifact=artifact,
        verifier_root=repository_root,
        timeout_seconds=timeout_seconds,
        official=True,
        authorized=True,
        use_wsl_runner=use_wsl_runner,
    )
    guard = dqi_exclusive_lock(lock_path) if definition.benchmark_id == "DQI" else nullcontext()
    with guard:
        return adapter.run(request)


def _safe_extract_archive(
    archive_path: Path, destination: Path, expected_members: tuple[str, ...]
) -> tuple[Path, ...]:
    with zipfile.ZipFile(archive_path, "r") as archive:
        bad_member = archive.testzip()
        if bad_member is not None:
            raise BaselinePortfolioError(f"ZIP CRC validation failed: {bad_member}")
        actual = tuple(sorted(archive.namelist()))
        if actual != tuple(sorted(expected_members)):
            raise BaselinePortfolioError(
                f"ZIP member mismatch: expected {sorted(expected_members)}, got {list(actual)}"
            )
        for info in archive.infolist():
            name = info.filename
            posix = PurePosixPath(name)
            windows = PureWindowsPath(name)
            file_mode = info.external_attr >> 16
            if (
                not name
                or "\\\\" in name
                or posix.is_absolute()
                or windows.is_absolute()
                or windows.drive
                or ".." in posix.parts
                or ".." in windows.parts
                or not posix.parts
                or (file_mode & 0o170000) == 0o120000
                or info.is_dir()
            ):
                raise BaselinePortfolioError(f"Unsafe ZIP member path or type: {name}")
        archive.extractall(destination)
    return tuple(destination / name for name in actual)


def _portfolio_geometric_mean(
    reference_costs: Mapping[str, float], candidate_costs: Mapping[str, float]
) -> float:
    ratios = []
    for task in ("INVSQRT", "DQI", "DFTHCSOS"):
        reference = float(reference_costs[task])
        candidate = float(candidate_costs[task])
        if (
            not math.isfinite(reference)
            or not math.isfinite(candidate)
            or reference <= 0
            or candidate <= 0
        ):
            raise ValueError(f"{task} scores must be finite and positive")
        ratios.append(math.log(reference / candidate))
    return math.exp(sum(ratios) / 3.0)


def run_baseline_portfolio(
    *,
    official_root: Path = DEFAULT_OFFICIAL_ROOT,
    output_dir: Path = DEFAULT_OUTPUT_ROOT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
    repository_root: Path = REPOSITORY_ROOT,
    authorize_official_verification: bool = False,
    timeout_seconds: float = 3600.0,
    use_wsl_runner: bool | None = None,
    adapter: VerifierAdapter | None = None,
) -> dict[str, Any]:
    """Run all three official references, assemble, then reverify the ZIP.

    This workflow uses observed official baseline scores as the reference costs
    for its package round-trip comparison. The resulting score should be near
    one; it is a packaging reproducibility check, not an optimization result.
    """
    if authorize_official_verification is not True:
        raise PermissionError(
            "Baseline portfolio verification requires "
            "authorize_official_verification=True"
        )
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(float(timeout_seconds))
        or timeout_seconds <= 0
    ):
        raise ValueError("timeout_seconds must be a finite positive number")

    repo_root = _absolute_without_symlinks(repository_root, label="Repository root")
    if not (repo_root / "benchmarks").is_dir():
        raise FileNotFoundError(f"Repository root is not a Q-OPTIMUS-AI checkout: {repo_root}")
    target_dir = _absolute_without_symlinks(output_dir, label="Baseline output directory")
    if target_dir.exists():
        raise FileExistsError(f"Baseline output directory already exists: {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=False)
    report_path = target_dir / "baseline-portfolio-report.json"
    report: dict[str, Any] = {
        "schema_version": 1,
        "workflow": "official baseline verify -> ZIP -> package reverify",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "repository_root": str(repo_root),
        "repository_revision": _git_revision(repo_root),
        "authorized": True,
        "status": "NOT_READY",
        "baseline_verifications": [],
        "package_verifications": [],
        "portfolio_archive": None,
        "portfolio_score": None,
        "score_interpretation": (
            "This is a baseline-only round-trip result. It is not an optimization score "
            "and cannot establish the owner-set 38.315 target."
        ),
    }

    try:
        preflight = _preflight(Path(official_root))
        report["official_root"] = str(preflight["official_root"])
        report["asset_manifest"] = {
            "path": str(preflight["asset_manifest"]["path"]),
            "sha256": preflight["asset_manifest"]["sha256"],
            "file_count": preflight["asset_manifest"]["file_count"],
            "total_bytes": preflight["asset_manifest"]["total_bytes"],
        }
        report["kickmix_library"] = str(preflight["kickmix_library"])
        report["kickmix_sha256"] = preflight["kickmix_sha256"]
        report["historical_registry_reference_scores"] = {
            item["benchmark_id"]: item["historical_reference_score"]
            for item in preflight["benchmarks"]
        }
        report["registered_official_verifier_sha256"] = {
            item["benchmark_id"]: item["verifier_sha256"]
            for item in preflight["benchmarks"]
        }
        report["registered_reference_paths"] = {
            item["benchmark_id"]: str(item["artifact"])
            for item in preflight["benchmarks"]
        }
        report["environment"] = {
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "use_wsl_runner": use_wsl_runner,
        }
    except Exception as exc:
        report["status"] = "NOT_READY"
        report["error"] = f"{type(exc).__name__}: {exc}"
        _atomic_json(report_path, report)
        return report

    verifier_adapter = adapter or VerifierAdapter()
    logs = target_dir / "logs" / "baseline"
    receipt_dir = target_dir / "receipts"
    logs.mkdir(parents=True, exist_ok=True)
    receipt_dir.mkdir(parents=True, exist_ok=True)
    # One host-global lock path: per-run or per-checkout locks would allow
    # independent campaign invocations to overlap on the same machine.
    lock_path = Path(
        os.environ.get(
            "Q_OPTIMUS_DQI_LOCK_PATH",
            str(Path(tempfile.gettempdir()) / "q-optimus-ai-dqi-verifier.lock"),
        )
    )
    definitions = {d.benchmark_id: d for d in list_benchmarks()}
    candidates: dict[str, CandidateManifest] = {}
    reference_costs: dict[str, float] = {}
    failures = []

    for item in preflight["benchmarks"]:
        task = item["benchmark_id"]
        definition = definitions[task]
        record: dict[str, Any] | None = None
        try:
            result = _run_one(
                definition=definition,
                artifact=item["artifact"],
                candidate_id=f"baseline-reference-{task.lower()}",
                repository_root=repo_root,
                timeout_seconds=float(timeout_seconds),
                use_wsl_runner=use_wsl_runner,
                adapter=verifier_adapter,
                lock_path=lock_path,
            )
            record = _record_result(
                result, stage="baseline", artifact=item["artifact"], log_dir=logs
            )
            record["receipt_status"] = "NOT_ATTEMPTED"
            report["baseline_verifications"].append(record)
            expected_shots = definition.baseline.resource_metrics.get("verified_shots")
            record["expected_full_verified_shots"] = expected_shots
            if (
                isinstance(expected_shots, bool)
                or not isinstance(expected_shots, int)
                or expected_shots <= 0
                or result.status is not VerificationStatus.PASS
                or result.official_run is not True
                or result.verifier_exit_code != 0
                or result.official_score is None
                or result.verified_shots != expected_shots
            ):
                failures.append(
                    f"{task}: official reference verifier did not produce a full PASS "
                    f"(expected verified_shots={expected_shots}, "
                    f"observed={result.verified_shots}, status={result.status.value})"
                )
                continue

            receipt_path = receipt_dir / f"{task.lower()}.json"
            receipt = write_candidate_receipt(
                result,
                artifact_path=item["artifact"],
                verifier_path=item["verifier"],
                official_root=preflight["official_root"],
                output_path=receipt_path,
                full_run=True,
                source_revision=report["repository_revision"],
                use_wsl_runner=use_wsl_runner,
            )
            candidates[task] = load_candidate_manifest(receipt)
            reference_costs[task] = float(result.official_score)
            record["receipt"] = str(receipt)
            record["receipt_status"] = "WRITTEN"
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            failures.append(f"{task}: {message}")
            if record is not None:
                record["receipt_status"] = "ERROR"
                record["receipt_error"] = message
            else:
                report["baseline_verifications"].append(
                    {
                        "benchmark_id": task,
                        "status": "ERROR",
                        "error": message,
                        "artifact_path": str(item["artifact"]),
                    }
                )

    if failures or set(candidates) != {"INVSQRT", "DQI", "DFTHCSOS"}:
        report["status"] = "BASELINE_VERIFICATION_FAILED"
        report["failures"] = failures or ["One or more task receipts are missing"]
        _atomic_json(report_path, report)
        return report

    archive_path = target_dir / "submission.zip"
    try:
        built = assemble_submission(
            candidates,
            archive_path,
            reference_costs=reference_costs,
        )
        report["portfolio_archive"] = {
            "path": str(built.archive_path),
            "sha256": built.archive_sha256,
            "members": list(built.archive_members),
            "sidecar_manifest": str(built.report_path),
        }
        report["baseline_reference_costs"] = reference_costs
        report["packaged_task_costs_from_receipts"] = dict(built.task_costs)
    except Exception as exc:
        report["status"] = "PORTFOLIO_ASSEMBLY_FAILED"
        report["error"] = f"{type(exc).__name__}: {exc}"
        _atomic_json(report_path, report)
        return report

    package_logs = target_dir / "logs" / "package-reverification"
    package_logs.mkdir(parents=True, exist_ok=True)
    expected_members = tuple(built.archive_members)
    # The WSL runner permits candidates only under the application root or official
    # sample/reference directories. Keep the temporary extracted package under .runtime.
    extraction_parent = _absolute_without_symlinks(
        repo_root / ".runtime" / "baseline-package-checks",
        label="Package verification runtime directory",
    )
    extraction_parent.mkdir(parents=True, exist_ok=True)
    package_temp: tempfile.TemporaryDirectory[str] | None = None
    package_costs: dict[str, float] = {}
    package_failures = []

    try:
        package_temp = tempfile.TemporaryDirectory(
            prefix="baseline-only-", dir=extraction_parent
        )
        extracted_root = Path(package_temp.name)
        _safe_extract_archive(archive_path, extracted_root, expected_members)
        task_artifacts = {
            "INVSQRT": next(
                extracted_root / name
                for name in expected_members
                if name.startswith("invsqrt.")
            ),
            "DQI": next(
                extracted_root / name
                for name in expected_members
                if name.startswith("dqi.")
            ),
            "DFTHCSOS": extracted_root / "dfthcsos",
        }
        for task in ("INVSQRT", "DQI", "DFTHCSOS"):
            artifact = task_artifacts[task]
            try:
                result = _run_one(
                    definition=definitions[task],
                    artifact=artifact,
                    candidate_id=f"baseline-zip-recheck-{task.lower()}",
                    repository_root=repo_root,
                    timeout_seconds=float(timeout_seconds),
                    use_wsl_runner=use_wsl_runner,
                    adapter=verifier_adapter,
                    lock_path=lock_path,
                )
                record = _record_result(
                    result,
                    stage="package-reverification",
                    artifact=artifact,
                    log_dir=package_logs,
                )
                report["package_verifications"].append(record)
                receipt_hash = candidates[task].artifact_sha256
                if result.circuit_sha256 != receipt_hash:
                    package_failures.append(
                        f"{task}: packaged artifact hash changed "
                        f"(receipt={receipt_hash}, verifier={result.circuit_sha256})"
                    )
                    continue

                expected_shots = definitions[task].baseline.resource_metrics.get(
                    "verified_shots"
                )
                record["expected_full_verified_shots"] = expected_shots
                full_pass = (
                    isinstance(expected_shots, int)
                    and not isinstance(expected_shots, bool)
                    and expected_shots > 0
                    and result.status is VerificationStatus.PASS
                    and result.official_run is True
                    and result.verifier_exit_code == 0
                    and isinstance(result.official_score, (int, float))
                    and not isinstance(result.official_score, bool)
                    and math.isfinite(float(result.official_score))
                    and float(result.official_score) > 0
                    and result.verified_shots == expected_shots
                )
                if not full_pass:
                    package_failures.append(
                        f"{task}: packaged artifact did not produce a full PASS "
                        f"(expected verified_shots={expected_shots}, "
                        f"observed={result.verified_shots}, status={result.status.value}, "
                        f"score={result.official_score})"
                    )
                    continue

                if task == "DFTHCSOS":
                    try:
                        official_payload = receipts._json_stdout(result.stdout)
                        expected_circuits = definitions[task].baseline.resource_metrics.get(
                            "number_of_angle_circuits"
                        )
                        reported_circuits = official_payload.get("num_circuits")
                        if (
                            isinstance(expected_circuits, bool)
                            or not isinstance(expected_circuits, int)
                            or expected_circuits <= 0
                            or isinstance(reported_circuits, bool)
                            or not isinstance(reported_circuits, int)
                            or reported_circuits != expected_circuits
                        ):
                            raise BaselinePortfolioError(
                                "DFTHCSOS packaged run has the wrong ANGLE circuit count: "
                                f"expected={expected_circuits}, reported={reported_circuits}"
                            )
                        canonical_sha256 = receipts._official_dfthcsos_submission_sha256(
                            artifact,
                            official_root=preflight["official_root"],
                            use_wsl_runner=use_wsl_runner,
                        )
                        reported_sha256 = official_payload.get("submission_sha256")
                        if (
                            not isinstance(reported_sha256, str)
                            or reported_sha256.lower() != canonical_sha256
                        ):
                            raise BaselinePortfolioError(
                                "DFTHCSOS packaged verifier submission_sha256 does not "
                                "match the independently recomputed canonical hash"
                            )
                        record["official_submission_sha256"] = canonical_sha256
                        record["expected_angle_circuit_count"] = expected_circuits
                    except Exception as exc:
                        message = f"{type(exc).__name__}: {exc}"
                        package_failures.append(f"DFTHCSOS: {message}")
                        record["official_submission_hash_status"] = "ERROR"
                        record["official_submission_hash_error"] = message
                        continue

                package_costs[task] = float(result.official_score)
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                package_failures.append(f"{task}: {message}")
                report["package_verifications"].append(
                    {
                        "stage": "package-reverification",
                        "benchmark_id": task,
                        "status": "ERROR",
                        "error": message,
                        "artifact_path": str(artifact),
                    }
                )
    except Exception as exc:
        package_failures.append(f"{type(exc).__name__}: {exc}")
    finally:
        if package_temp is not None:
            package_temp.cleanup()

    if package_failures or set(package_costs) != {"INVSQRT", "DQI", "DFTHCSOS"}:
        report["status"] = "PACKAGE_REVERIFICATION_FAILED"
        report["failures"] = package_failures or [
            "One or more packaged task verifications are missing"
        ]
        report["package_candidate_costs"] = package_costs
        _atomic_json(report_path, report)
        return report

    portfolio_score = _portfolio_geometric_mean(reference_costs, package_costs)
    report["package_candidate_costs"] = package_costs
    report["task_reference_over_candidate_ratios"] = {
        task: reference_costs[task] / package_costs[task]
        for task in ("INVSQRT", "DQI", "DFTHCSOS")
    }
    report["portfolio_score"] = portfolio_score
    report["optimization_target"] = 38.315
    report["optimization_target_met"] = False
    report["status"] = "BASELINE_ZIP_FULL_REVERIFICATION_PASS"
    report["score_interpretation"] = (
        "All three official sample references passed before and after ZIP packaging. "
        "The portfolio score is relative to freshly measured baseline runs and should be "
        "approximately 1.0. No optimization target or leaderboard result is claimed."
    )
    _atomic_json(report_path, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--authorize-official-verification",
        action="store_true",
        help="Explicitly authorize the full three-task official baseline verifier workflow.",
    )
    parser.add_argument("--official-root", type=Path, default=DEFAULT_OFFICIAL_ROOT)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--repository-root", type=Path, default=REPOSITORY_ROOT)
    parser.add_argument("--timeout-seconds", type=float, default=3600.0)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--wsl", action="store_true", help="Force WSL verification.")
    modes.add_argument("--native", action="store_true", help="Force native verification.")
    args = parser.parse_args(argv)

    if not args.authorize_official_verification:
        parser.error("pass --authorize-official-verification only after accepting the Kaggle rules")
    output_dir = args.output_dir or (
        DEFAULT_OUTPUT_ROOT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    use_wsl = True if args.wsl else False if args.native else None
    try:
        result = run_baseline_portfolio(
            official_root=args.official_root,
            output_dir=output_dir,
            repository_root=args.repository_root,
            authorize_official_verification=True,
            timeout_seconds=args.timeout_seconds,
            use_wsl_runner=use_wsl,
        )
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"BASELINE PORTFOLIO ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(
        {
            "status": result["status"],
            "report": str((Path(output_dir) / "baseline-portfolio-report.json").resolve()),
            "portfolio_archive": result.get("portfolio_archive"),
            "portfolio_score": result.get("portfolio_score"),
            "failures": result.get("failures", []),
        },
        indent=2,
    ))
    return 0 if result["status"] == "BASELINE_ZIP_FULL_REVERIFICATION_PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
