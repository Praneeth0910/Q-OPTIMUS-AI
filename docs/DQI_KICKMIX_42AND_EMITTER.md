# DQI KickMix 42-AND multiplier emitter

This module connects the exact polynomial-basis 42-term bilinear map from
evaluation.dqi_gf4_multiplier to a KickMix-compatible builder adapter.

## Interception and semantics

The official DQI reference builder calls:

    builder.ixor_gf2_mul(left, right, target=..., field=..., control=...)

The adapter forwards every other builder method unchanged and intercepts only
this field multiplication primitive. It preserves the target-XOR contract:

    target ^= left * right

Linear forms are prepared directly on the input registers: a sequence of
CNOTs folds each nonzero GF(2)-linear form onto its lowest selected qubit, and
the inverse CNOT sequence restores the original operand register.

For an uncontrolled term with one output bit, the adapter emits a direct CCX.
For an uncontrolled term with multiple output bits, it computes one MBUC AND,
fans that bit out with CNOTs, and clears it with del_and. Under an external
quantum control, a product AND is combined with the control either by a direct
CCX (single output) or by a second MBUC AND and CNOT fan-out (multiple outputs).
Every temporary AND is paired with del_and and all input-register basis
changes are undone.

## Tests and limitations

The symbolic-builder tests cover controlled and uncontrolled multiplication,
nonzero initial target values, input preservation, scratch cleanup, and
deterministic random GF(2^12) operands. These tests validate the classical
basis-state truth table only; they do not simulate KickMix's measurement-phase
semantics or official decoder-wide integration.

The next gate is to wrap the official Proos-Zalka reference builder with this
proxy, build complete baseline and optimized DQI circuits using the owner's
local competition assets, and run the unmodified verifier over multiple
independent salts. No verifier PASS or score improvement is claimed by the
unit tests alone.
