"""Classical GF(2^12) arithmetic for DQI research.

Elements use the competition polynomial-basis convention:
bit k is the coefficient of alpha**k, modulo
alpha**12 + alpha**6 + alpha**4 + alpha + 1 (0x1053).

This module is a classical mathematical oracle. It does not synthesize a
reversible circuit or establish official DQI verifier compatibility.
"""
from __future__ import annotations

from dataclasses import dataclass

FIELD_DEGREE = 12
FIELD_SIZE = 1 << FIELD_DEGREE
FIELD_ORDER = FIELD_SIZE - 1
FIELD_MASK = FIELD_SIZE - 1
FIELD_MODULUS_POLYNOMIAL = 0x1053
FIELD_REDUCTION_POLYNOMIAL = FIELD_MODULUS_POLYNOMIAL & FIELD_MASK
FIELD_PRIMITIVE_ELEMENT = 0x002
PRIME_FACTORS_OF_FIELD_ORDER = (3, 5, 7, 13)


def validate_element(value: int, *, name: str = "field element") -> int:
    """Return a valid 12-bit field element, rejecting bool and implicit casts."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value < FIELD_SIZE:
        raise ValueError(f"{name} must be in [0, {FIELD_SIZE - 1}]")
    return value


def gf_add(left: int, right: int) -> int:
    """Add two field elements (bitwise XOR in characteristic two)."""
    left = validate_element(left, name="left")
    right = validate_element(right, name="right")
    return left ^ right


def gf_multiply(left: int, right: int) -> int:
    """Multiply two polynomial-basis elements modulo 0x1053."""
    multiplicand = validate_element(left, name="left")
    multiplier = validate_element(right, name="right")
    product = 0
    while multiplier:
        if multiplier & 1:
            product ^= multiplicand
        multiplier >>= 1
        carry = multiplicand & (1 << (FIELD_DEGREE - 1))
        multiplicand = (multiplicand << 1) & FIELD_MASK
        if carry:
            multiplicand ^= FIELD_REDUCTION_POLYNOMIAL
    return product


def gf_square(value: int) -> int:
    """Square one field element."""
    return gf_multiply(value, value)


def gf_power(value: int, exponent: int) -> int:
    """Raise a field element to an integer exponent."""
    value = validate_element(value)
    if isinstance(exponent, bool) or not isinstance(exponent, int):
        raise TypeError("exponent must be an integer")
    if exponent < 0:
        if value == 0:
            raise ZeroDivisionError("zero cannot be raised to a negative power")
        return gf_power(gf_inverse(value), -exponent)
    result = 1
    base = value
    power = exponent
    while power:
        if power & 1:
            result = gf_multiply(result, base)
        base = gf_square(base)
        power >>= 1
    return result


def gf_inverse(value: int) -> int:
    """Return the multiplicative inverse; zero has no inverse."""
    value = validate_element(value)
    if value == 0:
        raise ZeroDivisionError("zero has no multiplicative inverse")
    return gf_power(value, FIELD_ORDER - 1)


def gf_divide(numerator: int, denominator: int) -> int:
    """Divide two field elements."""
    numerator = validate_element(numerator, name="numerator")
    denominator = validate_element(denominator, name="denominator")
    if denominator == 0:
        raise ZeroDivisionError("division by zero in GF(2^12)")
    return gf_multiply(numerator, gf_inverse(denominator))


def _binary_polynomial_remainder(dividend: int, divisor: int) -> int:
    if divisor <= 0:
        raise ValueError("binary polynomial divisor must be positive")
    divisor_degree = divisor.bit_length() - 1
    remainder = dividend
    while remainder and remainder.bit_length() - 1 >= divisor_degree:
        shift = remainder.bit_length() - 1 - divisor_degree
        remainder ^= divisor << shift
    return remainder


def _binary_polynomial_multiply(left: int, right: int) -> int:
    product = 0
    multiplicand = left
    multiplier = right
    while multiplier:
        if multiplier & 1:
            product ^= multiplicand
        multiplier >>= 1
        multiplicand <<= 1
    return product


def _binary_polynomial_gcd(left: int, right: int) -> int:
    while right:
        left, right = right, _binary_polynomial_remainder(left, right)
    return left


def is_irreducible_polynomial(polynomial: int, degree: int) -> bool:
    """Apply the Rabin irreducibility test over GF(2)."""
    if isinstance(polynomial, bool) or not isinstance(polynomial, int):
        raise TypeError("polynomial must be an integer bit mask")
    if isinstance(degree, bool) or not isinstance(degree, int):
        raise TypeError("degree must be an integer")
    if degree < 1 or polynomial.bit_length() - 1 != degree:
        return False
    if polynomial & 1 == 0:
        return False

    x = 0b10
    frobenius = x
    for _ in range(degree):
        squared = _binary_polynomial_multiply(frobenius, frobenius)
        frobenius = _binary_polynomial_remainder(squared, polynomial)
    if frobenius != x:
        return False

    distinct_prime_factors = {
        factor
        for factor in range(2, degree + 1)
        if degree % factor == 0
        and all(
            factor % candidate
            for candidate in range(2, int(factor**0.5) + 1)
        )
    }
    for factor in distinct_prime_factors:
        frobenius = x
        for _ in range(degree // factor):
            squared = _binary_polynomial_multiply(frobenius, frobenius)
            frobenius = _binary_polynomial_remainder(squared, polynomial)
        if _binary_polynomial_gcd(frobenius ^ x, polynomial) != 1:
            return False
    return True


def is_primitive_element(value: int) -> bool:
    """Return whether value generates the multiplicative group of GF(2^12)."""
    value = validate_element(value)
    if value == 0 or gf_power(value, FIELD_ORDER) != 1:
        return False
    return all(
        gf_power(value, FIELD_ORDER // factor) != 1
        for factor in PRIME_FACTORS_OF_FIELD_ORDER
    )


@dataclass(frozen=True)
class GF12LogTables:
    """Validated log/antilog tables for fast classical GF(2^12) products."""

    primitive_element: int
    exponent: tuple[int, ...]
    logarithm: tuple[int, ...]

    @classmethod
    def build(
        cls, primitive_element: int = FIELD_PRIMITIVE_ELEMENT
    ) -> "GF12LogTables":
        primitive_element = validate_element(
            primitive_element, name="primitive_element"
        )
        if not is_primitive_element(primitive_element):
            raise ValueError(
                f"{primitive_element} is not primitive in the configured field"
            )

        exponent = [0] * (2 * FIELD_ORDER)
        logarithm = [-1] * FIELD_SIZE
        value = 1
        for power in range(FIELD_ORDER):
            if logarithm[value] != -1:
                raise ArithmeticError(
                    "primitive-element cycle repeated before covering nonzero field"
                )
            exponent[power] = value
            logarithm[value] = power
            value = gf_multiply(value, primitive_element)

        if value != 1 or any(item < 0 for item in logarithm[1:]):
            raise ArithmeticError("log/antilog table does not cover the field")
        exponent[FIELD_ORDER:] = exponent[:FIELD_ORDER]
        return cls(
            primitive_element,
            tuple(exponent),
            tuple(logarithm),
        )

    def multiply(self, left: int, right: int) -> int:
        left = validate_element(left, name="left")
        right = validate_element(right, name="right")
        if left == 0 or right == 0:
            return 0
        return self.exponent[self.logarithm[left] + self.logarithm[right]]

    def inverse(self, value: int) -> int:
        value = validate_element(value)
        if value == 0:
            raise ZeroDivisionError("zero has no multiplicative inverse")
        return self.exponent[FIELD_ORDER - self.logarithm[value]]

    def power(self, value: int, exponent: int) -> int:
        value = validate_element(value)
        if isinstance(exponent, bool) or not isinstance(exponent, int):
            raise TypeError("exponent must be an integer")
        if exponent < 0:
            if value == 0:
                raise ZeroDivisionError("zero cannot be raised to a negative power")
            return self.power(self.inverse(value), -exponent)
        if exponent == 0:
            return 1
        if value == 0:
            return 0
        return self.exponent[
            (self.logarithm[value] * exponent) % FIELD_ORDER
        ]


DEFAULT_GF12_TABLES = GF12LogTables.build()
