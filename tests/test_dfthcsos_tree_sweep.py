from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import run_dfthcsos_tree_sweep as sweep


class FakeCircuit:
    def __init__(self, qubits=96, toffolis=23):
        self.num_qubits = qubits
        self._toffolis = toffolis

    def operation_statistics(self):
        return SimpleNamespace(num_toffoli_like=self._toffolis)


class FakeAngleBuilder:
    def build_angle_k_family(self, words, brot, batch_size):
        return (FakeCircuit(qubits=12 + brot + batch_size, toffolis=brot),)

    def write_kmx_family(self, circuits, directory, *, format, overwrite):
        path = Path(directory) / f"angle_k_0.{format}"
        path.write_text("fixture", encoding="utf-8")
        return [path]


class FakeVerifier:
    ORBITALS = 4
    QUBIT_CAP = 128

    def __init__(self):
        self.verify_calls = []

    def load_inputs(self, _path):
        return SimpleNamespace(
            w=np.zeros((1, 1, 2), dtype=np.float64),
            num_orbitals=4,
        )

    def evaluate_words(self, inputs, words, edges, brot):
        return {
            "error_1": 0.001,
            "error_2": 0.002,
            "Lambda": 60.0,
            "E_gap": 4.0,
            "lambda_eff": 55.0,
        }

    def passes_accuracy(self, metrics):
        return True

    def heuristic_costs(self, *args):
        return {"toffoli": 100, "qubits": 40}

    def verify(self, path, *, shots_per_address, salt):
        self.verify_calls.append((Path(path), shots_per_address, salt))
        return {
            "status": "PASS",
            "score": 1_234_567.0,
            "lambda_eff": 55.0,
            "toffoli_count": 12345.0,
            "num_qubits": 222,
            "verified_shots": 4 * shots_per_address,
            "submission_sha256": "b" * 64,
            "resources": {"toffoli": 12345, "qubits": 222},
            "metrics": {"error_1": 0.001, "error_2": 0.002},
        }


class FakeMath:
    @staticmethod
    def reconstruct_u_vectors(theta_over_pi, edges):
        from evaluation.dfthcsos_trees import reconstruct_vectors_from_words

        words = np.rint(
            np.asarray(theta_over_pi) * (1 << 7)
        ).astype(np.int64) % (1 << 8)
        return reconstruct_vectors_from_words(words, edges, brot=8)


def _source_bundle(tmp_path):
    tree = np.asarray([[0, 1], [1, 2], [2, 3]], dtype=np.int64)
    vectors = np.asarray(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
            [0.5, 0.5, 0.5, 0.5],
        ],
        dtype=np.float64,
    )
    from evaluation.dfthcsos_trees import encode_vectors_on_tree

    words = encode_vectors_on_tree(vectors, tree, brot=8)
    params = {
        "U": np.zeros((1, 1, 4), dtype=np.float64),
        "W": np.zeros((1, 1, 2), dtype=np.float64),
        "H2_I": np.zeros((1, 2), dtype=np.float64),
        "H1_I": np.asarray(0.0),
        "Hsym_lower": np.zeros((10,), dtype=np.float32),
        "tree_edges": tree,
    }
    path = tmp_path / "source.npz"
    np.savez(path, **params, angle_words=words)
    return path, params, words, tree, vectors


def test_load_source_bundle_decodes_all_word_rows(tmp_path):
    path, params, words, tree, vectors = _source_bundle(tmp_path)
    loaded, loaded_words, loaded_tree, loaded_vectors, inputs = (
        sweep._load_source_bundle(
            path,
            source_brot=8,
            verifier=FakeVerifier(),
            math_module=FakeMath(),
        )
    )
    assert set(loaded) == set(params)
    assert np.array_equal(loaded_words, words)
    assert np.array_equal(loaded_tree, tree)
    assert np.allclose(loaded_vectors, vectors, atol=1e-12)
    assert inputs.num_orbitals == 4


def test_tree_sweep_checks_accuracy_and_builds_different_representations(tmp_path, monkeypatch):
    path, params, words, tree, _ = _source_bundle(tmp_path)
    verifier = FakeVerifier()
    builder = FakeAngleBuilder()
    monkeypatch.setattr(sweep, "_resolve_official_root", lambda _: tmp_path)
    monkeypatch.setattr(
        sweep,
        "_load_official_components",
        lambda _: (verifier, builder, FakeMath()),
    )
    report = sweep.run_tree_sweep(
        path,
        source_brot=8,
        brot_values=(8,),
        batch_sizes=(4,),
        tree_names=("star", "balanced"),
        authorize_official_verification=False,
    )
    assert report["design_count"] >= 2
    assert report["official_verification_count"] == 0
    assert len(report["records"]) == report["design_count"]
    assert all(
        row["official_verifier_status"] == "NOT_RUN"
        for row in report["records"]
    )


def test_authorized_tree_sweep_writes_candidate_and_verifies_each_salt(
    tmp_path, monkeypatch
):
    path, params, words, tree, _ = _source_bundle(tmp_path)
    verifier = FakeVerifier()
    builder = FakeAngleBuilder()
    monkeypatch.setattr(sweep, "_resolve_official_root", lambda _: tmp_path)
    monkeypatch.setattr(
        sweep,
        "_load_official_components",
        lambda _: (verifier, builder, FakeMath()),
    )
    report = sweep.run_tree_sweep(
        path,
        source_brot=8,
        brot_values=(8,),
        batch_sizes=(4,),
        tree_names=("star",),
        authorize_official_verification=True,
        max_official_candidates=1,
        shots_per_address=3,
        salts=("a", "b"),
        runtime_dir=tmp_path / "runtime",
    )
    assert report["official_verification_count"] == 1
    assert len(verifier.verify_calls) == 2
    assert report["verification_records"][0]["status"] == "PASS_ALL_SALTS"
    assert (verifier.verify_calls[0][0] / "submission.npz").is_file()
