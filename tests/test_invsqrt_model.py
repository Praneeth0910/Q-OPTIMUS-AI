from __future__ import annotations

import numpy as np
import pytest

from evaluation.invsqrt_model import (
    MAX_X,
    InvsqrtDesign,
    build_coefficient_table,
    evaluate_full_domain,
    evaluate_integer_model,
    phase_units,
    reference_phase_and_tolerance,
)


def test_domain_and_design_validation():
    assert MAX_X == 3_133_452
    with pytest.raises(ValueError, match="degree"):
        InvsqrtDesign(degree=0)
    with pytest.raises(ValueError, match="degree"):
        InvsqrtDesign(degree=2, coefficient_widths=(24, 16))
    with pytest.raises(ValueError, match="one-dimensional"):
        evaluate_integer_model(InvsqrtDesign(), np.ones((2, 2), dtype=np.int64))
    with pytest.raises(ValueError, match="in"):
        evaluate_integer_model(InvsqrtDesign(), np.array([0, MAX_X + 1]))


def test_reference_is_integer_and_wraps_phase_modulo_one_turn():
    xs = np.array([1, 4, 16], dtype=np.int64)
    target, tolerance = reference_phase_and_tolerance(xs)
    assert target.dtype == np.uint64
    assert tolerance.dtype == np.uint64
    assert target[0] == 0
    assert target[1] == 1 << 63
    assert target[2] == 1 << 62
    assert np.all(tolerance > 0)


def test_coefficient_table_is_deterministic_and_quantized():
    design = InvsqrtDesign()
    first = build_coefficient_table(design)
    second = build_coefficient_table(design)
    assert len(first) == design.degree + 1
    assert all(np.array_equal(a, b) for a, b in zip(first, second))
    assert all(np.issubdtype(table.dtype, np.integer) for table in first)


def test_model_output_is_deterministic_and_phase_has_expected_width():
    design = InvsqrtDesign()
    xs = np.array([1, 2, 3, 17, 1024, MAX_X], dtype=np.int64)
    y1 = evaluate_integer_model(design, xs)
    assert np.array_equal(y1, evaluate_integer_model(design, xs))
    phase = phase_units(design, y1)
    assert phase.dtype == np.uint64
    assert phase.shape == xs.shape


def test_full_domain_runner_reports_all_inputs_and_margin():
    result = evaluate_full_domain(InvsqrtDesign(), chunk_size=250_000)
    assert result.valid_inputs == MAX_X
    assert 1 <= result.worst_x <= MAX_X
    assert result.maximum_ratio >= 0
    assert result.passed_model_gate == (result.maximum_ratio < 0.985)
