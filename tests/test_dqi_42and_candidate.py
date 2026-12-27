from __future__ import annotations

from pathlib import Path

import pytest

from scripts import build_dqi_42and_candidate as build


class FakeCircuit:
    def __init__(self):
        self.num_qubits = 17
        self.num_bits = 8

    def operation_statistics(self):
        return type("Stats", (), {"num_toffoli_like": 42})()

    def reaction_depth(self):
        return 123

    def __len__(self):
        return 456

    def to_file(self, path, *, format):
        Path(path).write_bytes(b"fake-circuit-" + format.encode())


class FakeBuilder:
    def create_quantum_register(self, width, *, name):
        return tuple((name, index) for index in range(width))

    def create_classical_register(self, width, *, name):
        return tuple((name, index) for index in range(width))

    def finish_circuit(self):
        return FakeCircuit()


class FakeKickMix:
    class GF2Field:
        def __init__(self, degree):
            self.degree = degree

    CircuitBuilder = FakeBuilder


class FakeDecoder:
    def __init__(self, n, field):
        self.n = n
        self.field = field

    def build_syndrome_decoding_mbuc(
        self, builder, *, syndromes, error_mbuc, n_iters
    ):
        assert len(syndromes) == self.n
        assert len(error_mbuc) >= self.n
        assert n_iters == 3 * (self.n + 1) + 9
        builder.create_quantum_register(1, name="proxy-forwarding-probe")


class FakeReference:
    ProosAndZalkaDecoder = FakeDecoder

    @staticmethod
    def default_n_iters(n):
        return 3 * (n + 1) + 9


def _fake_runtime(monkeypatch, tmp_path):
    class FakeEmitter:
        def __init__(self, builder, km, field):
            self._builder = builder
            self.multiplier_and_terms = 42

        def __getattr__(self, name):
            return getattr(self._builder, name)

    monkeypatch.setattr(
        "evaluation.dqi_kickmix_emitter.KickMixGf4MultiplierEmitter",
        FakeEmitter,
    )
    monkeypatch.setattr(build, "_resolve_official_root", lambda root: tmp_path)
    monkeypatch.setattr(
        build,
        "_load_official_runtime",
        lambda root: (
            FakeKickMix,
            FakeReference,
            object(),
            {"verifier": "a" * 64, "reference": "b" * 64},
        ),
    )


def test_builder_uses_unmodified_reference_decoder_through_proxy(monkeypatch, tmp_path):
    _fake_runtime(monkeypatch, tmp_path)
    circuit, terms = build.build_42and_circuit(
        km=FakeKickMix,
        reference_module=FakeReference,
        m=9,
        n=4,
        degree=12,
    )
    assert isinstance(circuit, FakeCircuit)
    assert terms == 42


def test_builder_requires_degree_12():
    with pytest.raises(ValueError, match="only for GF"):
        build.build_42and_circuit(
            km=FakeKickMix,
            reference_module=FakeReference,
            m=9,
            n=4,
            degree=8,
        )


def test_build_validates_shots_are_multiple_of_batch_size(monkeypatch, tmp_path):
    _fake_runtime(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="multiple of batch_size"):
        build.build_and_optionally_verify(
            official_root=tmp_path,
            output=tmp_path / "candidate.kmb",
            receipt=tmp_path / "receipt.json",
            m=9,
            n=4,
            num_shots=100,
            batch_size=64,
        )


def test_build_only_mode_writes_hash_bound_receipt_without_verifying(
    monkeypatch, tmp_path
):
    _fake_runtime(monkeypatch, tmp_path)
    result = build.build_and_optionally_verify(
        official_root=tmp_path,
        output=tmp_path / "candidate.kmb",
        receipt=tmp_path / "receipt.json",
        m=9,
        n=4,
        num_shots=256,
        batch_size=256,
    )
    assert result["candidate_artifact_sha256"]
    assert result["authorized_official_verification"] is False
    assert result["all_salts_passed"] is None
    assert result["verification_results"] == []
    assert (tmp_path / "candidate.kmb").is_file()
    assert (tmp_path / "receipt.json").is_file()


def test_build_refuses_to_overwrite_existing_candidate(monkeypatch, tmp_path):
    _fake_runtime(monkeypatch, tmp_path)
    output = tmp_path / "candidate.kmb"
    output.write_bytes(b"do-not-overwrite")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        build.build_and_optionally_verify(
            official_root=tmp_path,
            output=output,
            receipt=tmp_path / "receipt.json",
            m=9,
            n=4,
            num_shots=256,
            batch_size=256,
        )


def test_verifier_comparison_uses_same_seed_for_baseline_and_candidate():
    calls = []

    class FakeProblemSpec:
        @classmethod
        def benchmark_instance(cls, *, m, n, degree, num_shots):
            return (m, n, degree, num_shots)

    class FakeVerifier:
        ProblemSpecDQI = FakeProblemSpec

        @staticmethod
        def verify(
            circuit,
            spec,
            *,
            seed,
            salt,
            batch_size,
            log2_delta,
            max_workers,
        ):
            calls.append((circuit, seed, salt, spec, batch_size))
            score = 100.0 if circuit == "baseline" else 80.0
            return {
                "status": "PASS",
                "score": score,
                "effective_error_rate": 0.001,
                "value_errors": 0,
                "phase_errors": 0,
                "verified_shots": spec[3],
                "toffoli_count": score / 2,
                "num_qubits": 20,
                "reaction_depth": 30,
                "circuit_sha256": "a" * 64 if circuit == "baseline" else "b" * 64,
            }

    results = build._verify_pair(
        candidate="candidate",
        baseline="baseline",
        verifier_module=FakeVerifier,
        m=4095,
        n=70,
        degree=12,
        num_shots=102_400,
        batch_size=256,
        log2_delta=-128.0,
        max_workers=1,
        salts=("salt-a", "salt-b"),
    )

    assert len(calls) == 4
    assert calls[0][1] == calls[1][1]
    assert calls[2][1] == calls[3][1]
    assert calls[0][1] != calls[2][1]
    assert results[0]["score_ratio_baseline_over_candidate"] == pytest.approx(1.25)
    assert results[1]["score_ratio_baseline_over_candidate"] == pytest.approx(1.25)
