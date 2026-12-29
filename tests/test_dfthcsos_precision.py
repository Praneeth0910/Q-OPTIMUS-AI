from __future__ import annotations

import numpy as np
import pytest

from evaluation.dfthcsos_precision import (
    AnglePrecisionDesign,
    build_precision_designs,
    quantize_angle_words,
    validate_angle_word_shape,
)


def test_equal_precision_is_byte_value_preserving():
    words = np.asarray([[0, 1, 1024, 2047], [2, 100, 2048, 4095]])
    assert np.array_equal(
        quantize_angle_words(words, source_brot=12, target_brot=12),
        words,
    )


def test_quantization_uses_exact_nearest_even_ties():
    words = np.asarray([[1, 3, 5, 7, 9, 11]], dtype=np.int64)
    # 12-bit to 11-bit scale halves the integer words. Halfway ties go to even.
    assert quantize_angle_words(
        words, source_brot=12, target_brot=11
    ).tolist() == [[0, 2, 2, 4, 4, 6]]


def test_quantization_scales_angles_not_raw_bit_prefixes():
    words = np.asarray([[1024, 2048, 3072]], dtype=np.int64)
    result = quantize_angle_words(
        words, source_brot=12, target_brot=10
    )
    assert result.tolist() == [[256, 512, 768]]


def test_invalid_word_shape_and_range_are_rejected():
    with pytest.raises(ValueError, match="two-dimensional"):
        quantize_angle_words(np.asarray([1, 2]), source_brot=12, target_brot=8)
    with pytest.raises(ValueError, match="non-negative"):
        quantize_angle_words(np.asarray([[-1]]), source_brot=12, target_brot=8)
    with pytest.raises(ValueError, match="outside source_brot"):
        quantize_angle_words(np.asarray([[4096]]), source_brot=12, target_brot=8)


@pytest.mark.parametrize("value", [True, False, 0, 17, 1.0])
def test_invalid_precision_is_rejected(value):
    with pytest.raises((TypeError, ValueError)):
        AnglePrecisionDesign(value, 8)


def test_grid_is_sorted_and_deduplicated():
    assert build_precision_designs([12, 8, 12], [8, 4, 8]) == (
        AnglePrecisionDesign(8, 4),
        AnglePrecisionDesign(8, 8),
        AnglePrecisionDesign(12, 4),
        AnglePrecisionDesign(12, 8),
    )


def test_angle_word_shape_is_checked_against_official_rows_and_angles():
    words = np.zeros((3976, 75), dtype=np.int64)
    assert validate_angle_word_shape(
        words, expected_rows=3976, expected_angles=75
    ).shape == (3976, 75)
    with pytest.raises(ValueError, match="shape"):
        validate_angle_word_shape(
            words, expected_rows=3976, expected_angles=74
        )


def test_values_rounded_to_full_turn_wrap_to_zero():
    words = np.asarray([[4095]], dtype=np.int64)
    assert quantize_angle_words(
        words, source_brot=12, target_brot=7
    ).tolist() == [[0]]
