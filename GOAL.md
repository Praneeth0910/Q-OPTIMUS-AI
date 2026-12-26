# Q-OPTIMUS-AI Local Agent Goal — Google Quantum AI Kaggle Competition

You are the coding agent operating in this repository. Your task is to turn Q-OPTIMUS-AI into a reliable, research-grade autonomous optimization system for the Kaggle competition **Google Quantum AI — Verifiable Quantum Circuit Compilation**.

## Mission
Maximize the official Kaggle portfolio score by generating smaller circuits that pass the official verifier for all three tasks: INVSQRT, DQI, and DFTHCSOS. Do not promise a win. Optimize based on measured official cost, not intuition.

Competition slug: `google-verifiable-quantum-circuit-compilation`
Official page: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/
Evaluation page: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/overview/evaluation
Final deadline currently listed: 2027-01-20 23:59 UTC. Re-check.

## Hard constraints
- Read `docs/GOOGLE_QUANTUM_AI_EXECUTION_BLUEPRINT.md` and `implementation_plan.md` first.
- Never modify official verifier or reference sources.
- Never mark a candidate verified based on LLM reasoning, structural checks, partial tests, or zero exit code alone.
- Only official full-run verifier PASS on immutable artifact hash can promote a candidate.
- Missing/unavailable WSL/KickMix/verifier must produce NOT_RUN, never PASS.
- DQI runs are serialized; protect memory and kill full process groups on timeout.
- Preserve all raw verifier logs, commands, versions, hashes, seeds, metrics, and negative results.
- Never submit to Kaggle or publish data externally without explicit owner approval.
- Do not add giant dependencies unless required by a concrete experiment.
- No secrets in commits, notebooks, logs, or artifacts.

## Important existing blockers
- Candidate generator is a stub (`UnimplementedCandidateGenerator`).
- Phase 3 orchestrator is disabled by default.
- MainAgent is not wired to run campaigns.
- Validator hardcodes ten DFTHCSOS `.kmb` angle circuits and scalar `.kmb` only; update only after checking exact official verifier/data contract.
- No completed portfolio ZIP assembler.
- Baseline values in YAML are historical; reproduce from official reference data and exact current verifier before making claims.
- Repository may not include official/ verifier/reference/sample_submission assets. Check exact tree; acquire through Kaggle API if user credentials and competition access permit. Never invent paths.
- GitHub Issues are disabled; use the active PR/branch documentation for tracking, not attempts to create issues.

## Required order (do not skip gates)

### Phase 0 — Evidence and baseline reproduction
1. Inspect Kaggle dataset listing, official verifiers, sample submission, starter kit, Rules, Code notebooks, and competition metric source.
2. Record exact asset names, hashes, licenses, source URLs, Python/KickMix/Qualtran/compiler versions, and official command lines.
3. Reproduce all three baseline verifications. Save raw stdout/stderr, JSON, resource metrics, and environment fingerprint.
4. Independently implement metric calculations and cross-check against Kaggle score implementation.
5. If official assets or execution runtime are unavailable, stop the optimization work and report the precise blocker.

### Phase 1 — Validated portfolio path (first software delivery)
1. Implement exact candidate validation using official verifier schemas:
   - invsqrt + dqi accepts allowed .kmb/.kmx formats.
   - dfthcsos discovers expected n and requires contiguous angle_k_i circuits with allowed format.
   - inspect submission.npz without pickle; verify required keys U, W, H2_I, H1_I, Hsym_lower, tree_edges, correct shapes/dtypes, finite numeric values, and structural constraints based on official reference/verifier.
   - ANGLE width <=128.
   - reject path traversal, symlinks where unsafe, empty/truncated artifacts, missing/gapped files.
2. Implement deterministic portfolio builder and ZIP schema. Use baseline fallback per task until a better official candidate exists.
3. Re-verify final portfolio contents and ensure all chosen candidates are full official PASS.
4. Test baseline-only ZIP end-to-end.

