"""Classical specification for the DQI v4 reversible exception-slot register.

Each 7-bit slot stores step_index + 1; zero means empty. The circuit stores
exceptions in first-empty order during phase 1, clears matching slots during
phase 2, restores exceptions in ascending step order during reverse phase 2,
then clears them again while reversing phase 1.
"""
from __future__ import annotations

EXCEPTION_SLOT_BITS = 7
MAX_EXCEPTION_SLOTS = 2
MAX_STEP_INDEX = 69
SLOT_VALUE_LIMIT = 1 << EXCEPTION_SLOT_BITS


def _validate_step(step_index: int) -> int:
    if isinstance(step_index, bool) or not isinstance(step_index, int):
        raise TypeError("step_index must be an integer")
    if not 0 <= step_index <= MAX_STEP_INDEX:
        raise ValueError(f"step_index must be in [0, {MAX_STEP_INDEX}]")
    return step_index


def validate_slots(slots: tuple[int, ...]) -> tuple[int, ...]:
    if not isinstance(slots, tuple) or len(slots) != MAX_EXCEPTION_SLOTS:
        raise ValueError(
            f"slots must be a tuple of length {MAX_EXCEPTION_SLOTS}"
        )
    for value in slots:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("slot values must be integers")
        if not 0 <= value < SLOT_VALUE_LIMIT:
            raise ValueError("slot values must fit in seven bits")
    nonzero = [value for value in slots if value]
    if len(nonzero) != len(set(nonzero)):
        raise ValueError("exception step indices must be unique across slots")
    return slots


def store_exception(
    slots: tuple[int, ...],
    step_index: int,
) -> tuple[int, ...]:
    """Store one exception in the first empty slot or reject capacity overflow."""
    slots = validate_slots(slots)
    step_index = _validate_step(step_index)
    encoded = step_index + 1
    if encoded in slots:
        raise ValueError(f"step {step_index} is already recorded")
    try:
        empty = slots.index(0)
    except ValueError as exc:
        raise OverflowError(
            f"exception capacity {MAX_EXCEPTION_SLOTS} exceeded"
        ) from exc
    result = list(slots)
    result[empty] = encoded
    return tuple(result)


def contains_exception(
    slots: tuple[int, ...],
    step_index: int,
) -> bool:
    slots = validate_slots(slots)
    encoded = _validate_step(step_index) + 1
    return encoded in slots


def clear_exception(
    slots: tuple[int, ...],
    step_index: int,
) -> tuple[int, ...]:
    """Clear exactly one matching step marker, preserving the other slot."""
    slots = validate_slots(slots)
    encoded = _validate_step(step_index) + 1
    matches = [index for index, value in enumerate(slots) if value == encoded]
    if not matches:
        raise ValueError(f"step {step_index} is not recorded")
    if len(matches) != 1:
        raise ValueError(f"step {step_index} is recorded more than once")
    result = list(slots)
    result[matches[0]] = 0
    return tuple(result)


def reverse_phase2_restore(
    slots: tuple[int, ...],
    step_index: int,
) -> tuple[int, ...]:
    """Restore markers in the phase-2 reverse traversal (ascending step order)."""
    return store_exception(slots, step_index)
