# DQI official sampling and reliability model

This module adds a bounded classical implementation of the DQI verification
distribution and the competition's reliability-adjusted cost calculation.

## Error distribution

The official verifier draws each error weight k from probabilities w_k squared,
where w is the principal eigenvector of the DQI tridiagonal matrix. It then
samples distinct codeword positions uniformly, samples nonzero GF(2^12) values,
and samples one independent 12-bit measurement mask per codeword position.

The sampler in evaluation/dqi_sampling.py follows the official verifier's
random-number generator call order and uses the first-power syndrome convention:

    S_i = sum_j e_j * alpha**((i + 1) * j)

It is batch-oriented to avoid allocating the entire 102,400 x 4,095 mask matrix
at once. Each returned batch includes the planted sparse error patterns,
syndromes, measurement masks, and expected phase parities.

## Official reliability and cost

The evaluation.dqi_scoring module implements the official one-sided
Clopper-Pearson upper bound at confidence 1 - 2^log2_delta, the official
repetition overhead, and the DQI cost:

    epsilon_plus = CP_upper(value_errors + phase_errors, verified_shots)
    R = ln(2) / -ln(1/2 + 2 * sqrt(epsilon_plus))
    cost = R * qubits^2 * mean_toffoli_count

For the default 102,400 shots, zero observed failures still gives
epsilon_plus = 0.0008660587301657926 and R = 1.1912604648115832. A run whose
upper bound is at least 1/16 is rejected, matching the official verifier.

## Run tests

    python -m pytest tests/test_dqi_scoring.py tests/test_dqi_sampling.py -q

These tests cover the zero-failure confidence-bound reference value,
qubits-squared cost, weighted sampler normalization, deterministic sampling,
syndrome reconstruction, and measurement phase parity.

This is a classical sampling/scoring model. It does not verify a circuit,
simulate KickMix, or establish that a decoder is reversible or correct on the
official verifier's quantum inputs.
