# Q-OPTIMUS-AI — Current Project Status

**Status date:** 2026-12-27  
**Repository:** `Praneeth0910/Q-OPTIMUS-AI`  
**Current main commit:** `aededd6c575dac2c8ddc4cc7d7a9c0558f7af186`  
**Latest merged milestone:** PR #38 — `fix: verify full competition asset manifest before baseline execution`

This file records observed repository state and separates merged implementation from work that has actually been executed. It is not an official verifier result or a claim that the competition target has been reached.

## 1. Delivered software

The following code paths are present on `main`:

- **Candidate/portfolio validation:** supported scalar `.kmb`/`.kmx` artifacts; dynamic contiguous DFTHCSOS ANGLE circuits; safe inspection of `submission.npz`; required arrays and shape/type/finiteness checks; ANGLE width bounds; archive inventory and path safety.
- **Verifier provenance:** `submission.receipts.write_candidate_receipt` accepts typed official verifier results, checks official PASS/full-run metadata, registered verifier identity and artifact digest, records verifier/artifact hashes and run metadata, and preserves raw stdout/stderr logs. The receipt is provenance metadata, not a cryptographic signature.
- **Baseline round-trip runner:** `scripts/run_baseline_portfolio.py` requires explicit authorization, checks the downloaded asset manifest and registered reference/verifier files, runs INVSQRT/DQI/DFTHCSOS serially, enforces registered full-shot counts, writes receipts, builds and validates a baseline ZIP, extracts it, and re-runs the official verifiers on the extracted package.
- **Asset download integrity:** `scripts/fetch_competition_assets.py` creates `.asset-manifest.json`. PR #38 adds verification of its schema, required-asset contract, canonical relative paths, exact inventory (no missing/unlisted files), symlink absence, sizes, and SHA-256 hashes before an official verifier starts.
- **Concurrency and timeout safety:** DQI cross-process locking and process-group timeout handling are included in the verifier/baseline path.

See `docs/VERIFIED_SUBMISSION_PIPELINE.md` for the operational receipt and packaging contract.

## 2. Merge and CI evidence

PR #38 is merged. GitHub reports `main` at `aededd6c575dac2c8ddc4cc7d7a9c0558f7af186`.

The `.github/workflows/tests.yml` workflow is active and includes:
- the general Python test suite;
- focused DQI v4 acceptance tests;
- a post-merge acceptance job for receipts, baseline portfolio, DQI locking, artifact digests, baseline audit, native timeout handling, and portfolio packaging;
- `workflow_dispatch` for manual runs.

**CI status is unverified:** at the status check on 2026-12-27, GitHub returned zero workflow runs for the current main commit and zero commit statuses. No CI PASS is claimed. If automatic push triggering remains absent, manually run **Actions → Run Tests → Run workflow**, then record the exact run URL and per-job conclusions here.

## 3. Not yet demonstrated

The following are not complete and must not be represented as complete:

1. The official competition assets have not been fetched and verified in this execution session.
2. The Linux x86-64 KickMix runtime has not been demonstrated against the official verifier here.
3. The three official reference baseline runs have not been executed with their registered full-shot counts.
4. The baseline-only ZIP has not been shown to pass clean extraction and all three extracted-package official verifier re-runs.
5. The official metric calculation has not yet been reconciled against fresh reference-run evidence.
6. No optimized candidate has achieved an official score; the owner-set portfolio target of **38.315** remains an objective, not a result.

The remaining major software gaps are also explicit in `GOAL.md`: `UnimplementedCandidateGenerator` is still a stub, Phase 3 orchestration is disabled by default, and `MainAgent` is not wired to campaigns.

## 4. Next required gate — Phase 0

Do not start expensive candidate synthesis before official baseline evidence exists.

### Owner-side prerequisites
- Accept the Kaggle competition rules using the competing Kaggle account.
- Authenticate the Kaggle CLI locally and confirm the account has competition access.
- Ensure the local WSL/Linux environment has the supported x86-64 KickMix dependency installed.

### Run from the repository root in PowerShell

```powershell
python scripts/fetch_competition_assets.py

$env:Q_OPTIMUS_WSL_PYTHON = "/home/<linux-user>/.venv-kickmix/bin/python"

python scripts/run_baseline_portfolio.py --authorize-official-verification --wsl
```

Replace the interpreter placeholder with the actual absolute Linux path on the machine that will run the verifier. Do not commit machine-specific paths or Kaggle credentials. Use `--native` instead of `--wsl` only on a supported native KickMix host.

The run must produce an immutable report, receipts, raw verifier logs, hashes, and the baseline-only ZIP under `.runtime/baseline-portfolios/<timestamp>/`. A baseline round-trip score near 1.0 is a packaging/reproducibility check only; it is not optimization progress and cannot establish the 38.315 target.

### Exit criteria

Phase 0 is complete only when all three reference verifiers pass the registered full workloads, raw evidence and environment fingerprints are preserved, the ZIP is validated and cleanly extracted, all three extracted artifacts pass their official verifiers again, and the independent metric calculation agrees with the official scoring implementation.

Any missing asset, unavailable runtime, incomplete run, timeout, hash mismatch, or verifier failure remains NOT_READY/NOT_RUN/FAIL as appropriate. Do not manufacture a PASS receipt.

## 5. Owner boundary

The agent may implement code, tests, and documentation on focused branches and open pull requests. The owner retains merge approval and all Kaggle submission/publication decisions. No external submission or publication may occur without explicit owner approval.
