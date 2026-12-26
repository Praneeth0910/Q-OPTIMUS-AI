# Public Research Leads — Google Quantum AI Verifiable Circuit Compilation

**Research snapshot date:** 2026-12-26

This file records leads discovered during public web research. These are leads for independent reproduction, not verified improvements for Q-OPTIMUS-AI. Verify notebook version, exact candidate files, verifier results, and licensing before adapting any method.

## Current competition facts

- Official competition: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/
- Evaluation: https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/overview/evaluation
- The public leaderboard indicates a leading score around 35.6 in the latest indexed snapshot. Public leaderboard uses approximately half the test data; private standings can differ.
- Official scoring is the geometric mean of reference/candidate cost ratios. The task metrics differ substantially, so track per-task results and aggregate score.
- Official announcement explains the KickMix/Qualtran verifier-first paradigm and states circuits are fuzz-tested at high speed.

## Candidate research directions

### INVSQRT
Public solution research identifies phase calibration / lookup-table based inverse-square-root circuit construction as a promising direction. One public progress diary reports iterative precision tuning that improved its own INVSQRT cost. Treat its measured values as author-reported until reproduced locally.

Questions:
- Can a compact lookup or segmented approximation reduce Toffoli cost without violating worst-case per-input phase error?
- Can phase calibration reduce the number of rotation corrections?
- Can precision bits be allocated asymmetrically across intermediate values based on propagated error bounds?
- How does the Q multiplier change the best precision/ancilla trade-off?

### DQI
Public solution summaries point to tower-field arithmetic and exact 42-AND multiplication methods for GF(2^12) as promising optimizations. A public Kaggle notebook summary reports a Toffoli reduction on DQI; reproduce from its published notebook and independently run the official verifier.

Questions:
- Which GF(2^12) basis and tower representation minimizes reversible multiplication cost?
- Can subfield multiplication and basis transforms be shared across syndrome steps?
- What is the exact epsilon_plus upper confidence bound under the competition protocol?
- How do Q, T, and reliability jointly affect R(epsilon_plus)*Q^2*T?

### DFTHCSOS
Public material points to QROM batch-size tuning and joint factorization/Givens tree/QROM optimization. Some public experiments report ANGLE widths rejected above 128 qubits, consistent with the competition contract.

Questions:
- What batch size minimizes whole-block lambda_eff*T*Q while keeping every ANGLE circuit within 128 qubits?
- Can tensor factorization and rotation-tree construction be optimized jointly with QROM layout?
- What precision/error safety margin is needed for robust private-set verifier performance?

## Source list

- Official Kaggle overview and evaluation:
  https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/
  https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/overview/evaluation
- Official Google announcement:
  https://opensource.googleblog.com/2026/10/announcing-verifiable-quantum-circuit-compilation-competition-on-kaggle.html
- Companion paper:
  https://arxiv.org/abs/2610.23832
- Public leading notebook (version and outputs must be independently checked):
  https://www.kaggle.com/code/ozertuu/25-295-i-m-better-verified-sota-portfolio
- Public early-experiment diary (author-reported experiment records):
  https://dg-create.com/kaggle/quantum
- Public DQI / strategy overview:
  https://hackers.pocketplay.win/en/kaggle/google-verifiable-quantum-circuit-compilation/

## Research hygiene
- Prefer official Kaggle verifier/data and paper over third-party summaries.
- Do not copy code blindly. Review licenses and attribution; benchmark all adaptations independently.
- Public leaderboard and notebooks are partial/public evidence only; re-run official checks and do not overfit the public split.
- No result becomes a Q-OPTIMUS champion without our own full official verifier PASS, immutable hashes, and exact cost calculation.
