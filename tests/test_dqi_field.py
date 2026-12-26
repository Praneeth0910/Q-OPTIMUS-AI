from __future__ import annotations

import random

import pytest

from evaluation.dqi_field import (
    DEFAULT_GF12_TABLES,
    FIELD_DEGREE,
    FIELD_MODULUS_POLYNOMIAL,
    FIELD_ORDER,
    FIELD_PRIMITIVE_ELEMENT,
    FIELD_SIZE,
    GF12LogTables,
    gf_add,
    gf_divide,
    gf_inverse,
    gf_multiply,
    gf_power,
    gf_square,
    is_irreducible_polynomial,
    is_primitive_element,
    validate_element,
)


def test_field_contract_and_modulus_irreducibility():
    assert FIELD_DEGREE == 12
    assert FIELD_SIZE == 4096
    assert FIELD_ORDER == 4095
    assert FIELD_MODULUS_POLYNOMIAL == 0x1053
    assert is_irreducible_polynomial(FIELD_MODULUS_POLYNOMIAL, FIELD_DEGREE)
    assert not is_irreducible_polynomial(0x1001, FIELD_DEGREE)


def test_alpha_is_primitive_and_generates_every_nonzero_element_once():
    assert is_primitive_element(FIELD_PRIMITIVE_ELEMENT)
    values = [
        gf_power(FIELD_PRIMITIVE_ELEMENT, exponent)
        for exponent in range(FIELD_ORDER)
    ]
    assert len(set(values)) == FIELD_ORDER
    assert set(values) == set(range(1, FIELD_SIZE))
    assert gf_power(FIELD_PRIMITIVE_ELEMENT, FIELD_ORDER) == 1


def test_all_nonzero_elements_have_exact_multiplicative_inverses():
    for element in range(1, FIELD_SIZE):
        inverse = gf_inverse(element)
        assert 0 < inverse < FIELD_SIZE
        assert gf_multiply(element, inverse) == 1
        assert gf_multiply(inverse, element) == 1


def test_field_identities_and_distributivity_on_deterministic_pairs():
    rng = random.Random(0xD012)
    for _ in range(2_000):
        left = rng.randrange(FIELD_SIZE)
        right = rng.randrange(FIELD_SIZE)
        third = rng.randrange(FIELD_SIZE)
        assert gf_add(left, right) == gf_add(right, left)
        assert gf_add(left, left) == 0
        assert gf_multiply(left, right) == gf_multiply(right, left)
        assert gf_multiply(left, 1) == left
        assert gf_multiply(left, 0) == 0
        assert gf_multiply(left, gf_add(right, third)) == (
            gf_add(
                gf_multiply(left, right),
                gf_multiply(left, third),
            )
        )
        assert gf_square(left) == gf_multiply(left, left)


def test_division_and_negative_power():
    for numerator, denominator in ((0, 7), (17, 3), (4095, 2048), (1, 1)):
        quotient = gf_divide(numerator, denominator)
        assert gf_multiply(quotient, denominator) == numerator
        assert gf_power(denominator, -1) == gf_inverse(denominator)


def test_log_tables_match_reference_arithmetic_for_all_elements_and_probes():
    tables = DEFAULT_GF12_TABLES
    assert len(tables.exponent) == 2 * FIELD_ORDER
    assert len(tables.logarithm) == FIELD_SIZE
    assert tables.logarithm[0] == -1
    assert tables.logarithm[1] == 0
    for left in range(FIELD_SIZE):
        assert tables.multiply(left, 1) == left
        assert tables.multiply(left, FIELD_PRIMITIVE_ELEMENT) == gf_multiply(
            left, FIELD_PRIMITIVE_ELEMENT
        )
    rng = random.Random(1205)
    for _ in range(2_000):
        left = rng.randrange(FIELD_SIZE)
        right = rng.randrange(FIELD_SIZE)
        assert tables.multiply(left, right) == gf_multiply(left, right)
        if left:
            assert tables.inverse(left) == gf_inverse(left)
        else:
            with pytest.raises(ZeroDivisionError):
                tables.inverse(left)


def test_tables_power_matches_reference():
    tables = DEFAULT_GF12_TABLES
    for value in range(FIELD_SIZE):
        for exponent in (0, 1, 2, 3, 7, 12, 70, 4094, 4095, 4096):
            assert tables.power(value, exponent) == gf_power(value, exponent)


@pytest.mark.parametrize("value", [True, False, -1, FIELD_SIZE, 1.0, "2"])
def test_invalid_field_elements_are_rejected(value):
    with pytest.raises((TypeError, ValueError)):
        validate_element(value)


def test_zero_inverse_and_divide_by_zero_are_rejected():
    with pytest.raises(ZeroDivisionError):
        gf_inverse(0)
    with pytest.raises(ZeroDivisionError):
        gf_divide(3, 0)
    with pytest.raises(ZeroDivisionError):
        gf_power(0, -1)


def test_invalid_exponents_are_rejected():
    with pytest.raises(TypeError):
        gf_power(2, True)


def test_non_primitive_candidate_is_rejected_by_table_builder():
    with pytest.raises(ValueError, match="not primitive"):
        GF12LogTables.build(0)
