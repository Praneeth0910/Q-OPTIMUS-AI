"""Classical Reed-Solomon power-syndrome model for DQI research.

This module models the DQI syndrome convention:
S_i = sum_j e_j * alpha**((i + 1) * j).
It implements Berlekamp-Massey, locator root search and error-magnitude
recovery. It does not synthesize a reversible circuit or replace the verifier.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from evaluation.dqi_field import (
    DEFAULT_GF12_TABLES,
    FIELD_ORDER,
    FIELD_PRIMITIVE_ELEMENT,
    GF12LogTables,
    gf_divide,
    validate_element,
)
from evaluation.dqi_polynomial import (
    Polynomial,
    normalize_polynomial,
    polynomial_derivative,
    polynomial_multiply,
)

DEFAULT_SYNDROME_COUNT = 70
DEFAULT_MAX_ERRORS = DEFAULT_SYNDROME_COUNT // 2


class DqiRsModelError(ValueError):
    """Raised when a syndrome sequence is not decodable in this model."""


@dataclass(frozen=True)
class DqiRsDecodeResult:
    """Decoded error pattern and its exact classical reconstruction evidence."""

    positions: tuple[int, ...]
    magnitudes: tuple[int, ...]
    locator_polynomial: Polynomial
    error_evaluator_polynomial: Polynomial
    syndrome_count: int
    reconstructed_all_syndromes: bool
    first_power: int

    @property
    def error_count(self) -> int:
        return len(self.positions)

    def error_terms(self) -> tuple[tuple[int, int], ...]:
        return tuple(zip(self.positions, self.magnitudes))


def _validate_position(position: int) -> int:
    if isinstance(position, bool) or not isinstance(position, int):
        raise TypeError("error position must be an integer")
    if not 0 <= position < FIELD_ORDER:
        raise ValueError(f"error position must be in [0, {FIELD_ORDER - 1}]")
    return position


def _validate_syndrome_count(syndrome_count: int) -> int:
    if isinstance(syndrome_count, bool) or not isinstance(syndrome_count, int):
        raise TypeError("syndrome_count must be an integer")
    if not 1 <= syndrome_count <= FIELD_ORDER:
        raise ValueError(f"syndrome_count must be in [1, {FIELD_ORDER}]")
    return syndrome_count


def _validate_first_power(first_power: int) -> int:
    if isinstance(first_power, bool) or not isinstance(first_power, int):
        raise TypeError("first_power must be an integer")
    if first_power < 0:
        raise ValueError("first_power must be non-negative")
    return first_power


def syndrome_sequence(
    errors: Iterable[tuple[int, int]],
    *,
    syndrome_count: int = DEFAULT_SYNDROME_COUNT,
    first_power: int = 1,
    tables: GF12LogTables = DEFAULT_GF12_TABLES,
) -> tuple[int, ...]:
    """Encode sparse errors as DQI-style consecutive power syndromes.

    S_i = sum_j e_j * alpha**((i + first_power) * position_j).
    The default first_power=1 matches the DQI verifier's S_0..S_69
    coordinate convention. Set first_power=0 for a zeroth-power RS fixture.
    Positions must be distinct and magnitudes non-zero.
    """
    syndrome_count = _validate_syndrome_count(syndrome_count)
    first_power = _validate_first_power(first_power)
    accumulated = [0] * syndrome_count
    seen_positions: set[int] = set()

    for term in errors:
        if not isinstance(term, (tuple, list)) or len(term) != 2:
            raise ValueError("each error term must be a (position, magnitude) pair")
        position = _validate_position(term[0])
        magnitude = validate_element(term[1], name="error magnitude")
        if magnitude == 0:
            raise ValueError("error magnitudes must be nonzero")
        if position in seen_positions:
            raise ValueError(f"duplicate error position: {position}")
        seen_positions.add(position)

        evaluation_point = tables.power(FIELD_PRIMITIVE_ELEMENT, position)
        contribution = tables.multiply(
            magnitude, tables.power(evaluation_point, first_power)
        )
        for syndrome_index in range(syndrome_count):
            accumulated[syndrome_index] ^= contribution
            contribution = tables.multiply(contribution, evaluation_point)

    return tuple(accumulated)


def measurement_phase_parity(
    errors: Iterable[tuple[int, int]],
    measurement_masks: Iterable[int],
    *,
    expected_positions: int = FIELD_ORDER,
) -> int:
    """Return sum_j popcount(error_j AND M_j) modulo two.

    The mask sequence has one 12-bit field-element word for each expected
    codeword position (4,095 for the competition benchmark).
    """
    masks = tuple(
        validate_element(mask, name="measurement mask")
        for mask in measurement_masks
    )
    if (
        isinstance(expected_positions, bool)
        or not isinstance(expected_positions, int)
        or expected_positions <= 0
    ):
        raise ValueError("expected_positions must be a positive integer")
    if len(masks) != expected_positions:
        raise ValueError(
            f"measurement_masks must contain exactly {expected_positions} entries"
        )

    parity = 0
    seen_positions: set[int] = set()
    for term in errors:
        if not isinstance(term, (tuple, list)) or len(term) != 2:
            raise ValueError("each error term must be a (position, magnitude) pair")
        position = _validate_position(term[0])
        magnitude = validate_element(term[1], name="error magnitude")
        if magnitude == 0:
            raise ValueError("error magnitudes must be nonzero")
        if position in seen_positions:
            raise ValueError(f"duplicate error position: {position}")
        seen_positions.add(position)
        parity ^= (magnitude & masks[position]).bit_count() & 1
    return parity


def berlekamp_massey(
    syndromes: Iterable[int],
    *,
    tables: GF12LogTables = DEFAULT_GF12_TABLES,
) -> tuple[Polynomial, int]:
    """Return the minimal connection polynomial and its linear complexity.

    Coefficients are in ascending degree order. The result C satisfies
    S_n + C_1*S_(n-1) + ... + C_L*S_(n-L) = 0 after the transient prefix.
    """
    samples = tuple(
        validate_element(value, name="syndrome") for value in syndromes
    )
    if not samples:
        raise ValueError("at least one syndrome is required")

    count = len(samples)
    connection = [0] * (count + 1)
    previous = [0] * (count + 1)
    connection[0] = 1
    previous[0] = 1
    complexity = 0
    displacement = 1
    last_discrepancy = 1

    for sample_index in range(count):
        discrepancy = samples[sample_index]
        for coefficient_index in range(1, complexity + 1):
            discrepancy ^= tables.multiply(
                connection[coefficient_index],
                samples[sample_index - coefficient_index],
            )

        if discrepancy == 0:
            displacement += 1
            continue

        saved_connection = connection.copy()
        scale = tables.multiply(
            discrepancy,
            tables.inverse(last_discrepancy),
        )
        for previous_index in range(count + 1 - displacement):
            previous_coefficient = previous[previous_index]
            if previous_coefficient:
                target_index = previous_index + displacement
                connection[target_index] ^= tables.multiply(
                    scale, previous_coefficient
                )

        if 2 * complexity <= sample_index:
            complexity = sample_index + 1 - complexity
            previous = saved_connection
            last_discrepancy = discrepancy
            displacement = 1
        else:
            displacement += 1

    polynomial = normalize_polynomial(connection[: complexity + 1])
    if len(polynomial) != complexity + 1 or polynomial[0] != 1:
        raise ArithmeticError("Berlekamp-Massey produced a malformed connection polynomial")
    return polynomial, complexity


def _evaluate_polynomial(
    polynomial: Polynomial,
    point: int,
    tables: GF12LogTables,
) -> int:
    accumulator = 0
    for coefficient in reversed(polynomial):
        accumulator = (
            tables.multiply(accumulator, point) ^ coefficient
        )
    return accumulator


def find_error_positions(
    locator_polynomial: Iterable[int],
    *,
    expected_count: int | None = None,
    tables: GF12LogTables = DEFAULT_GF12_TABLES,
) -> tuple[int, ...]:
    """Find roots at inverse evaluation points alpha**(-position)."""
    locator = normalize_polynomial(locator_polynomial)
    if not locator:
        raise ValueError("locator polynomial must not be zero")
    if locator[0] != 1:
        raise ValueError("locator polynomial must have constant coefficient one")
    degree = len(locator) - 1
    if expected_count is not None:
        if isinstance(expected_count, bool) or not isinstance(expected_count, int):
            raise TypeError("expected_count must be an integer")
        if expected_count < 0:
            raise ValueError("expected_count must be non-negative")
        if degree != expected_count:
            raise ValueError(
                f"locator degree {degree} differs from expected count {expected_count}"
            )

    roots = []
    for position in range(FIELD_ORDER):
        inverse_evaluation_point = tables.power(
            FIELD_PRIMITIVE_ELEMENT,
            (FIELD_ORDER - position) % FIELD_ORDER,
        )
        if _evaluate_polynomial(
            locator, inverse_evaluation_point, tables
        ) == 0:
            roots.append(position)

    if len(roots) != degree:
        raise DqiRsModelError(
            f"locator degree {degree} has {len(roots)} roots on the "
            "configured nonzero evaluation set"
        )
    return tuple(roots)


def _solve_field_linear_system(
    matrix: list[list[int]],
    right_hand_side: list[int],
    *,
    tables: GF12LogTables,
) -> tuple[int, ...]:
    """Solve a square field matrix by deterministic Gauss-Jordan elimination."""
    size = len(right_hand_side)
    if len(matrix) != size or any(len(row) != size for row in matrix):
        raise ValueError("field linear system must be square")
    if size == 0:
        return ()

    augmented = [
        [
            validate_element(value, name="matrix coefficient")
            for value in row
        ]
        + [validate_element(right_hand_side[index], name="right-hand side")]
        for index, row in enumerate(matrix)
    ]

    for column in range(size):
        pivot = next(
            (
                row_index
                for row_index in range(column, size)
                if augmented[row_index][column] != 0
            ),
            None,
        )
        if pivot is None:
            raise DqiRsModelError("singular error-magnitude Vandermonde system")
        if pivot != column:
            augmented[column], augmented[pivot] = (
                augmented[pivot],
                augmented[column],
            )

        pivot_inverse = tables.inverse(augmented[column][column])
        for index in range(column, size + 1):
            augmented[column][index] = tables.multiply(
                augmented[column][index], pivot_inverse
            )

        for row_index in range(size):
            if row_index == column:
                continue
            factor = augmented[row_index][column]
            if factor == 0:
                continue
            for index in range(column, size + 1):
                augmented[row_index][index] ^= tables.multiply(
                    factor, augmented[column][index]
                )

    return tuple(augmented[row][size] for row in range(size))


def recover_error_magnitudes(
    syndromes: Iterable[int],
    positions: Iterable[int],
    *,
    first_power: int = 1,
    tables: GF12LogTables = DEFAULT_GF12_TABLES,
) -> tuple[int, ...]:
    """Recover nonzero amplitudes from the first L offset Vandermonde equations."""
    samples = tuple(validate_element(value, name="syndrome") for value in syndromes)
    first_power = _validate_first_power(first_power)
    checked_positions = tuple(_validate_position(item) for item in positions)
    if len(set(checked_positions)) != len(checked_positions):
        raise ValueError("error positions must be unique")
    count = len(checked_positions)
    if len(samples) < count:
        raise ValueError("not enough syndromes to recover error magnitudes")
    if count == 0:
        return ()

    evaluation_points = tuple(
        tables.power(FIELD_PRIMITIVE_ELEMENT, position)
        for position in checked_positions
    )
    matrix = [
        [
            tables.power(point, syndrome_index + first_power)
            for point in evaluation_points
        ]
        for syndrome_index in range(count)
    ]
    magnitudes = _solve_field_linear_system(
        matrix,
        list(samples[:count]),
        tables=tables,
    )
    if any(value == 0 for value in magnitudes):
        raise DqiRsModelError("decoded error pattern contains a zero magnitude")
    return magnitudes


def compute_error_evaluator_polynomial(
    syndromes: Iterable[int],
    locator_polynomial: Iterable[int],
) -> Polynomial:
    """Compute Omega(z) = S(z) * Lambda(z) mod z**n over GF(2^12)."""
    syndrome_values = tuple(
        validate_element(value, name="syndrome") for value in syndromes
    )
    samples = normalize_polynomial(syndrome_values)
    locator = normalize_polynomial(locator_polynomial)
    if not syndrome_values:
        raise ValueError("at least one syndrome is required")
    if not locator or locator[0] != 1:
        raise ValueError("locator polynomial must be nonzero with constant term one")
    product = polynomial_multiply(samples, locator)
    return normalize_polynomial(product[: len(syndrome_values)])


def recover_error_magnitudes_forney(
    syndromes: Iterable[int],
    locator_polynomial: Iterable[int],
    positions: Iterable[int],
    *,
    first_power: int = 1,
    tables: GF12LogTables = DEFAULT_GF12_TABLES,
) -> tuple[int, ...]:
    """Recover error values from Omega(root) / Lambda'(root).

    For S_i = sum_j e_j * X_j**(i + first_power), the correction factor is
    X_j**(1 - first_power). The DQI verifier uses first_power=1, for which
    the correction factor is one.
    """
    samples = tuple(validate_element(value, name="syndrome") for value in syndromes)
    first_power = _validate_first_power(first_power)
    locator = normalize_polynomial(locator_polynomial)
    checked_positions = tuple(_validate_position(item) for item in positions)
    if not samples:
        raise ValueError("at least one syndrome is required")
    if not locator or locator[0] != 1:
        raise ValueError("locator polynomial must be nonzero with constant term one")
    if len(set(checked_positions)) != len(checked_positions):
        raise ValueError("error positions must be unique")
    if len(checked_positions) != len(locator) - 1:
        raise ValueError("number of error positions must equal locator degree")

    evaluator = compute_error_evaluator_polynomial(samples, locator)
    derivative = normalize_polynomial(polynomial_derivative(locator))
    if not derivative:
        raise DqiRsModelError("error locator has a zero formal derivative")

    magnitudes = []
    for position in checked_positions:
        location = tables.power(FIELD_PRIMITIVE_ELEMENT, position)
        root = tables.inverse(location)
        denominator = _evaluate_polynomial(derivative, root, tables)
        if denominator == 0:
            raise DqiRsModelError(
                f"locator derivative vanishes at error position {position}"
            )
        numerator = _evaluate_polynomial(evaluator, root, tables)
        magnitude = tables.multiply(
            gf_divide(numerator, denominator),
            tables.power(location, 1 - first_power),
        )
        if magnitude == 0:
            raise DqiRsModelError(
                f"Forney recovery produced a zero magnitude at position {position}"
            )
        magnitudes.append(magnitude)
    return tuple(magnitudes)


def decode_syndromes(
    syndromes: Iterable[int],
    *,
    max_errors: int = DEFAULT_MAX_ERRORS,
    first_power: int = 1,
    tables: GF12LogTables = DEFAULT_GF12_TABLES,
) -> DqiRsDecodeResult:
    """Decode a bounded power-syndrome sequence and verify its reconstruction.

    The default first_power=1 follows the DQI syndrome formula
    S_i = sum_j e_j * alpha**((i + 1) * j). This remains a classical
    Reed-Solomon oracle, not a reversible implementation of the verifier.
    """
    samples = tuple(validate_element(value, name="syndrome") for value in syndromes)
    first_power = _validate_first_power(first_power)
    if not samples:
        raise ValueError("at least one syndrome is required")
    if isinstance(max_errors, bool) or not isinstance(max_errors, int):
        raise TypeError("max_errors must be an integer")
    if max_errors < 0 or max_errors > len(samples) // 2:
        raise ValueError(
            "max_errors must be non-negative and at most half the syndrome count"
        )

    locator, complexity = berlekamp_massey(samples, tables=tables)
    if complexity > max_errors:
        raise DqiRsModelError(
            f"syndrome complexity {complexity} exceeds maximum {max_errors}"
        )
    if complexity == 0:
        if any(samples):
            raise DqiRsModelError(
                "nonzero syndrome sequence has zero locator complexity"
            )
        return DqiRsDecodeResult(
            positions=(),
            magnitudes=(),
            locator_polynomial=locator,
            error_evaluator_polynomial=(),
            syndrome_count=len(samples),
            reconstructed_all_syndromes=True,
            first_power=first_power,
        )

    positions = find_error_positions(
        locator,
        expected_count=complexity,
        tables=tables,
    )
    error_evaluator = compute_error_evaluator_polynomial(samples, locator)
    magnitudes = recover_error_magnitudes_forney(
        samples,
        locator,
        positions,
        first_power=first_power,
        tables=tables,
    )
    terms = tuple(zip(positions, magnitudes))
    reconstructed = syndrome_sequence(
        terms,
        syndrome_count=len(samples),
        first_power=first_power,
        tables=tables,
    )
    if reconstructed != samples:
        raise DqiRsModelError(
            "decoded error pattern does not reconstruct the complete syndrome sequence"
        )
    return DqiRsDecodeResult(
        positions=positions,
        magnitudes=magnitudes,
        locator_polynomial=locator,
        error_evaluator_polynomial=error_evaluator,
        syndrome_count=len(samples),
        reconstructed_all_syndromes=True,
        first_power=first_power,
    )
