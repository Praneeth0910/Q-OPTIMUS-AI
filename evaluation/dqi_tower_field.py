"""Deterministic GF(2^12) tower-field coordinates for DQI multiplier research.

The field is represented as GF(2^12) = GF((((2^3)^2)^2)).
The coordinate convention and construction are adapted from the MIT-licensed
Verifiable Quantum Circuit Compilation project by María Pérez Schmit.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Callable, Sequence

FIELD_DEGREE = 12
FIELD_SIZE = 1 << FIELD_DEGREE
FIELD_ORDER = FIELD_SIZE - 1
PRIME_FACTORS = (3, 5, 7, 13)

GF8_MODULUS = 0b1011  # u^3 + u + 1


def gf8_multiply(left: int, right: int) -> int:
    """Multiply in GF(2^3) with modulus u^3 + u + 1."""
    if not 0 <= left < 8 or not 0 <= right < 8:
        raise ValueError("GF(8) elements must be three-bit integers")
    product = 0
    multiplicand = left
    multiplier = right
    while multiplier:
        if multiplier & 1:
            product ^= multiplicand
        multiplier >>= 1
        multiplicand <<= 1
        if multiplicand & 8:
            multiplicand ^= GF8_MODULUS
    return product


def gf8_power(value: int, exponent: int) -> int:
    if not 0 <= value < 8 or exponent < 0:
        raise ValueError("invalid GF(8) power")
    result = 1
    base = value
    while exponent:
        if exponent & 1:
            result = gf8_multiply(result, base)
        base = gf8_multiply(base, base)
        exponent >>= 1
    return result


def gf8_trace(value: int) -> int:
    """Absolute trace GF(8) -> GF(2)."""
    squared = gf8_multiply(value, value)
    fourth = gf8_multiply(squared, squared)
    return value ^ squared ^ fourth


GF8_LAMBDA = next(
    candidate for candidate in range(1, 8) if gf8_trace(candidate) == 1
)


def gf64_multiply(left: int, right: int) -> int:
    """Multiply in GF(64) = GF(8)[v]/(v^2 + v + lambda)."""
    if not 0 <= left < 64 or not 0 <= right < 64:
        raise ValueError("GF(64) elements must be six-bit integers")
    x0, x1 = left & 7, left >> 3
    y0, y1 = right & 7, right >> 3
    p0 = gf8_multiply(x0, y0)
    p1 = gf8_multiply(x1, y1)
    p2 = gf8_multiply(x0 ^ x1, y0 ^ y1)
    low = p0 ^ gf8_multiply(GF8_LAMBDA, p1)
    high = p2 ^ p0
    return low | (high << 3)


def gf64_power(value: int, exponent: int) -> int:
    if not 0 <= value < 64 or exponent < 0:
        raise ValueError("invalid GF(64) power")
    result = 1
    base = value
    while exponent:
        if exponent & 1:
            result = gf64_multiply(result, base)
        base = gf64_multiply(base, base)
        exponent >>= 1
    return result


def gf64_trace(value: int) -> int:
    """Absolute trace GF(64) -> GF(2)."""
    result = 0
    term = value
    for _ in range(6):
        result ^= term
        term = gf64_multiply(term, term)
    return result


GF64_MU = next(
    candidate for candidate in range(1, 64) if gf64_trace(candidate) == 1
)


def gf4096_multiply(left: int, right: int) -> int:
    """Multiply tower coordinates in GF(4096)=GF(64)[w]/(w^2+w+mu)."""
    if not 0 <= left < FIELD_SIZE or not 0 <= right < FIELD_SIZE:
        raise ValueError("GF(4096) elements must be 12-bit integers")
    x0, x1 = left & 63, left >> 6
    y0, y1 = right & 63, right >> 6
    p0 = gf64_multiply(x0, y0)
    p1 = gf64_multiply(x1, y1)
    p2 = gf64_multiply(x0 ^ x1, y0 ^ y1)
    low = p0 ^ gf64_multiply(GF64_MU, p1)
    high = p2 ^ p0
    return low | (high << 6)


def gf4096_power(value: int, exponent: int) -> int:
    if not 0 <= value < FIELD_SIZE or exponent < 0:
        raise ValueError("invalid GF(4096) power")
    result = 1
    base = value
    while exponent:
        if exponent & 1:
            result = gf4096_multiply(result, base)
        base = gf4096_multiply(base, base)
        exponent >>= 1
    return result


def binary_matrix_apply(columns: Sequence[int], value: int) -> int:
    """Apply a GF(2)-linear matrix stored as output columns."""
    result = 0
    bit_index = 0
    remaining = value
    while remaining:
        if remaining & 1:
            result ^= int(columns[bit_index])
        remaining >>= 1
        bit_index += 1
    return result


def binary_matrix_inverse(columns: Sequence[int], degree: int) -> tuple[int, ...]:
    """Invert a nonsingular GF(2) matrix represented by its columns."""
    if len(columns) != degree:
        raise ValueError("matrix column count must equal degree")
    rows: list[tuple[int, int]] = []
    for row_index in range(degree):
        row = 0
        for column_index in range(degree):
            if (int(columns[column_index]) >> row_index) & 1:
                row |= 1 << column_index
        rows.append((row, 1 << row_index))

    for column in range(degree):
        pivot = next(
            (
                row_index
                for row_index in range(column, degree)
                if (rows[row_index][0] >> column) & 1
            ),
            None,
        )
        if pivot is None:
            raise ValueError("matrix is singular over GF(2)")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for row_index in range(degree):
            if row_index != column and (
                rows[row_index][0] >> column
            ) & 1:
                rows[row_index] = (
                    rows[row_index][0] ^ rows[column][0],
                    rows[row_index][1] ^ rows[column][1],
                )

    inverse_columns = [0] * degree
    for row_index in range(degree):
        for column_index in range(degree):
            if (rows[row_index][1] >> column_index) & 1:
                inverse_columns[column_index] |= 1 << row_index
    return tuple(inverse_columns)


def binary_row_times_matrix(row: int, columns: Sequence[int]) -> int:
    """Return row-vector times matrix (columns stored as bit masks)."""
    result = 0
    for column_index, column in enumerate(columns):
        if (row & int(column)).bit_count() & 1:
            result |= 1 << column_index
    return result


def _tower_primitive_element() -> int:
    return next(
        candidate
        for candidate in range(2, FIELD_SIZE)
        if all(
            gf4096_power(candidate, FIELD_ORDER // factor) != 1
            for factor in PRIME_FACTORS
        )
    )


def _primitive_polynomial_coefficients(
    primitive: int,
) -> int:
    powers = [1]
    for _ in range(FIELD_DEGREE):
        powers.append(gf4096_multiply(powers[-1], primitive))
    inverse = binary_matrix_inverse(powers[:FIELD_DEGREE], FIELD_DEGREE)
    return binary_matrix_apply(inverse, powers[FIELD_DEGREE])


@lru_cache(maxsize=4)
def tower_to_polynomial_basis(
    polynomial_multiply: Callable[[int, int], int],
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Return T/T^-1 between tower coordinates and a supplied polynomial basis.

    T columns map tower coordinate basis vectors to the polynomial-basis
    field. The caller supplies the multiplication routine for that target
    field, which lets this same tower construction be checked against the
    official GF(2^12) polynomial modulus rather than assuming a basis match.
    """
    primitive = _tower_primitive_element()
    minimal_coefficients = _primitive_polynomial_coefficients(primitive)

    def evaluate_minimal_polynomial(root: int) -> bool:
        accumulator = 0
        power = 1
        for bit_index in range(FIELD_DEGREE):
            if (minimal_coefficients >> bit_index) & 1:
                accumulator ^= power
            power = polynomial_multiply(power, root)
        return accumulator == power

    root = next(
        (
            candidate
            for candidate in range(2, FIELD_SIZE)
            if evaluate_minimal_polynomial(candidate)
        ),
        None,
    )
    if root is None:
        raise ArithmeticError(
            "the tower primitive polynomial has no root in the target field"
        )

    logarithms: dict[int, int] = {}
    value = 1
    for exponent in range(FIELD_ORDER):
        if value in logarithms:
            raise ArithmeticError("tower primitive element cycle repeated early")
        logarithms[value] = exponent
        value = gf4096_multiply(value, primitive)
    if value != 1:
        raise ArithmeticError("tower primitive element has an invalid order")

    transform = tuple(
        _pow_binary_field(root, logarithms[1 << bit], polynomial_multiply)
        for bit in range(FIELD_DEGREE)
    )
    inverse = binary_matrix_inverse(transform, FIELD_DEGREE)

    for index in range(FIELD_DEGREE):
        for other in range(FIELD_DEGREE):
            left_tower = 1 << index
            right_tower = 1 << other
            mapped_product = binary_matrix_apply(
                transform,
                gf4096_multiply(left_tower, right_tower),
            )
            mapped_left = binary_matrix_apply(transform, left_tower)
            mapped_right = binary_matrix_apply(transform, right_tower)
            expected_product = polynomial_multiply(mapped_left, mapped_right)
            if mapped_product != expected_product:
                raise ArithmeticError("tower-to-polynomial map is not a field isomorphism")

    return transform, inverse


def _pow_binary_field(
    base: int,
    exponent: int,
    multiply: Callable[[int, int], int],
) -> int:
    result = 1
    value = base
    remaining = exponent
    while remaining:
        if remaining & 1:
            result = multiply(result, value)
        value = multiply(value, value)
        remaining >>= 1
    return result
