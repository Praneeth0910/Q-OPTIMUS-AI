"""Run official reference verifiers and write hash-bound baseline receipts.

This command never submits to Kaggle. Verifier execution requires the explicit
--authorize-official-verification flag.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from benchmarks.registry import list_benchmarks
from evaluation.verifier_adapter import (
    REPOSITORY_ROOT,
    VerificationRequest,
    VerificationStatus,
    VerifierAdapter,
)

COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG


def artifact_sha256(path: Path) -> str:
    """Hash a file or directory deterministically, including relative file names."""
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    digest = hashlib.sha256()
    files = [path] if path.is_file() else sorted(
        item for item in path.rglob("*") if item.is_file()
    )
    if path.is_dir() and not files:
        raise ValueError(f"Artifact directory is empty: {path}")
    for item in files:
        if item.is_symlink():
            raise ValueError(f"Artifact contains a symlink: {item}")
        if path.is_dir():
            digest.update(item.relative_to(path).as_posix().encode("utf-8"))
            digest.update(bytes([0]))
        with item.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _asset_relative_path(reference: str) -> Path:
    prefix = Path("data") / COMPETITION_SLUG
    try:
        return Path(reference).relative_to(prefix)
    except ValueError as exc:
        raise ValueError(
            f"Reference path must be under data/{COMPETITION_SLUG}: {reference}"
        ) from exc


def _verifier_path(verifier_path: str, official_root: Path) -> Path:
    relative = Path(verifier_path)
    if relative.parts and relative.parts[0] == "official":
        relative = Path(*relative.parts[1:])
    verifier = (official_root / relative).resolve()
    try:
        verifier.relative_to(official_root.resolve())
    except ValueError as exc:
        raise ValueError(f"Verifier escapes official asset root: {verifier}") from exc
    return verifier


def _git_revision(root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root,
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True, default=str)
            handle.write(chr(10))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def run_baseline_audit(
    *,
    official_root: Path = DEFAULT_OFFICIAL_ROOT,
    output_path: Path | None = None,
    use_wsl_runner: bool | None = None,
    adapter: VerifierAdapter | None = None,
) -> dict[str, Any]:
    """Verify each configured reference and optionally persist one receipt."""
    official_root = Path(official_root).expanduser().resolve()
    if not official_root.is_dir():
        raise FileNotFoundError(
            f"Official asset root is missing: {official_root}. "
            "Run python scripts/fetch_competition_assets.py first."
        )
    os.environ["Q_OPTIMUS_OFFICIAL_ROOT"] = str(official_root)
    kickmix_path = Path(
        os.environ.get("Q_OPTIMUS_KICKMIX_PATH", str(official_root / "kickmix"))
    ).expanduser().resolve()
    kickmix_library = kickmix_path / "kickmix.so"
    if not kickmix_library.is_file():
        raise FileNotFoundError(
            f"KickMix native library is missing: {kickmix_library}. "
            "Check Q_OPTIMUS_KICKMIX_PATH and the downloaded competition assets."
        )
    kickmix_sha256 = artifact_sha256(kickmix_library)
    verifier_adapter = adapter or VerifierAdapter()
    records: list[dict[str, Any]] = []

    for benchmark in list_benchmarks():
        baseline = benchmark.baseline
        reference = (official_root / _asset_relative_path(
            baseline.reference_artifact
        )).resolve()
        verifier = _verifier_path(benchmark.verifier_path, official_root)
        if not reference.exists():
            raise FileNotFoundError(
                f"{benchmark.benchmark_id} reference is missing: {reference}"
            )
        if not verifier.is_file():
            raise FileNotFoundError(
                f"{benchmark.benchmark_id} official verifier is missing: {verifier}"
            )
        reference_hash = artifact_sha256(reference)
        if reference.is_file() and baseline.reference_sha256 != reference_hash:
            raise ValueError(
                f"{benchmark.benchmark_id} reference SHA-256 mismatch: "
                f"expected {baseline.reference_sha256}, got {reference_hash}"
            )
        verifier_hash = artifact_sha256(verifier)
        started_at = datetime.now(timezone.utc).isoformat()
        result = verifier_adapter.run(
            VerificationRequest(
                benchmark_id=benchmark.benchmark_id,
                candidate_id=f"official-reference-{benchmark.benchmark_id.lower()}",
                candidate_artifact=reference,
                verifier_root=REPOSITORY_ROOT,
                timeout_seconds=3600,
                official=True,
                authorized=True,
                use_wsl_runner=use_wsl_runner,
            )
        )
        records.append({
            "benchmark_id": benchmark.benchmark_id,
            "candidate_id": result.candidate_id,
            "started_at": started_at,
            "reference_artifact": str(reference),
            "reference_sha256": reference_hash,
            "verifier_path": str(verifier),
            "verifier_sha256": verifier_hash,
            "kickmix_library": str(kickmix_library),
            "kickmix_sha256": kickmix_sha256,
            "expected_historical_score": baseline.official_score,
            "observed_official_score": result.official_score,
            "score_ratio_reference_over_observed": (
                baseline.official_score / result.official_score
                if baseline.official_score and result.official_score
                and result.official_score > 0 else None
            ),
            "status": result.status.value,
            "official_run": result.official_run,
            "verifier_exit_code": result.verifier_exit_code,
            "verified_shots": result.verified_shots,
            "resource_metrics": result.resource_metrics,
            "verification_parameters": result.verification_parameters,
            "runtime_seconds": result.runtime_seconds,
            "peak_memory_kb": result.peak_memory_kb,
            "stdout_sha256": hashlib.sha256(result.stdout.encode()).hexdigest(),
            "stderr_sha256": hashlib.sha256(result.stderr.encode()).hexdigest(),
            "error": result.error,
            "command": list(result.command),
        })

    payload = {
        "schema_version": 1,
        "competition": COMPETITION_SLUG,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "repository_revision": _git_revision(REPOSITORY_ROOT),
        "official_asset_root": str(official_root),
        "kickmix_library": str(kickmix_library),
        "kickmix_sha256": kickmix_sha256,
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "authorization": "explicit CLI flag supplied",
        "all_passed": all(
            item["status"] == VerificationStatus.PASS.value
            and item["official_run"] is True
            and item["observed_official_score"] is not None
            for item in records
        ),
        "benchmarks": records,
    }
    if output_path is not None:
        _atomic_json(Path(output_path).expanduser().resolve(), payload)
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run official reference verifiers and write hash-bound receipts."
    )
    parser.add_argument(
        "--authorize-official-verification",
        action="store_true",
        help="Explicitly authorize running the official competition verifiers.",
    )
    parser.add_argument("--official-root", type=Path, default=DEFAULT_OFFICIAL_ROOT)
    parser.add_argument("--output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--wsl", action="store_true", help="Force WSL verifier execution.")
    mode.add_argument("--native", action="store_true", help="Force native verifier execution.")
    args = parser.parse_args(argv)
    if not args.authorize_official_verification:
        parser.error("official execution requires --authorize-official-verification")

    output = args.output or (
        REPOSITORY_ROOT / ".runtime" / "baseline-audit"
        / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    )
    use_wsl = True if args.wsl else False if args.native else None
    try:
        payload = run_baseline_audit(
            official_root=args.official_root,
            output_path=output,
            use_wsl_runner=use_wsl,
        )
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"BASELINE AUDIT ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "all_passed": payload["all_passed"],
        "receipt": str(output.resolve()),
        "benchmarks": [
            {
                "benchmark_id": item["benchmark_id"],
                "status": item["status"],
                "score": item["observed_official_score"],
                "runtime_seconds": item["runtime_seconds"],
            }
            for item in payload["benchmarks"]
        ],
    }, indent=2))
    return 0 if payload["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
