"""Translate a target portfolio score into per-benchmark official-cost budgets.

All supplied candidate costs must come from official verifier runs. This
module does not estimate circuit resources or treat model gates as verified.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

from benchmarks.registry import list_benchmarks
from evaluation.scoring import geometric_mean_score

BENCHMARK_IDS = ("INVSQRT", "DQI", "DFTHCSOS")
DEFAULT_TARGET_SCORE = 38.315


def _validate_cost_map(
    values: Mapping[str, float],
    *,
    required: bool,
    label: str,
) -> dict[str, float]:
    normalized: dict[str, float] = {}
    for raw_key, raw_value in values.items():
        if not isinstance(raw_key, str):
            raise ValueError(f"{label} keys must be benchmark names")
        key = raw_key.upper()
        if key not in BENCHMARK_IDS:
            raise ValueError(f"Unknown benchmark in {label}: {raw_key}")
        if key in normalized:
            raise ValueError(f"Duplicate benchmark in {label}: {key}")
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            raise ValueError(f"{label} for {key} must be numeric")
        value = float(raw_value)
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{label} for {key} must be finite and positive")
        normalized[key] = value

    if required:
        missing = set(BENCHMARK_IDS) - set(normalized)
        if missing:
            raise ValueError(
                f"{label} must contain exactly {', '.join(BENCHMARK_IDS)}; "
                f"missing={sorted(missing)}"
            )
    return normalized


def registry_reference_costs() -> dict[str, float]:
    """Load historical reference costs from the benchmark registry."""
    references: dict[str, float] = {}
    for benchmark in list_benchmarks():
        score = benchmark.baseline.official_score
        if score is None:
            raise ValueError(f"Missing reference cost for {benchmark.benchmark_id}")
        references[benchmark.benchmark_id.upper()] = float(score)
    return _validate_cost_map(references, required=True, label="reference costs")


def compute_target_budget(
    target_score: float,
    reference_costs: Mapping[str, float],
    current_costs: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Calculate single-task cost caps while holding other tasks fixed.

    Missing current costs are conservatively set to their reference baselines
    and explicitly listed as assumptions, never described as measurements.
    """
    if isinstance(target_score, bool) or not isinstance(target_score, (int, float)):
        raise ValueError("target_score must be numeric")
    target = float(target_score)
    if not math.isfinite(target) or target <= 0:
        raise ValueError("target_score must be finite and positive")

    references = _validate_cost_map(
        reference_costs, required=True, label="reference costs"
    )
    supplied = _validate_cost_map(
        current_costs if current_costs is not None else {},
        required=False,
        label="current costs",
    )
    assumed_baseline_tasks = [
        benchmark_id for benchmark_id in BENCHMARK_IDS if benchmark_id not in supplied
    ]
    current = {
        benchmark_id: supplied.get(benchmark_id, references[benchmark_id])
        for benchmark_id in BENCHMARK_IDS
    }

    current_score = geometric_mean_score(current, references)
    target_ratio_product = target**3
    target_cost_product = math.prod(references.values()) / target_ratio_product
    current_ratio_product = math.prod(
        references[benchmark_id] / current[benchmark_id]
        for benchmark_id in BENCHMARK_IDS
    )

    equal_share_caps = {
        benchmark_id: references[benchmark_id] / target
        for benchmark_id in BENCHMARK_IDS
    }
    per_task: dict[str, dict[str, float]] = {}
    for benchmark_id in BENCHMARK_IDS:
        other_ids = [item for item in BENCHMARK_IDS if item != benchmark_id]
        other_cost_product = math.prod(current[item] for item in other_ids)
        other_ratio_product = math.prod(
            references[item] / current[item] for item in other_ids
        )
        maximum_cost = target_cost_product / other_cost_product
        present_cost = current[benchmark_id]
        reduction_required = max(
            0.0, (present_cost - maximum_cost) / present_cost * 100.0
        )
        cost_headroom = max(
            0.0, (maximum_cost - present_cost) / present_cost * 100.0
        )
        per_task[benchmark_id] = {
            "current_cost": present_cost,
            "current_improvement_ratio": references[benchmark_id] / present_cost,
            "max_cost_if_other_tasks_hold": maximum_cost,
            "required_improvement_ratio_if_other_tasks_hold": (
                target_ratio_product / other_ratio_product
            ),
            "additional_cost_reduction_required_percent": reduction_required,
            "cost_headroom_percent": cost_headroom,
        }

    return {
        "schema_version": 1,
        "target_score": target,
        "target_ratio_product": target_ratio_product,
        "target_reference_cost_product": target_cost_product,
        "reference_costs": references,
        "reference_basis": (
            "Historical official measurements in config/benchmarks.yaml. "
            "Reproduce the reference artifacts with the current official "
            "verifier before treating these values as refreshed baselines."
        ),
        "current_costs": current,
        "current_costs_assumed_at_baseline": assumed_baseline_tasks,
        "current_score_from_supplied_costs_and_baseline_fallbacks": current_score,
        "current_improvement_ratio_product": current_ratio_product,
        "remaining_ratio_product_to_target": target_ratio_product / current_ratio_product,
        "equal_improvement_cost_caps": equal_share_caps,
        "per_task_cost_caps_with_other_tasks_held": per_task,
        "interpretation": (
            "Every supplied current cost must come from an official verifier "
            "run. Missing tasks use reference-baseline fallback. These values "
            "are algebraic budgets, not predicted or achieved scores."
        ),
    }


def parse_cost_argument(value: str) -> tuple[str, float]:
    """Parse BENCHMARK=OFFICIAL_COST from the CLI."""
    if "=" not in value:
        raise argparse.ArgumentTypeError("cost must use BENCHMARK=OFFICIAL_COST")
    benchmark_id, raw_cost = value.split("=", 1)
    if not benchmark_id.strip():
        raise argparse.ArgumentTypeError("cost benchmark name must not be empty")
    try:
        cost = float(raw_cost)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("official cost must be numeric") from exc
    if not math.isfinite(cost) or cost <= 0:
        raise argparse.ArgumentTypeError("official cost must be finite and positive")
    return benchmark_id.strip().upper(), cost


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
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
    parser.add_argument("--target-score", type=float, default=DEFAULT_TARGET_SCORE)
    parser.add_argument(
        "--cost",
        action="append",
        type=parse_cost_argument,
        default=[],
        metavar="BENCHMARK=OFFICIAL_COST",
        help="measured official cost; repeat once per benchmark",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    try:
        costs: dict[str, float] = {}
        for benchmark_id, cost in args.cost:
            if benchmark_id in costs:
                raise ValueError(f"Duplicate current cost for {benchmark_id}")
            costs[benchmark_id] = cost
        report = compute_target_budget(
            args.target_score, registry_reference_costs(), costs
        )
        if args.output:
            _atomic_json(args.output.expanduser().resolve(), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (OSError, ValueError, KeyError) as exc:
        print(f"Target budget not calculated: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
