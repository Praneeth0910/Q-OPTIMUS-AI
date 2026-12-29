# DQI classical Euclidean key-equation model

This milestone provides a third independently testable classical route through
the DQI Reed-Solomon key equation. It implements polynomial extended Euclid
over the repository's GF(2^12) arithmetic.

## Euclidean recurrence

For the syndrome polynomial S(z) and n syndrome coordinates, the solver uses:

    r0 = z**n,  r1 = S(z)
    t0 = 0,     t1 = 1

Each classical iteration computes:

    q, r = divmod(r0, r1)
    r0, r1 = r1, r
    t0, t1 = t1, t0 + q*t1

It stops when degree(r1) is below the allowed error count. The resulting locator is normalized to Lambda(0)=1, the evaluator is the
corresponding normalized remainder, and the decoder checks that the locator
has exactly one field root per degree before recovering and validating
magnitudes with the classical Forney model. The implementation verifies the key equation directly:

    Omega(z) == S(z) * Lambda(z) mod z**n

## Cross-checks

For synthetic supports with 0, 1, 2, 7, 20 and 35 errors, the tests compare:

- the normalized Euclidean locator against the Berlekamp-Massey locator;
- the Euclidean remainder against the Forney error-evaluator polynomial;
- the full field-root set and Forney error magnitudes;
- reconstruction of all syndrome coordinates from the decoded position/value pairs.

The test fixtures cover both first_power=0 and the official DQI first_power=1
syndrome convention. A 36-error fixture must exceed the configured correction
capacity and be rejected.

## Important limitation

This is variable-length classical polynomial Euclid. The official competition
reference circuit uses a reversible synchronized EEA with a fixed iteration
schedule, quantum workspace, measurement-based uncomputation and phase
kickback. This module does not reproduce that circuit schedule or its resource
cost. It supplies a separate classical key-equation oracle for validating a
future reversible implementation.
