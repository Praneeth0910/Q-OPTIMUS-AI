"""Classical extended-Euclidean solver for the DQI Reed-Solomon key equation.

This is a polynomial-time classical oracle. It is not the official
synchronized reversible EEA circuit or a KickMix synthesis implementation.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from evaluation.dqi_field import FIELD_ORDER, gf_inverse, validate_element
from evaluation.dqi_rs_model import (
    DqiRsModelError,
    find_error_positions,
    recover_error_magnitudes_forney,
    syndrome_sequence,
)
from evaluation.dqi_polynomial import (
    Polynomial,
    normalize_polynomial,
    polynomial_add,
    polynomial_divmod,
    polynomial_multiply,
    polynomial_scale,
)
from evaluation.dqi_rs_model import DqiRsModelError


@dataclass(frozen=True)
class DqiKeyEquationSolution:
    """Normalized locator/evaluator pair and Euclidean iteration evidence."""

    locator_polynomial: Polynomial
    error_evaluator_polynomial: Polynomial
    syndrome_count: int
    max_errors: int
    eea_iterations: int
    error_positions: tuple[int, ...]
    error_magnitudes: tuple[int, ...]
    first_power: int
    key_equation_reconstructed: bool


def solve_key_equation_eea(
    syndromes: Iterable[int],
    *,
    max_errors: int | None = None,
    first_power: int = 1,
) -> DqiKeyEquationSolution:
    """Solve Omega = S * Lambda (mod z**n) by polynomial extended Euclid.

    Initial state:
        r0 = z**n, r1 = S(z), t0 = 0, t1 = 1

    Each iteration performs:
        q, r = divmod(r0, r1)
        (r0, r1) = (r1, r)
        (t0, t1) = (t1, t0 + q*t1)

    The algorithm stops when degree(r1) < max_errors. The output pair is
    normalized so Lambda(0)=1. For the DQI default n=70 this is a classical
    key-equation model with at most 35 locator roots.
    """
    syndrome_values = tuple(
        validate_element(value, name="syndrome") for value in syndromes
    )
    syndrome_count = len(syndrome_values)
    if isinstance(first_power, bool) or not isinstance(first_power, int):
        raise TypeError("first_power must be an integer")
    if first_power < 0:
        raise ValueError("first_power must be non-negative")
    if syndrome_count < 2:
        raise ValueError("at least two syndromes are required")

    if max_errors is None:
        max_errors = syndrome_count // 2
    if isinstance(max_errors, bool) or not isinstance(max_errors, int):
        raise TypeError("max_errors must be an integer")
    if not 0 <= max_errors <= syndrome_count // 2:
        raise ValueError("max_errors must be in [0, syndrome_count // 2]")

    if not any(syndrome_values):
        return DqiKeyEquationSolution(
            locator_polynomial=(1,),
            error_evaluator_polynomial=(),
            syndrome_count=syndrome_count,
            max_errors=max_errors,
            eea_iterations=0,
            error_positions=(),
            error_magnitudes=(),
            first_power=first_power,
            key_equation_reconstructed=True,
        )
    if max_errors == 0:
        raise DqiRsModelError(
            "nonzero syndrome sequence cannot be decoded with max_errors=0"
        )

    remainder_previous = (0,) * syndrome_count + (1,)
    remainder_current = normalize_polynomial(syndrome_values)
    locator_previous: Polynomial = ()
    locator_current: Polynomial = (1,)
    iterations = 0

    while (
        remainder_current
        and len(remainder_current) - 1 >= max_errors
    ):
        quotient, next_remainder = polynomial_divmod(
            remainder_previous, remainder_current
        )
        if not quotient:
            raise ArithmeticError(
                "Euclidean quotient unexpectedly became the zero polynomial"
            )
        next_locator = polynomial_add(
            locator_previous,
            polynomial_multiply(quotient, locator_current),
        )
        remainder_previous, remainder_current = (
            remainder_current,
            next_remainder,
        )
        locator_previous, locator_current = locator_current, next_locator
        iterations += 1
        if iterations > syndrome_count + 1:
            raise DqiRsModelError("Euclidean key-equation solver did not converge")

    if not locator_current or locator_current[0] == 0:
        raise DqiRsModelError(
            "Euclidean solver produced a locator with zero constant coefficient"
        )

    normalization = gf_inverse(locator_current[0])
    locator = normalize_polynomial(
        polynomial_scale(locator_current, normalization)
    )
    evaluator = normalize_polynomial(
        polynomial_scale(remainder_current, normalization)
    )
    if len(locator) - 1 > max_errors:
        raise DqiRsModelError(
            f"locator degree {len(locator) - 1} exceeds max_errors={max_errors}"
        )
    if evaluator and len(evaluator) - 1 >= max_errors:
        raise DqiRsModelError(
            f"evaluator degree {len(evaluator) - 1} is not below max_errors={max_errors}"
        )

    product = polynomial_multiply(
        normalize_polynomial(syndrome_values), locator
    )
    expected_evaluator = normalize_polynomial(product[:syndrome_count])
    if evaluator != expected_evaluator:
        raise DqiRsModelError(
            "Euclidean remainder does not match S(z) * Lambda(z) modulo z**n"
        )

    positions = find_error_positions(
        locator,
        expected_count=len(locator) - 1,
    )
    magnitudes = recover_error_magnitudes_forney(
        syndrome_values,
        locator,
        positions,
        first_power=first_power,
    )
    reconstructed = syndrome_sequence(
        tuple(zip(positions, magnitudes)),
        syndrome_count=syndrome_count,
        first_power=first_power,
    )
    if reconstructed != syndrome_values:
        raise DqiRsModelError(
            "Euclidean solution does not reconstruct the complete syndrome sequence"
        )

    return DqiKeyEquationSolution(
        locator_polynomial=locator,
        error_evaluator_polynomial=evaluator,
        syndrome_count=syndrome_count,
        max_errors=max_errors,
        eea_iterations=iterations,
        error_positions=positions,
        error_magnitudes=magnitudes,
        first_power=first_power,
        key_equation_reconstructed=True,
    )
