from __future__ import annotations

import numpy as np
import pytest

from experiments.dqi_v4.model.bounds import bounds


def _records(num_shots):
    values = np.zeros((num_shots, 70, 16), dtype=np.int64)
    values[:, :, 0] = 1
    values[:, :, 1] = 2
    values[:, :, 2] = 1
    values[:, :, 3] = 1
    values[:, :, 4] = 3
    values[:, :, 5] = 2
    values[:, :, 6] = 1
    values[:, :, 8] = 1
    values[:, :, 9] = 2
    values[:, :, 10] = 1
    values[:, :, 11] = 3
    values[:, :, 12] = 1
    values[:, :, 13] = 3
    values[:, :, 14] = 2
    return values


def test_bounds_returns_all_70_step_register_profiles_and_delta_range():
    ks = np.asarray([17, 18, 19, 20], dtype=np.int64)
    profile = bounds(ks, _records(4), kmin=18)

    for key in ("AF", "AG", "W", "R", "VF", "VG", "M2", "W2", "LVF", "LVG"):
        assert len(profile[key]) == 70
        assert all(isinstance(value, int) for value in profile[key])
    assert profile["delta_range"] == [1, 1]


def test_bounds_floor_filters_low_weight_samples_before_taking_maxima():
    ks = np.asarray([10, 20], dtype=np.int64)
    records = _records(2)
    records[0, :, 0] = 100
    records[1, :, 0] = 7
    profile = bounds(ks, records, kmin=20)
    assert max(profile["AF"]) == 7


def test_bounds_rejects_empty_eligible_sample_set():
    with pytest.raises(ValueError, match="no simulated shots"):
        bounds(np.asarray([1, 2]), _records(2), kmin=20)
