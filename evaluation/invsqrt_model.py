"""Exact integer model for the INVSQRT piecewise-polynomial research track.

This is an adapted, model-only implementation of the publicly documented
piecewise-polynomial approach in MaricelPS/verifiable-quantum-compilation.
It deliberately does not build circuits or claim official verification.

Copyright (c) 2026 María Pérez Schmit; MIT license.
See licenses/INVSQRT_MODEL_MIT_LICENSE.txt and docs/INVSQRT_EXACT_MODEL.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np

N_P = 10
INPUT_WIDTH = 2 * N_P + 2
NORMALIZED_FRAC_BITS = INPUT_WIDTH - 2
MAX_X = 3 * (2**N_P - 2) ** 2
MASK64 = (1 << 64) - 1


@dataclass(frozen=True)
class InvsqrtDesign:
    """Fixed-point polynomial architecture parameters; defaults are a research seed."""

    address_bits: int = 9
    degree: int = 2
    coefficient_widths: tuple[int, ...] = (30, 22, 13)
    delta_limits: tuple[int, ...] = (20, 20)
    dropped_phase_bits: int = 0
    constant_bias: int = 0
    controlled_adders: bool = False
    binary_normalization: bool = False
    single_bit_normalization: bool = False

    def __post_init__(self) -> None:
        if not 3 <= self.address_bits <= 16:
            raise ValueError("address_bits must be between 3 and INPUT_WIDTH")
        if not 1 <= self.degree <= 4:
            raise ValueError("degree must be between 1 and 4")
        if len(self.coefficient_widths) != self.degree + 1:
            raise ValueError("coefficient_widths must have degree + 1 entries")
        if len(self.delta_limits) != self.degree:
            raise ValueError("delta_limits must have degree entries")
        if any(isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 60 for v in self.coefficient_widths):
            raise ValueError("coefficient widths must be integers in [1, 60]")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in self.delta_limits):
            raise ValueError("delta limits must be positive integers")
        if not 0 <= self.dropped_phase_bits < self.output_fraction_bits:
            raise ValueError("dropped_phase_bits is outside the output register")
        if self.single_bit_normalization and self.binary_normalization:
            raise ValueError("single-bit and binary normalization are separate modes")
        if self.output_fraction_bits >= 64:
            raise ValueError("output_fraction_bits must be below 64 for uint64 phase arithmetic")

    @property
    def segment_fraction_bits(self) -> int:
        return self.address_bits - 2

    @property
    def output_fraction_bits(self) -> int:
        return self.coefficient_widths[0] + N_P

    @property
    def mantissa_fraction_bits(self) -> int:
        return INPUT_WIDTH - 1 if self.single_bit_normalization else NORMALIZED_FRAC_BITS

    def used_delta_exponents(self, step: int) -> tuple[int, ...]:
        first = self.address_bits if self.single_bit_normalization else self.segment_fraction_bits + 1
        last = min(self.delta_limits[step], self.mantissa_fraction_bits)
        return tuple(range(first, last + 1))


@dataclass(frozen=True)
class InvsqrtErrorResult:
    maximum_ratio: float
    worst_x: int
    valid_inputs: int
    tolerance_margin: float
    passed_model_gate: bool


def _validate_inputs(xs: np.ndarray | Iterable[int]) -> np.ndarray:
    values = np.asarray(xs, dtype=np.int64)
    if values.ndim != 1:
        raise ValueError("xs must be a one-dimensional collection")
    if values.size == 0:
        raise ValueError("xs must not be empty")
    if np.any(values < 1) or np.any(values > MAX_X):
        raise ValueError(f"every x must be in [1, {MAX_X}]")
    return values


def coefficient_segments(design: InvsqrtDesign):
    """Yield (address, segment_start, segment_width, scale)."""
    if design.single_bit_normalization:
        width = 2.0 ** -(design.address_bits - 1)
        for parity in (0, 1):
            for fraction in range(2 ** (design.address_bits - 1)):
                address = parity * 2 ** (design.address_bits - 1) + fraction
                yield address, 1 + fraction * width, width, 2.0 ** ((parity - 1) / 2)
    else:
        width = 2.0 ** -design.segment_fraction_bits
        for address in range(2 ** design.segment_fraction_bits, 2 ** design.address_bits):
            yield address, address * width, width, 1.0


def build_coefficient_table(design: InvsqrtDesign) -> tuple[np.ndarray, ...]:
    """Fit and quantize one polynomial per address segment."""
    tables = [np.zeros(2**design.address_bits, dtype=np.int64) for _ in range(design.degree + 1)]
    nodes_unit = (np.cos((2 * np.arange(64) + 1) * np.pi / 128) + 1) / 2
    for address, start, width, scale in coefficient_segments(design):
        nodes = nodes_unit * width
        fitted = np.polynomial.Chebyshev.fit(
            nodes,
            scale / np.sqrt(start + nodes),
            design.degree,
            domain=[0, width],
        )
        coefficients = fitted.convert(
            kind=np.polynomial.Polynomial,
            domain=[0, width],
            window=[0, width],
        ).coef
        for index, coefficient in enumerate(coefficients):
            if (coefficient < 0) != (index % 2 == 1):
                raise ValueError(f"unexpected derivative sign for coefficient {index} at address {address}")
            quantized = round(abs(float(coefficient)) * 2**design.coefficient_widths[index])
            if index == 0:
                quantized += design.constant_bias
            if not 0 <= quantized < 2**63:
                raise OverflowError("quantized coefficient does not fit the signed integer model")
            tables[index][address] = quantized
    return tuple(tables)


def normalize_inputs(xs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Normalize in two-bit steps, matching the circuit's reversible shift convention."""
    bit_lengths = np.floor(np.log2(xs)).astype(np.int64) + 1
    shifts = (INPUT_WIDTH - bit_lengths) // 2
    return shifts, xs << (2 * shifts)


