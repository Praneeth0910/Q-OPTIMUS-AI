from __future__ import annotations

import random

from evaluation.dqi_field import FIELD_ORDER, FIELD_SIZE, gf_inverse, gf_multiply
from evaluation.dqi_rs_model import decode_syndromes, syndrome_sequence
from ..model import gf


def test_v4_classical_field_matches_repository_field_on_all_basis_pairs():
    for left_bit in range(12):
        for right_bit in range(12):
            left = 1 << left_bit
            right = 1 << right_bit
            assert gf.mul(left, right) == gf_multiply(left, right)


def test_v4_classical_inverse_matches_repository_for_every_nonzero_element():
    for value in range(1, FIELD_SIZE):
        assert gf.inv(value) == gf_inverse(value)
        assert gf.mul(value, gf.inv(value)) == 1
    assert gf.inv(0) == 0


def test_v4_sampler_uses_first_power_syndromes_and_same_locator_polynomial():
    rng = random.Random(0xV412)
    for weight in (0, 1, 2, 7, 20, 35):
        positions = rng.sample(range(FIELD_ORDER), weight)
        errors = tuple(
            (position, rng.randrange(1, FIELD_SIZE))
            for position in positions
        )
        actual_syndromes, actual_locator, _, _ = gf.sample(
            rng,
            weight=weight,
        ) if False else (None, None, None, None)
        # Build the same sparse error through the model's own deterministic
        # generator, then use the repository syndrome oracle as the cross-check.
        syndromes, locator, sampled_positions, sampled_values = gf.sample(
            rng,
            weight=weight,
        )
        terms = tuple(
            (int(position), int(value))
            for position, value in zip(sampled_positions, sampled_values)
        )
        assert tuple(syndromes) == syndrome_sequence(terms)
        decoded = decode_syndromes(syndromes)
        assert set(decoded.error_terms()) == set(terms)
        assert tuple(locator) == decoded.locator_polynomial
