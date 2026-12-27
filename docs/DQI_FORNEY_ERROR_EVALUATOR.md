# DQI Forney error-evaluator model

This milestone adds a second, independent classical route for recovering
Reed-Solomon error magnitudes from the syndrome sequence. It uses the standard
error-evaluator polynomial instead of solving a dense Vandermonde system.

## Key-equation construction

For the DQI convention:

    S_i = sum_j e_j * X_j**(i + 1),  X_j = alpha**j

the error-locator polynomial is:

    Lambda(z) = product_j (1 + X_j*z)

The error-evaluator polynomial is the finite product truncated to the
available syndrome sequence:

    Omega(z) = S(z) * Lambda(z) mod z**n

At the root z = X_j**(-1), the magnitude is recovered by:

    e_j = Omega(z) / Lambda'(z)

For the explicitly supported alternate convention with first_power = a, the
magnitude formula includes X_j**(1-a). The official DQI convention uses
a = 1, so this correction factor is one.

## Implementation and independent cross-check

The DQI decoder model now:
1. runs Berlekamp-Massey to obtain Lambda;
2. locates all roots over the 4,095 nonzero field elements;
3. forms Omega from the syndrome and locator polynomials;
4. evaluates Omega and Lambda' at each inverse location;
5. computes magnitudes with Forney's formula;
6. reconstructs every syndrome as a final classical consistency check.

The previous Vandermonde/Gauss-Jordan magnitude solver remains available as an
independent oracle. Tests compare the two methods for error weights
1, 2, 7, 20 and 35 under both first_power=0 and first_power=1, checking exact
error positions and magnitudes.

This remains a classical mathematical decoder. It does not provide a
reversible EEA, Chien search, or Forney circuit; does not restore quantum
syndrome registers; and does not prove the official circuit's phase or
workspace contract.
