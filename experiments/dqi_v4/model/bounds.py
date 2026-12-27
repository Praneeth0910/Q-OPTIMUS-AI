"""Per-step register sizes for `decoder.py`, measured on simulated shots.

The circuit's layout is fixed classically: at each step it needs to know how many coefficient
registers each polynomial may occupy, which positions a swap or a multiply sweep must touch, and
which registers are guaranteed zero and can be reused. This script simulates the classical model on
random shots (plus extra shots at low error weights), takes the maxima over shots with weight
>= KMIN, and writes them to `bounds_k20.json`.

    python -m experiments.dqi_v4.model.bounds 100000 1000 20

Generated profiles default to .runtime/dqi-v4-bounds and never overwrite the
pinned bounds_k20.json that ships with the experiment.
"""
import json
import multiprocessing as mp
import os
import sys
from pathlib import Path

import numpy as np

from .. import _paths  # noqa: E402,F401
from . import gf  # noqa: E402
from .two_phase import N, tlen  # noqa: E402
from evaluation.dqi_sampling import optimal_dqi_weight_probabilities

WEIGHT_PROBABILITIES = optimal_dqi_weight_probabilities()
KMIN = 20                     # shots with fewer errors (probability ~1e-5) are allowed to fail
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUTPUT_DIR = REPOSITORY_ROOT / ".runtime" / "dqi-v4-bounds"


def simulate(args):
    """One shot. Returns its weight, whether sigma was right, and per-step length records."""
    seed, weight = args
    rng = np.random.default_rng(seed)
    S, _, pos, _ = gf.sample(rng, weight=weight, probs=WEIGHT_PROBABILITIES)
    rec = np.zeros((N, 16), dtype=np.int64)
    f, g, delta = [1] + [0] * N, [S[N - 1 - i] for i in range(N)] + [0], 1
    stash, swaps = [], []
    for t in range(N):
        lf0, lg0 = tlen(f), tlen(g)
        swap = delta > 0 and g[0] != 0
        if swap:
            f, g, delta = g, f, -delta
        c = gf.div(g[0], f[0])
        L = max(len(f), len(g))
        f, g = f + [0] * (L - len(f)), g + [0] * (L - len(g))
        g = [g[i] ^ gf.mul(c, f[i]) for i in range(L)][1:]
        delta += 1
        stash.append(c)
        swaps.append(swap)
        rec[t, :7] = [lf0, lg0, swap, c != 0, tlen(f), tlen(g), delta]
    vf, vg = [], [1]
    for j, t in enumerate(reversed(range(N))):
        c = stash[t]
        lvf0, lvg0 = tlen(vf), tlen(vg)
        new = [0] + vf
        new += [0] * (max(len(new), len(vg)) - len(new))
        for i in range(len(vg)):
            new[i] ^= gf.mul(c, vg[i])
        vf = new
        lvf1 = tlen(vf)
        if swaps[t]:
            vf, vg = vg, vf
        rec[j, 8:15] = [lvf0, lvg0, c != 0, lvf1, swaps[t], tlen(vf), tlen(vg)]
    sigma = list(reversed(vg[:tlen(vg)]))
    ok = len(sigma) == len(pos) + 1 and all(gf.poly_eval(sigma, gf.pw(-int(p))) == 0 for p in pos)
    exceptions = int(
        np.count_nonzero(
            ((rec[:, 6] <= 0) & (rec[:, 3] != 0)) != rec[:, 2].astype(bool)
        )
    )
    return len(pos), ok, rec, exceptions


