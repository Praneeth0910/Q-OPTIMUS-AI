# Q-OPTIMUS-AI Local Agent Goal — Google Quantum AI Kaggle Competition

You are the coding agent operating in this repository. Your task is to turn Q-OPTIMUS-AI into a reliable, research-grade autonomous optimization system for the Kaggle competition **Google Quantum AI — Verifiable Quantum Circuit Compilation**.

## Mission
Maximize the official Kaggle portfolio score by generating smaller circuits that pass the official verifier for all three tasks: INVSQRT, DQI, and DFTHCSOS. Do not promise a win. Optimize based on measured official cost, not intuition.

## Owner-set minimum score target

The owner has set **38.315** as the minimum official Kaggle portfolio score target. Treat this as the combined geometric-mean score, not as a per-task multiplier or a projected score.

- The product of the three reference-cost / candidate-cost ratios must be at least `56,247.922905875`.
- Use `evaluation/target_budget.py` + `docs/TARGET_SCORE_38_315.md` to calculate task-specific cost ceilings from complete official-verifier measurements.
- The equal-contribution cost caps based on the historical registry values are approximately 54,202.642 for INVSQRT, 637,856,285,624 for DQI, and 87,579,266.301 for DFTHCSOS. These are allocation examples, not mandatory independent thresholds.
- Reproduce the reference costs with the current official verifier before treating the historical values as refreshed baselines.
- Never report the target as achieved from model gates, structural proxies, projected costs, public-circuit claims, or a partial verifier run. Only a complete official portfolio result counts.


Competition slug: `google-verifiable-quantum-circuit-compilation`
Official page: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/
Evaluation page: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/overview/evaluation
Key dates (re-check the official timeline before acting):
- 2027-01-13 23:59 UTC: entry and team-merger deadline; accept the Rules before this date.
- 2027-01-20 23:59 UTC: final submission deadline. The current official Timeline endpoint also labels this as the Longest Leader Prize Deadline and says qualifying notebooks/datasets are to be made public after the deadline.
- Date discrepancy: an older Kaggle Overview snapshot still says 2027-01-04 for the Longest Leader cutoff. Treat the current Timeline/Rules page as authoritative and re-check immediately before publishing; do not rely on the older 4 January text.

Read `docs/COMPETITION_FRONTIER_2026-12-26.md` before selecting an optimization task. A third-party research snapshot dated 2026-12-26 reports a public leader at 37.99796; treat that as a dated external reference, not an official API read.

## Hard constraints
- Read `docs/PROJECT_STATUS_2026-12-27.md`, `docs/GOOGLE_QUANTUM_AI_EXECUTION_BLUEPRINT.md`, and `implementation_plan.md` before changing the plan. The status report and this file describe the current implementation; `implementation_plan.md` is a historical 2025-11-20 audit and must not be treated as current repository state.
- Never modify official verifier or reference sources.
- Never mark a candidate verified based on LLM reasoning, structural checks, partial tests, or zero exit code alone.
- Only official full-run verifier PASS on immutable artifact hash can promote a candidate.
- Missing/unavailable WSL/KickMix/verifier must produce NOT_RUN, never PASS.
- DQI runs are serialized; protect memory and kill full process groups on timeout.
- Preserve all raw verifier logs, commands, versions, hashes, seeds, metrics, and negative results.
- Never submit to Kaggle or publish data externally without explicit owner approval.
- Do not add giant dependencies unless required by a concrete experiment.
- No secrets in commits, notebooks, logs, or artifacts.

## Current research frontier and task priorities

- INVSQRT: public research has a 36-qubit circuit at roughly 34.57x over the reference. A 145-qubit table-polynomial implementation is a useful baseline, but its author reports that local tweaks to that design stop improving Q × cost. Investigate a different architecture, use an exact integer model, and exhaustively check the full 3,133,452-input domain before circuit synthesis.
- DQI: public research has reached roughly 900 qubits and 80x reference cost. Because DQI cost contains Q², prioritize register lifetime, packing, and reversible decoder architecture. Study tower-field GF(2^12), fixed-schedule divsteps, and 42-AND GF(4^6) multiplication as independent research leads. Test failure probability across verifier salts using the official confidence bound.
- DFTHCSOS: public research reports roughly 13.75x reference cost with ~405 qubits and 12.9k Toffolis. Co-optimize factorization, quantized refit, Givens tree and Boolean-synthesized QROM/ANGLE loaders. Keep every ANGLE circuit <=128 qubits and preserve margin below error/spectral limits.
- Do not make a public-only ZIP ensemble the final strategy. It is useful for benchmarking and provenance comparison; the competition prize target requires careful rules/licensing review and original, reproducible contributions.
- Maintain per-task public-frontier measurements separately from our own official verifier results. Never copy reported public scores into our experiment database as if we reproduced them.

