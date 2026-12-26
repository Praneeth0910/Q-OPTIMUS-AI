"""Pure numerical helpers for bounded DFTHCSOS ANGLE precision screens.

These helpers only re-quantize the submitted angle-word table. They do not
verify chemistry accuracy, synthesize KickMix circuits, or estimate the
official portfolio score.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np


@dataclass(frozen=True, order=True)
class AnglePrecisionDesign:
    """One ANGLE word precision and QROM batch-size configuration."""

    brot: int
    batch_size: int

    def __post_init__(self) -> None:
        for name, value in (("brot", self.brot), ("batch_size", self.batch_size)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be an integer")
            if value <= 0:
                raise ValueError(f"{name} must be positive")
        if self.brot > 16:
            raise ValueError("brot above 16 is not supported by this bounded screen")


def quantize_angle_words(
    angle_words: np.ndarray,
    *,
    source_brot: int,
    target_brot: int,
) -> np.ndarray:
    """Rescale angle words with exact integer nearest-even rounding.

    The represented angle is theta/pi = word / 2**(brot - 1). This rescales
    from source_brot to target_brot and uses ties-to-even, avoiding float
    conversion and platform-dependent rounding.
    """
    for name, value in (
        ("source_brot", source_brot),
        ("target_brot", target_brot),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an integer")
        if not 1 <= value <= 16:
            raise ValueError(f"{name} must be in [1, 16]")

    words = np.asarray(angle_words)
    if words.ndim != 2 or not np.issubdtype(words.dtype, np.integer):
        raise ValueError("angle_words must be a two-dimensional integer array")
    if np.any(words < 0):
        raise ValueError("angle_words must be non-negative")
    if np.any(words >= (1 << source_brot)):
        raise ValueError("angle_words contain values outside source_brot width")

    values = words.astype(np.int64, copy=False)
    source_scale = 1 << (source_brot - 1)
    target_scale = 1 << (target_brot - 1)
    numerator = values * target_scale
    quotient, remainder = np.divmod(numerator, source_scale)
    twice_remainder = remainder * 2
    round_up = (twice_remainder > source_scale) | (
        (twice_remainder == source_scale) & ((quotient & 1) == 1)
    )
    quantized = quotient + round_up.astype(np.int64)

    # A value rounded to exactly 2*pi is equivalent to zero for this phase
    # encoding, so wrap the period boundary instead of saturating or failing.
    quantized %= 1 << target_brot
    return quantized.astype(np.int64, copy=False)


def build_precision_designs(
    brot_values: Iterable[int],
    batch_sizes: Iterable[int],
) -> tuple[AnglePrecisionDesign, ...]:
    """Return a deterministic, de-duplicated grid of bounded ANGLE designs."""
    brots = tuple(brot_values)
    batches = tuple(batch_sizes)
    if not brots or not batches:
        raise ValueError("brot_values and batch_sizes must both be non-empty")
    designs = {
        AnglePrecisionDesign(brot, batch_size)
        for brot in brots
        for batch_size in batches
    }
    return tuple(sorted(designs))


def validate_angle_word_shape(
    angle_words: np.ndarray,
    *,
    expected_rows: int,
    expected_angles: int,
) -> np.ndarray:
    """Check the official (N + R*B, N - 1) integer word-table shape."""
    words = np.asarray(angle_words)
    if words.ndim != 2 or not np.issubdtype(words.dtype, np.integer):
        raise ValueError("angle_words must be a two-dimensional integer array")
    if words.shape != (expected_rows, expected_angles):
        raise ValueError(
            f"angle_words must have shape {(expected_rows, expected_angles)}, "
            f"got {words.shape}"
        )
    if np.any(words < 0):
        raise ValueError("angle_words must be non-negative")
    return words.astype(np.int64, copy=False)
