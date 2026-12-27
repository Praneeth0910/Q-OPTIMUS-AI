"""Official DQI confidence-bound reliability and cost calculations.

These functions reproduce the competition verifier's one-sided
Clopper-Pearson upper bound, repetition overhead, and R * Q**2 * T metric.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_LOG2_DELTA = -128.0
DEFAULT_SHOTS = 102_400
MAX_EFFECTIVE_ERROR_RATE = 1.0 / 16.0


@dataclass(frozen=True)
class DqiReliabilityCost:
    """Reliability and official cost components for one DQI verifier run."""

    value_errors: int
    phase_errors: int
    verified_shots: int
    empirical_error_rate: float
    epsilon_plus: float
    repetition_factor: float
    qubits: int
    mean_toffoli_count: float
    official_cost: float


def _validate_count(value: int, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    return value


def clopper_pearson_upper_bound(
    errors: int,
    shots: int,
    *,
    log2_delta: float = DEFAULT_LOG2_DELTA,
) -> float:
    """Return the verifier's one-sided Clopper-Pearson upper error bound."""
    errors = _validate_count(errors, name="errors")
    shots = _validate_count(shots, name="shots")
    if shots <= 0 or not 0 <= errors <= shots:
        raise ValueError("expected shots > 0 and 0 <= errors <= shots")
    if (
        isinstance(log2_delta, bool)
        or not isinstance(log2_delta, (int, float))
        or not math.isfinite(float(log2_delta))
        or log2_delta > 0
    ):
        raise ValueError("log2_delta must be finite and <= 0")

    if errors == shots or log2_delta == 0.0:
        return 1.0 if errors == shots else errors / shots

    log_delta = float(log2_delta) * math.log(2.0)
    if errors == 0:
        return -math.expm1(log_delta / shots)

    import numpy as np

    indices = np.arange(errors + 1, dtype=np.float64)
    log_combinations = np.r_[
        0.0,
        np.cumsum(
            np.log(shots - indices[1:] + 1.0) - np.log(indices[1:])
        ),
    ]

    def log_tail(probability: float) -> float:
        terms = (
            log_combinations
            + indices * math.log(probability)
            + (shots - indices) * math.log1p(-probability)
        )
        maximum = float(terms.max())
        return maximum + math.log(float(np.exp(terms - maximum).sum()))

    lower = (
        errors / shots
        if log_tail(errors / shots) >= log_delta
        else 0.0
    )
    upper = 1.0
    for _ in range(64):
        midpoint = 0.5 * (lower + upper)
        if midpoint == lower or midpoint == upper:
            break
        if log_tail(midpoint) > log_delta:
            lower = midpoint
        else:
            upper = midpoint
    return upper


def repetition_overhead(epsilon: float) -> float:
    """Return R(epsilon) = ln(2) / -ln(1/2 + 2*sqrt(epsilon))."""
    if (
        isinstance(epsilon, bool)
        or not isinstance(epsilon, (int, float))
        or not math.isfinite(float(epsilon))
        or not 0.0 <= epsilon < MAX_EFFECTIVE_ERROR_RATE
    ):
        raise ValueError(
            f"epsilon must be finite and in [0, {MAX_EFFECTIVE_ERROR_RATE})"
        )
    if epsilon == 0.0:
        return 1.0
    return math.log(2.0) / -math.log(0.5 + 2.0 * math.sqrt(epsilon))


def evaluate_dqi_cost(
    *,
    value_errors: int,
    phase_errors: int,
    verified_shots: int,
    qubits: int,
    mean_toffoli_count: float,
    log2_delta: float = DEFAULT_LOG2_DELTA,
) -> DqiReliabilityCost:
    """Compute the official DQI cost from a complete verification result."""
    value_errors = _validate_count(value_errors, name="value_errors")
    phase_errors = _validate_count(phase_errors, name="phase_errors")
    qubits = _validate_count(qubits, name="qubits")
    if value_errors < 0 or phase_errors < 0:
        raise ValueError("error counts must be non-negative")
    if qubits <= 0:
        raise ValueError("qubits must be positive")
    if (
        isinstance(mean_toffoli_count, bool)
        or not isinstance(mean_toffoli_count, (int, float))
        or not math.isfinite(float(mean_toffoli_count))
        or mean_toffoli_count <= 0
    ):
        raise ValueError("mean_toffoli_count must be finite and positive")

    verified_shots = _validate_count(verified_shots, name="verified_shots")
    if verified_shots <= 0:
        raise ValueError("verified_shots must be positive")
    total_errors = value_errors + phase_errors
    if total_errors > verified_shots:
        raise ValueError("total errors cannot exceed verified_shots")
    epsilon_plus = clopper_pearson_upper_bound(
        total_errors, verified_shots, log2_delta=log2_delta
    )
    if epsilon_plus >= MAX_EFFECTIVE_ERROR_RATE:
        raise ValueError(
            f"epsilon_plus={epsilon_plus:.12g} is not below 1/16; "
            "the official DQI verifier would reject the run"
        )
    repetition_factor = repetition_overhead(epsilon_plus)
    empirical_error_rate = total_errors / verified_shots
    official_cost = (
        repetition_factor
        * (qubits**2)
        * float(mean_toffoli_count)
    )
    return DqiReliabilityCost(
        value_errors=value_errors,
        phase_errors=phase_errors,
        verified_shots=verified_shots,
        empirical_error_rate=empirical_error_rate,
        epsilon_plus=epsilon_plus,
        repetition_factor=repetition_factor,
        qubits=qubits,
        mean_toffoli_count=float(mean_toffoli_count),
        official_cost=official_cost,
    )
