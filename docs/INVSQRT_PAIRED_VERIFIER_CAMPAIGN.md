# INVSQRT paired-seed official verifier campaign

This runner connects the existing exhaustive integer model and KickMix
candidate builder to the competition's unmodified INVSQRT verifier.

## Campaign gates

1. Resolve the selected local competition asset root and validate the
   asset-manifest entries for the official INVSQRT verifier and reference
   circuit helper.
2. Import KickMix and the official verifier from that selected asset root;
   check that imported modules resolve to the expected local paths.
3. Build the candidate through evaluation.invsqrt_circuit_builder, which
   first checks every valid input in the INVSQRT integer model. A design that
   fails the full-domain error/tolerance gate is never synthesized.
4. Load the official baseline sample_submission/invsqrt.kmb and the saved
   candidate from their exact file paths.
5. For each salt, derive one deterministic seed and pass that identical seed
   to baseline and candidate. The paired comparison therefore uses identical
   input values and simulator randomness.
6. Record the official verifier's score, Q, Toffoli-equivalent cost, T-count,
   rotation count, epsilon, reaction depth, worst error margin, worst x,
   verified-shot count and circuit SHA-256.
7. Write a campaign receipt without overwriting existing candidate,
   build-receipt or campaign files.

## Build-only and full verification modes

Build-only mode is the default. It runs the full-domain integer-model gate and
synthesizes a fresh candidate but does not run the expensive official
simulator.

Full official verification requires:

    --authorize-official-verification

The official verifier defaults to 64 shots per input x. A full competition
run covers every valid x from 1 through 3,133,452 for every shot. The default
batch size is 256 and must divide the total number of shots. Set max-workers
to 1 for conservative memory use, or raise it when local memory allows.

Example:

    python scripts/fetch_competition_assets.py
    python scripts/run_invsqrt_campaign.py
    python scripts/run_invsqrt_campaign.py --authorize-official-verification \
      --salt invsqrt-a --salt invsqrt-b --salt invsqrt-c \
      --salt invsqrt-d --salt invsqrt-e

For a quick early screen, use shots-per-x 1 and a compatible batch size
(e.g. 4). This is not the full official shot count and must be labelled as a
screen, not a final campaign result.

## Evidence boundary

The integer-model gate is a necessary numerical precondition, not a circuit
verification. Static circuit resources are not the official cost. Only a PASS
from the unmodified official verifier for both baseline and candidate on all
requested paired seeds, bound to the recorded circuit hash, is a validated
result. The script never submits to Kaggle.
