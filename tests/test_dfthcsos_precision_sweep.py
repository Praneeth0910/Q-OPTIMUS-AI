from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import run_dfthcsos_precision_sweep as sweep


class FakeCircuit:
    def __init__(self, qubits=96, toffolis=23):
        self.num_qubits = qubits
        self._toffolis = toffolis

    def operation_statistics(self):
        return SimpleNamespace(num_toffoli_like=self._toffolis)

    def __len__(self):
        return 10


class FakeAngleBuilder:
    def build_angle_k_family(self, words, brot, batch_size):
        return tuple(
            FakeCircuit(qubits=20 + batch_size * brot, toffolis=brot + index)
            for index in range(2)
        )

    def write_kmx_family(self, circuits, directory, *, format, overwrite):
        suffix = "." + format
        paths = []
        for index, _ in enumerate(circuits):
            path = Path(directory) / f"angle_k_{index}{suffix}"
            path.write_text(f"fake circuit {index}", encoding="utf-8")
            paths.append(path)
        return paths


class FakeVerifier:
    QUBIT_CAP = 128

    def __init__(self):
        self.verify_calls = []

    def evaluate_words(self, inputs, words, tree_edges, brot):
        return {
            "error_1": 0.005,
            "error_2": 0.006,
            "Lambda": 55.0,
            "E_gap": 4.0,
            "lambda_eff": 50.0 + brot / 100,
        }

    def passes_accuracy(self, metrics):
        return metrics["error_1"] <= 0.020 and metrics["error_2"] <= 0.020

    def heuristic_costs(self, num_orbitals, rank, bases, ensemble, brot):
        return {
            "toffoli": rank * bases * ensemble + brot,
            "qubits": rank + bases + ensemble + brot,
        }

    def verify(self, directory, *, shots_per_address, salt):
        self.verify_calls.append((Path(directory), shots_per_address, salt))
        return {
            "status": "PASS",
            "score": 123456.0,
            "lambda_eff": 50.0,
            "toffoli_count": 6789,
            "num_qubits": 511,
            "verified_shots": 78 * shots_per_address,
            "submission_sha256": "a" * 64,
            "resources": {"toffoli": 6789, "qubits": 511},
            "metrics": {"error_1": 0.005, "error_2": 0.006},
        }


def _fake_inputs():
    return SimpleNamespace(
        w=np.zeros((2, 3, 4), dtype=np.float64),
        num_orbitals=76,
        num_vectors=82,
    )


