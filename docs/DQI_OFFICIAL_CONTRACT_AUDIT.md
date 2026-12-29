# DQI official contract and asset audit

The official DQI verifier and its reference-circuit builder are downloaded
through the competition Kaggle asset fetcher and kept outside Git. This audit
checks that the local copies match the source fingerprints published by the
public mirror at:

    https://github.com/qarena-ai/dqi

The mirror README says the two source files are byte-for-byte copies of the
competition assets and publishes these SHA-256 fingerprints:

| Local asset path | Role | Expected SHA-256 |
|---|---|---|
| verifiers/dqi/verify_submission_dqi.py | Official verifier | f14274bc0943fb9769ddb01131be6063191a15009fe1caf1d4bdd9fd25194e65 |
| verifiers/dqi/dqi_reference_circuit.py | Reference circuit builder | 2b8e1b80a806157c333a7e308eaf2499ee09de499efbc05875202c327959959e |

## Contract points checked

The audit confirms the exact file hashes and also checks selected source
markers documenting:

- the 70 syndrome registers S_i = sum_j e_j alpha^((i+1)j);
- the classical 4,095-mask phase rule (-1)^(sum_j popcount(e_j AND M_j));
- default benchmark dimensions m=4095, n=70, field degree 12;
- 102,400 default shots and log2(delta)=-128;
- the official reference builder class and its syndrome-decoding entry point.

A passing audit means the local source files match those expected fingerprints
and the selected source markers are present. It does not execute the verifier,
check KickMix installation, verify a candidate circuit, establish DQI
robustness over salts, or compute a score.

## Run

After fetching the official competition assets:

    python scripts/fetch_competition_assets.py
    python scripts/audit_dqi_contract.py

Use --official-root to select a non-default local asset directory and --output
to choose another receipt path. The script writes a JSON receipt to
.runtime/dqi-contract-audit.json by default.

Do not commit the official verifier, reference circuit builder, KickMix
library, or downloaded competition data.
