# Google Quantum AI Competition Execution Blueprint

**Target:** Google Quantum AI — Verifiable Quantum Circuit Compilation (Kaggle)
**Competition slug:** `google-verifiable-quantum-circuit-compilation`
**Final submission deadline:** 2027-01-20 23:59 UTC (verify the Kaggle page before every milestone)
**Branch:** `feat/google-quantum-ai-competition-readiness`

> This blueprint is an engineering plan, not a claim that Q-OPTIMUS-AI can currently generate a winning submission. Winning cannot be guaranteed. Every improvement must be supported by official verifier output and reproducible artifacts.

## 1. Competition contract (source of truth)

The official Kaggle overview describes three optimization tasks and scores the geometric mean of per-task reference-cost / candidate-cost ratios:

`Score = ((C_ref,invsqrt / C_invsqrt) * (C_ref,dqi / C_dqi) * (C_ref,dfthcsos / C_dfthcsos))^(1/3)`

The authoritative evaluation formulas currently documented on the official competition page are:

- **INVSQRT:** `C = Q * (Toffolis + T gates / 4)`.
- **DQI:** `C = R(epsilon_plus) * Q^2 * T`, where `epsilon_plus` is an upper confidence bound on decoder failure rate and `R(epsilon) = ln(2) / -ln(1/2 + 2*sqrt(epsilon))`.
- **DFTHCSOS:** `C = lambda_eff * T * Q`, where `lambda_eff = sqrt(E_gap * (2*Lambda - E_gap))`. Q and T cover the whole block encoding, not only ANGLE circuits. ANGLE width above 128 qubits is invalid.

The final ZIP must contain:
- `invsqrt.kmb` or `invsqrt.kmx`
- `dqi.kmb` or `dqi.kmx`
- `dfthcsos/` with contiguous `angle_k_0 ... angle_k_(n-1)` circuits (`.kmb` or `.kmx`) and `submission.npz` containing `U`, `W`, `H2_I`, `H1_I`, `Hsym_lower`, and `tree_edges`.

Scoring takes approximately 45 minutes. Kaggle competition rules, official verifier code, and the current downloadable competition assets override this summary if they differ.

## 2. Current repository state and delivery status

The current source-of-truth status is maintained in `docs/PROJECT_STATUS_2026-12-27.md`. The repository's current main head at the time of that report is `aededd6c575dac2c8ddc4cc7d7a9c0558f7af186` (merge of PR #38).

### Implemented and merged
- Candidate portfolio validation covers supported `.kmb`/`.kmx` artifacts, dynamic DFTHCSOS ANGLE discovery/continuity, required NPZ keys and structural constraints, and measured ANGLE width limits.
- `submission.receipts` writes content-bound verifier provenance, checks the registered verifier and artifact digest, and preserves raw stdout/stderr plus run metadata. A JSON receipt is not a cryptographic signature and does not independently prove that a caller ran the full workload.
- `scripts/run_baseline_portfolio.py` provides the authorized baseline-only full-run and clean-package round-trip workflow, including serial task execution, the DQI lock, full-shot checks, receipt creation, deterministic ZIP validation, extraction, and verifier re-runs.
- `scripts/fetch_competition_assets.py` records a local download manifest. PR #38 added strict pre-verification validation of the manifest schema, exact required-asset inventory, safe canonical paths, symlink rejection, file sizes, and SHA-256 digests.
- The test workflow includes general tests, focused DQI v4 acceptance, and a post-merge verifier/portfolio acceptance job.

### Still incomplete
- `UnimplementedCandidateGenerator.generate()` remains a stub.
- Phase 3 orchestration remains disabled by default.
- `MainAgent` is not wired to run autonomous campaigns.
- No successful official reference baseline or baseline-only ZIP round-trip has been evidenced in the current session. The merged workflow is implemented but must not be described as executed or passed until its raw official outputs are available.
- No official candidate optimization score has been achieved or claimed.

### CI evidence boundary
As of 2026-12-27, the GitHub Actions workflow is active and exposes `workflow_dispatch`, but the GitHub API reported zero workflow runs and zero commit statuses for the current main merge commit. Therefore there is no CI PASS to report. Use the Actions UI to run the **Run Tests** workflow manually if automatic push-triggered runs remain absent, then record the exact run URL and job conclusions.

## 3. Operating principles

