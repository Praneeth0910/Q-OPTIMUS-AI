"""Deterministic exhaustive evaluator for explicitly supplied INVSQRT designs.

This is a research harness, not an optimizer cost model. It reports numerical
feasibility and transparent architecture proxies; only the official verifier
can establish a candidate's competition cost.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

from evaluation.invsqrt_model import InvsqrtDesign, evaluate_full_domain

_DESIGN_FIELDS = {field.name for field in fields(InvsqrtDesign)}


def load_designs(path: Path) -> list[tuple[str, InvsqrtDesign]]:
    """Load named designs from JSON, rejecting unknown or ambiguous fields."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != {"designs"}:
        raise ValueError("design file must contain exactly one top-level 'designs' array")
    entries = payload["designs"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("'designs' must be a non-empty array")
    loaded: list[tuple[str, InvsqrtDesign]] = []
    names: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != {"name", "parameters"}:
            raise ValueError(f"designs[{index}] must contain exactly 'name' and 'parameters'")
        name, parameters = entry["name"], entry["parameters"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"designs[{index}].name must be a non-empty string")
        if name in names:
            raise ValueError(f"duplicate design name: {name}")
        if not isinstance(parameters, dict):
            raise ValueError(f"designs[{index}].parameters must be an object")
        unknown = set(parameters) - _DESIGN_FIELDS
        if unknown:
            raise ValueError(f"unknown parameters for {name}: {sorted(unknown)}")
        loaded.append((name, InvsqrtDesign(**parameters)))
        names.add(name)
    return loaded


def architecture_proxies(design: InvsqrtDesign) -> dict[str, int]:
    """Return transparent structural proxies, never an estimated gate/cost score."""
    # build_coefficient_table allocates one dense 2**address_bits array per
    # coefficient, including zero-filled addresses. Count the full allocation.
    table_entries = 2**design.address_bits
    return {
        "dense_coefficient_table_storage_bits_upper_bound": table_entries
        * sum(design.coefficient_widths),
        "horner_controlled_subtraction_terms": sum(
            len(design.used_delta_exponents(step)) for step in range(design.degree)
        ),
        "retained_phase_bits": design.output_fraction_bits - design.dropped_phase_bits,
    }


def pareto_design_names(records: list[dict[str, Any]]) -> list[str]:
    """Return numerically feasible designs not dominated on storage proxy and error."""
    feasible = [record for record in records if record["result"]["passed_model_gate"]]
    frontier: list[str] = []
    for candidate in feasible:
        c_storage = candidate["architecture_proxies"][
            "dense_coefficient_table_storage_bits_upper_bound"
        ]
        c_error = candidate["result"]["maximum_ratio"]
        dominated = any(
            other is not candidate
            and other["architecture_proxies"][
                "dense_coefficient_table_storage_bits_upper_bound"
            ] <= c_storage
            and other["result"]["maximum_ratio"] <= c_error
            and (
                other["architecture_proxies"][
                    "dense_coefficient_table_storage_bits_upper_bound"
                ] < c_storage
                or other["result"]["maximum_ratio"] < c_error
            )
            for other in feasible
        )
        if not dominated:
            frontier.append(candidate["name"])
    return sorted(frontier)


def run_design_sweep(
    designs: list[tuple[str, InvsqrtDesign]],
    *,
    chunk_size: int = 131_072,
    acceptance_margin: float = 0.985,
) -> dict[str, Any]:
    """Run the full valid input domain for every supplied design."""
    if not designs:
        raise ValueError("at least one design is required")
    names = [name for name, _ in designs]
    if len(names) != len(set(names)):
        raise ValueError("design names must be unique")
    records = []
    for name, design in designs:
        result = evaluate_full_domain(
            design, chunk_size=chunk_size, acceptance_margin=acceptance_margin
        )
        records.append(
            {
                "name": name,
                "design": asdict(design),
                "architecture_proxies": architecture_proxies(design),
                "result": asdict(result),
            }
        )
    records.sort(
        key=lambda record: (
            not record["result"]["passed_model_gate"],
            record["architecture_proxies"][
                "dense_coefficient_table_storage_bits_upper_bound"
            ],
            record["result"]["maximum_ratio"],
            record["name"],
        )
    )
    return {
        "schema_version": 1,
        "benchmark": "INVSQRT",
        "evaluation_domain": "all valid x in [1, 3133452]",
        "acceptance_margin": acceptance_margin,
        "chunk_size": chunk_size,
        "design_count": len(records),
        "model_gate_pass_count": sum(
            record["result"]["passed_model_gate"] for record in records
        ),
        "pareto_feasible_designs": pareto_design_names(records),
        "ranking_note": (
            "Ordering is by model-gate status, dense coefficient-table storage "
            "proxy, then worst error ratio. The proxy is not KickMix cost, "
            "Toffoli count, T-count, or official competition score."
        ),
        "records": records,
    }


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Write a complete JSON report atomically in the destination directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--designs", type=Path, required=True, help="JSON matrix of named designs")
    parser.add_argument("--output", type=Path, required=True, help="JSON report destination")
    parser.add_argument("--chunk-size", type=int, default=131_072)
    parser.add_argument("--acceptance-margin", type=float, default=0.985)
    args = parser.parse_args(argv)
    designs = load_designs(args.designs)
    report = run_design_sweep(
        designs, chunk_size=args.chunk_size, acceptance_margin=args.acceptance_margin
    )
    write_json_atomic(args.output, report)
    print(json.dumps({key: report[key] for key in (
        "design_count", "model_gate_pass_count", "pareto_feasible_designs"
    )}, indent=2))
    return 0 if report["model_gate_pass_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
