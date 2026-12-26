from __future__ import annotations

import numpy as np
import pytest

from evaluation.dqi_rs_model import (
    measurement_phase_parity,
    syndrome_sequence,
)
from evaluation.dqi_sampling import (
    DqiProblemSpec,
    optimal_dqi_weight_probabilities,
    sample_dqi_batch,
)


def test_official_weight_probabilities_are_normalized_and_bounded():
    probabilities = optimal_dqi_weight_probabilities()
    assert probabilities.shape == (36,)
    assert np.isfinite(probabilities).all()
    assert (probabilities >= 0).all()
    assert probabilities.sum() == pytest.approx(1.0)
    assert probabilities[-1] > 0


def test_sampler_reproduces_syndromes_and_phase_for_every_sampled_shot():
    spec = DqiProblemSpec(m=127, n=20, r=2016)
    rng = np.random.default_rng(0xD012)
    probabilities = optimal_dqi_weight_probabilities(spec)
    batch = sample_dqi_batch(
        24,
        rng,
        spec=spec,
        weight_probabilities=probabilities,
    )

    assert batch.syndromes.shape == (24, 20)
    assert batch.measurement_masks.shape == (24, 127)
    assert batch.expected_phase_parities.shape == (24,)
    for shot, errors in enumerate(batch.errors):
        assert tuple(batch.syndromes[shot]) == syndrome_sequence(
            errors, syndrome_count=spec.n, first_power=1
        )
        assert batch.expected_phase_parities[shot] == bool(
            measurement_phase_parity(
                errors,
                batch.measurement_masks[shot].tolist(),
                expected_positions=spec.m,
            )
        )


def test_sampler_is_deterministic_for_a_fixed_seed():
    spec = DqiProblemSpec(m=127, n=20, r=2016)
    left = sample_dqi_batch(12, np.random.default_rng(123), spec=spec)
    right = sample_dqi_batch(12, np.random.default_rng(123), spec=spec)
    assert np.array_equal(left.syndromes, right.syndromes)
    assert np.array_equal(left.measurement_masks, right.measurement_masks)
    assert np.array_equal(left.expected_phase_parities, right.expected_phase_parities)
    assert left.errors == right.errors


def test_sampler_rejects_invalid_spec_rng_and_probabilities():
    with pytest.raises(ValueError, match="degree=12"):
        DqiProblemSpec(degree=8)
    with pytest.raises(ValueError, match="shape"):
        sample_dqi_batch(
            3, np.random.default_rng(1), weight_probabilities=np.asarray([1.0])
        )
    with pytest.raises(ValueError, match="sum to one"):
        sample_dqi_batch(
            3,
            np.random.default_rng(1),
            weight_probabilities=np.zeros(36),
        )
    with pytest.raises(TypeError, match="Generator"):
        sample_dqi_batch(1, object())


def test_zero_weight_only_fixture_has_zero_syndromes_and_phase():
    probabilities = np.zeros(36)
    probabilities[0] = 1.0
    batch = sample_dqi_batch(
        4,
        np.random.default_rng(8),
        weight_probabilities=probabilities,
    )
    assert not batch.syndromes.any()
    assert not batch.expected_phase_parities.any()
    assert batch.errors == ((), (), (), ())
