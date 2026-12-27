# Verified Submission Portfolio Pipeline

## Purpose

`submission.portfolio` creates the final Kaggle ZIP only when it receives one candidate receipt for each benchmark (`INVSQRT`, `DQI`, and `DFTHCSOS`). It does not invent or download circuits and does not execute official verifiers.

The packager checks:
- task identity and receipt fields;
- declared official `PASS`, full-run flag, zero verifier exit code, positive verified-shot count, verifier version and SHA-256;
- the candidate artifact's actual SHA-256 against its receipt;
- scalar artifact formats (`.kmb` or `.kmx`);
- DFTHCSOS ANGLE circuit numbering from zero with no gaps and no duplicate index across formats;
- the official DFTHCSOS factorization contract in `submission.npz`:
  - `U`: real, finite, non-object array with shape `(R, B, 76)`;
  - `W`: real, finite, non-object array with shape `(R, B, C)`, sharing `(R, B)) with `U`;
  - `H2_I`: real, finite array with shape `(R, C)`;
  - `H1_I`: exactly one real, finite scalar value;
  - `Hsym_lower`: real, finite array with shape `(2926,)`;
  - `tree_edges`: integer array with shape `(75, 2)`;
  - duplicate ZIP entries and object/complex arrays are rejected. `H1_I` and `Hsym_lower` remain present for the six-array file contract even though the official verifier replaces those shifts with its pinned baseline values;
- one measured integer qubit width for every ANGLE circuit (must be 1–128);
- final ZIP CRC and exact member list.

It streams circuit bytes so large DQI circuits do not need to be read fully into memory. It does not recompress circuits, fixes ZIP member timestamps, avoids overwriting existing output by default, and atomically writes a sidecar manifest containing hashes and candidate provenance. Reference costs are validated before creating output directories or staging a ZIP; output and sidecar paths reject symlink components.

**Important limitation:** JSON receipt metadata is provenance, not a cryptographic signature. The packager validates that declaration and the artifact bytes, but does not independently prove the verifier was official. Only the trusted experiment pipeline should produce receipts after running the official verifier. The packager itself never converts structural validity into a verifier PASS.

## Receipt schema

Save one JSON file per benchmark. Example for a scalar candidate:

```json
{
  "benchmark_id": "INVSQRT",
  "candidate_id": "invsqrt-candidate-001",
  "artifact_path": "../candidates/invsqrt.kmb",
  "artifact_sha256": "<64-character-sha256-of-artifact>",
  "verification_status": "PASS",
  "official_run": true,
  "full_run": true,
  "verifier_sha256": "<64-character-sha256-of-official-verifier>",
  "verifier_version": "<pinned-verifier-version-or-commit>",
  "verifier_exit_code": 0,
  "official_score": 1234.5,
  "verified_shots": 200540928,
  "command": ["python", "verify_submission_invsqrt.py", "invsqrt.kmb"],
  "verification_parameters": {},
  "resource_metrics": {},
  "source_revision": "<git-commit-sha>"
}
```

For DQI, `official_score` is the official DQI task cost (not a normalized improvement ratio), and `verified_shots` is the full official verifier's shot count.

For DFTHCSOS, `artifact_path` points to a directory containing `submission.npz` and contiguous `angle_k_0 ... angle_k_(n-1)` files. Add `angle_qubit_counts` containing exactly one verifier-measured width per circuit:

```json
{
  "benchmark_id": "DFTHCSOS",
  "candidate_id": "dfthcsos-candidate-001",
  "artifact_path": "../candidates/dfthcsos",
  "artifact_sha256": "<directory-sha256-from-submission.portfolio>",
  "verification_status": "PASS",
  "official_run": true,
  "full_run": true,
  "verifier_sha256": "<64-character-sha256-of-official-verifier>",
  "verifier_version": "<pinned-verifier-version-or-commit>",
  "verifier_exit_code": 0,
  "official_score": 123456.0,
  "verified_shots": 254464,
  "angle_qubit_counts": [64, 96],
  "command": ["python", "verify.py", "submission.npz", "."],
  "verification_parameters": {},
  "resource_metrics": {},
  "source_revision": "<git-commit-sha>"
}
```

Replace all placeholders with measured values. Do not put a candidate in a receipt until the full official verifier run has completed. `artifact_sha256` for a directory is produced by the packager's canonical path-and-content hash. You can compute it with this snippet after preparing the directory:

```python
from pathlib import Path
from submission.portfolio import _hash_directory

print(_hash_directory(Path("candidates/dfthcsos")))
```

## Build the ZIP

Install the project's test/runtime dependencies (NumPy is required for safe NPZ inspection), then run:

```bash
python -m submission.assemble \
  --invsqrt-manifest runs/invsqrt/receipt.json \
  --dqi-manifest runs/dqi/receipt.json \
  --dfthcsos-manifest runs/dfthcsos/receipt.json \
  --output submissions/submission.zip
```

Optionally provide all three freshly reproduced reference costs to calculate the official geometric-mean ratio:

```bash
python -m submission.assemble \
  --invsqrt-manifest runs/invsqrt/receipt.json \
  --dqi-manifest runs/dqi/receipt.json \
  --dfthcsos-manifest runs/dfthcsos/receipt.json \
  --reference-cost-invsqrt <reference-cost> \
  --reference-cost-dqi <reference-cost> \
  --reference-cost-dfthcsos <reference-cost> \
  --output submissions/submission.zip
```

The command writes:
- `submissions/submission.zip`: exact competition payload;
- `submissions/submission.zip.manifest.json`: archive SHA-256, included members, selected candidate IDs, candidate/verifier hashes, task costs, and aggregate score (when reference costs are supplied).

The command refuses to overwrite an existing archive or sidecar unless `--overwrite` is explicitly supplied. Keep released archives immutable and use a new output name for each run.

## Test suite

Run the isolated packager tests:

```bash
python -m pytest tests/test_submission_portfolio.py -q
```

The tests use synthetic temporary artifacts only. They exercise packaging and validation logic; they are not quantum circuits and do not prove any official verifier PASS.
