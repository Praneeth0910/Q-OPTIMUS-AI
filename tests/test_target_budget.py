from __future__ import annotations

import json
import math

import pytest

from evaluation.target_budget import (
    _atomic_json,
    compute_target_budget,
    parse_cost_argument,
)

REFERENCES = {
    "INVSQRT": 2_076_774.233715282,
    "DQI": 24_439_463_583_672.93,
    "DFTHCSOS": 3_355_599_588.3155375,
}


def test_equal_share_caps_for_owner_target_38_315():
    report = compute_target_budget(38.315, REFERENCES)

    assert report["target_ratio_product"] == pytest.approx(56_247.922905875)
    assert report["current_score_from_supplied_costs_and_baseline_fallbacks"] == pytest.approx(1.0)
    assert report["remaining_ratio_product_to_target"] == pytest.approx(56_247.922905875)
    assert report["equal_improvement_cost_caps"]["INVSQRT"] == pytest.approx(54_202.64214316)
    assert report["equal_improvement_cost_caps"]["DQI"] == pytest.approx(637_856_285_623.7225)
    assert report["equal_improvement_cost_caps"]["DFTHCSOS"] == pytest.approx(87_579_266.30081007)
    assert set(report["current_costs_assumed_at_baseline"]) == set(REFERENCES)


def test_missing_tasks_fall_back_to_reference_and_task_cap_moves():
    report = compute_target_budget(
        38.315,
        REFERENCES,
        {"INVSQRT": REFERENCES["INVSQRT"] / 40.0},
    )

    assert report["current_costs_assumed_at_baseline"] == ["DQI", "DFTHCSOS"]
    assert report["current_score_from_supplied_costs_and_baseline_fallbacks"] == pytest.approx(
        40.0 ** (1 / 3)
    )
    assert report["per_task_cost_caps_with_other_tasks_held"]["DQI"][
        "max_cost_if_other_tasks_hold"
    ] == pytest.approx(REFERENCES["DQI"] / (38.315**3 / 40.0))


def test_measured_costs_can_already_exceed_target():
    measured = {key: value / 50.0 for key, value in REFERENCES.items()}
    report = compute_target_budget(38.315, REFERENCES, measured)

    assert report["current_score_from_supplied_costs_and_baseline_fallbacks"] == pytest.approx(50.0)
    assert report["remaining_ratio_product_to_target"] < 1.0
    assert all(
        row["cost_headroom_percent"] > 0
        for row in report["per_task_cost_caps_with_other_tasks_held"].values()
    )


@pytest.mark.parametrize("target", [0, -1, math.inf, -math.inf, math.nan, True])
def test_rejects_invalid_target(target):
    with pytest.raises(ValueError, match="target_score"):
        compute_target_budget(target, REFERENCES)


@pytest.mark.parametrize("cost", [0, -1, math.inf, math.nan, True])
def test_rejects_invalid_reference_and_candidate_costs(cost):
    bad_references = dict(REFERENCES, INVSQRT=cost)
    with pytest.raises(ValueError):
        compute_target_budget(38.315, bad_references)
    with pytest.raises(ValueError):
        compute_target_budget(38.315, REFERENCES, {"DQI": cost})


def test_rejects_unknown_missing_and_duplicate_benchmarks():
    with pytest.raises(ValueError, match="Unknown benchmark"):
        compute_target_budget(38.315, REFERENCES, {"OTHER": 1.0})
    with pytest.raises(ValueError, match="missing"):
        compute_target_budget(38.315, {"INVSQRT": 1.0})
    with pytest.raises(ValueError, match="Duplicate benchmark"):
        compute_target_budget(
            38.315,
            {"INVSQRT": 1, "invsqrt": 2, "DQI": 3, "DFTHCSOS": 4},
        )


def test_cost_argument_parser():
    assert parse_cost_argument("invsqrt=123.5") == ("INVSQRT", 123.5)
    with pytest.raises(Exception):
        parse_cost_argument("INVSQRT=0")
    with pytest.raises(Exception):
        parse_cost_argument("INVSQRT=nan")


def test_atomic_report_output(tmp_path):
    destination = tmp_path / "nested" / "target.json"
    _atomic_json(destination, {"target": 38.315})
    assert json.loads(destination.read_text()) == {"target": 38.315}
    assert destination.read_text().endswith("\n")
    assert not list(destination.parent.glob(".target.json.*"))
