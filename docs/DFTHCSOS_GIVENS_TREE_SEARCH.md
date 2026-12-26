# DFTHCSOS Givens-tree search

This experiment varies the Givens tree while preserving the input unit-vector
set represented by the source sample's `angle_words` table.

## Method

1. Load the source factorization, quantized angle words and source tree from
   the local official sample submission.
2. Reconstruct the source unit vectors with the official DFTHC math helper.
3. Generate alternative rooted, topologically ordered Givens trees: path,
   balanced binary, star, and seeded random.
4. Decompose each same unit vector onto each new tree by reverse Givens
   elimination. The angle for edge (p,c) is `atan2(v[c], v[p])` and its
   inverse rotation zeroes the child coordinate.
5. Quantize each angle at the selected `brot` precision using the official
   word encoding `theta/pi = word / 2**(brot - 1)`.
6. Evaluate the new words with the official numerical chemistry metric and
   `passes_accuracy`; build official reference ANGLE families; record
   circuit width and static Toffoli-like counts.
7. Optionally write the candidate `submission.npz` plus ANGLE family and
   run the official verifier for each requested salt.

The source-preserved candidate keeps the original tree and exact original
angle words as a byte-for-byte numerical control. Other tree candidates are
re-encoded from the source's reconstructed, already-quantized vectors, so
this search measures representation changes rather than a new factorization.

## Scoring and evidence boundary

The analytic state-preparation/Givens proxy excludes the measured ANGLE
Toffoli cost and shared-workspace interaction. It is only a pre-screen. The
official verifier's returned score, resources and submission SHA-256 are the
only authoritative values. Every salt result is recorded separately; a single
failure prevents a `PASS_ALL_SALTS` status.

Run after fetching the official asset package:

    python scripts/fetch_competition_assets.py
    python scripts/audit_dfthcsos_contract.py
    python -m pytest tests/test_dfthcsos_trees.py tests/test_dfthcsos_tree_sweep.py -q
    python scripts/run_dfthcsos_tree_sweep.py

To run the verifier on the top candidates, add
`--authorize-official-verification` and the desired `--salt` values.
The default sweep is bounded by `--max-designs` and `--max-official-candidates`.
The runtime directory is unique per run so previous receipts and artifacts
are retained.
