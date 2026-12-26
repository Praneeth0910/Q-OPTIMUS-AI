# Official Google Quantum AI Competition Asset Setup

The first baseline-reproduction milestone needs the official KickMix runtime, all three verifier implementations, reference circuit files, the DFTHCSOS NPZ and ANGLE circuits, and the bundled licenses.

## 1. Accept the competition rules

Sign into the Kaggle account that will compete and accept the rules on:

https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/

The competition data API may refuse access until rule acceptance is recorded.

## 2. Install and authenticate Kaggle CLI

Install the current Kaggle CLI by following its official documentation:

https://github.com/Kaggle/kaggle-cli

Supported authentication options include:
- `kaggle auth login` (OAuth);
- `KAGGLE_API_TOKEN` in the current shell session;
- a token file at `~/.kaggle/access_token`;
- legacy `~/.kaggle/kaggle.json` credentials.

The CLI reads credentials from your local environment/configuration. Never paste credentials into source files, notebooks, logs, shell history, or Git commits. Revoke a token if it is exposed.

## 3. Download and hash the official data

From the repository root:

```bash
python scripts/fetch_competition_assets.py
```

The script:
1. Lists the competition files through Kaggle CLI.
2. Downloads and unpacks the competition bundle.
3. Requires all three verifier entry points, KickMix runtime and license, scalar reference circuits, DFTHCSOS reference NPZ and its ten reference ANGLE circuits.
4. Writes `.asset-manifest.json` with file sizes, SHA-256 hashes, timestamp and Kaggle CLI version.
5. Promotes the staged tree only after the required-file checks pass.

The destination is `data/google-verifiable-quantum-circuit-compilation/`, which is covered by the repository's `data/*` ignore rule.

To refresh an existing dataset:

```bash
python scripts/fetch_competition_assets.py --force
```

A force refresh preserves the old directory as a timestamped backup; it does not delete it.

## 4. Verify and license-check the tree

Check that the generated manifest contains:
- `kickmix/kickmix.so` and `kickmix/LICENSE.txt`;
- `verifiers/LICENSE.txt`;
- INVSQRT, DQI and DFTHCSOS verifier entry points;
- `sample_submission/invsqrt.kmb` and `sample_submission/dqi.kmb`;
- `sample_submission/dfthcsos/submission.npz` and contiguous numbered reference ANGLE circuits.

The manifest establishes local byte integrity, not licensing rights. Read the bundled licenses and the Kaggle Competition Rules before adapting or publishing code and data. The expected paths are based on the competition data layout and the publicly documented competition fetch list; if the organizers change the bundle, inspect the recorded `competition-files.csv` and update the allowlist only after checking the official source.

## 5. Baseline gate

Once files exist:
1. Pin Python, KickMix/Qualtran, native compiler and verifier dependencies.
2. Build or validate the KickMix binary for the host operating system and architecture.
3. Run each official verifier against its unmodified reference artifact.
4. Independently recompute each task cost and compare with the official metric implementation.
5. Preserve raw stdout/stderr, commands, input and verifier hashes, environment, runtime, memory and scores.

Structural validation and synthetic tests do not prove verifier correctness. Do not create candidate PASS receipts or assemble a final ZIP until all three full official reference runs succeed.
