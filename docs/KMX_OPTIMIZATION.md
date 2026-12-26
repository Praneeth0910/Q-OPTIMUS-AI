# Conservative Kickmix KMX optimizer

This tool applies a deliberately small set of local algebraic identities to a human-readable Kickmix `.kmx` circuit. It is intended as a post-compiler cleanup pass, not as a replacement for the domain-specific compiler.

## Supported transformations

1. Cancels two adjacent identical self-inverse gates: `X`, `CX`, `CCX`, `SWAP`, `CSWAP`, `Z`, `CZ`, and `CCZ`.
2. Combines adjacent `Z_POW` operations on the same qubit when their classical conditions are identical. Decimal arithmetic is exact; exponents are reduced modulo two half-turns. An exact identity is removed.

The optimizer never crosses blank lines, comments, inline comments, metadata, control-flow instructions, or unsupported operations. It does not rewrite `.kmb` binary files, reorder gates, compact qubit IDs, or simplify HMR/measurement-based uncomputation. It preserves all lines it does not explicitly optimize.

## Usage

Always write to a new path:

```bash
python scripts/optimize_kmx.py \
  --input runs/invsqrt/candidate.kmx \
  --output runs/invsqrt/candidate-peephole.kmx
```

Use `--overwrite` only when intentionally replacing a previous output. The JSON report includes input/output SHA-256 hashes, instruction counts, and the number of each transformation. Qubit count is the highest referenced qubit ID plus one.

The report is a structural delta only. It does **not** estimate the official benchmark score, prove circuit equivalence beyond the listed local identities, or imply a verifier PASS. Every output must pass the official verifier and receive a fresh score before it can be promoted into the campaign ledger or submission portfolio.

## Tests

```bash
python -m pytest tests/test_kmx_optimizer.py -q
```

All tests use small synthetic text circuits. They do not execute Kickmix or the competition verifier.
