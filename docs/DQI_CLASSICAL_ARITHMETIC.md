# DQI classical finite-field and polynomial kernel

This milestone establishes a small, auditable classical algebra layer for
research on the DQI Reed–Solomon decoder. It intentionally does not claim to
implement the full decoder, emit reversible gates, or pass the official DQI
verifier.

## Field contract

The module uses polynomial-basis elements in the integer range 0..4095:

- bit k is the coefficient of alpha to the power k;
- addition is XOR;
- multiplication is polynomial multiplication modulo
  alpha^12 + alpha^6 + alpha^4 + alpha + 1 = 0x1053;
- alpha is represented by integer 2.

The modulus is documented in independent DQI finite-field research
implementations. See the field declaration and report at:

https://github.com/superscienceandtech/Google-Quantum-AI/blob/f9642ccad52d7ec3e4c6d41357c8374ac92778de/src/dqi_decoder/field.py

https://github.com/superscienceandtech/Google-Quantum-AI/blob/f9642ccad52d7ec3e4c6d41357c8374ac92778de/docs/research/DQI_P009_REVERSIBLE_FINITE_FIELD_PRIMITIVES_REPORT.md

The module independently checks polynomial irreducibility and primitive
element order instead of trusting a precomputed table.

## Implemented operations

The evaluation.dqi_field module provides strict 12-bit element validation,
field addition, multiplication, squaring, exponentiation, inverse and
division, a Rabin irreducibility check for binary polynomials, primitive
element validation and immutable log/antilog tables.

The evaluation.dqi_polynomial module provides canonical low-degree-first
polynomial tuples, with the empty tuple representing zero, plus addition,
scaling, multiplication, long division, monic gcd, Horner evaluation and
formal derivative in characteristic two.

## Tests and evidence boundary

The tests cover all 4,095 nonzero field inverses, the complete 4,095-element
primitive-element cycle, the table multiplier's products with every element
for two fixed probes, deterministic field-law checks, and randomized
polynomial multiply/divide/gcd round trips.

These are classical finite-field and polynomial tests only. They do not
establish the exact official verifier's syndrome input and output conventions,
the Reed–Solomon syndrome construction and decoder's off-promise behavior,
reversible target-XOR behavior, clean ancilla, phase correctness, the official
DQI epsilon-plus confidence bound, or the resource score.

The next DQI milestone is a deterministic, small-instance syndrome and decoder
oracle tied to the competition's actual verifier contract, followed by a
reversible circuit construction. The downloaded official verifier assets are
the source of truth for that integration.
