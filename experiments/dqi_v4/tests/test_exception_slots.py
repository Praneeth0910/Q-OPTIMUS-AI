from __future__ import annotations

import pytest

from experiments.dqi_v4.exception_slots import (
    EXCEPTION_SLOT_BITS,
    MAX_EXCEPTION_SLOTS,
    clear_exception,
    contains_exception,
    reverse_phase2_restore,
    store_exception,
    validate_slots,
)


def test_first_empty_slot_preserves_distinct_exception_indices():
    slots = (0, 0)
    slots = store_exception(slots, 4)
    assert slots == (5, 0)
    slots = store_exception(slots, 19)
    assert slots == (5, 20)
    assert contains_exception(slots, 4)
    assert contains_exception(slots, 19)


def test_phase2_consumes_in_reverse_order_and_reverse_phase2_restores_in_forward_order():
    original = (5, 20)
    phase2 = clear_exception(original, 19)
    phase2 = clear_exception(phase2, 4)
    assert phase2 == (0, 0)

    restored = reverse_phase2_restore(phase2, 4)
    restored = reverse_phase2_restore(restored, 19)
    assert restored == original


def test_phase1_reverse_clears_each_recorded_exception_once():
    slots = store_exception((0, 0), 2)
    slots = store_exception(slots, 60)
    slots = clear_exception(slots, 60)
    slots = clear_exception(slots, 2)
    assert slots == (0, 0)


def test_capacity_and_duplicate_step_are_rejected():
    slots = store_exception((0, 0), 1)
    with pytest.raises(ValueError, match="already recorded"):
        store_exception(slots, 1)
    slots = store_exception(slots, 7)
    with pytest.raises(OverflowError, match="capacity 2 exceeded"):
        store_exception(slots, 9)


def test_invalid_slot_width_and_step_indices_are_rejected():
    assert EXCEPTION_SLOT_BITS == 7
    assert MAX_EXCEPTION_SLOTS == 2
    with pytest.raises(ValueError, match="length 2"):
        validate_slots((0,))
    with pytest.raises(ValueError, match="seven bits"):
        validate_slots((128, 0))
    with pytest.raises(ValueError, match="step_index"):
        store_exception((0, 0), 70)
    with pytest.raises(TypeError, match="step_index"):
        store_exception((0, 0), True)
    with pytest.raises(ValueError, match="not recorded"):
        clear_exception((0, 0), 4)
