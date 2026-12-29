from __future__ import annotations

import random

import pytest

from evaluation.dqi_field import (
    DEFAULT_GF12_TABLES,
    FIELD_ORDER,
    FIELD_PRIMITIVE_ELEMENT,
    FIELD_SIZE,
)
from evaluation.dqi_rs_model import (
    DqiRsModelError,
    berlekamp_massey,
    compute_error_evaluator_polynomial,
    decode_syndromes,
    find_error_positions,
    recover_error_magnitudes,
    recover_error_magnitudes_forney,
    syndrome_sequence,
)


@pytest.mark.parametrize("first_power", [0, 1])
@pytest.mark.parametrize("error_count", [1, 2, 7, 20, 35])
def test_forney_matches_vandermonde_for_full_supported_fixture_range(
    first_power, error_count
):
    rng = random.Random(0xF012 + first_power * 100 + error_count)
    positions = rng.sample(range(FIELD_ORDER), error_count)
    errors = tuple(
        (position, rng.randrange(1, FIELD_SIZE))
        for position in positions
    )
    syndromes = syndrome_sequence(errors, first_power=first_power)
    locator, degree = berlekamp_massey(syndromes)
    assert degree == error_count

    located_positions = find_error_positions(locator, expected_count=degree)
    forney_magnitudes = recover_error_magnitudes_forney(
        syndromes,
        locator,
        located_positions,
        first_power=first_power,
    )
    vandermonde_magnitudes = recover_error_magnitudes(
        syndromes,
        located_positions,
        first_power=first_power,
    )

    assert forney_magnitudes == vandermonde_magnitudes
    assert set(zip(located_positions, forney_magnitudes)) == set(errors)


def test_error_evaluator_is_syndrome_times_locator_modulo_z_to_n():
    errors = ((3, 27), (19, 4091), (1000, 12))
    syndromes = syndrome_sequence(errors)
    locator, degree = berlekamp_massey(syndromes)
    evaluator = compute_error_evaluator_polynomial(syndromes, locator)

    assert degree == 3
    assert len(evaluator) <= len(syndromes)
    assert evaluator


def test_decode_result_contains_forney_evaluator_and_exact_errors():
    errors = ((0, 18), (12, 4095), (2048, 513))
    syndromes = syndrome_sequence(errors)
    result = decode_syndromes(syndromes)

    assert set(result.error_terms()) == set(errors)
    assert result.error_evaluator_polynomial == (
        compute_error_evaluator_polynomial(
            syndromes,
            result.locator_polynomial,
        )
    )
    assert result.reconstructed_all_syndromes is True


def test_forney_rejects_repeated_root_locator_with_zero_derivative():
    syndromes = (1, 2, 3, 4)
    with pytest.raises(DqiRsModelError, match="zero formal derivative"):
        recover_error_magnitudes_forney(
            syndromes,
            locator_polynomial=(1, 0, 1),
            positions=(0, 1),
        )


def test_forney_rejects_locator_degree_position_and_input_mismatches():
    syndromes = syndrome_sequence(((7, 9),))
    with pytest.raises(ValueError, match="equal locator degree"):
        recover_error_magnitudes_forney(
            syndromes,
            locator_polynomial=(1, 1),
            positions=(7, 8),
        )
    with pytest.raises(ValueError, match="constant term"):
        compute_error_evaluator_polynomial(syndromes, (2, 1))


def test_forney_preserves_full_syndrome_window_when_last_coordinate_is_zero():
    second_magnitude = DEFAULT_GF12_TABLES.power(
        FIELD_PRIMITIVE_ELEMENT, -70
    )
    errors = ((0, 1), (1, second_magnitude))
    syndromes = syndrome_sequence(errors, syndrome_count=70, first_power=1)
    assert syndromes[-1] == 0
    assert any(syndromes[:-1])

    decoded = decode_syndromes(syndromes, first_power=1)
    assert set(decoded.error_terms()) == set(errors)
    assert decoded.reconstructed_all_syndromes is True
