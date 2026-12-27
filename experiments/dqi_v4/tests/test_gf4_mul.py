"""The 42-AND GF(2^12) multiplier of v4: exact as a bilinear map, and as a kickmix circuit."""
import numpy as np
import pytest

km = pytest.importorskip("kickmix")

from .. import gf4_mul, tower
from .test_tower import _run

GF = km.GF2Field(12)


def test_terms_exact_on_all_basis_pairs():
    # Both sides are GF(2)-bilinear, so agreeing on all 144 pairs of basis vectors proves equality everywhere.
    terms = gf4_mul.terms_mul4096_gf4()
    assert len(terms) == 42
    for i in range(12):
        for j in range(12):
            assert tower._eval_terms(terms, 1 << i, 1 << j) == tower.mul4096(1 << i, 1 << j)


def test_multiply_42_toffolis_in_kickmix_basis():
    T, Tinv = tower.basis_matrices()
    terms = tower.precompose(gf4_mul.terms_mul4096_gf4(), xmap=Tinv, ymap=Tinv, outmap=T)
    rng = np.random.default_rng(5)
    x, y, z = (rng.integers(0, 4096, 4096) for _ in range(3))

    def build(b, regs):
        s = b.alloc_qubits(1)[0]
        tower.emit_bilinear(b, *regs, terms, s)
        b.free(s)

    (xo, yo, zo), dirty, phase, tof = _run(build, [x, y, z], [12, 12, 12])
    expected = np.array([c ^ GF.mul(int(a), int(b)) for a, b, c in zip(x, y, z)])
    assert (zo == expected).all() and (xo == x).all() and (yo == y).all()
    assert not dirty.any() and not phase.any()
    assert tof == 42