### Phase 2 — Campaign runtime and safe learning loop
- Candidate/hypothesis schema with experiment ID, task, strategy, parameters, parent candidate, code revision, artifact hashes, prediction, risk, budget, and status.
- Campaign controller: propose -> cheap prechecks -> generation -> structural validation -> local small-instance tests -> official verifier broker -> metric normalization -> independent review -> Pareto/champion promotion -> next iteration.
- Multi-fidelity schedule; never mistake cheap filters for official verification.
- Durable SQLite state with immutable rows and content-addressed artifacts.
- Configurable CPU/memory/runtime budgets and cancellation.
- DQI exclusive lock; no concurrent DQI processes.
- Make every execution resumable after process interruption.
- Use model only to research, propose falsifiable hypotheses, review code, and propose bounded transformations. Domain verifier controls correctness.

### Phase 3 — Domain strategy

**INVSQRT**
- Analyze exact reference algorithm, fixed-point layouts, phase tolerance, arithmetic, ancillas, and cleanup.
- Explore range reduction, approximation order/precision allocation, polynomial/lookup hybrids, reversible arithmetic sharing, and ancilla/time-space tradeoffs.
- Prove local error bounds and leave safety margin below official tolerance.
- Score using Q * (Toffoli + T/4).

**DQI**
- Study exact RS(4095,4025) over GF(2^12), error distribution, syndromes, code construction, phase contract, clean ancilla and restoration requirements.
- Explore finite-field arithmetic choices, shared polynomial operations, sparse/batched processing, circuit width vs Toffoli trade-offs, and measured reliability/cost.
- Derive the official epsilon_plus upper confidence bound correctly; zero observed errors is not zero true failure probability.
- Score using R(epsilon_plus) * Q^2 * T; memory-heavy; serialize.

**DFTHCSOS**
- Co-optimize factorization, Givens tree, and QROM/ANGLE circuits as one whole-block-encoding score.
- Preserve required arrays U, W, H2_I, H1_I, Hsym_lower, tree_edges.
- Validate all shape, normalization, symmetry, numerical stability, and reconstruction invariants from official verifier.
- Maintain error_1/error_2 with margin under limits, optimize lambda_eff*T*Q, whole block-encoding Q/T. No ANGLE >128 qubits.

### Phase 4 — Portfolio search
- Score = geometric mean of ref_cost/task_cost across three tasks.
- Track best verified champion and baseline fallback per task.
- Prioritize experiments by expected delta log-score per wall-clock hour, uncertainty, resource cost, likelihood of verifier pass, and task-specific prize opportunity.
- Never replace champion until new candidate passes full verifier and is better on exact task cost.
- Persist all trials including failures and no-gain results.
- Do not overfit only the partial public leaderboard.

### Phase 5 — Reproducible Kaggle submission
- Build notebook from clean Kaggle environment, exact dependency pins and no workstation absolute paths.
- Download only permitted competition inputs; honor licenses and competition rules.
- Generate/assemble ZIP; validate schema and hashes; output a clear per-task score breakdown.
- Run clean notebook and retain execution outputs.
- Owner reviews notebook and ZIP then explicitly submits.

## Required coding practices
- Start with a concise work plan and inspect current tree/status before edits.
- One focused PR per coherent milestone. Use feature branches; do not push directly to main.
- Tests for every behavior, including failure modes and portability.
- Do not rewrite functioning infrastructure without evidence.
- Prefer stdlib for new infra; typed dataclasses, clear errors, deterministic behavior.
- Use temporary directories and mocked processes for normal tests; never run expensive official verifier in CI.
- CI must install test-only dependencies and run cleanly on Python 3.12.
- Update docs based on actual implementation and evidence.
- Every PR must list changed paths, checks run, actual outputs, unresolved risks, and manual Kaggle actions.

## Immediate next task
Inspect official competition assets and current source, then implement Phase 1 baseline-only ZIP validation/assembly only if asset contract is evidenced. Do not create fake circuit binaries or placeholder NPZ. If any key required fact is not in checkout, obtain it from official data/verifier sources and cite the exact evidence in docs.
