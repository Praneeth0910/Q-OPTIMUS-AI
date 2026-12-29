from __future__ import annotations

import random
from dataclasses import dataclass

import pytest

from evaluation.dqi_field import gf_multiply
from evaluation.dqi_kickmix_emitter import KickMixGf4MultiplierEmitter


@dataclass(frozen=True)
class FakeQ:
    index: int


class FakeKickMix:
    @staticmethod
    def array(values):
        return tuple(values)


class FakeBuilder:
    def __init__(self):
        self.values = {}
        self.next_index = 0
        self.allocated = []
        self.ccx_count = 0
        self.init_and_count = 0
        self.del_and_count = 0

    def alloc_qubits(self, count):
        result = tuple(FakeQ(self.next_index + index) for index in range(count))
        self.next_index += count
        self.allocated.append(result)
        for qubit in result:
            self.values[qubit] = 0
        return result

    def free(self, qubits):
        for qubit in qubits:
            assert self.values[qubit] == 0
            del self.values[qubit]

    def cx(self, control, target):
        controls = control if isinstance(control, (tuple, list)) else (control,)
        targets = target if isinstance(target, (tuple, list)) else (target,)
        parity = 0
        for qubit in controls:
            parity ^= self.values[qubit]
        for qubit in targets:
            self.values[qubit] ^= parity

    def ccx(self, left, right, target):
        self.ccx_count += 1
        self.values[target] ^= self.values[left] & self.values[right]

    def init_and(self, left, right, target):
        self.init_and_count += 1
        assert self.values[target] == 0
        self.values[target] = self.values[left] & self.values[right]

    def del_and(self, left, right, target):
        self.del_and_count += 1
        assert self.values[target] == self.values[left] & self.values[right]
        self.values[target] = 0


class FakeField:
    degree = 12


def _make_inputs(builder, left_value, right_value, target_value, control_value):
    left = builder.alloc_qubits(12)
    right = builder.alloc_qubits(12)
    target = builder.alloc_qubits(12)
    control = builder.alloc_qubits(1)[0]
    for index in range(12):
        builder.values[left[index]] = (left_value >> index) & 1
        builder.values[right[index]] = (right_value >> index) & 1
        builder.values[target[index]] = (target_value >> index) & 1
    builder.values[control] = control_value
    return left, right, target, control


def _read_register(builder, register):
    return sum(builder.values[qubit] << index for index, qubit in enumerate(register))


def _discard_fixture_registers(builder, *registers):
    for register in registers:
        for qubit in register:
            builder.values[qubit] = 0
        builder.free(register)


@pytest.mark.parametrize("control_value", [0, 1])
@pytest.mark.parametrize("seed", [17, 91, 2026])
def test_emitter_matches_field_multiplication_truth_table(control_value, seed):
    rng = random.Random(seed)
    builder = FakeBuilder()
    emitter = KickMixGf4MultiplierEmitter(builder, FakeKickMix(), FakeField())

    for _ in range(100):
        left_value = rng.randrange(1 << 12)
        right_value = rng.randrange(1 << 12)
        target_value = rng.randrange(1 << 12)
        left, right, target, control = _make_inputs(
            builder,
            left_value,
            right_value,
            target_value,
            control_value,
        )
        emitter.ixor_gf2_mul(
            left,
            right,
            target=target,
            field=FakeField(),
            control=control,
        )

        expected = target_value ^ (
            gf_multiply(left_value, right_value) if control_value else 0
        )
        assert _read_register(builder, target) == expected
        assert _read_register(builder, left) == left_value
        assert _read_register(builder, right) == right_value
        assert builder.values[control] == control_value
        assert builder.init_and_count == builder.del_and_count
        _discard_fixture_registers(
            builder, left, right, target, (control,)
        )


def test_uncontrolled_multiplier_uses_direct_ccx_for_single_output_terms():
    builder = FakeBuilder()
    emitter = KickMixGf4MultiplierEmitter(builder, FakeKickMix(), FakeField())
    left, right, target, control = _make_inputs(builder, 0x123, 0xACE, 0x5A5, 1)
    emitter.ixor_gf2_mul(left, right, target=target, field=FakeField())
    assert _read_register(builder, target) == (
        0x5A5 ^ gf_multiply(0x123, 0xACE)
    )
    assert builder.init_and_count == builder.del_and_count
    _discard_fixture_registers(builder, left, right, target, (control,))


def test_false_control_is_a_noop_without_scratch_allocation():
    builder = FakeBuilder()
    emitter = KickMixGf4MultiplierEmitter(builder, FakeKickMix(), FakeField())
    left, right, target, _ = _make_inputs(builder, 7, 19, 23, 0)
    before = len(builder.allocated)
    emitter.ixor_gf2_mul(
        left,
        right,
        target=target,
        field=FakeField(),
        control=False,
    )
    assert len(builder.allocated) == before


def test_rejects_wrong_field_degree_and_register_widths():
    builder = FakeBuilder()
    emitter = KickMixGf4MultiplierEmitter(builder, FakeKickMix(), FakeField())
    with pytest.raises(ValueError, match="degree"):
        emitter.ixor_gf2_mul(
            (0,) * 12, (0,) * 12, target=(0,) * 12,
            field=type("OtherField", (), {"degree": 8})(),
        )
    with pytest.raises(ValueError, match="12 qubits"):
        emitter.ixor_gf2_mul(
            (0,) * 11, (0,) * 12, target=(0,) * 12, field=FakeField(),
        )


def test_proxy_forwards_unmodified_builder_methods():
    builder = FakeBuilder()
    emitter = KickMixGf4MultiplierEmitter(builder, FakeKickMix(), FakeField())
    assert emitter.alloc_qubits(1) == builder.allocated[-1]
    assert emitter._builder is builder
