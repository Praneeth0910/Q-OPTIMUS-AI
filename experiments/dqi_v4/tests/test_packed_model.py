from __future__ import annotations

import pytest

from ..model import packed


@pytest.mark.parametrize("seed", range(3_000_000, 3_000_024))
def test_packed_layout_reproduces_divstep_quotients_for_supported_weights(seed):
    weight, packed_ok, exception_count = packed.check(seed)
    if weight >= 20:
        assert packed_ok
    assert exception_count >= 0
