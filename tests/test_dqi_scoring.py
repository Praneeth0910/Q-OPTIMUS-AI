from __future__ import annotations

import math

import pytest

from evaluation.dqi_scoring import (
    DEFAULT_LOG2_DELTA,
    clopper_pearson_upper_bound,
    evaluate_dqi_cost,
    repetition_overhead,
)


def test_zero_failure_default_confidence_bound_matches_official_reference():
    epsilon = clopper_pearson_upper_bound(
        0, 102_400, log2_delta=DEFAULT_LOG2_DELTA
    )
    assert epsilon == pytest.approx(0.0008660587301657926, rel=1e-12)
    assert repetition_overhead(epsilon) == pytest.approx(
        1.1912604648115832, rel=1e-12
    )


def test_clopper_pearson_edge_cases_and_monotonicity():
    assert clopper_pearson_upper_bound(10, 10) == 1.0
    assert clopper_pearson_upper_bound(2, 10, log2_delta=0.0) == 0.2
    values = [
        clopper_pearson_upper_bound(errors, 1_000)
        for errors in (0, 1, 2, 5, 10, 25)
    ]
    assert values == sorted(values)


def test_dqi_cost_uses_qubits_squared_and_mean_toffoli_count():
    result = evaluate_dqi_cost(
        value_errors=0,
        phase_errors=0,
        verified_shots=102_400,
        qubits=1_811,
        mean_toffoli_count=966_684.0,
    )
    assert result.epsilon_plus == pytest.approx(0.0008660587301657926)
    assert result.repetition_factor == pytest.approx(1.1912604648115832)
    assert result.official_cost == pytest.approx(
        result.repetition_factor * (1_811**2) * 966_684.0
    )


@pytest.mark.parametrize(
    "errors,shots",
    [(-1, 10), (11, 10), (0, 0)],
)
def test_confidence_bound_rejects_invalid_counts(errors, shots):
    with pytest.raises(ValueError):
        clopper_pearson_upper_bound(errors, shots)


def test_official_rejection_boundary_is_enforced():
    with pytest.raises(ValueError, match="not below 1/16"):
        evaluate_dqi_cost(
            value_errors=100,
            phase_errors=0,
            verified_shots=100,
            qubits=100,
            mean_toffoli_count=1000,
        )


def test_repetition_factor_rejects_epsilon_outside_official_domain():
    for value in (-1.0, 1.0 / 16.0, math.nan, math.inf):
        with pytest.raises(ValueError):
            repetition_overhead(value)
