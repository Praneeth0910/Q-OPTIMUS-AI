# Verified Submission Portfolio Pipeline

## Purpose

`submission.portfolio` creates the final Kaggle ZIP only when it receives one candidate receipt for each benchmark (`INVSQRT`, `DQI`, and `DFTHCSOS`). It does not invent or download circuits and does not execute official verifiers.

The packager checks:
- task identity and receipt fields;
- declared official `PASS`, full-run flag, zero verifier exit code, positive verified-shot count, verifier version and SHA-256;
- the candidate artifact's actual SHA-256 against its receipt;
- scalar artifact formats (`.kmb` or `.kmx`);
- DFTHCSOS ANGLE circuit numbering from zero with no gaps and no duplicate index across formats;
- non-empty, numeric, finite `submission.npz` arrays `U`, `W`, `H2_I`, `H1_I`, `Hsym_lower`, and `tree_edges`;
- verifier-reported qubit width for every ANGLE circuit (must be 1–128);
- final ZIP CRC and exact member list.

It streams circuit bytes so large DQI circuits do not need to be read fully into memory. It does not recompress circuits, fixes ZIP member timestamps, avoids overwriting existing output by default, and writes a sidecar manifest containing hashes and candidate provenance.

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

## Create a receipt from an official verifier result

Use `submission.receipts.write_candidate_receipt` with the typed
`VerificationResult` returned by `VerifierAdapter`:

```python
from pathlib import Path
from submission.receipts import write_candidate_receipt

receipt = write_candidate_receipt(
    verification_result,
    artifact_path=Path("runs/invsqrt/candidate.kmb"),
    verifier_path=Path("data/google-verifiable-quantum-circuit-compilation/verifiers/invsqrt/verify_submission_invsqrt.py"),
    official_root=Path("data/google-verifiable-quantum-circuit-compilation"),
    output_path=Path("runs/invsqrt/receipt.json"),
    full_run=True,  # caller asserts the complete official workload was used
    source_revision="<candidate-git-commit>",
)
```

The writer refuses non-PASS, non-official, nonzero-exit, partial, or
artifact-hash-mismatched results. It requires the verifier path to match the
benchmark registry, hashes the actual verifier file, and records that hash as
the content-addressed verifier version. The raw stdout and stderr are written
beside the JSON as `receipt.json.stdout.log` and `receipt.json.stderr.log`,
with their hashes, runtime and peak memory recorded in the receipt.

For DFTHCSOS, the writer requires KickMix, loads every ANGLE file to measure
its actual qubit width, and cross-checks the maximum against the official
verifier's `resources.angles_qubits` field. It does not trust a caller-supplied
width list.

**The `full_run=True` argument is an explicit caller assertion**, not an
independent cryptographic proof that every official shot/address was run. The
caller must set it only after confirming the task-specific full workload and
parameters. The JSON receipt remains provenance metadata, not a signed
attestation. Failed runs should still be retained in the experiment tracker
with their raw logs; they must never be turned into candidate PASS receipts.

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
