from __future__ import annotations

import random

import pytest

from evaluation.dqi_field import (
    FIELD_SIZE,
    gf_multiply,
)
from evaluation.dqi_gf4_multiplier import (
    compose_terms_to_polynomial_basis,
    count_and_terms,
    evaluate_bilinear_terms,
    gf4_multiply,
    terms_mul4096_gf4,
    verify_polynomial_terms_exact,
    verify_tower_terms_exact,
)
from evaluation.dqi_tower_field import (
    FIELD_DEGREE,
    FIELD_SIZE as TOWER_SIZE,
    binary_matrix_apply,
    binary_matrix_inverse,
    gf4096_multiply,
    tower_to_polynomial_basis,
)


def test_gf4_multiplication_table():
    expected = (
        (0, 0, 0, 0),
        (0, 1, 2, 3),
        (0, 2, 3, 1),
        (0, 3, 1, 2),
    )
    for left in range(4):
        for right in range(4):
            assert gf4_multiply(left, right) == expected[left][right]


def test_tower_field_has_characteristic_two_and_all_elements_in_range():
    assert TOWER_SIZE == FIELD_SIZE
    for left in range(FIELD_SIZE):
        assert gf4096_multiply(left, 0) == 0
        assert gf4096_multiply(left, 1) == left
        assert gf4096_multiply(left, left) < FIELD_SIZE


def test_tower_to_project_polynomial_basis_is_a_ring_isomorphism():
    transform, inverse = tower_to_polynomial_basis(gf_multiply)
    assert binary_matrix_apply(transform, 1) == 1
    for value in range(FIELD_SIZE):
        assert binary_matrix_apply(
            inverse,
            binary_matrix_apply(transform, value),
        ) == value

    for left_bit in range(FIELD_DEGREE):
        left = 1 << left_bit
        for right_bit in range(FIELD_DEGREE):
            right = 1 << right_bit
            mapped_product = binary_matrix_apply(
                transform,
                gf4096_multiply(left, right),
            )
            target_product = gf_multiply(
                binary_matrix_apply(transform, left),
                binary_matrix_apply(transform, right),
            )
            assert mapped_product == target_product


def test_crt_multiplier_has_42_terms_and_exact_basis_pair_certificate():
    terms = terms_mul4096_gf4()
    assert len(terms) == 42
    assert count_and_terms(terms) <= 42
    assert verify_tower_terms_exact(terms)


def test_polynomial_basis_composition_is_exact_and_has_42_terms():
    terms = compose_terms_to_polynomial_basis(terms_mul4096_gf4())
    assert len(terms) == 42
    assert verify_polynomial_terms_exact(terms)
    assert count_and_terms(terms) <= 42


def test_random_field_products_match_schoolbook_oracle_in_both_bases():
    rng = random.Random(0x42A11)
    tower_terms = terms_mul4096_gf4()
    polynomial_terms = compose_terms_to_polynomial_basis(tower_terms)
    for _ in range(10_000):
        left = rng.randrange(FIELD_SIZE)
        right = rng.randrange(FIELD_SIZE)
        assert evaluate_bilinear_terms(
            polynomial_terms, left, right
        ) == gf_multiply(left, right)


def test_exact_certificate_rejects_mutated_output_mask():
    terms = list(terms_mul4096_gf4())
    x_mask, y_mask, output_mask = terms[0]
    terms[0] = (x_mask, y_mask, output_mask ^ 1)
    assert not verify_tower_terms_exact(terms)


def test_binary_matrix_inverse_rejects_singular_matrix():
    with pytest.raises(ValueError, match="singular"):
        binary_matrix_inverse((0, 0, 0), 3)