def evaluate_integer_model(
    design: InvsqrtDesign,
    xs: np.ndarray | Iterable[int],
    *,
    coefficient_table: tuple[np.ndarray, ...] | None = None,
) -> np.ndarray:
    """Return the exact integer output register y1 produced by the fixed-point model."""
    values = _validate_inputs(xs)
    tables = coefficient_table or build_coefficient_table(design)

    if design.single_bit_normalization:
        top_zero_bits = INPUT_WIDTH - (np.floor(np.log2(values)).astype(np.int64) + 1)
        normalized = values << top_zero_bits
        shifts = top_zero_bits >> 1
        address = (top_zero_bits & 1) * 2 ** (design.address_bits - 1)
        address += (normalized >> (INPUT_WIDTH - design.address_bits)) & (2 ** (design.address_bits - 1) - 1)
    else:
        shifts, normalized = normalize_inputs(values)
        address = normalized >> (INPUT_WIDTH - design.address_bits)

    registers = [table[address] for table in tables]
    widths = design.coefficient_widths
    accumulator = registers[design.degree]
    for step, coefficient_index in enumerate(range(design.degree - 1, -1, -1)):
        target = registers[coefficient_index].copy()
        for exponent in design.used_delta_exponents(step):
            bit = (normalized >> (design.mantissa_fraction_bits - exponent)) & 1
            shift = widths[coefficient_index + 1] + exponent - widths[coefficient_index]
            term = accumulator >> shift if shift >= 0 else accumulator << (-shift)
            target = target - bit * term
        accumulator = target

    return accumulator << shifts


def phase_units(design: InvsqrtDesign, y1: np.ndarray) -> np.ndarray:
    """Map the circuit's output bits to unsigned 64-bit phase units."""
    retained = (y1 >> design.dropped_phase_bits) << design.dropped_phase_bits
    return (retained.astype(np.uint64) << np.uint64(64 - design.output_fraction_bits)) & np.uint64(MASK64)


def reference_phase_and_tolerance(xs: np.ndarray | Iterable[int]) -> tuple[np.ndarray, np.ndarray]:
    """Integer reference calculation used by the public INVSQRT model."""
    values = _validate_inputs(xs)
    roots = [math.isqrt((1 << 130) // int(value)) for value in values]
    target = np.asarray([((root + 1) >> 1) & MASK64 for root in roots], dtype=np.uint64)
    tolerance = np.asarray([min(root >> 25, 1 << 63) for root in roots], dtype=np.uint64)
    return target, tolerance


def evaluate_full_domain(
    design: InvsqrtDesign,
    *,
    chunk_size: int = 131_072,
    acceptance_margin: float = 0.985,
) -> InvsqrtErrorResult:
    """Exhaustively check all 3,133,452 valid inputs using bounded working memory.

    A result below acceptance_margin is a numerical-model gate only. It is not
    circuit synthesis, KickMix fuzz testing, or an official verifier PASS.
    """
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    if not 0 < acceptance_margin < 1:
        raise ValueError("acceptance_margin must be between zero and one")

    tables = build_coefficient_table(design)
    maximum_ratio = -1.0
    worst_x = 1
    processed = 0
    for start in range(1, MAX_X + 1, chunk_size):
        stop = min(start + chunk_size, MAX_X + 1)
        xs = np.arange(start, stop, dtype=np.int64)
        y1 = evaluate_integer_model(design, xs, coefficient_table=tables)
        processed += int(xs.size)
        if np.any(y1 < 0) or np.any(y1 >= 1 << (design.output_fraction_bits + 1)):
            return InvsqrtErrorResult(math.inf, int(xs[0]), processed, -math.inf, False)
        actual = phase_units(design, y1)
        target, tolerance = reference_phase_and_tolerance(xs)
        signed_error = (actual - target).view(np.int64)
        ratios = np.abs(signed_error.astype(np.float64)) / tolerance.astype(np.float64)
        local_index = int(np.argmax(ratios))
        local_ratio = float(ratios[local_index])
        if local_ratio > maximum_ratio:
            maximum_ratio = local_ratio
            worst_x = int(xs[local_index])

    margin = 1.0 - maximum_ratio
    return InvsqrtErrorResult(
        maximum_ratio=maximum_ratio,
        worst_x=worst_x,
        valid_inputs=processed,
        tolerance_margin=margin,
        passed_model_gate=maximum_ratio < acceptance_margin,
    )
