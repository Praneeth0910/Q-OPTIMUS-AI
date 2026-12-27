from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evaluation.invsqrt_model import InvsqrtDesign
from scripts import run_invsqrt_campaign as campaign


class FakeCircuit:
    def __init__(self, path: str):
        self.path = Path(path)
        self.num_qubits = 128 if "candidate" in self.path.name else 22

    def operation_statistics(self):
        return SimpleNamespace(num_toffoli_like=9000)

    def reaction_depth(self):
        return 12000

    def __len__(self):
        return 24000


class FakeCircuitFactory:
    @staticmethod
    def from_file(path, *, format):
        assert format in {"kmb", "kmx"}
        return FakeCircuit(path)


class FakeKickMix:
    Circuit = FakeCircuitFactory


class FakeSpec:
    @staticmethod
    def for_n_p(n_p, *, beta, precision_bits, shots_per_x):
        return SimpleNamespace(
            width=2 * n_p + 2,
            max_x=3 * (2**n_p - 2) ** 2,
            beta=beta,
            precision_bits=precision_bits,
            shots_per_x=shots_per_x,
            num_shots=3 * (2**n_p - 2) ** 2 * shots_per_x,
        )


class FakeVerifier:
    ProblemSpecInvSqrt = FakeSpec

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
        max_workers,
    ):
        self.calls.append((circuit.path.name, seed, salt, batch_size, spec.num_shots))
        score = 1_000_000.0 if "invsqrt.kmb" in circuit.path.name else 800_000.0
        return {
            "status": "PASS",
            "score": score,
            "toffoli_equivalent": score / circuit.num_qubits,
            "toffoli_count": 9000.0,
            "max_toffoli_count": 9100,
            "t_count": 500.0,
            "rotation_count": 300.0,
            "rotation_eps": 1e-7,
            "num_qubits": circuit.num_qubits,
            "reaction_depth": 12000,
            "num_ops": 24000,
            "verified_shots": spec.num_shots,
            "worst_error_over_tolerance": 0.8,
            "worst_x": 42,
            "circuit_sha256": "a" * 64 if "invsqrt.kmb" in circuit.path.name else "b" * 64,
        }


def _runtime():
    return FakeKickMix, FakeVerifier()


def _fake_builder(design, output_path, *, official_root, acceptance_margin, chunk_size, overwrite):
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_bytes(b"fake-invsqrt-candidate")
    digest = campaign._sha256(Path(output_path))
    receipt = {
        "artifact_sha256": digest,
        "design": {
            "address_bits": design.address_bits,
            "degree": design.degree,
            "coefficient_widths": list(design.coefficient_widths),
            "delta_limits": list(design.delta_limits),
        },
        "model_gate": {
            "passed_model_gate": True,
            "maximum_ratio": 0.80,
            "worst_x": 42,
            "valid_inputs": 3_133_452,
        },
    }
    Path(str(output_path) + ".build.json").write_text(
        json.dumps(receipt), encoding="utf-8"
    )
    return receipt


def test_paired_seed_is_stable_per_salt():
    assert campaign._paired_seed("salt-a") == campaign._paired_seed("salt-a")
    assert campaign._paired_seed("salt-a") != campaign._paired_seed("salt-b")


def test_baseline_and_candidate_use_same_seed_for_each_salt():
    verifier = FakeVerifier()
    rows = campaign._verify_pair(
        candidate=FakeCircuit("candidate.kmb"),
        baseline=FakeCircuit("invsqrt.kmb"),
        verifier=verifier,
        n_p=10,
        shots_per_x=1,
        batch_size=4,
        max_workers=1,
        salts=("a", "b"),
    )
    assert len(verifier.calls) == 4
    assert verifier.calls[0][1] == verifier.calls[1][1]
    assert verifier.calls[2][1] == verifier.calls[3][1]
    assert verifier.calls[0][1] != verifier.calls[2][1]
    assert rows[0]["score_ratio_baseline_over_candidate"] == pytest.approx(1.25)


def test_build_only_mode_writes_hash_bound_campaign_receipt(tmp_path):
    output = tmp_path / "candidate.kmb"
    receipt = tmp_path / "campaign.json"
    result = campaign.run_invsqrt_campaign(
        design=InvsqrtDesign(),
        official_root=tmp_path,
        output=output,
        campaign_receipt=receipt,
        runtime=_runtime(),
        candidate_builder=_fake_builder,
    )
    assert result["authorized_official_verification"] is False
    assert result["all_salts_passed"] is None
    assert result["verification_results"] == []
    assert result["candidate_artifact_sha256"]
    assert output.is_file()
    assert Path(result["build_receipt"]).is_file()
    assert receipt.is_file()


def test_authorized_campaign_verifies_baseline_and_candidate_per_salt(tmp_path):
    baseline = tmp_path / "sample_submission" / "invsqrt.kmb"
    baseline.parent.mkdir(parents=True)
    baseline.write_bytes(b"official baseline")
    verifier = FakeVerifier()
    result = campaign.run_invsqrt_campaign(
        design=InvsqrtDesign(),
        official_root=tmp_path,
        output=tmp_path / "candidate.kmb",
        campaign_receipt=tmp_path / "campaign.json",
        authorize_official_verification=True,
        shots_per_x=1,
        batch_size=4,
        salts=("salt-a", "salt-b"),
        runtime=(FakeKickMix, verifier),
        candidate_builder=_fake_builder,
    )
    assert result["all_salts_passed"] is True
    assert len(verifier.calls) == 4
    assert verifier.calls[0][1] == verifier.calls[1][1]
    assert verifier.calls[2][1] == verifier.calls[3][1]
    assert result["verification_results"][0]["score_ratio_baseline_over_candidate"] == pytest.approx(1.25)
    assert result["baseline_artifact_sha256"]


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"n_p": 8}, "requires n_p=10"),
        ({"shots_per_x": 0}, "positive integer"),
        ({"batch_size": 0}, "positive integer"),
        ({"salts": ()}, "non-empty sequence"),
    ],
)
def test_campaign_rejects_invalid_options(tmp_path, overrides, message):
    args = {
        "official_root": tmp_path,
        "output": tmp_path / "candidate.kmb",
        "campaign_receipt": tmp_path / "campaign.json",
        "runtime": _runtime(),
        "candidate_builder": _fake_builder,
    }
    args.update(overrides)
    with pytest.raises(ValueError, match=message):
        campaign.run_invsqrt_campaign(**args)


def test_campaign_refuses_to_overwrite_candidate_or_receipt(tmp_path):
    output = tmp_path / "candidate.kmb"
    output.write_bytes(b"keep")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        campaign.run_invsqrt_campaign(
            official_root=tmp_path,
            output=output,
            runtime=_runtime(),
            candidate_builder=_fake_builder,
        )
