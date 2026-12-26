from __future__ import annotations

import random

import pytest

from evaluation.dqi_field import gf_multiply
from evaluation.dqi_polynomial import (
    normalize_polynomial,
    polynomial_add,
    polynomial_degree,
    polynomial_derivative,
    polynomial_divmod,
    polynomial_evaluate,
    polynomial_gcd,
    polynomial_multiply,
    polynomial_scale,
)


def test_zero_and_trailing_zero_normalization():
    assert normalize_polynomial([]) == ()
    assert normalize_polynomial([0, 0, 0]) == ()
    assert normalize_polynomial([1, 2, 0, 0]) == (1, 2)
    assert polynomial_degree(()) == -1
    assert polynomial_degree([0, 0, 1]) == 2


def test_addition_is_xor_and_cancels_equal_polynomials():
    polynomial = (3, 17, 4095, 0, 0)
    assert polynomial_add(polynomial, ()) == (3, 17, 4095)
    assert polynomial_add(polynomial, polynomial) == ()


def test_multiplication_and_horner_evaluation_agree():
    left = (3, 8, 17)
    right = (1, 4)
    product = polynomial_multiply(left, right)
    assert product == (
        3,
        gf_multiply(3, 4) ^ 8,
        gf_multiply(8, 4) ^ 17,
        gf_multiply(17, 4),
    )
    for point in (0, 1, 2, 17, 4095):
        assert polynomial_evaluate(product, point) == gf_multiply(
            polynomial_evaluate(left, point),
            polynomial_evaluate(right, point),
        )


def test_division_reconstructs_deterministic_random_inputs():
    rng = random.Random(0xD1A1DE)
    for _ in range(100):
        divisor = tuple(
            rng.randrange(1, 4096) for _ in range(rng.randrange(1, 8))
        )
        quotient = tuple(
            rng.randrange(4096) for _ in range(rng.randrange(0, 8))
        )
        remainder = tuple(
            rng.randrange(4096) for _ in range(rng.randrange(0, len(divisor)))
        )
        dividend = polynomial_add(
            polynomial_multiply(divisor, quotient),
            remainder,
        )
        actual_quotient, actual_remainder = polynomial_divmod(
            dividend, divisor
        )
        assert actual_quotient == normalize_polynomial(quotient)
        assert actual_remainder == normalize_polynomial(remainder)
        assert len(actual_remainder) < len(normalize_polynomial(divisor))


def test_gcd_is_monic_and_divides_both_operands():
    common = (3, 8, 2)
    left = polynomial_multiply(common, (1, 2, 4))
    right = polynomial_multiply(common, (7, 9, 11))
    result = polynomial_gcd(left, right)
    assert result
    assert result[-1] == 1
    assert polynomial_divmod(left, result)[1] == ()
    assert polynomial_divmod(right, result)[1] == ()


def test_derivative_uses_characteristic_two_rule():
    assert polynomial_derivative((1, 2, 3, 4, 5, 6)) == (2, 0, 4, 0, 6)
    assert polynomial_derivative((9,)) == ()
    assert polynomial_derivative(()) == ()


def test_scale_and_bad_inputs():
    assert polynomial_scale((1, 2, 3), 0) == ()
    assert polynomial_scale((1, 2, 3), 1) == (1, 2, 3)
    with pytest.raises(ZeroDivisionError):
        polynomial_divmod((1, 2), ())
    with pytest.raises(TypeError):
        normalize_polynomial("abc")
    with pytest.raises(ValueError):
        normalize_polynomial((1, 4096))
