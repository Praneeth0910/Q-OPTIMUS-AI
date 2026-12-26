# INVSQRT KickMix circuit generator

This generator closes the gap between the exhaustive integer model and an
actual KickMix circuit artifact.

## Provenance and runtime inputs

The polynomial pipeline and synthesis structure are adapted from María Pérez
Schmit's MIT-licensed verifiable-quantum-compilation project,
particularly invsqrt/invsqrt_poly.py. The corresponding MIT license is retained
in licenses/INVSQRT_MODEL_MIT_LICENSE.txt.

At runtime the builder imports three low-level reversible primitives from the
official competition asset file:

    verifiers/invsqrt/nr_reference_circuit.py

It does not copy, alter, or commit that official helper. KickMix is imported
from the official competition asset directory or from Q_OPTIMUS_KICKMIX_PATH.
The fetched competition data must remain local and untracked.

## Build

After fetching official assets and installing the matching KickMix runtime:

    python scripts/fetch_competition_assets.py

    python -m evaluation.invsqrt_circuit_builder \
      --output .runtime/candidates/invsqrt/polynomial-seed.kmb \
      --acceptance-margin 0.985

The generator:
1. validates the output format and overwrite policy;
2. evaluates the integer model across all 3,133,452 valid inputs;
3. refuses circuit synthesis if the numerical model gate fails;
4. loads the official helper and KickMix runtime from the local assets;
5. builds the reversible normalization, QROM lookup, truncated Horner arithmetic,
   denormalization, phase, and inverse-cleanup pipeline;
6. writes the circuit and a sidecar build receipt containing the exact artifact
   and helper hashes, design, numerical gate result, and static resource counts.

Use --official-root when assets are not at the repository's default data path.
Use Q_OPTIMUS_KICKMIX_PATH when KickMix is installed in a separate module
directory. Use --overwrite only when intentionally replacing a prior artifact.

## Official verification remains mandatory

A passing integer model is not a circuit-verifier PASS. The generated circuit
must be run through the unmodified official INVSQRT verifier on its exact SHA-256
before promotion. The sidecar deliberately records:

- official_verifier_run = false
- official_verification_status = NOT_RUN

Static qubit and Toffoli-like counts are useful for triage but are not the
official competition score. Use the verifier's measured metrics and the
portfolio score calculator for any performance claim.

This implementation is an attributed research baseline, not a claim of a new
best-known architecture or prize eligibility. It is a first generator for
closed-loop experimentation; the 38.315 target requires verified gains across
the three-task portfolio.
