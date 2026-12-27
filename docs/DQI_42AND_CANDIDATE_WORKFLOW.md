# DQI 42-AND reference-decoder build and verification harness

This harness connects the 42-AND multiplier proxy to the official DQI
Proos-Zalka reference decoder without modifying the official verifier or
reference source files.

## Build path

The script:

1. checks the SHA-256 fingerprints of the local official DQI verifier and
   reference builder;
2. imports KickMix and the official reference modules exclusively from the
   selected local competition asset directory;
3. allocates the official syndrome and MBUC registers;
4. instantiates the unmodified ProosZalkaDecoder;
5. passes the builder proxy, which intercepts only ixor_gf2_mul;
6. serializes the resulting circuit to a new, non-overwriting KMB/KMX path;
7. writes a JSON receipt containing source hashes, circuit hash, qubits,
   Toffoli-like count, operation count and reaction depth.

The official source builder and synchronized EEA schedule are not copied or
patched. The proxy substitutes only the GF(2^12) multiplication operation.

## Explicit verifier authorization

Circuit construction alone is the default. To run the unmodified official
DQI verifier, add:

    --authorize-official-verification

The harness then loads the official baseline sample circuit and evaluates
both baseline and 42-AND candidate with the same shot count, batch size,
confidence parameter and deterministic seed derived from the salt. Each
baseline/candidate pair therefore receives the same sampled syndromes and
simulator randomness. It records both results, the common seed and the
baseline_score/candidate_score ratio for every salt. It never submits to Kaggle.

Use the full default 102,400 shots and batch size 256 for meaningful
competition-confidence checks. The default max_workers value is 1 to limit
memory use; raise it only when sufficient RAM is available.

Example:

    python scripts/fetch_competition_assets.py
    python scripts/audit_dqi_contract.py
    python scripts/build_dqi_42and_candidate.py
    python scripts/build_dqi_42and_candidate.py \
      --authorize-official-verification \
      --salt check-a \
      --salt check-b

The default output is .runtime/dqi-42and/dqi-42and.kmb and the JSON receipt is
.runtime/dqi-42and/verification.json. Existing output files are never
overwritten.

## Evidence boundary

The build receipt's operation count is a deterministic structural metric;
the official verifier's returned per-shot score is authoritative. The
candidate must restore every syndrome register, all non-syndrome qubits and
produce the exact MBUC phase across the official weighted test distribution.
No successful result is presumed by this script. Only status=PASS from the
official verifier for every requested salt counts as a verified result.
