from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import run_dqi_v4_campaign as campaign


class FakeCircuit:
    def __init__(self, marker="candidate"):
        self.marker = marker
        self.num_qubits = 1811 if marker == "baseline" else 1827
        self.num_bits = 4485

    def operation_statistics(self):
        return SimpleNamespace(num_toffoli_like=966684)

    def reaction_depth(self):
        return 123456

    def __len__(self):
        return 456789

    def to_file(self, path, *, format):
        Path(path).write_bytes((self.marker + "-" + format).encode())


class FakeCircuitLoader:
    @staticmethod
    def from_file(path, *, format):
        assert Path(path).is_file()
        return FakeCircuit("baseline")


class FakeKickMix:
    Circuit = FakeCircuitLoader


class FakeDecoder:
    PACKED_LEN = 143
    X_BITS = 23
    EXCEPTION_SLOT_BITS = 7
    MAX_EXCEPTION_SLOTS = 2
    EXCEPTION_COUNT_BITS = 7
    STORED_EXCEPTION_COUNT_BITS = 2

    @staticmethod
    def build_circuit(*, m, n, degree):
        assert (n, degree) == (70, 12)
        return FakeCircuit(f"v4-m{m}")


class FakeProblemSpec:
    @classmethod
    def benchmark_instance(cls, *, m, n, degree, num_shots):
        return (m, n, degree, num_shots)


class FakeVerifier:
    ProblemSpecDQI = FakeProblemSpec

    def __init__(self):
        self.calls = []

    def verify(
        self,
        circuit,
        spec,
        *,
        seed,
        salt,
        batch_size,
        log2_delta,
        max_workers,
    ):
        self.calls.append(
            (circuit.marker, seed, salt, spec, batch_size, max_workers)
        )
        score = 100.0 if circuit.marker == "baseline" else 80.0
        return {
            "status": "PASS",
            "score": score,
            "value_errors": 0,
            "phase_errors": 0,
            "verified_shots": spec[3],
            "effective_error_rate": 0.001,
            "repetition_factor": 1.2,
            "toffoli_count": 1000.0 if circuit.marker == "baseline" else 800.0,
            "max_toffoli_count": 1000,
            "num_qubits": 1811 if circuit.marker == "baseline" else 1827,
            "reaction_depth": 123,
            "num_ops": 456,
            "circuit_sha256": "a" * 64 if circuit.marker == "baseline" else "b" * 64,
        }


def _runtime(verifier=None):
    return (
        FakeKickMix,
        verifier or FakeVerifier(),
        {"verifier_sha256": "f" * 64, "kickmix_sha256": "k" * 64},
    )


def test_paired_seed_is_stable_per_salt_and_changes_between_salts():
    assert campaign._paired_seed("alpha") == campaign._paired_seed("alpha")
    assert campaign._paired_seed("alpha") != campaign._paired_seed("beta")


def test_verifier_pairs_baseline_and_v4_on_identical_seed():
    verifier = FakeVerifier()
    rows = campaign._verify_pair(
        candidate=FakeCircuit("v4"),
        baseline=FakeCircuit("baseline"),
        verifier=verifier,
        m=4095,
        n=70,
        degree=12,
        num_shots=102_400,
        batch_size=256,
        log2_delta=-128.0,
        max_workers=1,
        salts=("salt-a", "salt-b"),
    )
    assert len(verifier.calls) == 4
    assert verifier.calls[0][1] == verifier.calls[1][1]
    assert verifier.calls[2][1] == verifier.calls[3][1]
    assert verifier.calls[0][1] != verifier.calls[2][1]
    assert rows[0]["score_ratio_baseline_over_v4"] == pytest.approx(1.25)
    assert rows[1]["score_ratio_baseline_over_v4"] == pytest.approx(1.25)


def test_build_only_mode_writes_artifact_and_receipt_without_running_verifier(
    tmp_path,
):
    verifier = FakeVerifier()
    output = tmp_path / "candidate.kmb"
    receipt = tmp_path / "receipt.json"
    result = campaign.run_v4_campaign(
        official_root=tmp_path,
        output=output,
        receipt=receipt,
        m=4095,
        num_shots=256,
        batch_size=256,
        runtime=_runtime(verifier),
        decoder_module=FakeDecoder,
    )
    assert result["authorized_official_verification"] is False
    assert result["all_salts_passed"] is None
    assert result["verification_results"] == []
    assert result["candidate_artifact_sha256"]
    assert result["layout"]["exception_register_bits"] == 23
    assert result["layout"]["exception_slot_bits"] == 7
    assert result["layout"]["max_exception_slots"] == 2
    assert result["layout"]["exception_overflow_count_bits"] == 7
    assert result["layout"]["stored_exception_count_bits"] == 2
    assert result["layout"]["exception_slots_register_bits"] == 14
    assert result["layout"]["exception_state_bits"] == 23
    assert output.is_file()
    assert receipt.is_file()
    assert verifier.calls == []


