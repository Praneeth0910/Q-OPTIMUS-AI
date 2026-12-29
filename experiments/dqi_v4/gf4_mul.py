"""GF(2^12) multiplication with 42 ANDs, seeing GF(2^12) as GF(4^6).

a, b are degree-5 polynomials over GF(4) in a generator y of GF(2^12) over GF(4). Their product
(degree 10) is recovered by CRT from its residues modulo t, t+1, t+w, t+w^2, the leading
coefficient ("infinity") and three irreducible quadratics: 5 + 3*3 = 14 GF(4) products, each
3 ANDs (Karatsuba over GF(4) = GF(2)[w]/(w^2+w+1)), so 42 ANDs instead of the tower's 54.
All linear maps (evaluations, residues, CRT, reduction modulo the minimal polynomial of y)
are folded into the AND terms' linear forms and output vectors.

Terms are in tower coordinates, like tower.terms_mul4096(), and use the same format.
"""
from __future__ import annotations

import functools
import random

from . import tower

N = 12


def g4mul(a, b):
    """GF(4) product; bit 0 = coefficient of 1, bit 1 = coefficient of w, w^2 = w + 1."""
    a0, a1, b0, b1 = a & 1, a >> 1, b & 1, b >> 1
    hi = a1 & b1
    c0 = (a0 & b0) ^ hi
    c1 = (a0 & b1) ^ (a1 & b0) ^ hi
    return c0 | (c1 << 1)


def _setup():
    order = (1 << N) - 1
    g = next(c for c in range(2, 1 << N)
             if all(tower.pow4096(c, order // p) != 1 for p in (3, 5, 7, 13)))
    w = tower.pow4096(g, order // 3)
    assert tower.mul4096(w, w) == w ^ 1
    y = g
    ypow = [1]
    for _ in range(6):
        ypow.append(tower.mul4096(ypow[-1], y))
    # GF(2) basis: column 2i + e is w^e y^i.
    B = []
    for i in range(6):
        B += [ypow[i], tower.mul4096(w, ypow[i])]
    Binv = tower.mat_inverse(B, N)

    def coords(z):
        v = tower.mat_apply(Binv, z)
        return [(v >> (2 * i)) & 3 for i in range(6)]

    def from_coords(c):
        z = 0
        for i, ci in enumerate(c):
            if ci & 1:
                z ^= B[2 * i]
            if ci & 2:
                z ^= B[2 * i + 1]
        return z

    return w, coords, from_coords


def _irreducible_quadratics():
    out = []
    for a in range(4):
        for b in range(1, 4):
            if all((g4mul(r, r) ^ g4mul(a, r) ^ b) != 0 for r in range(4)):
                out.append((a, b))       # t^2 + a t + b
    return out


def _poly_mod_quadratic(c, q):
    """Residue of sum c_i t^i modulo t^2 + q0 t + q1, as (u0, u1)."""
    a, b = q
    r = list(c)
    for d in range(len(r) - 1, 1, -1):
        lead = r[d]
        if lead:
            r[d] = 0
            r[d - 1] ^= g4mul(lead, a)
            r[d - 2] ^= g4mul(lead, b)
    return r[0], r[1]


def _eval(c, x):
    acc, p = 0, 1
    for ci in c:
        acc ^= g4mul(ci, p)
        p = g4mul(p, x)
    return acc


@functools.lru_cache(maxsize=None)
def terms_mul4096_gf4():
    w, coords, _ = _setup()
    W = 2  # GF(4) code of w
    quads = _irreducible_quadratics()[:3]
    # GF(4)-valued GF(2)-linear functionals of a register value, as functions.
    functionals = []                               # pairs (phi_x, phi_y) multiplied in GF(4)
    for r in (0, 1, W, g4mul(W, W)):
        f = lambda z, r=r: _eval(coords(z), r)
        functionals.append((f, f))
    lead = lambda z: coords(z)[5]
    functionals.append((lead, lead))
    for q in quads:
        u0 = lambda z, q=q: _poly_mod_quadratic(coords(z), q)[0]
        u1 = lambda z, q=q: _poly_mod_quadratic(coords(z), q)[1]
        us = lambda z, q=q: u0(z, q) ^ u1(z, q)
        functionals += [(u0, u0), (u1, u1), (us, us)]
    assert len(functionals) == 14
    # Each GF(4) product -> 3 ANDs on GF(2) forms (Karatsuba over GF(4)).
    forms = []
    for fx, fy in functionals:
        def form(f, sel):
            m = 0
            for j in range(N):
                v = f(1 << j)
                bit = (v & 1) if sel == 0 else ((v >> 1) & 1) if sel == 1 else ((v ^ (v >> 1)) & 1)
                m |= bit << j
            return m
        for sel in (0, 1, 2):
            forms.append((form(fx, sel), form(fy, sel)))
    assert len(forms) == 42 and all(xf and yf for xf, yf in forms)
    # Output map: solve product bit k = sum_t n_t AND_t over GF(2) from samples.
    rng = random.Random(11)
    rows, rhs = [], []
    par = lambda m, v: bin(m & v).count('1') & 1
    for _ in range(400):
        a, b = rng.randrange(1 << N), rng.randrange(1 << N)
        rows.append(sum((par(xf, a) & par(yf, b)) << t for t, (xf, yf) in enumerate(forms)))
        rhs.append(tower.mul4096(a, b))
    outvecs = [0] * 42
    for k in range(N):
        sol = _solve(rows, [(r >> k) & 1 for r in rhs], 42)
        for t in range(42):
            if (sol >> t) & 1:
                outvecs[t] |= 1 << k
    terms = tuple((xf, yf, ov) for (xf, yf), ov in zip(forms, outvecs))
    tower._check_terms(terms, N, N, tower.mul4096, samples=4000)
    return terms


def _solve(rows, rhs, n):
    """One solution x of rows . x = rhs over GF(2) (rows as n-bit ints); asserts consistency."""
    pivots = []                                    # (pivot bit, row, rhs)
    for r, v in zip(rows, rhs):
        for p, pr, pv in pivots:
            if (r >> p) & 1:
                r ^= pr
                v ^= pv
        if r:
            p = r.bit_length() - 1
            pivots.append((p, r, v))
        else:
            assert v == 0, 'inconsistent: product not in the span of the AND terms'
    x = 0
    for p, r, v in reversed(pivots):
        # Back-substitute: bits above p are already fixed in x.
        val = v ^ (bin(r & x & ~(1 << p)).count('1') & 1)
        if val:
            x |= 1 << p
    return x


if __name__ == '__main__':
    t = terms_mul4096_gf4()
    print(len(t), 'terms; exhaustive check on 4000 random pairs passed')