def bounds(ks, recs, kmin=KMIN):
    if isinstance(kmin, bool) or not isinstance(kmin, int) or not 0 <= kmin <= 35:
        raise ValueError("kmin must be an integer in [0, 35]")
    selected = ks >= kmin
    if not selected.any():
        raise ValueError(f"no simulated shots have error weight >= kmin={kmin}")
    r = recs[selected]
    lf0, lg0, sw, cnz, lf1, lg1, dl = (r[:, :, i] for i in range(7))
    fs, gs = np.where(sw, lg0, lf0), np.where(sw, lf0, lg0)          # after the conditional swap
    comb = np.where(cnz, np.maximum(fs, gs), gs)
    b = dict(
        AF=np.maximum.reduce([lf0, fs, lf1]).max(0),                  # registers holding f
        AG=np.maximum.reduce([lg0, gs, comb]).max(0),                 # registers holding g
        W=np.where(sw, np.maximum(lf0, lg0), 0).max(0),               # positions a swap touches
        R=np.where(cnz, fs, 0).max(0),                                # positions g += c f touches
    )
    vf0, vg0, c2, vf1, sw2, vfa, vga = (r[:, :, 8 + i] for i in range(7))
    b.update(
        VF=np.maximum.reduce([vf0 + 1, vf1, vfa]).max(0),
        VG=np.maximum.reduce([vg0, vga]).max(0),
        M2=np.where(c2, vg0, 0).max(0),                               # positions v_f += c v_g touches
        W2=np.where(sw2, np.maximum(vf1, vg0), 0).max(0),
    )
    out = {k: [int(x) for x in v] for k, v in b.items()}
    out['LVF'] = [max(a, c, d) for a, c, d in zip(out['VF'], out['W2'], out['M2'])]
    out['LVG'] = [max(a, c, d) for a, c, d in zip(out['VG'], out['W2'], out['M2'])]
    out['delta_range'] = [int(dl.min()), int(dl.max())]
    return out


def collect_samples(
    n_random: int,
    n_per_weight: int,
    *,
    min_fixed_weight: int = 14,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Collect one reusable sample set for multiple candidate weight floors."""
    for name, value in (("n_random", n_random), ("n_per_weight", n_per_weight)):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be a positive integer")
    if (
        isinstance(min_fixed_weight, bool)
        or not isinstance(min_fixed_weight, int)
        or not 0 <= min_fixed_weight <= 35
    ):
        raise ValueError("min_fixed_weight must be in [0, 35]")

    tasks = [(1000 + index, None) for index in range(n_random)]
    tasks += [
        (
            1_000_000
            + (weight - min_fixed_weight) * n_per_weight
            + index,
            weight,
        )
        for weight in range(min_fixed_weight, 36)
        for index in range(n_per_weight)
    ]
    with mp.Pool() as pool:
        results = pool.map(simulate, tasks, chunksize=20)
    ks = np.asarray([item[0] for item in results], dtype=np.int64)
    sigma_ok = np.asarray([item[1] for item in results], dtype=bool)
    records = np.stack([item[2] for item in results])
    exceptions = np.asarray([item[3] for item in results], dtype=np.int64)
    return ks, sigma_ok, records, exceptions


def main(n_random: int, n_per_weight: int, kmin: int) -> Path:
    ks, sigma_ok, records, exceptions = collect_samples(
        n_random,
        n_per_weight,
        min_fixed_weight=max(0, kmin - 2),
    )
    profile = bounds(ks, records, kmin)
    profile["k_min"] = kmin
    profile["num_random_shots"] = n_random
    profile["num_fixed_weight_shots"] = n_per_weight * (36 - max(0, kmin - 2))
    profile["sigma_model_failures_random"] = int((~sigma_ok[:n_random]).sum())
    profile["double_exceptions_random"] = int((exceptions[:n_random] >= 2).sum())
    output = Path(
        os.environ.get(
            "Q_OPTIMUS_DQI_V4_BOUNDS_OUTPUT",
            str(DEFAULT_OUTPUT_DIR / f"bounds_k{kmin}.json"),
        )
    ).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(
            f"refusing to overwrite existing generated bounds: {output}"
        )
    output.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    print(f"{len(ks)} shots, sigma correct in {sigma_ok.sum()}")
    double_count = int((exceptions[:n_random] >= 2).sum())
    print(f"double-exception random shots: {double_count}/{n_random}")
    print("wrote", output)
    return output


if __name__ == "__main__":
    main(
        int(sys.argv[1]) if len(sys.argv) > 1 else 6000,
        int(sys.argv[2]) if len(sys.argv) > 2 else 150,
        int(sys.argv[3]) if len(sys.argv) > 3 else KMIN,
    )
