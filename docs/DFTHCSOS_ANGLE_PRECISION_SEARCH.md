# DFTHCSOS ANGLE precision and batch-size search

This bounded experiment screen sweeps two coupled ANGLE design choices:
rotation word precision (brot) and number of angle words loaded by each QROM
circuit (J, called batch_size by the reference builder).

## Important scoring context

A lower angle precision can reduce the size of the persistent angle-word
registers, the Givens-rotation cost, and the QROM output width. It also changes
the decoded unit vectors and therefore error_1, error_2, Lambda, E_gap and
lambda_eff. The verifier prices the complete block encoding:

    score = lambda_eff * T_total * Q_total

The total cost includes the measured ANGLE family, outer and inner state
preparation, and Givens rotations. Temporary workspaces are shared across
sequential stages, so the verifier adds the maximum temporary workspace, not
the sum.

The screen also checks the hard 128-qubit limit on every ANGLE circuit. It
preserves the official strict numerical gates: both errors <=20 mHa,
Lambda >49.0, E_gap >3.914898 Ha, and valid lambda_eff domain.

## Model-only and official modes

The bounded default grid is brot = 7, 9, 12 crossed with QROM batch sizes
J = 4, 8, 12, 15 (12 total designs). The script releases each built family
before building the next and caps the grid with --max-designs. It rebuilds
only the top few candidates for official verification, rather than retaining
all circuit families in memory.

Default mode:
- loads the factorization and angle_words table from the official sample or
  owner-supplied NPZ;
- calls the local official verifier's evaluate_words and passes_accuracy;
- quantizes angle words using exact integer nearest-even rounding;
- builds the official reference ANGLE circuits in memory;
- records ANGLE family width, static Toffoli-like count, and the official
  analytic state-preparation/Givens cost model;
- ranks only with an explicitly labelled proxy that excludes measured ANGLE
  cost. It does not call this an official candidate score.

To generate files and call the full official verifier, add:

    python scripts/run_dfthcsos_precision_sweep.py \
      --authorize-official-verification \
      --max-official-candidates 3 \
      --shots-per-address 64 \
      --salt local-screen-a \
      --salt local-screen-b

The best proxy-feasible configurations are written to the local runtime
directory as contiguous ANGLE KMB families and submission.npz. The unmodified
official verifier is then run for every supplied salt. The receipt records
status, score, metrics, resources and submission hash for each salt. A failure
under one salt is preserved and not hidden by another passing salt.

## Baseline and provenance

The default source NPZ is the official competition sample submission and must
include the helper angle_words table in addition to U, W, H2_I, H1_I,
Hsym_lower and tree_edges. The official verifier ignores the submitted
H1_I and Hsym_lower values and replaces them with the pinned baseline symmetry
shifts; the search preserves those arrays rather than optimizing them.

The script imports the verifier and ANGLE reference builder from the owner's
local official asset directory. It does not copy official source code or
competition data into this repository.

## Run

    python scripts/fetch_competition_assets.py
    python scripts/audit_dfthcsos_contract.py
    python -m pytest tests/test_dfthcsos_precision.py -q
    python scripts/run_dfthcsos_precision_sweep.py

Model screening and static circuit metrics are not official verification.
Only a returned PASS from the unmodified official verifier on the recorded
submission hash counts as a verified chemistry candidate.