1. **Verifier is the correctness oracle.** A candidate is not correct because an LLM says so, a unit test passes, a simulator approximation looks plausible, or a subprocess exits zero.
2. **Never modify official verifier/reference files.** Copy sources and candidate artifacts into isolated, content-addressed work directories.
3. **No silent fallback.** If official WSL/KickMix verification is unavailable, mark the attempt `NOT_RUN`; never treat it as PASS.
4. **Hash every artifact.** Record source revision, generator version, parameters, candidate SHA-256, verifier revision, full command, status, metrics, logs, runtime, and peak memory.
5. **Resource-bounded execution.** DQI must be serialized unless memory measurements prove otherwise. Kill process groups on timeout. Set per-task CPU, memory, and time budgets.
6. **Separate exploration from promotion.** Cheap local checks may filter candidates; only complete official PASS results can enter the verified archive or be assembled for final submission.
7. **Optimize the competition objective.** Track normalized per-task cost and the portfolio geometric mean. Do not optimize raw gate count if it increases the task cost.
8. **Deterministic reproducibility.** Persist seeds, config, inputs, versions, and exact commands; reruns of an immutable candidate must not overwrite previous results.
9. **Human approval for external actions.** The system can prepare a ZIP and Kaggle notebook, but must not submit or publish without explicit owner authorization.
10. **No fabricated leaderboard results or research citations.**

## 4. Milestones and exit criteria

### M0 — Reproduce the official baseline (P0)
- Obtain the official Kaggle competition dataset and inspect its files, licenses, starter kit, reference submission, verifier source, and notebooks.
- Pin and record KickMix/Qualtran dependencies, Python version, compiler/runtime versions, and verifier hashes.
- Re-run the three reference artifacts through the official verifier on the intended runtime.
- Save raw logs and parsed metrics under an immutable baseline run.
- Recompute each task cost independently and compare to Kaggle's metric implementation.
- Exit only when all three baseline tasks reproduce PASS and the official scores within documented tolerances.

### M1 — Close the correctness and submission pipeline (P0)
The implementation work for candidate validation, content-bound verifier receipts, deterministic packaging, asset-manifest verification, and the baseline-only round-trip runner is merged. Do not reopen completed implementation work without a failing regression or concrete official-contract discrepancy.
- Preserve the exact `.kmb`/`.kmx` contract, dynamic contiguous DFTHCSOS ANGLE set, required NPZ arrays/shapes/dtypes/finiteness, and angle width <= 128.
- Keep regression tests for missing files, index gaps, unsupported extensions, corrupted NPZ, path traversal, symlinks, extra/unlisted files, digest mismatches, incomplete candidates, and failed/partial official runs.
- Remaining exit gate: run the complete baseline-only workflow using the official assets and pinned KickMix runtime; pass the three reference verifiers, deterministic ZIP checks, clean extraction, and all three extracted-package verifier re-runs. Preserve exact evidence. This gate has not yet been demonstrated.

### M2 — Make experiments durable, safe, and comparable (P0)
- Ensure every run is immutable and idempotent; archive results and logs.
- Persist campaign, candidate, verification, resource, and portfolio records.
- Enforce exclusive DQI lock and configurable concurrency/resource policies for all tasks.
- Add verifier capability detection and clear `NOT_RUN` / `ERROR` / `TIMEOUT` semantics.
- Exit only when mocked integration tests cover every failure state and a real baseline run succeeds.

### M3 — Build deterministic, domain-specific candidate generators (P0/P1)
Do not ask a general-purpose LLM to invent full binary circuits. Build constrained generators and search operators around inspectable representations and proven semantics.

**INVSQRT**
- Reverse-engineer the reference circuit's computation phases, fixed-point representation, approximation structure, ancilla use, and uncomputation.
- Explore precision allocation, range reduction, polynomial/lookup approximations, reversible arithmetic reuse, and ancilla/time-space trade-offs.
- Derive error budgets mathematically and retain guard bands below the official per-input phase tolerance.
- Use local sampled differential tests for rapid pruning, then official full verifier for promotion.

**DQI**
- Treat this as a decoder algorithm and reversible arithmetic problem, not merely gate peephole optimization.
- Study the supplied RS(4095, 4025) over GF(2^12) verifier, syndrome construction, error model, phase semantics, and confidence-bound scoring.
- Explore alternative finite-field arithmetic, shared subexpressions, sparse/batched syndrome operations, circuit width vs Toffoli tradeoffs, and error-reduction policies.
- Preserve input syndromes and all clean-ancilla invariants. Use exact small-instance mathematical tests before large fuzzing.
- Keep DQI execution serialized and memory-budgeted.

