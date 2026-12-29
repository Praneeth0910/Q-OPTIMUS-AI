from __future__ import annotations

import random

import pytest

from evaluation.dqi_field import (
    DEFAULT_GF12_TABLES,
    FIELD_ORDER,
    FIELD_SIZE,
    FIELD_PRIMITIVE_ELEMENT,
)
from evaluation.dqi_polynomial import polynomial_multiply
from evaluation.dqi_rs_model import (
    DEFAULT_MAX_ERRORS,
    DEFAULT_SYNDROME_COUNT,
    DqiRsModelError,
    berlekamp_massey,
    decode_syndromes,
    find_error_positions,
    recover_error_magnitudes,
    syndrome_sequence,
)


@pytest.mark.parametrize("error_count", [0, 1, 2, 7, 20, 35])
def test_decode_synthetic_power_syndromes_exactly(error_count):
    rng = random.Random(9821 + error_count)
    positions = rng.sample(range(FIELD_ORDER), error_count)
    errors = tuple(
        (position, rng.randrange(1, FIELD_SIZE))
        for position in positions
    )
    syndromes = syndrome_sequence(errors)
    decoded = decode_syndromes(syndromes)

    assert decoded.error_count == error_count
    assert set(decoded.error_terms()) == set(errors)
    assert decoded.syndrome_count == DEFAULT_SYNDROME_COUNT
    assert decoded.reconstructed_all_syndromes is True
    assert decoded.first_power == 1
    assert syndrome_sequence(decoded.error_terms()) == syndromes


def test_locator_matches_product_of_one_plus_location_times_z():
    positions = (0, 7, 49, 2048)
    errors = tuple((position, position + 1) for position in positions)
    syndromes = syndrome_sequence(errors)
    locator, degree = berlekamp_massey(syndromes)

    expected = (1,)
    for position in positions:
        evaluation_point = DEFAULT_GF12_TABLES.power(
            FIELD_PRIMITIVE_ELEMENT, position
        )
        expected = polynomial_multiply(expected, (1, evaluation_point))

    assert degree == len(positions)
    assert locator == expected
    assert find_error_positions(locator) == positions


def test_magnitude_recovery_matches_known_positions():
    errors = ((4, 9), (17, 2048), (100, 4095))
    syndromes = syndrome_sequence(errors)
    positions = tuple(position for position, _ in errors)
    assert recover_error_magnitudes(syndromes, positions) == tuple(
        magnitude for _, magnitude in errors
    )


def test_nonzero_syndrome_with_more_than_half_capacity_is_rejected():
    rng = random.Random(0xBAD35)
    positions = rng.sample(range(FIELD_ORDER), DEFAULT_MAX_ERRORS + 1)
    errors = tuple(
        (position, rng.randrange(1, FIELD_SIZE))
        for position in positions
    )
    syndromes = syndrome_sequence(errors)
    with pytest.raises(DqiRsModelError):
        decode_syndromes(syndromes)


def test_unstructured_syndrome_sequence_is_not_accepted_without_root_match():
    syndromes = tuple((index * 173 + 19) % FIELD_SIZE for index in range(70))
    with pytest.raises(DqiRsModelError):
        decode_syndromes(syndromes)


def test_rejects_invalid_decoder_capacity_and_empty_syndromes():
    with pytest.raises(ValueError, match="at least one"):
        decode_syndromes(())
    with pytest.raises(ValueError, match="half"):
        decode_syndromes((1, 2, 3), max_errors=2)
    with pytest.raises(TypeError, match="max_errors"):
        decode_syndromes((1, 2), max_errors=True)


def test_rejects_duplicate_positions_and_invalid_error_terms():
    with pytest.raises(ValueError, match="duplicate"):
        syndrome_sequence(((1, 7), (1, 8)))
    with pytest.raises(ValueError, match="nonzero"):
        syndrome_sequence(((1, 0),))
    with pytest.raises(ValueError, match="position"):
        syndrome_sequence(((FIELD_ORDER, 1),))
    with pytest.raises(TypeError, match="position"):
        syndrome_sequence(((True, 1),))


def test_rejects_locator_with_wrong_constant_coefficient_or_root_count():
    with pytest.raises(ValueError, match="constant coefficient"):
        find_error_positions((2, 1))
    with pytest.raises(DqiRsModelError, match="roots"):
        find_error_positions((1, 3, 1))


def test_zero_syndromes_decode_to_empty_error_pattern():
    decoded = decode_syndromes((0,) * DEFAULT_SYNDROME_COUNT)
    assert decoded.positions == ()
    assert decoded.magnitudes == ()
    assert decoded.locator_polynomial == (1,)
    assert decoded.reconstructed_all_syndromes is True


def test_first_power_zero_and_one_conventions_both_decode_exactly():
    errors = ((5, 17), (99, 2031), (4094, 4095))
    for first_power in (0, 1):
        syndromes = syndrome_sequence(errors, first_power=first_power)
        decoded = decode_syndromes(syndromes, first_power=first_power)
        assert set(decoded.error_terms()) == set(errors)
        assert decoded.first_power == first_power


def test_dqi_phase_parity_uses_bitwise_inner_product_of_error_and_mask_words():
    from evaluation.dqi_rs_model import measurement_phase_parity

    masks = [0] * FIELD_ORDER
    masks[4] = 0b0101
    masks[17] = 0b0011
    errors = ((4, 0b1011), (17, 0b0111))
    # popcount(1001) + popcount(0011) = 1 + 2 = 3 (odd)
    assert measurement_phase_parity(errors, masks) == 1
    masks[17] = 0b0100
    # popcount(0001) + popcount(0100) = 1 + 1 = 2 (even)
    assert measurement_phase_parity(errors, masks) == 0


def test_phase_parity_rejects_wrong_mask_count_and_duplicate_positions():
    from evaluation.dqi_rs_model import measurement_phase_parity

    with pytest.raises(ValueError, match="exactly"):
        measurement_phase_parity((), (0, 1))
    with pytest.raises(ValueError, match="duplicate"):
        measurement_phase_parity(((1, 3), (1, 4)), (0,) * FIELD_ORDER)
