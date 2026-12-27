# DFTHCSOS official verifier contract and asset audit

The DFTHCSOS scoring package is fetched from the official competition Kaggle
data bundle and kept outside Git. This audit compares the local files against
the published manifest of the public source mirror at:

    https://github.com/qarena-ai/dfthcsos

The mirror states that its verifier package is the competition's copy and
publishes the following file hashes:

| Local asset | Role | Expected SHA-256 |
|---|---|---|
| verifiers/dfthcsos/verify.py | Official scoring entry point | 0775be7a528922367caebe9e4d051d6199811f1aefeaa4b793eaaa4621b8ec9d |
| verifiers/dfthcsos/SCORING_README.md | Scoring and submission contract | c2228569f96e58e118419bc32be2be9e33d6abffb8117cb0b91e1fc25b2a0230 |
| verifiers/dfthcsos/FeMoCo76o113e.fixed_shifts.npz | Pinned symmetry shifts | 7b7facf63fe35a9d9d3d00787ffdb700c863fa845fe4724d7f7c54778151cd87 |
| verifiers/dfthcsos/FeMoCo76o113e.fcidump | Reference FCIDUMP | e5a48af746fd075026dec9e8f5df2d363802a121e8c53af9a0b984bde695e1bd |
| verifiers/dfthcsos/scoreinfra/circuits.py | ANGLE register and circuit verifier | fc027b52fdcebe14404f403a089122485d097ed65d03e6d989623d620b1ab68c |
| verifiers/dfthcsos/scoreinfra/costs_prepare.py | Analytic state-preparation costs | 7f1e190c42fc5325f3e6689fbbef51f95b0cb12f1c828cda92b6c088e72206da |
| verifiers/dfthcsos/scoreinfra/dfthc_math.py | Hamiltonian and lambda metrics | ae82898d47a7a86b96378fb906e0f8a9f46003065cf19c7c09952a123b5b5af8 |
| verifiers/dfthcsos/scoreinfra/reference.py | System constants and input loaders | a2d5a63191d655729e29f0fde1e85fe4630bf896a91a63bb894d8d7daf71ed39 |
| verifiers/dfthcsos/example_submission/angle_k_reference_circuit.py | Reference ANGLE builder | 8daccdca69f2d718b0176cd9281803df84a988ea5ac6c167fbb02e461ac2b371 |

The complete expected file map also checks the scoreinfra package and
competition license. The 128 MB FCIDUMP is streamed through SHA-256; it is
never loaded into memory by the audit.

## Scoring rules that the audit protects

The official chemistry cost is:

    score = lambda_eff * T_total * Q_total
    lambda_eff = sqrt(E_gap * (2 * Lambda - E_gap))

The total Toffoli count includes the measured ANGLE family plus outer and
inner state preparation and the two-pass Givens rotations. Total qubits add
persistent state-preparation and ANGLE word registers, plus the maximum
temporary workspace across stages (not the sum of each stage's temporary
workspace).

Accuracy and strict acceptance rules are part of the scoring contract:

- error_1 <= 20 mHa and error_2 <= 20 mHa;
- Lambda > 49.0 and E_gap > 3.914898 Ha (equality is rejected);
- every ANGLE_k circuit uses at most 128 qubits;
- submitted H1_I and Hsym_lower do not replace the pinned baseline symmetry
  shifts; the verifier ignores those submitted shift arrays.

## Run

After fetching official competition assets:

    python scripts/fetch_competition_assets.py
    python scripts/audit_dfthcsos_contract.py

The script writes .runtime/dfthcsos-contract-audit.json by default. Its
receipt includes per-file expected/actual hashes, size, manifest binding,
source-marker checks, and an overall PASS/MISMATCH result.

A PASS confirms only local source/data identity and the documented source
markers. It does not run KickMix or the DFTHCSOS verifier, verify any factor
or ANGLE circuit, or claim a lower chemistry score.
