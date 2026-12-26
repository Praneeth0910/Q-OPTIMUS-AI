"""Exact 42-AND bilinear multiplier for GF(2^12).

The decomposition uses GF(4^6) Chinese-remainder functionals and three-AND
Karatsuba multiplication for each GF(4) product. Its output masks are solved
from all 12*12 input basis pairs, not random samples. Because both the target
field product and each AND term are bilinear over GF(2), this basis-pair
certificate proves the emitted Boolean map for every pair of 12-bit inputs.

The construction is adapted from the MIT-licensed project:
https://github.com/MaricelPS/verifiable-quantum-compilation
See licenses/DQI_GF4_MULTIPLIER_MIT_LICENSE.txt.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Callable, Sequence

from evaluation.dqi_field import gf_multiply
from evaluation.dqi_tower_field import (
    FIELD_DEGREE,
    FIELD_SIZE,
    binary_matrix_apply,
    binary_row_times_matrix,
    gf4096_multiply,
    gf4096_power,
    tower_to_polynomial_basis,
)

BilinearTerm = tuple[int, int, int]


def gf4_multiply(left: int, right: int) -> int:
    """Multiply two GF(4) values in basis {1, w}, w^2+w+1=0."""
    if not 0 <= left < 4 or not 0 <= right < 4:
        raise ValueError("GF(4) elements must be two-bit integers")
    a0, a1 = left & 1, left >> 1
    b0, b1 = right & 1, right >> 1
    p0 = a0 & b0
    p1 = a1 & b1
    p2 = (a0 ^ a1) & (b0 ^ b1)
    return (p0 ^ p1) | ((p2 ^ p0) << 1)


def _irreducible_quadratics() -> tuple[tuple[int, int], ...]:
    """Return (a,b) for the six irreducible monic quadratics t^2+a*t+b."""
    result = []
    for linear in range(4):
        for constant in range(4):
            has_root = any(
                gf4_multiply(value, value)
                ^ gf4_multiply(linear, value)
                ^ constant
                == 0
                for value in range(4)
            )
            if not has_root:
                result.append((linear, constant))
    if len(result) != 6:
        raise ArithmeticError(
            f"expected six irreducible monic quadratics over GF(4), got {len(result)}"
        )
    return tuple(result)


def _setup_gf4_coordinates():
    """Construct GF(4)^6 coordinates for the tower field GF(2^12)."""
    order = FIELD_SIZE - 1
    primitive = next(
        value
        for value in range(2, FIELD_SIZE)
        if all(
            gf4096_power(value, order // prime) != 1
            for prime in (3, 5, 7, 13)
        )
    )
    omega = gf4096_power(primitive, order // 3)
    if gf4096_multiply(omega, omega) != (omega ^ 1):
        raise ArithmeticError("GF(4) subfield generator has an invalid relation")

    powers = [1]
    for _ in range(6):
        powers.append(gf4096_multiply(powers[-1], primitive))

    basis_columns = []
    for power in powers[:6]:
        basis_columns.append(power)
        basis_columns.append(gf4096_multiply(omega, power))

    from_basis = tuple(basis_columns)
    to_coordinates = _inverse_matrix(from_basis)

    def coordinates(value: int) -> tuple[int, ...]:
        packed = binary_matrix_apply(to_coordinates, value)
        return tuple((packed >> (2 * index)) & 3 for index in range(6))

    def from_coordinates(values: Sequence[int]) -> int:
        if len(values) != 6 or any(not 0 <= int(value) < 4 for value in values):
            raise ValueError("GF(4)^6 coordinate vector must contain six two-bit values")
        packed = sum(int(value) << (2 * index) for index, value in enumerate(values))
        return binary_matrix_apply(from_basis, packed)

    # The coordinate basis must preserve 1 and the GF(4) generator.
    if from_coordinates((1, 0, 0, 0, 0, 0)) != 1:
        raise ArithmeticError("GF(4)^6 basis does not map its identity to one")
    if from_coordinates((2, 0, 0, 0, 0, 0)) != omega:
        raise ArithmeticError("GF(4)^6 basis does not map w to omega")

    return omega, coordinates, from_coordinates


def _inverse_matrix(columns: Sequence[int]) -> tuple[int, ...]:
    """Local 12x12 matrix inverse wrapper with an explicit dimension check."""
    from evaluation.dqi_tower_field import binary_matrix_inverse

    if len(columns) != FIELD_DEGREE:
        raise ValueError("GF(2^12) basis matrix must have 12 columns")
    return binary_matrix_inverse(columns, FIELD_DEGREE)


def _polynomial_remainder_quadratic(
    coefficients: Sequence[int],
    linear: int,
    constant: int,
) -> tuple[int, int]:
    """Reduce a degree<6 GF(4) polynomial modulo t^2+linear*t+constant."""
    if len(coefficients) != 6:
        raise ValueError("GF(4) polynomial must have six coefficients")
    work = [int(value) for value in coefficients]
    if any(not 0 <= value < 4 for value in work):
        raise ValueError("GF(4) polynomial coefficients must be two-bit values")
    if not 0 <= linear < 4 or not 0 <= constant < 4:
        raise ValueError("quadratic coefficients must be GF(4) values")
    for degree in range(5, 1, -1):
        factor = work[degree]
        if not factor:
            continue
        work[degree] = 0
        work[degree - 1] ^= gf4_multiply(factor, linear)
        work[degree - 2] ^= gf4_multiply(factor, constant)
    return work[0], work[1]


def _solve_exact_gf2_system(
    rows: Sequence[int],
    right_hand_sides: Sequence[int],
    *,
    variables: int,
) -> int:
    """Find one solution of a consistent binary linear system."""
    if len(rows) != len(right_hand_sides):
        raise ValueError("linear-system row and right-hand-side counts differ")
    pivots: dict[int, tuple[int, int]] = {}
    for raw_row, raw_rhs in zip(rows, right_hand_sides):
        row = int(raw_row)
        rhs = int(raw_rhs)
        if rhs not in (0, 1):
            raise ValueError("binary right-hand side must be 0 or 1")
        if row >> variables:
            raise ValueError("linear-system row exceeds variable width")
        while row:
            pivot = row.bit_length() - 1
            known = pivots.get(pivot)
            if known is None:
                pivots[pivot] = (row, rhs)
                break
            row ^= known[0]
            rhs ^= known[1]
        if not row and rhs:
            raise ValueError("binary linear system is inconsistent")

    solution = 0
    for pivot in sorted(pivots):
        row, rhs = pivots[pivot]
        lower = row & ((1 << pivot) - 1)
        value = rhs ^ ((lower & solution).bit_count() & 1)
        if value:
            solution |= 1 << pivot

    if any(((int(row) & solution).bit_count() & 1) != int(rhs)
           for row, rhs in zip(rows, right_hand_sides)):
        raise ArithmeticError("binary linear-system solution failed exact substitution")
    return solution


def _parity(mask: int, value: int) -> int:
    return (mask & value).bit_count() & 1


def _frobenius_quadratic_representatives(
    quadratics: Sequence[tuple[int, int]],
) -> tuple[tuple[int, int], ...]:
    """Choose one monic irreducible quadratic from each Frobenius orbit."""
    unseen = set(quadratics)
    representatives = []
    while unseen:
        current = min(unseen)
        conjugate = (
            gf4_multiply(current[0], current[0]),
            gf4_multiply(current[1], current[1]),
        )
        if conjugate == current:
            raise ArithmeticError(
                "an irreducible GF(4) quadratic unexpectedly has a fixed Frobenius orbit"
            )
        if conjugate not in unseen:
            raise ArithmeticError("quadratic Frobenius orbits are not closed")
        representatives.append(min(current, conjugate))
        unseen.remove(current)
        unseen.remove(conjugate)
    result = tuple(sorted(representatives))
    if len(result) != 3:
        raise ArithmeticError(
            f"expected three Frobenius orbits of irreducible quadratics, got {len(result)}"
        )
    return result


@lru_cache(maxsize=1)
def terms_mul4096_gf4() -> tuple[BilinearTerm, ...]:
    """Return an exact 42-AND GF(2^12) multiplier from a rank-14 CRT split.

    The fourteen GF(4) multiplication points are four field evaluations, one
    leading coefficient, and three irreducible quadratic remainders. The six
    irreducible quadratics form three Frobenius-conjugate pairs; one
    representative from each pair is sufficient for this CRT construction.
    """
    _, coordinates, _ = _setup_gf4_coordinates()
    quadratics = _irreducible_quadratics()
    if len(quadratics) != 6:
        raise ArithmeticError("GF(4) must have six irreducible monic quadratics")
    quadratic_split = _frobenius_quadratic_representatives(quadratics)

    functionals: list[Callable[[int], int]] = []

    # Four linear factors over GF(4).
    for root in (0, 1, 2, 3):
        functionals.append(
            lambda value, root=root: _evaluate_gf4_polynomial(
                coordinates(value), root
            )
        )

    # The leading coefficient supplies the degree-six point at infinity.
    functionals.append(lambda value: coordinates(value)[5])

    # Three irreducible quadratic factors; each contributes two GF(4)
    # remainder coordinates and their sum for a Karatsuba product.
    for linear, constant in quadratic_split:
        def coefficient_zero(value, linear=linear, constant=constant):
            return _polynomial_remainder_quadratic(
                coordinates(value), linear, constant
            )[0]

        def coefficient_one(value, linear=linear, constant=constant):
            return _polynomial_remainder_quadratic(
                coordinates(value), linear, constant
            )[1]

        def coefficient_sum(value, linear=linear, constant=constant):
            zero, one = _polynomial_remainder_quadratic(
                coordinates(value), linear, constant
            )
            return zero ^ one

        functionals.extend(
            (coefficient_zero, coefficient_one, coefficient_sum)
        )

    if len(functionals) != 14:
        raise ArithmeticError("rank-14 CRT split has an invalid functional count")

    forms: list[tuple[int, int]] = []
    for functional in functionals:
        for selector in (0, 1, 2):
            x_mask = 0
            y_mask = 0
            for bit_index in range(FIELD_DEGREE):
                x_value = functional(1 << bit_index)
                y_value = functional(1 << bit_index)
                x_bit = (
                    x_value & 1
                    if selector == 0
                    else (x_value >> 1) & 1
                    if selector == 1
                    else (x_value ^ (x_value >> 1)) & 1
                )
                y_bit = (
                    y_value & 1
                    if selector == 0
                    else (y_value >> 1) & 1
                    if selector == 1
                    else (y_value ^ (y_value >> 1)) & 1
                )
                x_mask |= x_bit << bit_index
                y_mask |= y_bit << bit_index
            forms.append((x_mask, y_mask))

    if len(forms) != 42 or any(
        not x_mask or not y_mask for x_mask, y_mask in forms
    ):
        raise ArithmeticError("rank-14 CRT split did not produce 42 valid AND forms")

    # For a bilinear map, checking all input basis pairs (e_i,e_j) determines
    # the map for every pair of inputs. No random sampling is used.
    basis_pairs = tuple(
        (1 << left_bit, 1 << right_bit)
        for left_bit in range(FIELD_DEGREE)
        for right_bit in range(FIELD_DEGREE)
    )
    products = tuple(
        gf4096_multiply(left, right) for left, right in basis_pairs
    )
    rows = []
    for left, right in basis_pairs:
        feature_row = 0
        for term_index, (x_mask, y_mask) in enumerate(forms):
            feature_row |= (
                _parity(x_mask, left) & _parity(y_mask, right)
            ) << term_index
        rows.append(feature_row)

    output_masks = [0] * len(forms)
    for output_bit in range(FIELD_DEGREE):
        solution = _solve_exact_gf2_system(
            rows,
            [(product >> output_bit) & 1 for product in products],
            variables=len(forms),
        )
        for term_index in range(len(forms)):
            if (solution >> term_index) & 1:
                output_masks[term_index] |= 1 << output_bit

    terms = tuple(
        (x_mask, y_mask, output_mask)
        for (x_mask, y_mask), output_mask in zip(forms, output_masks)
    )
    if len(terms) != 42 or count_and_terms(terms) != 42:
        raise ArithmeticError("GF(4^6) CRT map is not a 42-AND decomposition")
    if not verify_tower_terms_exact(terms):
        raise ArithmeticError("42-term GF(2^12) map failed the exact basis-pair certificate")
    return terms

def _evaluate_gf4_polynomial(
    coefficients: Sequence[int],
    point: int,
) -> int:
    result = 0
    for coefficient in reversed(coefficients):
        result = gf4_multiply(result, point) ^ int(coefficient)
    return result


def evaluate_bilinear_terms(
    terms: Sequence[BilinearTerm],
    left: int,
    right: int,
) -> int:
    """Evaluate an XOR-of-AND bilinear multiplier term list."""
    if isinstance(left, bool) or not isinstance(left, int):
        raise TypeError("left must be an integer")
    if isinstance(right, bool) or not isinstance(right, int):
        raise TypeError("right must be an integer")
    if not 0 <= left < FIELD_SIZE or not 0 <= right < FIELD_SIZE:
        raise ValueError("left and right must be 12-bit field elements")
    result = 0
    for x_mask, y_mask, output_mask in terms:
        bit = _parity(x_mask, left) & _parity(y_mask, right)
        if bit:
            result ^= output_mask
    return result


def verify_tower_terms_exact(
    terms: Sequence[BilinearTerm],
) -> bool:
    """Verify the term map on all 144 basis pairs (an exact bilinear certificate)."""
    if len(terms) != 42:
        return False
    for left_bit in range(FIELD_DEGREE):
        left = 1 << left_bit
        for right_bit in range(FIELD_DEGREE):
            right = 1 << right_bit
            if evaluate_bilinear_terms(terms, left, right) != gf4096_multiply(
                left, right
            ):
                return False
    return True


def compose_terms_to_polynomial_basis(
    terms: Sequence[BilinearTerm],
) -> tuple[BilinearTerm, ...]:
    """Map tower-coordinate terms into the repository's GF(2^12) polynomial basis."""
    transform, inverse = tower_to_polynomial_basis(gf_multiply)
    converted = tuple(
        (
            binary_row_times_matrix(x_mask, inverse),
            binary_row_times_matrix(y_mask, inverse),
            binary_matrix_apply(transform, output_mask),
        )
        for x_mask, y_mask, output_mask in terms
    )
    if not verify_polynomial_terms_exact(converted):
        raise ArithmeticError("composed GF(2^12) map failed exact basis-pair verification")
    return converted


def verify_polynomial_terms_exact(
    terms: Sequence[BilinearTerm],
) -> bool:
    """Verify a polynomial-basis term map against the project's 0x1053 product."""
    if len(terms) != 42:
        return False
    for left_bit in range(FIELD_DEGREE):
        left = 1 << left_bit
        for right_bit in range(FIELD_DEGREE):
            right = 1 << right_bit
            if evaluate_bilinear_terms(terms, left, right) != gf_multiply(
                left, right
            ):
                return False
    return True


def count_and_terms(terms: Sequence[BilinearTerm]) -> int:
    """Count nonzero nonlinear AND products in a bilinear term list."""
    return sum(1 for x_mask, y_mask, output_mask in terms if output_mask)
