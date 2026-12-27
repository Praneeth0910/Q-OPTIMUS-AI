"""Classical model of the two-phase key-equation solver used by `decoder.py`.

Run it to check the algorithm on random shots before touching a quantum circuit:

    COMP_DIR=... python dqi/model/two_phase.py 400

For every shot it checks that sigma has its roots exactly at the error positions, that every quotient
popped in phase 2 is recoverable, and that the Forney formula used by the circuit gives every error value.
"""
import sys

import numpy as np

from .. import _paths  # noqa: E402,F401
from . import gf  # noqa: E402

N = 70  # syndromes


def tlen(p):
    """Length without trailing zero coefficients."""
    n = len(p)
    while n and p[n - 1] == 0:
        n -= 1
    return n


def phase1(S, n=N):
    """Divsteps on the reversed remainders. Returns f, g, the stashed quotients and the swap bits."""
    f = [1] + [0] * n                              # reversed x^n
    g = [S[n - 1 - i] for i in range(n)] + [0]     # reversed S(x)
    delta = 1
    stash, swaps, rec = [], [], []
    for t in range(n):
        swap = delta > 0 and g[0] != 0
        if swap:
            f, g = g, f
            delta = -delta
        c = gf.div(g[0], f[0])
        L = max(len(f), len(g))
        f, g = f + [0] * (L - len(f)), g + [0] * (L - len(g))
        comb = [g[i] ^ gf.mul(c, f[i]) for i in range(L)]
        assert comb[0] == 0
        g = comb[1:]                               # exact division by x
        delta += 1
        stash.append(c)
        swaps.append(swap)
        rec.append(dict(t=t, lf=tlen(f), lg=tlen(g), delta=delta, swap=swap, c=c))
    return f, g, stash, swaps, rec


def phase2(stash, swaps):
    """Replays v <- v T_t P_t from t = n-1 down to 0, popping c_t from v_f's constant term."""
    vf, vg = [0], [1]
    rec = []
    for t in reversed(range(len(stash))):
        c = stash[t]
        L = max(len(vf) + 1, len(vg))
        new = [0] + vf
        new += [0] * (L - len(new))
        for i in range(len(vg)):
            new[i] ^= gf.mul(c, vg[i])
        vf = new
        recoverable = c == 0 or vg[0] != 0         # c = vf[0] / vg[0]
        rec.append(dict(t=t, c=c, recoverable=recoverable, lvf=tlen(vf), lvg=tlen(vg)))
        if swaps[t]:
            vf, vg = vg, vf
    return vf, vg, rec                             # (omega_rev, sigma_rev)


def forney_value(vf, vg, j):
    """Error value at position j (X = alpha^j) as the circuit computes it; 0 if sigma_rev(X) != 0."""
    s = odd = w = 0
    for i, cf in enumerate(vg):
        term = gf.mul(cf, gf.pw(i * j))
        s ^= term
        if i % 2:
            odd ^= term
    for i, cf in enumerate(vf):
        w ^= gf.mul(cf, gf.pw((i - 70) * j))
    return gf.mul(w, gf.inv(odd)) if s == 0 else 0


def main(num_shots):
    from evaluation.dqi_sampling import optimal_dqi_weight_probabilities
    probs = optimal_dqi_weight_probabilities()
    rng = np.random.default_rng(0)
    bad_sigma = bad_pop = bad_value = checked = 0
    for _ in range(num_shots):
        S, sig, pos, vals = gf.sample(rng, probs=probs)
        _, _, stash, swaps, _ = phase1(S)
        vf, vg, rec = phase2(stash, swaps)
        bad_pop += sum(not r['recoverable'] for r in rec)
        sigma = list(reversed(vg[:tlen(vg)]))
        bad_sigma += not (len(sigma) == len(pos) + 1
                          and all(gf.poly_eval(sigma, gf.pw(-int(p))) == 0 for p in pos))
        errors = dict(zip(map(int, pos), map(int, vals)))
        for j in list(errors) + [int(x) for x in rng.integers(0, 4095, 20)]:
            checked += 1
            bad_value += forney_value(vf, vg, j) != errors.get(j, 0)
    print(f'{num_shots} shots: wrong sigma {bad_sigma}, unrecoverable pops {bad_pop}, '
          f'wrong error values {bad_value} of {checked} positions checked')


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 200)


EXCEPTION_SLOT_BITS = 7
MAX_EXCEPTION_SLOTS = 2
EXCEPTION_COUNT_BITS = 7
STORED_EXCEPTION_COUNT_BITS = 2
MAX_EXCEPTION_OVERFLOW = N - MAX_EXCEPTION_SLOTS


