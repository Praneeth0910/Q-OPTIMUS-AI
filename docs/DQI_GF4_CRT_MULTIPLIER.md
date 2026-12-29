# DQI 42-AND GF(2^12) multiplier

This module builds a bilinear multiplication circuit specification using the
GF(4^6) Chinese-remainder approach described in María Pérez Schmit's
MIT-licensed *Verifiable Quantum Circuit Compilation* project.

## Representation and provenance

The 12-bit field is represented as a tower:

    GF(2^12) = GF(4^6)
             = GF(((GF(2^3))^2)^2)

The implementation derives the tower basis and then constructs an explicit
ring isomorphism into the repository's GF(2^12) polynomial basis (modulus
0x1053). It does not assume that integer bit layouts in the tower and
polynomial bases are interchangeable.

The adapted source's MIT license is retained in
licenses/DQI_GF4_MULTIPLIER_MIT_LICENSE.txt. The original project is:
https://github.com/MaricelPS/verifiable-quantum-compilation

## Exact 42-term construction

The GF(4^6) Chinese-remainder decomposition uses:
- evaluation at the four GF(4) roots;
- one leading-coefficient functional;
- remainder coordinates for one representative from each of the three
  Frobenius-conjugate pairs of irreducible monic quadratics over GF(4).

Each of the 14 GF(4) products is implemented with three GF(2) AND products
using a Karatsuba identity, yielding 42 bilinear terms. Each term is a triple
(x_mask, y_mask, output_mask) and contributes the AND of two linear forms to
one or more output bits.

The output masks are not obtained from random product samples. They are
solved from all 144 pairs of the 12 input basis vectors. Since the target
field multiplication and every term are bilinear over GF(2), agreement on
those 144 pairs is an exact certificate for all 4096 x 4096 input pairs.

## Polynomial-basis composition

The tower basis is generated independently. The module finds a primitive
element, derives its minimal polynomial, finds a corresponding root in the
project's modulus-0x1053 field, and computes the linear isomorphism T and
T^-1. The 42 masks are precomposed with T^-1 on both inputs and T on the
output. A second complete 144-basis-pair certificate checks the resulting
terms directly against evaluation.dqi_field.gf_multiply.

## Current scope

The module emits an exact classical bilinear term list only. It does not yet
replace KickMix's ixor_gf2_mul operation inside the official synchronized EEA
builder. A follow-up integration must:
1. implement an MBUC emitter for controlled multiplication;
2. expose the 42-AND primitive through a builder adapter;
3. differential-test it against the official field multiplication primitive;
4. build complete DQI candidates and run the unmodified verifier on multiple
   independently salted shots.

No reversible circuit, official DQI verifier PASS, score improvement, or
submission is claimed by this module.
