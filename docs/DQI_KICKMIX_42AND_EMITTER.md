# DQI KickMix 42-AND multiplier emitter

This module connects the exact polynomial-basis 42-term bilinear map from
\`evaluation.dqi_gf4_multiplier\` to a KickMix-compatible builder adapter.

## Interception and semantics

The official DQI reference builder calls:

    builder.ixor_gf2_mul(left, right, target=..., field=..., control=...)

The adapter forwards every other builder method unchanged and intercepts only
this field multiplication primitive. It preserves the target-XOR contract:

    target ^= left * right

When no control is supplied, each bilinear term computes one AND with
\`init_and\`, fans that scratch bit out to the selected output bits, then clears
it with \`del_and\`. When the operation is externally controlled, a second
measurement-based AND combines the product term with the control qubit before
the output toggles. All linear-form and AND scratch qubits are cleaned and
freed before returning.

## Tests and limitations

The fake-builder tests evaluate the emitted operation sequence for 12-bit
inputs and compare it with the repository's field multiplier, including
controlled and uncontrolled operations and nonzero initial target values.
These are classical truth-table tests; they do not simulate KickMix's phase
semantics.

The adapter is not yet installed in a complete reference-decoder build
workflow. The next integration gate is a byte-pinned import of the official
reference builder, differential comparison of complete baseline and adapted
DQI circuits on the official verifier across independent salts, and measured
R*Q^2*T cost. No verifier PASS or score improvement is claimed by these unit
tests alone.
