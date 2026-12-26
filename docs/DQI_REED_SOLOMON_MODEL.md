# DQI classical Reed-Solomon syndrome model

This is a second, deliberately scoped DQI foundation milestone. It adds an
end-to-end classical error-pattern model on top of the GF(2^12) field and
polynomial operations in evaluation/dqi_field.py and
evaluation/dqi_polynomial.py.

## Explicit syndrome convention

For a sparse error pattern with distinct positions i and nonzero field
magnitudes e_i, define:

    X_i = alpha**i
    S_j = sum_i e_i * X_i**j

The model uses positions 0..4094, alpha=2, and a caller-selected number of
consecutive syndromes. With 70 syndromes, the generic Reed-Solomon error
locator has a unique correction radius of up to 35 errors under this
power-syndrome convention.

This convention is made explicit to make the model reproducible. It is not
presented as the official DQI verifier's exact syndrome indexing, matrix,
error distribution, or phase contract. Those must be resolved by running and
inspecting the downloaded official competition verifier before this model is
used as an implementation oracle.

## Decoder stages

1. Build consecutive power syndromes from a sparse set of distinct error
   locations and nonzero magnitudes.
2. Run Berlekamp-Massey to recover the minimal connection/locator polynomial.
3. Search the 4,095 nonzero evaluation points for inverse-location roots.
4. Recover magnitudes by solving the first L Vandermonde equations over
   GF(2^12).
5. Reconstruct every supplied syndrome and reject any result that does not
   match the complete input sequence.

The implementation is a classical oracle only. It does not emit a reversible
circuit, preserve quantum input registers, perform measurement-based
uncomputation, compute the competition epsilon-plus confidence bound, or
report a DQI cost.

## Tests

The deterministic tests decode synthetic supports of 0, 1, 2, 7, 20 and 35
errors, compare the locator polynomial to an independently assembled product
of its linear factors, check magnitude recovery, and reject an over-capacity
36-error fixture plus malformed/unstructured inputs.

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
