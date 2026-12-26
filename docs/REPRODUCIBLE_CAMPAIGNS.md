# Reproducible optimization campaigns

The official baseline audit reproduces the three reference submissions. The campaign runner is the next layer: it evaluates a bounded set of **already prepared** candidate artifacts through the existing structural validator, official verifier adapter, SQLite experiment tracker, and verified-only Pareto archive.

## Safety and scope

- This runner does not synthesize or modify quantum circuits.
- Every artifact path is relative to the manifest and must resolve inside the manifest directory. Symlinks that resolve outside are rejected.
- Candidate identities must be unique per benchmark because the experiment database enforces that invariant.
- The default budget is 20 candidates. Each verifier timeout is capped at one hour; lower values are recommended for iteration.
- Official execution requires the explicit `--authorize-official-verification` flag and an explicit `--native` or `--wsl` mode.
- Every candidate is evaluated sequentially. DQI remains single-worker through the verifier adapter.
- Structural validity is not an official PASS. Only the verifier adapter's official result and score are recorded as such.
- Reports are provenance records, not cryptographic signatures. Keep the SQLite database and immutable candidate artifacts together.

## Manifest

Create a JSON file beside the candidate artifacts:

```json
{
  "schema_version": 1,
  "campaign": "invsqrt-precision-sweep-01",
  "source_revision": "<git commit SHA>",
  "candidates": [
    {
      "benchmark_id": "INVSQRT",
      "candidate_id": "invsqrt-precision-24-seed-7",
      "artifact": "candidates/invsqrt-precision-24.kmb",
      "strategy": "precision-sweep",
      "random_seed": 7,
      "timeout_seconds": 1800,
      "parameters": {
        "precision_bits": 24
      }
    }
  ]
}
```

The path in `artifact` is relative to the manifest's directory. The artifact must already exist. Use a distinct candidate ID for every benchmark/variant pair.

## Run

Windows host delegating to WSL (set the interpreter in the same PowerShell session as described in the README baseline-audit section):

```powershell
python scripts/run_campaign.py --manifest runs/campaign.json --wsl --authorize-official-verification
```

Native Linux/WSL:

```bash
python scripts/run_campaign.py --manifest runs/campaign.json --native --authorize-official-verification
```

Optional controls:

- `--max-candidates 5` lowers the manifest budget.
- `--runtime-dir .runtime/campaign-01` isolates the SQLite ledger.
- `--output .runtime/campaign-01/report.json` chooses the atomic JSON report destination.
- Existing report files are never replaced silently; pass `--overwrite` only when replacement is intentional.

Exit code 0 means every candidate returned an official PASS with a score; 1 means the campaign completed but at least one candidate did not; 2 means the manifest or execution setup was invalid. Never interpret exit code 1 as a successful optimization.

## Tests

```bash
python -m pytest tests/test_campaign_runner.py tests/test_baseline_audit.py -q
```

The campaign tests use synthetic artifacts and a fake runner. They validate manifest safety and report plumbing; they do not execute quantum verifiers or demonstrate a score improvement.