**DFTHCSOS**
- Co-optimize the factorization, Givens tree, and ANGLE/QROM circuits as one portfolio.
- Explore tensor/factorization objectives and rotation tree cost, with all required array invariants and numeric stability.
- Optimize the official lambda_eff * T * Q metric, not ANGLE circuit size in isolation.
- Enforce angle circuit width <= 128 and keep error_1/error_2 below their limits with explicit safety margin.
- Validate NPZ schema, deterministic array serialization, contiguous circuit indices, and complete portfolio.

### M4 — Hypothesis-driven search and learning (P1)
- Convert each research hypothesis into a typed, parameterized experiment with an expected metric effect and a falsifiable prediction.
- Use multi-fidelity evaluation: static estimates -> small exact fixtures -> limited local verifier runs -> official full verifier.
- Rank experiments by expected log-score gain per wall-clock hour, adjusted for uncertainty, memory, correctness risk, and resource budget.
- Update strategy priors from observed experiment outcomes, preserving negative results.
- Use LLMs for literature synthesis, code review, hypothesis generation, and bounded code transformation—not for unverified correctness decisions.

### M5 — Competition portfolio optimization (P1)
Because the global score is a geometric mean, a proportional cost reduction on any task has equal first-order weight in log-score space. Run an explicit portfolio optimizer:
- Maintain the best official verified candidate for each task, including the official baseline as fallback.
- Calculate task cost with the exact official metric implementation.
- Report task ratios and global geometric mean after every promotion.
- Prioritize work by expected improvement to the global log score, while considering the independent single-task prizes.
- Do not replace an existing best candidate until the new candidate is officially verified and cost-dominant.

### M6 — Kaggle reproducibility and final release (P0)
- Create a clean Kaggle notebook that fetches only allowed/public inputs, installs pinned dependencies, generates or copies candidates, verifies/assembles the portfolio, and emits the exact ZIP.
- Include a notebook execution log, environment fingerprint, artifact hashes, and final metric breakdown.
- Validate public availability and licensing obligations for every used dataset/source after the relevant deadline.
- Run the notebook from a clean environment with no developer-machine paths or secrets.
- Owner reviews final ZIP and notebook before explicit Kaggle submission.

## 5. Current execution priorities

1. Complete the owner-side Kaggle Rules acceptance and local Kaggle CLI authentication.
2. Download the official competition assets with `scripts/fetch_competition_assets.py`; review asset provenance and generated manifest.
3. Configure the Linux x86-64 KickMix interpreter/module path and run `scripts/run_baseline_portfolio.py` in authorized WSL or native mode.
4. Reconcile the three full reference-verifier outputs, raw logs, resource metrics, environment versions, and cost calculations. Do not mark Phase 0 complete until the baseline-only ZIP also passes clean extraction and all three verifier re-runs.
5. Only after that evidence gate, close any discovered validator/metric discrepancies and implement the deterministic campaign runtime. Candidate generation, Phase 3 orchestration, and MainAgent campaign dispatch remain incomplete.
6. Develop task-specific optimization hypotheses and generators in measured, bounded experiments. Promote only official full-run PASS candidates tied to immutable artifact hashes.
7. Prepare a clean, reproducible Kaggle notebook/ZIP for owner review. Submission/publication remains owner-approved only.

## 6. Acceptance gates

A milestone is not complete unless:
- Focused unit/integration tests pass.
- Official baseline and candidate verifier results are preserved as raw evidence.
- Each PASS is official, full-domain, full-shot, and tied to immutable content hashes.
- Cost calculations match the official scoring code.
- Candidate archive and final portfolio contain no unverified artifacts.
- The final notebook/ZIP can be regenerated from a clean environment.

## 7. Competition references

- Official Kaggle competition: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/
- Evaluation: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/overview/evaluation
- Rules: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/rules
- Google announcement: https://opensource.googleblog.com/2026/10/announcing-verifiable-quantum-circuit-compilation-competition-on-kaggle.html
- Companion paper: https://arxiv.org/abs/2610.23832
- KickMix/Qualtran: https://github.com/quantumlib/Qualtran

## 8. Immediate owner decisions

- Ensure Kaggle account has accepted competition rules before the entry deadline.
- Confirm whether you are competing solo or with a team (team merge deadline applies).
- Choose primary engineering environment and ensure the official verifier can be run there reliably.
- Prioritize global leaderboard score first; retain separate single-task prize experiments where useful.