def test_authorized_campaign_verifies_baseline_and_candidate_per_salt(tmp_path):
    baseline_path = tmp_path / "sample_submission" / "dqi.kmb"
    baseline_path.parent.mkdir(parents=True)
    baseline_path.write_bytes(b"official sample circuit")
    verifier = FakeVerifier()
    output = tmp_path / "candidate.kmb"
    receipt = tmp_path / "receipt.json"

    result = campaign.run_v4_campaign(
        official_root=tmp_path,
        output=output,
        receipt=receipt,
        authorize_official_verification=True,
        num_shots=512,
        batch_size=256,
        salts=("a", "b"),
        runtime=_runtime(verifier),
        decoder_module=FakeDecoder,
    )
    assert result["all_salts_passed"] is True
    assert len(result["verification_results"]) == 2
    assert len(verifier.calls) == 4
    assert verifier.calls[0][1] == verifier.calls[1][1]
    assert verifier.calls[2][1] == verifier.calls[3][1]
    assert result["verification_results"][0]["score_ratio_baseline_over_v4"] == 1.25
    assert result["baseline_artifact_sha256"]


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"n": 64}, "requires n=70"),
        ({"degree": 8}, "requires n=70"),
        ({"num_shots": 100, "batch_size": 64}, "multiple of batch_size"),
        ({"num_shots": 0}, "positive integer"),
        ({"salts": ()}, "non-empty sequence"),
    ],
)
def test_campaign_rejects_invalid_benchmark_configuration(tmp_path, overrides, message):
    options = {
        "official_root": tmp_path,
        "output": tmp_path / "candidate.kmb",
        "receipt": tmp_path / "receipt.json",
        "runtime": _runtime(),
        "decoder_module": FakeDecoder,
    }
    options.update(overrides)
    with pytest.raises(ValueError, match=message):
        campaign.run_v4_campaign(**options)


def test_campaign_refuses_to_overwrite_candidate_file(tmp_path):
    output = tmp_path / "candidate.kmb"
    output.write_bytes(b"preserve-me")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        campaign.run_v4_campaign(
            official_root=tmp_path,
            output=output,
            receipt=tmp_path / "receipt.json",
            runtime=_runtime(),
            decoder_module=FakeDecoder,
        )


def test_official_comparison_rejects_reduced_codeword_length(tmp_path):
    with pytest.raises(ValueError, match="requires the full m=4095"):
        campaign.run_v4_campaign(
            official_root=tmp_path,
            output=tmp_path / "candidate.kmb",
            receipt=tmp_path / "receipt.json",
            m=300,
            authorize_official_verification=True,
            runtime=_runtime(),
            decoder_module=FakeDecoder,
        )


def test_campaign_refuses_to_overwrite_existing_receipt(tmp_path):
    output = tmp_path / "candidate.kmb"
    receipt = tmp_path / "receipt.json"
    receipt.write_text("keep-this-receipt", encoding="utf-8")
    with pytest.raises(FileExistsError, match="refusing to overwrite existing DQI v4 receipt"):
        campaign.run_v4_campaign(
            official_root=tmp_path,
            output=output,
            receipt=receipt,
            runtime=_runtime(),
            decoder_module=FakeDecoder,
        )


def test_campaign_records_and_applies_selected_bounds_profile(tmp_path, monkeypatch):
    bounds_file = tmp_path / "bounds_k18.json"
    bounds_file.write_text('{"k_min": 18, "AF": [70]}', encoding="utf-8")
    result = campaign.run_v4_campaign(
        official_root=tmp_path,
        output=tmp_path / "candidate.kmb",
        receipt=tmp_path / "receipt.json",
        bounds_file=bounds_file,
        runtime=_runtime(),
        decoder_module=FakeDecoder,
    )
    assert result["layout"]["register_bounds"] == str(bounds_file.resolve())
    assert result["layout"]["register_bounds_k_min"] == 18
    assert result["layout"]["register_bounds_sha256"]
    assert __import__("os").environ["Q_OPTIMUS_DQI_V4_BOUNDS_PATH"] == str(
        bounds_file.resolve()
    )