def _validate_exception_state(
    slots: tuple[int, int],
    overflow_count: int,
    stored_count: int,
) -> tuple[tuple[int, int], int, int]:
    if not isinstance(slots, tuple) or len(slots) != MAX_EXCEPTION_SLOTS:
        raise ValueError("slots must contain exactly two entries")
    if any(
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value < (1 << EXCEPTION_SLOT_BITS)
        for value in slots
    ):
        raise ValueError("slot values must be seven-bit integers")
    occupied = [value for value in slots if value]
    if len(occupied) != len(set(occupied)):
        raise ValueError("stored exception indices must be unique")
    if (
        isinstance(overflow_count, bool)
        or not isinstance(overflow_count, int)
        or not 0 <= overflow_count <= MAX_EXCEPTION_OVERFLOW
    ):
        raise ValueError("overflow_count must be in [0, 68]")
    if (
        isinstance(stored_count, bool)
        or not isinstance(stored_count, int)
        or not 0 <= stored_count <= MAX_EXCEPTION_SLOTS
    ):
        raise ValueError("stored_count must be in [0, 2]")
    if len(occupied) != stored_count:
        raise ValueError("stored_count does not match occupied exception slots")
    return slots, overflow_count, stored_count


def _validate_exception_step(step_index: int) -> int:
    if isinstance(step_index, bool) or not isinstance(step_index, int):
        raise TypeError("step_index must be an integer")
    if not 0 <= step_index < N:
        raise ValueError(f"step_index must be in [0, {N - 1}]")
    return step_index


def record_exception_event(
    slots: tuple[int, int],
    overflow_count: int,
    stored_count: int,
    step_index: int,
) -> tuple[tuple[int, int], int, int]:
    """Store the first two indices; count all later events as overflow."""
    slots, overflow_count, stored_count = _validate_exception_state(
        slots, overflow_count, stored_count
    )
    step_index = _validate_exception_step(step_index)
    encoded = step_index + 1
    if encoded in slots:
        raise ValueError(f"exception step {step_index} is already stored")

    if stored_count < MAX_EXCEPTION_SLOTS:
        if slots[stored_count] != 0:
            raise ValueError("the next exception slot is unexpectedly occupied")
        updated = list(slots)
        updated[stored_count] = encoded
        slots = tuple(updated)
        stored_count += 1
    else:
        if overflow_count >= MAX_EXCEPTION_OVERFLOW:
            raise OverflowError("exception overflow counter capacity exceeded")
        overflow_count += 1
    return slots, overflow_count, stored_count



def record_stored_exception_event(
    slots: tuple[int, int],
    overflow_count: int,
    stored_count: int,
    step_index: int,
) -> tuple[tuple[int, int], int, int]:
    """Record only one of the two indexed events; leave overflow unchanged."""
    slots, overflow_count, stored_count = _validate_exception_state(
        slots, overflow_count, stored_count
    )
    step_index = _validate_exception_step(step_index)
    if stored_count >= MAX_EXCEPTION_SLOTS:
        raise OverflowError("both indexed exception slots are already occupied")
    encoded = step_index + 1
    if encoded in slots:
        raise ValueError(f"exception step {step_index} is already stored")
    if slots[stored_count] != 0:
        raise ValueError("the next indexed exception slot is not empty")
    updated = list(slots)
    updated[stored_count] = encoded
    return tuple(updated), overflow_count, stored_count + 1


def clear_stored_exception_event(
    slots: tuple[int, int],
    overflow_count: int,
    stored_count: int,
    step_index: int,
) -> tuple[tuple[int, int], int, int]:
    """Clear one indexed event during phase 2; overflow is untouched."""
    slots, overflow_count, stored_count = _validate_exception_state(
        slots, overflow_count, stored_count
    )
    step_index = _validate_exception_step(step_index)
    if stored_count == 0:
        raise ValueError("no indexed exception remains to clear")
    slot_index = stored_count - 1
    if slots[slot_index] != step_index + 1:
        raise ValueError("indexed exception slots must be cleared in reverse order")
    updated = list(slots)
    updated[slot_index] = 0
    return tuple(updated), overflow_count, stored_count - 1


def clear_exception_event(
    slots: tuple[int, int],
    overflow_count: int,
    stored_count: int,
    step_index: int,
) -> tuple[tuple[int, int], int, int]:
    """Reverse events in descending order: overflow first, stored slots last."""
    slots, overflow_count, stored_count = _validate_exception_state(
        slots, overflow_count, stored_count
    )
    step_index = _validate_exception_step(step_index)

    if overflow_count > 0:
        overflow_count -= 1
    else:
        if stored_count == 0:
            raise ValueError("no exception event remains to clear")
        slot_index = stored_count - 1
        if slots[slot_index] != step_index + 1:
            raise ValueError("stored exception slots must be cleared in reverse order")
        updated = list(slots)
        updated[slot_index] = 0
        slots = tuple(updated)
        stored_count -= 1
    return slots, overflow_count, stored_count
