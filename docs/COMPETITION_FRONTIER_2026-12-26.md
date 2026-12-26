# Competition Frontier and Research Priorities — 2026-12-26

**Research snapshot:** 26 December 2026  
**Competition:** Google Quantum AI — Verifiable Quantum Circuit Compilation  
**Deadline:** 20 January 2027, 23:59 UTC

This document turns public, dated competition evidence into concrete hypotheses for Q-OPTIMUS-AI. It is not a claim that any public circuit is eligible for a prize, that its author-reported score has been reproduced locally, or that Q-OPTIMUS-AI has achieved these results.

## 1. Competition clock

The official Kaggle pages currently contain a timeline discrepancy:
- The current `/overview/timeline` endpoint lists **13 January 2027** as the entry and team-merger deadline, and **20 January 2027** as both the final submission deadline and the Longest Leader Prize Deadline. It says qualifying notebooks and datasets must be made public after the deadline.
- An older overview snapshot lists **4 January 2027** as the Longest Leader cutoff.
- **13 January 2027:** Accept the Rules and complete team formation/merger before this deadline.
- **20 January 2027:** Final submission deadline.

Use the current official Timeline and Rules pages as the source of truth and re-check before publishing. Do not rely on cached or older overview text for Longest Leader eligibility.

The mid-competition milestone deadline (20 November 2026) has passed. For a new entrant, prioritize eligibility and the final leaderboard; only pursue the Longest Leader prize if an actual, reproducible top entry can be produced and published in time.

Official current timeline: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/overview/timeline
Official older overview snapshot (date discrepancy): https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/

## 2. Current public frontier (dated evidence)

A public research repository updated on 26 December 2026 reports:
- Its own best submission: **33.95324**, rank 468 of 5,677.
- Public leader at that snapshot: **37.99796**.
- A roughly **4.04-point** raw-score gap.

This is a third-party snapshot rather than a live authoritative Kaggle API response. The public Kaggle leaderboard changes frequently and is calculated on approximately half of the test data. Re-check the official leaderboard before each decision and do not infer private leaderboard rank from public score.

Sources:
- Live Kaggle leaderboard: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/leaderboard
- Dated research log and score breakdown: https://github.com/Acceleratorer/quantum-circuit-compilation-clean
- Official leaderboard methodology note: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/leaderboard

## 3. Public task frontier and what it implies

The competition score is the geometric mean of the three reference-cost / candidate-cost ratios. A relative cost reduction on one task matters, but a strong portfolio requires all three tasks.

### INVSQRT — the next gain requires a new architecture

Evidence from public work:
- An independently developed table-driven polynomial solution reports **145 qubits**, **2,543 Toffolis**, **33 rotations**, cost **403,607**, and **5.15×** over the reference.
- Its exact integer model exhaustively evaluates the phase-error ratio over all 3,133,452 valid inputs before building a circuit.
- A later public 36-qubit circuit is reported at cost about **60,076**, approximately **34.57×** over the reference.
- That 36-qubit architecture is materially different from simply tuning the 145-qubit polynomial design. The latter's author reports that common local gate/width tweaks made the product Q × C worse.

High-value Q-OPTIMUS research:
1. Build an exact integer reference model and a full-domain exhaustive error evaluator before circuit synthesis.
2. Treat the 36-qubit architecture as a performance ceiling and research lead, not as code to copy blindly.
3. Search for a new architecture that reuses input and accumulator registers, releases values as soon as possible, and reduces logical qubits before micro-optimizing individual gates.
4. Keep a conservative phase-error margin; never promote a candidate near the formal tolerance without full official verification.

### DQI — reduce live state, then optimize reliability and field arithmetic

Evidence from public work:
- A tower-field implementation represents GF(2¹²) as GF(((2³)²)²), reducing a field inverse from hundreds of Toffoli-equivalents to a much smaller subfield construction.
- A two-phase Bernstein–Yang divstep key-equation solver uses a fixed schedule, storing quotients in registers freed by remainder reduction and replaying the transitions to reconstruct the error-locator and evaluator polynomials.
- Packing remainder arrays and recomputing most swap conditions reduces the independently developed implementation to **1,811 qubits** and **966,684 Toffolis**, with a reported **6.35×** improvement.
- A 42-AND GF(2¹²) multiplier can be obtained by viewing the field as GF(4⁶) and reconstructing products using a Chinese-remainder decomposition.
- A separate public portfolio reports a **900-qubit** DQI circuit and about **80×** reference-cost improvement. It also reports nonzero failed-shot counts across some verifier salts.

High-value Q-OPTIMUS research:
1. Make qubit count a primary objective because DQI cost contains Q². Profile every retained field element, quotient/stash register, flag and clean-ancilla lifetime.
2. Explore constant-schedule key-equation solvers and register packing; prove the classical algorithm on small and randomized instances before synthesis.
3. Explore tower bases and GF(4⁶) multiplication as separate, independently testable layers.
4. Estimate the official upper confidence bound on the decoder failure probability exactly. Zero observed errors does not mean zero true failure probability; run multiple independently salted verifier trials.
5. Keep DQI verifier jobs serialized and budget memory explicitly.

