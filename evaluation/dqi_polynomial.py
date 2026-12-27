"""Low-degree-first GF(2^12) polynomial operations for DQI models.

The zero polynomial is the empty tuple. Trailing zero coefficients are
removed, and every coefficient is validated against evaluation.dqi_field.
"""
from __future__ import annotations

from collections.abc import Iterable

from evaluation.dqi_field import (
    gf_inverse,
    gf_multiply,
    validate_element,
)

Polynomial = tuple[int, ...]


def normalize_polynomial(coefficients: Iterable[int]) -> Polynomial:
    """Validate coefficients and return a canonical low-degree-first tuple."""
    if isinstance(coefficients, (str, bytes)):
        raise TypeError("polynomial coefficients must be an iterable of integers")
    result = [
        validate_element(value, name="polynomial coefficient")
        for value in coefficients
    ]
    while result and result[-1] == 0:
        result.pop()
    return tuple(result)


def polynomial_degree(polynomial: Iterable[int]) -> int:
    """Return degree, or -1 for the zero polynomial."""
    return len(normalize_polynomial(polynomial)) - 1


def polynomial_add(
    left: Iterable[int],
    right: Iterable[int],
) -> Polynomial:
    """Add polynomials coefficient-wise in characteristic two."""
    a = normalize_polynomial(left)
    b = normalize_polynomial(right)
    length = max(len(a), len(b))
    result = [0] * length
    for index in range(length):
        result[index] = (
            (a[index] if index < len(a) else 0)
            ^ (b[index] if index < len(b) else 0)
        )
    return normalize_polynomial(result)


def polynomial_scale(
    polynomial: Iterable[int],
    scalar: int,
) -> Polynomial:
    """Multiply every coefficient by a field scalar."""
    coefficients = normalize_polynomial(polynomial)
    scalar = validate_element(scalar, name="scalar")
    if scalar == 0 or not coefficients:
        return ()
    return normalize_polynomial(
        gf_multiply(coefficient, scalar) for coefficient in coefficients
    )


def polynomial_multiply(
    left: Iterable[int],
    right: Iterable[int],
) -> Polynomial:
    """Multiply polynomials using convolution over GF(2^12)."""
    a = normalize_polynomial(left)
    b = normalize_polynomial(right)
    if not a or not b:
        return ()
    result = [0] * (len(a) + len(b) - 1)
    for left_index, left_value in enumerate(a):
        if left_value == 0:
            continue
        for right_index, right_value in enumerate(b):
            if right_value:
                result[left_index + right_index] ^= gf_multiply(
                    left_value, right_value
                )
    return normalize_polynomial(result)


def polynomial_divmod(
    dividend: Iterable[int],
    divisor: Iterable[int],
) -> tuple[Polynomial, Polynomial]:
    """Return quotient and remainder under exact polynomial long division."""
    remainder = list(normalize_polynomial(dividend))
    denominator = normalize_polynomial(divisor)
    if not denominator:
        raise ZeroDivisionError("polynomial division by the zero polynomial")
    if len(remainder) < len(denominator):
        return (), tuple(remainder)

    quotient = [0] * (len(remainder) - len(denominator) + 1)
    inverse_leading = gf_inverse(denominator[-1])
    while remainder and len(remainder) >= len(denominator):
        shift = len(remainder) - len(denominator)
        factor = gf_multiply(remainder[-1], inverse_leading)
        quotient[shift] ^= factor
        if factor:
            for index, coefficient in enumerate(denominator):
                remainder[shift + index] ^= gf_multiply(factor, coefficient)
        while remainder and remainder[-1] == 0:
            remainder.pop()
    return normalize_polynomial(quotient), tuple(remainder)


def polynomial_gcd(
    left: Iterable[int],
    right: Iterable[int],
) -> Polynomial:
    """Return the monic polynomial gcd."""
    a = normalize_polynomial(left)
    b = normalize_polynomial(right)
    while b:
        _, remainder = polynomial_divmod(a, b)
        a, b = b, remainder
    if not a:
        return ()
    return polynomial_scale(a, gf_inverse(a[-1]))


def polynomial_evaluate(
    polynomial: Iterable[int],
    point: int,
) -> int:
    """Evaluate a polynomial at a field element using Horner's rule."""
    coefficients = normalize_polynomial(polynomial)
    point = validate_element(point, name="point")
    accumulator = 0
    for coefficient in reversed(coefficients):
        accumulator = gf_multiply(accumulator, point) ^ coefficient
    return accumulator


def polynomial_derivative(polynomial: Iterable[int]) -> Polynomial:
    """Formal derivative in characteristic two."""
    coefficients = normalize_polynomial(polynomial)
    if len(coefficients) <= 1:
        return ()
    result = [0] * (len(coefficients) - 1)
    for degree in range(1, len(coefficients)):
        if degree & 1:
            result[degree - 1] = coefficients[degree]
    return normalize_polynomial(result)