def _fake_factorization_data():
    params = {
        "U": np.zeros((2, 3, 76), dtype=np.float64),
        "W": np.zeros((2, 3, 4), dtype=np.float64),
        "H2_I": np.zeros((2, 4), dtype=np.float64),
        "H1_I": np.asarray(0.0),
        "Hsym_lower": np.zeros((76 * 77 // 2,), dtype=np.float32),
        "tree_edges": np.zeros((75, 2), dtype=np.int64),
    }
    words = np.zeros((82, 75), dtype=np.int64)
    return params, words, params["tree_edges"], _fake_inputs()


def test_load_factorization_checks_official_npz_contract(tmp_path, monkeypatch):
    params, words, edges, inputs = _fake_factorization_data()
    path = tmp_path / "factorization.npz"
    np.savez(path, **params, angle_words=words)
    monkeypatch.setattr(
        sweep,
        "validate_angle_word_shape",
        lambda values, *, expected_rows, expected_angles: values,
    )

    class Loader:
        def load_inputs(self, _):
            return inputs

    loaded_params, loaded_words, loaded_edges, loaded_inputs = (
        sweep._load_factorization(path, verifier=Loader())
    )
    assert set(loaded_params) == set(params)
    assert np.array_equal(loaded_words, words)
    assert np.array_equal(loaded_edges, edges)
    assert loaded_inputs.num_vectors == inputs.num_vectors


def test_load_factorization_rejects_missing_angle_words(tmp_path):
    params, _, _, _ = _fake_factorization_data()
    path = tmp_path / "factorization.npz"
    np.savez(path, **params)
    with pytest.raises(ValueError, match="angle_words"):
        sweep._load_factorization(path, verifier=object())


def test_model_screen_reports_accuracy_and_width_without_official_score():
    params, words, edges, inputs = _fake_factorization_data()
    verifier = FakeVerifier()
    angle_builder = FakeAngleBuilder()
    record, circuits, quantized = sweep._screen_design(
        sweep.AnglePrecisionDesign(8, 4),
        source_brot=12,
        source_words=words,
        tree_edges=edges,
        inputs=inputs,
        verifier=verifier,
        angle_builder=angle_builder,
    )

    assert record["passes_official_numerical_accuracy_gates"] is True
    assert record["angle_within_128_qubit_cap"] is True
    assert record["official_verifier_status"] == "NOT_RUN"
    assert record["lambda_eff_times_analytic_heuristic_proxy"] > 0
    assert "not the official chemistry score" in record["proxy_warning"]
    assert len(circuits) == 2
    assert np.all(quantized == 0)


def test_precision_sweep_does_not_run_official_verifier_without_authorization(
    tmp_path, monkeypatch
):
    params, words, edges, inputs = _fake_factorization_data()
    source = tmp_path / "source.npz"
    source.write_bytes(b"fixture")
    verifier = FakeVerifier()
    angle_builder = FakeAngleBuilder()
    monkeypatch.setattr(sweep, "_resolve_official_root", lambda _: tmp_path)
    monkeypatch.setattr(
        sweep,
        "_load_official_components",
        lambda _: (verifier, angle_builder),
    )
    monkeypatch.setattr(
        sweep,
        "_load_factorization",
        lambda *args, **kwargs: (params, words, edges, inputs),
    )

    report = sweep.run_precision_sweep(
        source,
        brot_values=(8, 9),
        batch_sizes=(4, 8),
        runtime_dir=tmp_path / "runtime",
        authorize_official_verification=False,
    )
    assert report["design_count"] == 4
    assert report["official_verification_count"] == 0
    assert verifier.verify_calls == []
    assert all(
        item["official_verifier_status"] == "NOT_RUN"
        for item in report["records"]
    )


def test_authorized_sweep_writes_artifact_and_runs_every_requested_salt(
    tmp_path, monkeypatch
):
    params, words, edges, inputs = _fake_factorization_data()
    source = tmp_path / "source.npz"
    source.write_bytes(b"fixture")
    verifier = FakeVerifier()
    angle_builder = FakeAngleBuilder()
    monkeypatch.setattr(sweep, "_resolve_official_root", lambda _: tmp_path)
    monkeypatch.setattr(
        sweep,
        "_load_official_components",
        lambda _: (verifier, angle_builder),
    )
    monkeypatch.setattr(
        sweep,
        "_load_factorization",
        lambda *args, **kwargs: (params, words, edges, inputs),
    )

    report = sweep.run_precision_sweep(
        source,
        brot_values=(8,),
        batch_sizes=(4,),
        authorize_official_verification=True,
        max_official_candidates=1,
        shots_per_address=3,
        salts=("salt-a", "salt-b"),
        runtime_dir=tmp_path / "runtime",
    )
    assert report["official_verification_count"] == 1
    assert len(verifier.verify_calls) == 2
    candidate_dir = tmp_path / "runtime" / "brot08-j04"
    assert (candidate_dir / "submission.npz").is_file()
    assert (candidate_dir / "angle_k_0.kmb").is_file()
    assert report["records"][0]["official_verifier_status"] == "PASS_ALL_SALTS"
    assert [item["salt"] for item in verifier.verify_calls] == [
        "salt-a",
        "salt-b",
    ]


def test_sweep_rejects_empty_salt_list_and_invalid_limits(tmp_path, monkeypatch):
    source = tmp_path / "source.npz"
    source.write_bytes(b"fixture")
    monkeypatch.setattr(sweep, "_resolve_official_root", lambda _: tmp_path)
    monkeypatch.setattr(
        sweep,
        "_load_official_components",
        lambda _: (FakeVerifier(), FakeAngleBuilder()),
    )
    monkeypatch.setattr(
        sweep,
        "_load_factorization",
        lambda *args, **kwargs: _fake_factorization_data(),
    )
    with pytest.raises(ValueError, match="at least one verifier salt"):
        sweep.run_precision_sweep(source, salts=())
    with pytest.raises(ValueError, match="max_official_candidates"):
        sweep.run_precision_sweep(source, max_official_candidates=0)
    with pytest.raises(ValueError, match="max_designs"):
        sweep.run_precision_sweep(source, brot_values=(7, 8), batch_sizes=(4, 8), max_designs=3)
    with pytest.raises(ValueError, match="source_brot"):
        sweep.run_precision_sweep(source, source_brot=0)
