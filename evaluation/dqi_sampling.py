"""Reproduce the official DQI weighted shot distribution classically.

This is a bounded, batch-oriented sampler for tests and classical decoder
experiments. It follows the official verifier's RNG call order and first-power
syndrome convention. It does not run KickMix or verify a circuit.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from evaluation.dqi_field import (
    DEFAULT_GF12_TABLES,
    FIELD_ORDER,
    FIELD_PRIMITIVE_ELEMENT,
    FIELD_SIZE,
    GF12LogTables,
)
from evaluation.dqi_rs_model import measurement_phase_parity, syndrome_sequence

DEFAULT_M = 4095
DEFAULT_N = 70
DEFAULT_DEGREE = 12
DEFAULT_R = 2016
DEFAULT_MAX_ERRORS = DEFAULT_N // 2


@dataclass(frozen=True)
class DqiProblemSpec:
    """DQI classical sampler parameters."""

    m: int = DEFAULT_M
    n: int = DEFAULT_N
    degree: int = DEFAULT_DEGREE
    r: int = DEFAULT_R

    def __post_init__(self) -> None:
        for name, value in (
            ("m", self.m),
            ("n", self.n),
            ("degree", self.degree),
            ("r", self.r),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
        if self.degree != 12:
            raise ValueError("this DQI sampler currently requires degree=12")
        if not 2 <= self.n < self.m <= FIELD_ORDER:
            raise ValueError("expected 2 <= n < m <= 4095")
        if not 0 < self.r < FIELD_SIZE:
            raise ValueError("r must be in (0, 4096)")


@dataclass(frozen=True)
class DqiSampleBatch:
    """One batch of DQI test inputs and their classical planted error patterns."""

    syndromes: np.ndarray
    measurement_masks: np.ndarray
    expected_phase_parities: np.ndarray
    errors: tuple[tuple[tuple[int, int], ...], ...]

    @property
    def num_shots(self) -> int:
        return int(self.syndromes.shape[0])


def optimal_dqi_weight_probabilities(
    spec: DqiProblemSpec = DqiProblemSpec(),
) -> np.ndarray:
    """Return the official DQI error-weight probabilities w_k squared."""
    q = 1 << spec.degree
    max_errors = spec.n // 2
    k = np.arange(max_errors + 1, dtype=np.float64)
    off_diagonal = np.sqrt(k[1:] * (spec.m - k[1:] + 1))
    diagonal_scale = (q - 2 * spec.r) / np.sqrt(
        spec.r * (q - spec.r)
    )
    matrix = (
        np.diag(k * diagonal_scale)
        + np.diag(off_diagonal, 1)
        + np.diag(off_diagonal, -1)
    )
    _, eigenvectors = np.linalg.eigh(matrix)
    weights = np.abs(eigenvectors[:, -1])
    weights /= np.linalg.norm(weights)
    probabilities = weights**2
    probabilities /= probabilities.sum()
    return probabilities


def sample_dqi_batch(
    num_shots: int,
    rng: np.random.Generator,
    *,
    spec: DqiProblemSpec = DqiProblemSpec(),
    weight_probabilities: np.ndarray | None = None,
    tables: GF12LogTables = DEFAULT_GF12_TABLES,
) -> DqiSampleBatch:
    """Sample one DQI batch using the official verifier's RNG draw order."""
    if isinstance(num_shots, bool) or not isinstance(num_shots, int):
        raise TypeError("num_shots must be an integer")
    if num_shots <= 0:
        raise ValueError("num_shots must be positive")
    if not isinstance(rng, np.random.Generator):
        raise TypeError("rng must be numpy.random.Generator")

    probabilities = (
        optimal_dqi_weight_probabilities(spec)
        if weight_probabilities is None
        else np.asarray(weight_probabilities, dtype=np.float64)
    )
    expected_size = spec.n // 2 + 1
    if probabilities.shape != (expected_size,):
        raise ValueError(
            f"weight_probabilities must have shape ({expected_size},)"
        )
    if (
        not np.isfinite(probabilities).all()
        or (probabilities < 0).any()
        or not np.isclose(probabilities.sum(), 1.0, rtol=0.0, atol=1e-12)
    ):
        raise ValueError("weight_probabilities must be finite, non-negative, and sum to one")

    weights = rng.choice(len(probabilities), size=num_shots, p=probabilities)
    maximum_value = (1 << tables_field_degree(tables)) - 1
    masks = rng.integers(
        0,
        maximum_value,
        size=(num_shots, spec.m),
        endpoint=True,
        dtype=np.int64,
    )
    syndromes = np.zeros((num_shots, spec.n), dtype=np.int64)
    phases = np.zeros(num_shots, dtype=bool)
    error_patterns: list[tuple[tuple[int, int], ...]] = [()] * num_shots
    row_powers = np.arange(1, spec.n + 1, dtype=np.int64)[:, None]

    for shot in np.flatnonzero(weights):
        error_count = int(weights[shot])
        positions = rng.choice(spec.m, size=error_count, replace=False)
        values = rng.integers(
            1,
            maximum_value,
            size=error_count,
            endpoint=True,
            dtype=np.int64,
        )
        exponents = (
            tables_log(tables, values)[None, :]
            + row_powers * positions[None, :]
        ) % FIELD_ORDER
        syndromes[shot] = np.bitwise_xor.reduce(
            tables_antilog(tables, exponents), axis=1
        )
        errors = tuple(
            (int(position), int(value))
            for position, value in zip(positions, values)
        )
        error_patterns[shot] = errors
        phases[shot] = measurement_phase_parity(
            errors,
            masks[shot].tolist(),
            expected_positions=spec.m,
        )

    return DqiSampleBatch(
        syndromes=syndromes,
        measurement_masks=masks,
        expected_phase_parities=phases,
        errors=tuple(error_patterns),
    )


def tables_field_degree(tables: GF12LogTables) -> int:
    """Infer the supported field degree from the immutable log-table shape."""
    if len(tables.logarithm) != FIELD_SIZE or len(tables.exponent) != 2 * FIELD_ORDER:
        raise ValueError("tables do not describe the competition GF(2^12) field")
    return 12


def tables_log(tables: GF12LogTables, values: np.ndarray) -> np.ndarray:
    """Vectorized log lookup for sampled nonzero elements."""
    return np.fromiter(
        (tables.logarithm[int(value)] for value in values),
        dtype=np.int64,
        count=len(values),
    )


def tables_antilog(tables: GF12LogTables, exponents: np.ndarray) -> np.ndarray:
    """Vectorized antilog lookup for matrix-shaped exponent arrays."""
    flat = np.fromiter(
        (tables.exponent[int(value)] for value in exponents.flat),
        dtype=np.int64,
        count=exponents.size,
    )
    return flat.reshape(exponents.shape)
