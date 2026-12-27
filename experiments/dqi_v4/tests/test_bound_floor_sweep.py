from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from scripts import run_dqi_v4_bound_floor_sweep as sweep


class FakeBoundsModel:
    @staticmethod
    def collect_samples(n_random, n_per_weight, *, min_fixed_weight):
        assert n_random == 4
        assert n_per_weight == 2
        assert min_fixed_weight in (14, 16)
        ks = np.asarray([14, 16, 17, 18, 19, 20, 20, 25], dtype=np.int64)
        sigma_ok = np.asarray([True, True, True, True, True, True, False, True])
        records = np.zeros((len(ks), 70, 16), dtype=np.int64)
        exception_counts = np.asarray([0, 0, 1, 2, 0, 0, 0, 0], dtype=np.int64)
        return ks, sigma_ok, records, exception_counts

    @staticmethod
    def bounds(ks, records, kmin):
        assert np.count_nonzero(ks >= kmin) > 0
        return {
            name: [maximum] * 70
            for name, maximum in (
                ("AF", 70),
                ("AG", 70),
                ("W", 35),
                ("R", 35),
                ("VF", 36),
                ("VG", 35),
                ("M2", 35),
                ("W2", 35),
                ("LVF", 36),
                ("LVG", 35),
            )
        } | {"delta_range": [-35, 35]}


def _uniform_weights():
    return np.full(36, 1.0 / 36.0, dtype=np.float64)


def test_bound_sweep_writes_reproducible_profiles_and_probability_metrics(tmp_path):
    result = sweep.run_bound_floor_sweep(
        kmin_values=(16, 18),
        n_random=4,
        n_per_weight=2,
        output_root=tmp_path,
        model_module=FakeBoundsModel,
        weight_probabilities=_uniform_weights(),
    )

    assert result["kmin_values"] == [16, 18]
    assert result["official_verification_performed"] is False
    assert len(result["profiles"]) == 2
    low, high = result["profiles"]
    assert low["excluded_low_weight_probability"] == pytest.approx(16 / 36)
    assert high["excluded_low_weight_probability"] == pytest.approx(18 / 36)
    assert low["observed_random_exception_ge_2_rate"] == pytest.approx(1 / 4)
    assert low["observed_random_sigma_model_failure_rate"] == pytest.approx(0)
    assert low["profile_sha256"]
    assert Path(low["profile_path"]).is_file()
    assert Path(high["profile_path"]).is_file()
    assert Path(result["report_path"]).is_file()


def test_bound_sweep_can_measure_circuit_resources_per_profile(tmp_path, monkeypatch):
    builds = []

    def fake_decoder_builder(profile_path):
        profile = Path(profile_path)
        builds.append(profile)
        return {
            "num_qubits": 1800 + int(profile.stem.removeprefix("bounds_k")),
            "num_toffoli_like": 900_000,
            "reaction_depth": 200_000,
            "num_ops": 300_000,
        }

    result = sweep.run_bound_floor_sweep(
        kmin_values=(18,),
        n_random=4,
        n_per_weight=2,
        output_root=tmp_path,
        build_circuits=True,
        model_module=FakeBoundsModel,
        decoder_builder=fake_decoder_builder,
        weight_probabilities=_uniform_weights(),
    )

    assert len(builds) == 1
    assert result["profiles"][0]["circuit_build_status"] == "BUILT"
    assert result["profiles"][0]["circuit_resources"]["num_qubits"] == 1818
    assert __import__("os").environ["Q_OPTIMUS_DQI_V4_BOUNDS_PATH"] == str(
        builds[0].resolve()
    )


def test_bound_sweep_rejects_invalid_floor_and_sample_counts(tmp_path):
    with pytest.raises(ValueError, match="kmin_values must be non-empty"):
        sweep.run_bound_floor_sweep(
            kmin_values=(),
            n_random=4,
            n_per_weight=2,
            output_root=tmp_path,
            model_module=FakeBoundsModel,
            weight_probabilities=_uniform_weights(),
        )
    with pytest.raises(ValueError, match="positive integer"):
        sweep.run_bound_floor_sweep(
            kmin_values=(18,),
            n_random=0,
            n_per_weight=2,
            output_root=tmp_path,
            model_module=FakeBoundsModel,
            weight_probabilities=_uniform_weights(),
        )


def test_bound_sweep_rejects_non_normalized_probability_vectors(tmp_path):
    with pytest.raises(ValueError, match="sum to one"):
        sweep.run_bound_floor_sweep(
            kmin_values=(18,),
            n_random=4,
            n_per_weight=2,
            output_root=tmp_path,
            model_module=FakeBoundsModel,
            weight_probabilities=np.zeros(36),
        )
