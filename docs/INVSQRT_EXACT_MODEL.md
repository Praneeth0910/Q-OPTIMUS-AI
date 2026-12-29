# INVSQRT exact integer model

This is the first numerical research gate for the INVSQRT task. It implements a table-driven, piecewise-polynomial fixed-point model and compares its phase against the integer reference over the complete valid input domain.

## Provenance

The integer model and the KickMix synthesis pipeline are adapted from María Pérez Schmit's MIT-licensed [verifiable-quantum-compilation](https://github.com/MaricelPS/verifiable-quantum-compilation) project, particularly `invsqrt/invsqrt_poly.py`. The original license is retained in `licenses/INVSQRT_MODEL_MIT_LICENSE.txt`. The local circuit builder imports the low-level reference arithmetic helpers at runtime from the owner's downloaded official competition assets; it does not copy or modify those verifier files. See `docs/INVSQRT_CIRCUIT_GENERATOR.md`.

## What it does

- Defines a parameterized polynomial design (address precision, degree, coefficient widths, Horner delta limits, phase-bit truncation, bias, and normalization mode).
- Fits per-segment Chebyshev polynomials, converts them to power coefficients, and quantizes them to integer registers.
- Reproduces the fixed-point Horner arithmetic with integer shifts and subtraction.
- Computes the target phase and tolerance with integer square roots and 64-bit phase units.
- Evaluates all **3,133,452** valid inputs in bounded chunks, reporting the worst error/tolerance ratio and its input.

## Run the exhaustive numerical gate

```bash
python -m pytest tests/test_invsqrt_model.py -q
python -m evaluation.invsqrt_model_cli --acceptance-margin 0.985
```

A model result below 0.985 is only a numerical-model acceptance gate. It is not a generated circuit, a KickMix fuzz result, or an official verifier PASS. Do not register it as a verified candidate or include it in the submission portfolio.

## Research next steps

1. Reproduce the documented upstream seed result with the exact current competition verifier and immutable artifact hashes.
2. Search widths, delta limits, coefficient bias and phase truncation against the exhaustive integer model.
3. Use `evaluation/invsqrt_circuit_builder.py` to synthesize the selected design after the full-domain gate passes.
4. Fuzz the generated circuit, run the official verifier, and compare the measured official cost to the reproduced baseline.
