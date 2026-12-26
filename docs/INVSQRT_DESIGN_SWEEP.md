# INVSQRT design sweep

The exact integer model in `evaluation/invsqrt_model.py` is a feasibility gate.
This harness evaluates a user-supplied matrix of named designs over the complete
valid input domain and produces a reproducible JSON report.

## Run

Create a JSON matrix matching `config/invsqrt_designs.example.json`, then run:

```bash
python -m evaluation.invsqrt_search \
  --designs config/invsqrt_designs.example.json \
  --output .runtime/invsqrt/design-sweep.json \
  --acceptance-margin 0.985
```

Each design is evaluated exhaustively; this is not a sampled estimate. Use a
small matrix first because the full-domain evaluation is repeated for every
design. The report records the full design parameters, worst error ratio,
worst-case input, model-gate result, and a Pareto frontier.

## Interpreting the report

The dense coefficient-table storage upper bound and Horner controlled
subtraction-term count are transparent architecture proxies. They are useful
for pruning experiments, but they are **not** gate counts, qubit counts,
Toffoli/T counts, runtime predictions, or the competition cost. The Pareto
frontier is only over model-feasible designs and minimizes the storage proxy
and worst error ratio together.

Do not promote a design based on this report. The next gates remain:
1. synthesize a reversible KickMix circuit from the design;
2. fuzz and establish circuit/model agreement;
3. run the official verifier with immutable artifact and verifier hashes;
4. compare the official cost with the reproduced baseline.

No candidate is submitted or marked officially verified by this tool.