## Important existing blockers and delivered pipeline

### Still blocking campaign optimization
- Candidate generation is still a stub (`UnimplementedCandidateGenerator`).
- The Phase 3 orchestrator remains disabled by default.
- `MainAgent` is not wired to run autonomous campaigns.
- Do not enable expensive candidate synthesis or claim optimization progress until Phase 0 has reproduced all three official reference verifiers and the baseline portfolio round-trip.

### Portfolio and verifier infrastructure now implemented
- Dynamic `.kmb`/`.kmx` candidate validation and flexible DFTHCSOS structure support were merged earlier; retain fail-closed behavior and validate against the official schema.
- The trusted verifier receipt writer is implemented in `submission.receipts`. It binds the receipt to artifact bytes and the registered verifier, and preserves verifier logs and measured metadata. Receipts remain provenance records, not cryptographic signatures.
- The baseline portfolio runner is implemented in `scripts/run_baseline_portfolio.py`. It performs manifest and registry checks, runs the three reference verifiers serially, requires registered full-shot counts, builds a baseline ZIP, extracts it, and re-runs the verifiers on the extracted package.
- The asset fetcher writes `.asset-manifest.json`; PR #38 added strict inventory, path, symlink, size, and SHA-256 verification before the baseline runner launches an official verifier.
- These are implementation facts, not execution evidence. As of the status report dated 2026-12-27, the official assets/KickMix environment and a successful full baseline round-trip have not been evidenced in this repository session. The gate remains NOT_RUN until the owner runs it locally and preserves the output.

### Evidence and repository operations
- Baseline values in YAML are historical; reproduce them with official reference data and the exact current verifier before making claims.
- Never assume the official verifier/reference/sample-submission assets exist in the checkout. Acquire them through the documented Kaggle workflow when credentials and competition access permit. Never invent paths.
- GitHub Issues are disabled; use PRs and branch documentation for tracking.

## Required order (do not skip gates)

### Phase 0 — Evidence and baseline reproduction
1. Inspect Kaggle dataset listing, official verifiers, sample submission, starter kit, Rules, Code notebooks, and competition metric source.
2. Record exact asset names, hashes, licenses, source URLs, Python/KickMix/Qualtran/compiler versions, and official command lines.
3. Reproduce all three baseline verifications. Save raw stdout/stderr, JSON, resource metrics, and environment fingerprint.
4. Independently implement metric calculations and cross-check against Kaggle score implementation.
5. If official assets or execution runtime are unavailable, stop the optimization work and report the precise blocker.

### Phase 1 — Validated portfolio path (implementation delivered; execution gate pending)
The core validation, receipt, deterministic packaging, downloaded-asset manifest, and baseline round-trip orchestration code has been merged. See `docs/VERIFIED_SUBMISSION_PIPELINE.md` and `docs/PROJECT_STATUS_2026-12-27.md` for the implemented contracts.

1. Preserve fail-closed validation for scalar `.kmb`/`.kmx` artifacts and dynamic, contiguous DFTHCSOS ANGLE circuits.
2. Preserve safe `submission.npz` inspection without pickle, required keys and shape/dtype/finiteness checks, ANGLE width <=128, and rejection of unsafe paths, symlinks, incomplete files, and archive drift.
3. Do not treat receipt JSON or structural checks as proof of official correctness; only full official verifier PASS on immutable artifact bytes can promote a candidate.
4. After Phase 0 is satisfied, run the baseline-only portfolio workflow end-to-end. It must pass all three original reference verifiers, package/CRC/inventory checks, clean extraction, and all three extracted-package re-verifications. This execution evidence is still pending; no optimization campaign may bypass it.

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
1. Owner: accept the official Kaggle competition rules and authenticate Kaggle CLI on the machine that will run the verifier.
2. Fetch the official assets with `python scripts/fetch_competition_assets.py`; review the generated manifest and keep credentials out of the repository.
3. Pin/configure the Linux x86-64 KickMix environment using `Q_OPTIMUS_WSL_PYTHON` (or a supported native KickMix environment).
4. Run `python scripts/run_baseline_portfolio.py --authorize-official-verification --wsl` (or `--native` on a supported native host). Preserve the complete report, receipts, raw logs, hashes, and environment fingerprint.
5. Only after the baseline report records all three original and extracted-package verifier runs as full PASS, independently cross-check the metric implementation and cost model. Then proceed to the exact INVSQRT integer model, DQI classical decoder model, and DFTHCSOS cost model before allowing expensive candidate synthesis.
Do not create fake circuit binaries or placeholder NPZ. Missing assets/runtime must stay NOT_READY or NOT_RUN; obtain missing facts from official competition assets and cite exact evidence in docs.
