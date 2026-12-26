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

## 2. Current repository state observed during this audit

The existing codebase already has useful infrastructure:
- Main/researcher LLM agents, developer tools, and run transcript viewer.
- Benchmark registry and YAML baseline records.
- Verifier adapter and WSL verifier runner.
- Candidate structural validation, resource analysis, score helpers, Pareto archive, and SQLite experiment tracker.
- Strategy and Phase 3 agent interfaces.

Critical incomplete or risky areas documented in `implementation_plan.md` and source:
- `UnimplementedCandidateGenerator.generate()` intentionally raises `NotImplementedError`.
- Phase 3 orchestration defaults to disabled; the MainAgent does not yet run an end-to-end candidate campaign.
- The existing structural validator on `main` still has an older fixed-ten-`.kmb` limitation; PR #6 proposes dynamic ANGLE discovery, `.kmb`/`.kmx` support and NPZ structural checks. Verify/merge only after test acceptance.
- The first verified-only portfolio packager now exists under `submission/portfolio.py`, but its JSON verifier receipts are provenance metadata rather than cryptographic proof, and a real baseline-only archive has not yet been validated.
- The experiment runner still needs explicit operational gates, durable verifier receipts, resource preflight and a trusted end-to-end campaign integration.
- Baseline figures in YAML are historical records. Recompute them with the checked-out official verifier and reference artifacts; do not present them as current reproduced results until then.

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
- Make artifact validation match the official contract exactly, including `.kmb`/`.kmx`, dynamic DFTHCSOS circuit count, contiguous indices, required NPZ keys, array shapes/dtypes/finiteness, and angle width <= 128.
- Build a portfolio assembler that accepts only verified candidates and baseline fallbacks, creates the exact ZIP layout, and validates the ZIP after writing.
- Add tests for missing files, index gaps, unsupported extensions, corrupted NPZ, path traversal, extra files, and incomplete candidate sets.
- Test the final ZIP against the official verifier/scoring path.
- Exit only when a baseline-only ZIP reproduces the same three baseline results.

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

## 5. First implementation priorities

1. Read the complete current official Kaggle Rules, Evaluation, Data, and Code pages. Capture a dated snapshot and hashes.
2. Confirm official assets are present in this checkout; the prior repository audit states they were absent at that time. Download/prepare them through the documented Kaggle workflow, never by inventing a path.
3. Run baseline reproduction on all three tracks.
4. Fix the validator and build the portfolio assembler; this is the highest leverage integration blocker.
5. Wire the safe campaign loop with candidate-generator plugins, experiment budgets, persistence, and verified-only promotion.
6. Implement one measurable optimization per task, then benchmark and compare the normalized cost.
7. Publish a reproducible Kaggle notebook and iterate against the leaderboard.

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
