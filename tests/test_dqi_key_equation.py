from __future__ import annotations

import random

import pytest

from evaluation.dqi_field import FIELD_ORDER, FIELD_SIZE
from evaluation.dqi_rs_model import (
    berlekamp_massey,
    compute_error_evaluator_polynomial,
    decode_syndromes,
    syndrome_sequence,
)
from evaluation.dqi_key_equation import (
    DqiKeyEquationSolution,
    solve_key_equation_eea,
)


@pytest.mark.parametrize("first_power", [0, 1])
@pytest.mark.parametrize("error_count", [0, 1, 2, 7, 20, 35])
def test_euclidean_solver_matches_berlekamp_massey_and_forney(
    first_power, error_count
):
    rng = random.Random(0xEEA70 + first_power * 100 + error_count)
    positions = rng.sample(range(FIELD_ORDER), error_count)
    errors = tuple(
        (position, rng.randrange(1, FIELD_SIZE))
        for position in positions
    )
    syndromes = syndrome_sequence(errors, first_power=first_power)

    solution = solve_key_equation_eea(
        syndromes,
        first_power=first_power,
    )
    locator_bm, complexity = berlekamp_massey(syndromes)
    evaluator_forney = compute_error_evaluator_polynomial(
        syndromes, locator_bm
    )
    decoded = decode_syndromes(
        syndromes,
        first_power=first_power,
    )

    assert isinstance(solution, DqiKeyEquationSolution)
    assert solution.locator_polynomial == locator_bm
    assert solution.error_evaluator_polynomial == evaluator_forney
    assert solution.locator_polynomial == decoded.locator_polynomial
    assert solution.error_evaluator_polynomial == decoded.error_evaluator_polynomial
    assert complexity == error_count
    assert solution.eea_iterations == error_count
    assert solution.error_positions == decoded.positions
    assert solution.error_magnitudes == decoded.magnitudes
    assert solution.first_power == first_power
    assert solution.key_equation_reconstructed is True


def test_euclidean_solution_has_constant_one_and_bounded_degrees():
    errors = ((0, 17), (17, 2048), (4094, 4095))
    syndromes = syndrome_sequence(errors)
    solution = solve_key_equation_eea(syndromes)

    assert solution.locator_polynomial[0] == 1
    assert len(solution.locator_polynomial) - 1 == 3
    assert len(solution.error_evaluator_polynomial) - 1 < 3


def test_euclidean_solver_rejects_sequence_over_capacity():
    rng = random.Random(0xEEA36)
    positions = rng.sample(range(FIELD_ORDER), 36)
    errors = tuple(
        (position, rng.randrange(1, FIELD_SIZE))
        for position in positions
    )
    syndromes = syndrome_sequence(errors)
    from evaluation.dqi_rs_model import DqiRsModelError

    with pytest.raises(DqiRsModelError, match="roots"):
        solve_key_equation_eea(syndromes)


def test_zero_sequence_and_zero_capacity():
    solution = solve_key_equation_eea((0,) * 70)
    assert solution.locator_polynomial == (1,)
    assert solution.error_evaluator_polynomial == ()
    assert solution.eea_iterations == 0

    with pytest.raises(ValueError, match="max_errors=0"):
        solve_key_equation_eea((1, 2, 3, 4), max_errors=0)


def test_solver_rejects_invalid_syndromes_and_capacity():
    with pytest.raises(ValueError, match="at least two"):
        solve_key_equation_eea((1,))
    with pytest.raises(ValueError, match="max_errors"):
        solve_key_equation_eea((1, 2, 3, 4), max_errors=3)
    with pytest.raises(TypeError, match="max_errors"):
        solve_key_equation_eea((1, 2, 3, 4), max_errors=True)
    with pytest.raises(TypeError, match="first_power"):
        solve_key_equation_eea((1, 2, 3, 4), first_power=True)
    with pytest.raises(ValueError):
        solve_key_equation_eea((1, 2, 3, 4), first_power=-1)
    with pytest.raises(ValueError):
        solve_key_equation_eea((1, 4096, 3, 4))
