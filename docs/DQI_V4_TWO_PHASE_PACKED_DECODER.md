# DQI v4: constant-schedule two-phase packed decoder

This experiment ports the DQI v4 decoder published in María Pérez Schmit's
MIT-licensed repository:

    https://github.com/MaricelPS/verifiable-quantum-compilation

The MIT license text is retained in
licenses/DQI_V4_UPSTREAM_MIT_LICENSE.txt. Competition data, the official
verifier and KickMix binary remain local and are not redistributed.

## What is being ported

The decoder replaces the official synchronized extended Euclidean algorithm
with a constant-schedule, two-phase key-equation solver:

1. **Phase 1 — Bernstein–Yang-style divsteps.** It runs exactly 70 steps on
   reversed polynomial remainders. Each quotient is stashed in a register
   released by exact division by x.
2. **Phase 2 — transition replay.** It replays the transition matrices in
   reverse order, popping the quotient stash and rebuilding the reversed
   error evaluator and locator polynomials.
3. **Forney/MBUC phase.** It evaluates the reversed polynomials at all 4,095
   positions, applies the phase kickback for the error word, and uncomputes
   temporary state.
4. **Packed storage.** The two remainder polynomials share one 143-register
   array; the phase-1 and phase-2 workspaces are sized from
   bounds_k20.json. A 23-qubit exception register contains two 7-bit indexed
   slots, a 7-bit overflow-event counter, and a 2-bit stored-slot counter.
   Only the first two exception indices are available for phase-2 swap
   reconstruction; later events are counted but not individually indexed.

The package includes the complete upstream tower arithmetic and 42-AND
GF(2^12) GF(4^6)-CRT multiplier, plus the classical divstep, packed-layout and
Forney models. Package imports have been adapted to this repository's
Q_OPTIMUS_OFFICIAL_ROOT and Q_OPTIMUS_KICKMIX_PATH configuration. The official
reference decoder and verifier are not patched or copied into the package.

## Published upstream evidence (not a result from this repository)

The upstream DQI README reports its v4 full-verifier run at 1,811 qubits,
966,684 mean Toffolis per shot, 5 failures in 102,400 shots, and score
3.846×10^12, approximately 6.35× better than the reference. Its five-salt
summary reports 5–11 failures and an average improvement around 6.31×.

Those are the upstream author's published results. They have **not** been
replicated by this repository, and they are not asserted as our candidate's
resources or score. The original k_min=20 layout excludes low-error shots
and has only one indexed exception slot. This branch stores the first two
exception indices, tracks later events in a 7-bit overflow counter, and
reversibly restores the bookkeeping across the full 70-step schedule.
However, decoder correctness is still only guaranteed for shots with at most
two exceptional steps: later indices are counted but are not available for
phase-2 swap reconstruction. The official verifier's multi-salt result is
the acceptance gate.

## Local validation sequence

After fetching the competition package:

    python scripts/fetch_competition_assets.py
    python scripts/audit_dqi_contract.py

First run the classical two-phase model without the simulator:

    python -m pytest experiments/dqi_v4/tests/test_two_phase.py -m "not slow" -q

Then run the KickMix basis-state, ancilla and phase tests, followed by the
small-instance/full-circuit tests:

    python -m pytest experiments/dqi_v4/tests -q

The full paired-seed campaign builds a fresh candidate and compares it with
the official sample circuit:

    python scripts/run_dqi_v4_campaign.py
    python scripts/run_dqi_v4_campaign.py --authorize-official-verification \
      --salt dqi-v4-a --salt dqi-v4-b --salt dqi-v4-c --salt dqi-v4-d --salt dqi-v4-e

Each baseline/candidate pair receives the same explicit verifier seed for a
given salt, so the two circuits are tested on identical random syndromes and
simulator randomness. The campaign records the candidate file hash, verifier
and KickMix hashes, resources, per-salt value/phase failures, effective error
rate and official score. Existing candidate outputs are never overwritten.

## Evidence boundary

A passing classical model does not prove the reversible circuit. A passing
KickMix unit test does not prove the full DQI phase/uncomputation contract.
Only a PASS from the unmodified official verifier for every recorded salt
counts as a validated DQI v4 result. No Kaggle submission is made by this
experiment.
