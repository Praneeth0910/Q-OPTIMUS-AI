# DQI classical Reed-Solomon syndrome model

This is a second, deliberately scoped DQI foundation milestone. It adds an
end-to-end classical error-pattern model on top of the GF(2^12) field and
polynomial operations in evaluation/dqi_field.py and
evaluation/dqi_polynomial.py.

## Explicit syndrome convention

For a sparse error pattern with distinct positions j and nonzero field
magnitudes e_j, define X_j = alpha**j and:

    S_i = sum_j e_j * X_j**(i + 1),  i = 0..69

The default first-power offset of one matches the DQI verifier header, which
defines S_i = sum_j e_j * alpha**((i+1)j). The module also supports an explicit
zeroth-power test mode (first_power=0). With 70 consecutive syndromes, the
generic Reed-Solomon error locator has a correction radius of up to 35 errors
under this convention.

The official DQI source mirror at
https://github.com/qarena-ai/dqi states that its verifier files are byte-for-byte
copies of the competition assets and publishes SHA-256 digests:
- verifier: f14274bc0943fb9769ddb01131be6063191a15009fe1caf1d4bdd9fd25194e65
- reference circuit builder: 2b8e1b80a806157c333a7e308eaf2499ee09de499efbc05875202c327959959e

These are public-mirror fingerprints, not a substitute for checking the
owner's freshly downloaded Kaggle files. The local competition asset bundle
remains the integration source of truth.

## Decoder stages

1. Build consecutive power syndromes from a sparse set of distinct error
   locations and nonzero magnitudes.
2. Run Berlekamp-Massey to recover the minimal connection/locator polynomial.
3. Search the 4,095 nonzero evaluation points for inverse-location roots.
4. Form the truncated error evaluator Omega = S * Lambda mod z^n and recover
   magnitudes with Forney's formula Omega(root) / Lambda'(root), including the
   first-power offset correction for alternate fixtures.
5. Retain a separate Vandermonde/Gauss-Jordan solver as an independent
   classical cross-check.
6. Reconstruct every supplied syndrome and reject any result that does not
   match the complete input sequence.

The module also computes the DQI phase parity from a decoded error word and
the 4,095 classical 12-bit mask words:

    phase_parity = sum_j popcount(e_j AND M_j) mod 2

The implementation is a classical oracle only. It does not emit a reversible
circuit, preserve quantum input registers, perform measurement-based
uncomputation, compute the competition epsilon-plus confidence bound, or
report a DQI cost.

## Tests

The deterministic tests decode synthetic supports of 0, 1, 2, 7, 20 and 35
errors using the verifier-style first-power convention, check both first_power
modes, compare the locator polynomial to an independently assembled product
of its linear factors, check magnitude and phase-parity recovery, and reject
an over-capacity 36-error fixture plus malformed/unstructured inputs.

## Required next integration gate

Before using this decoder to guide a KickMix circuit generator:

- fetch and pin the official DQI verifier and reference circuit from the
  competition assets;
- establish its exact syndrome construction, indexing, error-location
  mapping, phase convention, output XOR behavior, and behavior outside the
  promised error domain;
- compare the official reference decoder on generated small fixtures against
  this classical oracle;
- add differential tests for all known verifier branches and edge cases.

No quantum correctness, official verifier PASS, candidate promotion, or Kaggle
submission is claimed by this milestone.
