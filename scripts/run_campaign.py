"""Run a bounded, manifest-driven campaign over prepared candidate artifacts.

This runner never generates circuits. Every candidate must already exist beneath
its manifest directory and pass the repository's structural validator.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from benchmarks.registry import list_benchmarks
from engine.experiment_runner import ExperimentRunner
from storage.experiment_tracker import ExperimentTracker

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAX_CANDIDATES = 20
MAX_TIMEOUT_SECONDS = 3600


def _load_manifest(path: Path, *, max_candidates: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    manifest_path = path.expanduser().resolve(strict=True)
    if not manifest_path.is_file():
        raise ValueError("Campaign manifest must be a regular JSON file")
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid campaign JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Campaign manifest must be a JSON object")
    if payload.get("schema_version") != 1:
        raise ValueError("Campaign manifest schema_version must be 1")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("Campaign must contain a non-empty candidates array")
    if len(candidates) > max_candidates:
        raise ValueError(f"Campaign has {len(candidates)} candidates; limit is {max_candidates}")

    known = {item.benchmark_id for item in list_benchmarks()}
    seen: set[tuple[str, str]] = set()
    normalized: list[dict[str, Any]] = []
    root = manifest_path.parent.resolve()
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise ValueError(f"candidates[{index}] must be an object")
        benchmark = candidate.get("benchmark_id")
        candidate_id = candidate.get("candidate_id")
        strategy = candidate.get("strategy")
        artifact = candidate.get("artifact")
        timeout = candidate.get("timeout_seconds", 3600)
        parameters = candidate.get("parameters", {})
        seed = candidate.get("random_seed")
        if not isinstance(benchmark, str) or benchmark.upper() not in known:
            raise ValueError(f"candidates[{index}] has an unknown benchmark_id")
        benchmark = benchmark.upper()
        if not isinstance(candidate_id, str) or not candidate_id.strip() or len(candidate_id) > 128:
            raise ValueError(f"candidates[{index}] has an invalid candidate_id")
        identity = (benchmark, candidate_id)
        if identity in seen:
            raise ValueError(f"Duplicate candidate identity: {benchmark}/{candidate_id}")
        seen.add(identity)
        if not isinstance(strategy, str) or not strategy.strip():
            raise ValueError(f"candidates[{index}] strategy must be a non-empty string")
        if not isinstance(artifact, str) or not artifact.strip():
            raise ValueError(f"candidates[{index}] artifact must be a relative path")
        raw_artifact = Path(artifact)
        if raw_artifact.is_absolute():
            raise ValueError(f"candidates[{index}] artifact must be relative to the manifest")
        resolved_artifact = (root / raw_artifact).resolve()
        try:
            resolved_artifact.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"candidates[{index}] artifact escapes the manifest directory") from exc
        if not resolved_artifact.exists():
            raise ValueError(f"candidates[{index}] artifact does not exist")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= MAX_TIMEOUT_SECONDS:
            raise ValueError(f"candidates[{index}] timeout_seconds must be between 1 and {MAX_TIMEOUT_SECONDS}")
        if not isinstance(parameters, dict):
            raise ValueError(f"candidates[{index}] parameters must be an object")
        if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
            raise ValueError(f"candidates[{index}] random_seed must be an integer")
        normalized.append({
            "benchmark_id": benchmark,
            "candidate_id": candidate_id,
            "artifact": resolved_artifact,
            "strategy": strategy.strip(),
            "timeout_seconds": float(timeout),
            "parameters": parameters,
            "random_seed": seed,
        })
    return payload, normalized


def run_campaign(
    manifest_path: Path,
    *,
    authorize: bool,
    use_wsl: bool,
    runtime_dir: Path,
    output_path: Path,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    runner: ExperimentRunner | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not authorize:
        raise PermissionError("Official campaign execution requires --authorize-official-verification")
    payload, candidates = _load_manifest(manifest_path, max_candidates=max_candidates)
    output_path = output_path.expanduser().resolve()
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite campaign report: {output_path}")
    runtime_dir = runtime_dir.expanduser().resolve()
    runtime_dir.mkdir(parents=True, exist_ok=True)
    os.environ["Q_OPTIMUS_RUNTIME_DIR"] = str(runtime_dir)
    tracker = ExperimentTracker(runtime_dir / "experiments.sqlite3")
    experiment_runner = runner or ExperimentRunner(tracker)
    records: list[dict[str, Any]] = []
    for candidate in candidates:
        result = experiment_runner.evaluate(
            benchmark_id=candidate["benchmark_id"],
            candidate_id=candidate["candidate_id"],
            artifact=candidate["artifact"],
            verifier_root=REPOSITORY_ROOT,
            strategy=candidate["strategy"],
            timeout_seconds=candidate["timeout_seconds"],
            authorized=True,
            use_wsl_runner=use_wsl,
            source_revision=payload.get("source_revision"),
            parameters=candidate["parameters"],
            random_seed=candidate["random_seed"],
        )
        records.append({
            "strategy": candidate["strategy"],
            "parameters": candidate["parameters"],
            "random_seed": candidate["random_seed"],
            "artifact_path": str(candidate["artifact"]),
            "benchmark_id": result.benchmark_id,
            "candidate_id": result.candidate_id,
            "status": result.status.value,
            "official_run": result.official_run,
            "official_score": result.official_score,
            "verified_shots": result.verified_shots,
            "artifact_sha256": result.circuit_sha256,
            "verifier_exit_code": result.verifier_exit_code,
            "runtime_seconds": result.runtime_seconds,
            "peak_memory_kb": result.peak_memory_kb,
            "error": result.error,
        })
    report = {
        "schema_version": 1,
        "campaign": payload.get("campaign", "unnamed"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "manifest": str(Path(manifest_path).expanduser().resolve()),
        "source_revision": payload.get("source_revision"),
        "authorized_official_verification": True,
        "candidate_count": len(records),
        "all_passed": bool(records) and all(
            item["status"] == "PASS" and item["official_run"] and item["official_score"] is not None
            for item in records
        ),
        "records": records,
        "database": str(runtime_dir / "experiments.sqlite3"),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(output_path.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, output_path)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--runtime-dir", type=Path, default=REPOSITORY_ROOT / ".runtime" / "campaign")
    parser.add_argument("--output", type=Path, default=REPOSITORY_ROOT / ".runtime" / "campaign" / "latest.json")
    parser.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--wsl", action="store_true")
    mode.add_argument("--native", action="store_true")
    parser.add_argument("--authorize-official-verification", action="store_true")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing report explicitly")
    args = parser.parse_args(argv)
    try:
        report = run_campaign(
            args.manifest,
            authorize=args.authorize_official_verification,
            use_wsl=args.wsl,
            runtime_dir=args.runtime_dir,
            output_path=args.output,
            max_candidates=args.max_candidates,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError, PermissionError, KeyError) as exc:
        print(f"Campaign not run: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