### DFTHCSOS — co-optimize factorization, loaders and the Givens tree

Evidence from public work:
- A public factorization experiment reports a strong shape around **(R, B, C) = (8, 143, 200)** with 13-bit angles and a **1.719×** improvement, using quantization-aware refitting.
- A public state-of-the-art line reports a compact shape around **(9, 127, 45)** with 7-bit angle precision, **405 qubits**, **12,862 Toffolis**, and approximately **13.75×** over the reference.
- The public loaders use Boolean synthesis of output bits over address bits; the reported loader cost is substantially below ordinary unary iteration.
- The best public result operates close to the allowed 20 mHa error and spectral-gap bounds; this leaves little numerical margin.

High-value Q-OPTIMUS research:
1. Implement the official analytical cost model before training factorization candidates. Screen shapes and bit precision before expensive optimization.
2. Train/refit factors at the quantized values used by the circuit. Reconstruct the one-body term from quantized vectors, not their floating-point predecessors.
3. Co-optimize factorization parameters, copies, precision, Givens tree and loader synthesis. The loader circuits and the factorization are not independent.
4. Investigate Boolean-function/ANF synthesis and shared linear forms for the angle loaders; compare every loader with the official cost and correctness checks.
5. Enforce ANGLE width <=128, exact ZIP layout, NPZ <=64 MiB where the official metric requires it, and explicit margins below all chemistry error/spectral gates.

## 4. Public work worth reading (not blindly copying)

### Independent algorithm and circuit work
- María Pérez Schmit, *Verifiable quantum circuit compilation*: https://github.com/MaricelPS/verifiable-quantum-compilation
  - MIT-licensed source code; competition data and verifier assets are not redistributed.
  - Particularly useful: `invsqrt/invsqrt_poly.py`, `invsqrt/optimize.py`, `dqi/decoder_tower_eea.py`, `dqi/gf4_mul.py`, and `chemistry/src/costmodel.py`.
  - Its README explains the exact-model-before-synthesis approach and the DQI two-phase decoder.
- A public multi-salt portfolio audit: https://github.com/rjcc/kaggle/tree/main/quantum-circuit-compilation
  - Its v1 notebook verified selected public circuit files across eight salts and documented exact SHA-256s.
  - Its author states the notebook added no new circuit and only assembled public outputs. Treat it as a baseline comparison and robustness methodology, not as original Q-OPTIMUS research.
- Public competition experiments and provenance: https://github.com/Acceleratorer/quantum-circuit-compilation-clean
  - Its README explicitly distinguishes public-circuit assembly from original generators and documents task cost levers.

### Method and paper references
- Competition paper: https://arxiv.org/abs/2610.23832
- DQI / Reed–Solomon decoding: https://arxiv.org/abs/2408.08292
- DQI circuit construction: https://arxiv.org/abs/2510.10967
- Berlekamp–Massey alternative for DQI: https://arxiv.org/abs/2610.22367
- 42-Toffoli GF(2¹²) multiplier: https://arxiv.org/abs/2602.15285
- Flip-graph tensor search: https://arxiv.org/abs/2502.06264
- QROM / select-swap and measurement-based uncomputation: https://arxiv.org/abs/1812.00954 and https://arxiv.org/abs/1902.02134
- Double-factorized tensor hypercontraction: https://arxiv.org/abs/2011.03494

## 5. Q-OPTIMUS execution priority

1. **M0 baseline:** use the merged Kaggle asset fetcher, pin the native KickMix environment, and reproduce all three reference verifiers with immutable hashes.
2. **M1 portfolio:** verify that the merged packager accepts only full official PASS receipts and creates the exact ZIP.
3. **INVSQRT prototype:** build the exhaustive integer model and search for an architecture below the public 36-qubit frontier.
4. **DQI prototype:** profile register lifetimes; build a classical small-instance model for a fixed-schedule decoder; test field arithmetic separately.
5. **DFTHCSOS prototype:** implement the closed-form cost model and a factorization/loader experiment harness before using GPU time.
6. **Portfolio:** compare geometric-mean improvement over a freshly reproduced baseline; retain the best verified candidate for each task.
7. **Public notebook and final submission:** create a clean, reproducible Kaggle notebook with exact dependency pins, provenance and all required licenses.

## 6. Integrity and eligibility rules

- Public leaderboard files and author-reported improvements are research evidence, not a Q-OPTIMUS verifier result.
- Never claim a candidate is correct until the official verifier has passed it on the immutable file hash.
- Review the upstream license and required attribution before adapting code, notebooks, factorization data or circuits.
- Do not assume that a portfolio made entirely from unchanged public circuits is prize-eligible. The public-portfolio authors themselves distinguish this from original circuit generation; check the official rules for the competition's exact eligibility requirements.
- Keep competition data outside Git. Publish datasets only when the Rules and licenses permit it, and only with owner approval.
- Preserve negative experiments and the exact verifier salts/seeds where available.
