# Score budget for the 38.315 target

The owner-set minimum portfolio score is **38.315**. The official metric is the
geometric mean of the three reference-cost / candidate-cost ratios:

    score = ((ref_INVSQRT / cost_INVSQRT)
           * (ref_DQI / cost_DQI)
           * (ref_DFTHCSOS / cost_DFTHCSOS)) ** (1/3)

Therefore, the product of the three improvement ratios must reach
**56,247.922905875**.

## Equal-contribution cost caps

Using the historical reference costs currently stored in
config/benchmarks.yaml, an equal 38.315x improvement on each task implies:

| Task | Historical reference cost | Equal-share maximum candidate cost |
|---|---:|---:|
| INVSQRT | 2,076,774.233715282 | 54,202.642143 |
| DQI | 24,439,463,583,672.93 | 637,856,285,623.723 |
| DFTHCSOS | 3,355,599,588.3155375 | 87,579,266.301 |

These are one possible allocation, not mandatory per-task thresholds. The
geometric mean permits uneven contributions. A stronger DQI improvement can
compensate for a weaker chemistry ratio, provided the product still meets the
required threshold.

## Calculate caps against measured candidates

Run using current official candidate costs. Omitted tasks are conservatively
treated as reference-baseline cost, and are explicitly listed as assumptions.

    python -m evaluation.target_budget --target-score 38.315

    python -m evaluation.target_budget --target-score 38.315 \
      --cost INVSQRT=54202.642143 \
      --cost DQI=637856285623.723 \
      --cost DFTHCSOS=87579266.301 \
      --output .runtime/target-budget-38.315.json

For each benchmark, the report gives the maximum cost it may have while the
other two tasks remain at their supplied current costs. This threshold helps
choose which experiment to fund next.

**Evidence requirement:** every supplied candidate cost must come from an
official verifier run on the exact candidate artifact. Do not pass model
predictions, structural proxies, author-reported public results, partial
verifier runs, or manually estimated costs. The registry reference values are
historical; reproduce the reference submission with the current official
verifier before treating them as refreshed baselines.

This tool calculates algebraic budgets only. It does not generate circuits,
verify candidates, predict a leaderboard score, or submit to Kaggle.
