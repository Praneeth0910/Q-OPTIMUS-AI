from __future__ import annotations

import json

import pytest

from evaluation.invsqrt_model import InvsqrtDesign, InvsqrtErrorResult
from evaluation.invsqrt_search import (
    architecture_proxies,
    load_designs,
    pareto_design_names,
    run_design_sweep,
    write_json_atomic,
)


def test_load_designs_rejects_unknown_and_duplicate_fields(tmp_path):
    path = tmp_path / "designs.json"
    path.write_text(
        json.dumps(
            {"designs": [{"name": "a", "parameters": {"address_bits": 9, "not_a_parameter": 1}}]}
        )
    )
    with pytest.raises(ValueError, match="unknown parameters"):
        load_designs(path)

    path.write_text(
        json.dumps(
            {
                "designs": [
                    {"name": "same", "parameters": {}},
                    {"name": "same", "parameters": {}},
                ]
            }
        )
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_designs(path)


def test_architecture_proxies_are_explicit_structural_counts():
    design = InvsqrtDesign()
    proxy = architecture_proxies(design)
    assert proxy["dense_coefficient_table_storage_bits_upper_bound"] == 512 * (30 + 22 + 13)
    assert proxy["horner_controlled_subtraction_terms"] == 26
    assert proxy["retained_phase_bits"] == design.output_fraction_bits


def test_pareto_frontier_only_contains_feasible_nondominated_designs():
    def record(name, storage, error, passed=True):
        return {
            "name": name,
            "architecture_proxies": {
                "dense_coefficient_table_storage_bits_upper_bound": storage
            },
            "result": {"maximum_ratio": error, "passed_model_gate": passed},
        }

    records = [
        record("small-best", 100, 0.90),
        record("dominated", 120, 0.95),
        record("large-accurate", 150, 0.80),
        record("failed", 50, 0.10, False),
    ]
    assert pareto_design_names(records) == ["large-accurate", "small-best"]


def test_sweep_runs_each_design_and_writes_atomic_report(tmp_path, monkeypatch):
    import evaluation.invsqrt_search as search

    seen = []

    def fake_evaluate(design, *, chunk_size, acceptance_margin):
        seen.append(design)
        return InvsqrtErrorResult(
            maximum_ratio=0.8,
            worst_x=42,
            valid_inputs=3_133_452,
            tolerance_margin=0.2,
            passed_model_gate=True,
        )

    monkeypatch.setattr(search, "evaluate_full_domain", fake_evaluate)
    report = run_design_sweep(
        [("seed", InvsqrtDesign()), ("alt", InvsqrtDesign(address_bits=10))],
        chunk_size=123,
        acceptance_margin=0.985,
    )
    assert len(seen) == 2
    assert report["model_gate_pass_count"] == 2
    assert report["pareto_feasible_designs"]
    destination = tmp_path / "nested" / "report.json"
    write_json_atomic(destination, report)
    assert json.loads(destination.read_text())["design_count"] == 2
    assert not list(destination.parent.glob(".report.json.*"))


def test_sweep_requires_unique_nonempty_designs():
    with pytest.raises(ValueError, match="at least one"):
        run_design_sweep([])
    with pytest.raises(ValueError, match="unique"):
        run_design_sweep([("same", InvsqrtDesign()), ("same", InvsqrtDesign())])
