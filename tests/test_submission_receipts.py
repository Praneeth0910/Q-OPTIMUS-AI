from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from evaluation.verifier_adapter import VerificationResult, VerificationStatus
from submission.portfolio import CandidateManifest, _artifact_hash
from submission import receipts
from submission.receipts import CandidateReceiptError, write_candidate_receipt


def _registered_verifier(root: Path, task: str) -> Path:
    relative = {
        "INVSQRT": Path("verifiers/invsqrt/verify_submission_invsqrt.py"),
        "DQI": Path("verifiers/dqi/verify_submission_dqi.py"),
        "DFTHCSOS": Path("verifiers/dfthcsos/verify.py"),
    }[task]
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# pinned {task} official verifier fixture\n", encoding="utf-8")
    return path


def _result(
    task: str,
    artifact: Path,
    *,
    status=VerificationStatus.PASS,
    official_run=True,
    stdout="{}",
    digest=None,
) -> VerificationResult:
    return VerificationResult(
        benchmark_id=task,
        candidate_id=f"{task.lower()}-candidate-001",
        status=status,
        official_score=12.5,
        verified_shots={"INVSQRT": 200540928, "DQI": 102400, "DFTHCSOS": 254464}[task],
        resource_metrics={"fixture": True},
        circuit_sha256=digest or _artifact_hash(artifact),
        verifier_exit_code=0 if status is VerificationStatus.PASS else 1,
        verification_parameters={"shots": 256},
        runtime_seconds=12.0,
        peak_memory_kb=2048,
        stdout=stdout,
        stderr="verifier stderr fixture",
        error=None if status is VerificationStatus.PASS else "failed",
        official_run=official_run,
        command=("python", "official-verifier.py", str(artifact)),
    )


def test_writes_receipt_bound_to_official_verifier_artifact_and_raw_logs(tmp_path):
    artifact = tmp_path / "candidate.kmb"
    artifact.write_bytes(b"candidate-circuit-bytes")
    official_root = tmp_path / "official-assets"
    verifier = _registered_verifier(official_root, "INVSQRT")
    output = tmp_path / "receipts" / "invsqrt.json"
    result = _result("INVSQRT", artifact)

    receipt_path = write_candidate_receipt(
        result,
        artifact_path=artifact,
        verifier_path=verifier,
        official_root=official_root,
        output_path=output,
        full_run=True,
        source_revision="a" * 40,
    )

    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    stdout_path = Path(str(output) + ".stdout.log")
    stderr_path = Path(str(output) + ".stderr.log")
    assert receipt["verification_status"] == "PASS"
    assert receipt["official_run"] is True
    assert receipt["full_run"] is True
    assert receipt["artifact_sha256"] == _artifact_hash(artifact)
    assert receipt["verifier_sha256"] == hashlib.sha256(verifier.read_bytes()).hexdigest()
    assert receipt["verifier_version"] == f"sha256:{receipt['verifier_sha256']}"
    assert receipt["execution_evidence"]["stdout_sha256"] == hashlib.sha256(
        result.stdout.encode("utf-8")
    ).hexdigest()
    assert stdout_path.read_text(encoding="utf-8") == result.stdout
    assert stderr_path.read_text(encoding="utf-8") == result.stderr

    manifest = CandidateManifest.from_dict(receipt, base_dir=output.parent)
    manifest.validate_receipt("INVSQRT")


@pytest.mark.parametrize(
    ("result_kwargs", "full_run", "message"),
    [
        ({"status": VerificationStatus.FAIL}, True, "Only an official verifier PASS"),
        ({"official_run": False}, True, "not marked as an official run"),
        ({}, False, "complete benchmark workload"),
    ],
)
def test_refuses_failed_unofficial_or_partial_results_without_writing(
    tmp_path, result_kwargs, full_run, message
):
    artifact = tmp_path / "candidate.kmb"
    artifact.write_bytes(b"candidate")
    official_root = tmp_path / "official-assets"
    verifier = _registered_verifier(official_root, "INVSQRT")
    output = tmp_path / "receipt.json"
    result = _result("INVSQRT", artifact, **result_kwargs)

    with pytest.raises(CandidateReceiptError, match=message):
        write_candidate_receipt(
            result,
            artifact_path=artifact,
            verifier_path=verifier,
            official_root=official_root,
            output_path=output,
            full_run=full_run,
        )
    assert not output.exists()
    assert not Path(str(output) + ".stdout.log").exists()


def test_refuses_artifact_changed_after_verifier_pass(tmp_path):
    artifact = tmp_path / "candidate.kmb"
    artifact.write_bytes(b"before")
    official_root = tmp_path / "official-assets"
    verifier = _registered_verifier(official_root, "INVSQRT")
    result = _result("INVSQRT", artifact)
    artifact.write_bytes(b"changed-after-verification")

    with pytest.raises(CandidateReceiptError, match="does not match"):
        write_candidate_receipt(
            result,
            artifact_path=artifact,
            verifier_path=verifier,
            official_root=official_root,
            output_path=tmp_path / "receipt.json",
            full_run=True,
        )


def test_refuses_unregistered_verifier_path(tmp_path):
    artifact = tmp_path / "candidate.kmb"
    artifact.write_bytes(b"candidate")
    official_root = tmp_path / "official-assets"
    registered = _registered_verifier(official_root, "INVSQRT")
    alternate = official_root / "verifiers/invsqrt/alternate.py"
    alternate.write_text("# not the registered verifier", encoding="utf-8")
    result = _result("INVSQRT", artifact)

    with pytest.raises(CandidateReceiptError, match="does not match the benchmark registry"):
        write_candidate_receipt(
            result,
            artifact_path=artifact,
            verifier_path=alternate,
            official_root=official_root,
            output_path=tmp_path / "receipt.json",
            full_run=True,
        )
    assert registered.is_file()


def test_dfthcsos_receipt_measures_each_angle_circuit_with_kickmix(
    tmp_path, monkeypatch
):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    for index in range(10):
        suffix = "kmb" if index % 2 == 0 else "kmx"
        (artifact / f"angle_k_{index}.{suffix}").write_bytes(
            f"angle-{index}".encode()
        )
    np.savez(
        artifact / "submission.npz",
        U=np.zeros((1, 1, 76)),
        W=np.ones((1, 1, 1)),
        H2_I=np.ones((1, 1)),
        H1_I=np.array(0.0),
        Hsym_lower=np.zeros(2926),
        tree_edges=np.column_stack((np.arange(75), np.arange(1, 76))),
    )

    widths = {
        f"angle_k_{index}.{'kmb' if index % 2 == 0 else 'kmx'}": (
            72 if index == 1 else 64
        )
        for index in range(10)
    }

    class FakeCircuit:
        @staticmethod
        def from_file(path, *, format):
            assert Path(path).suffix[1:] == format
            return SimpleNamespace(num_qubits=widths[Path(path).name])

    monkeypatch.setitem(sys.modules, "kickmix", SimpleNamespace(Circuit=FakeCircuit))
    monkeypatch.setattr(
        receipts, "_official_dfthcsos_submission_sha256", lambda *args, **kwargs: "a" * 64
    )
    stdout = json.dumps(
        {
            "status": "PASS",
            "score": 12.5,
            "verified_shots": 254464,
            "num_circuits": 10,
            "submission_sha256": "a" * 64,
            "resources": {"angles_qubits": 72},
            "metrics": {"error_1": 0.001, "error_2": 0.002},
        }
    )
    result = _result("DFTHCSOS", artifact, stdout=stdout)
    official_root = tmp_path / "official-assets"
    verifier = _registered_verifier(official_root, "DFTHCSOS")

    receipt_path = write_candidate_receipt(
        result,
        artifact_path=artifact,
        verifier_path=verifier,
        official_root=official_root,
        output_path=tmp_path / "dfthcsos.json",
        full_run=True,
    )
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["angle_qubit_counts"] == [64, 72, 64, 64, 64, 64, 64, 64, 64, 64]
    assert receipt["official_submission_sha256"] == "a" * 64
    assert receipt["resource_metrics"]["official_resources"]["angles_qubits"] == 72


def test_dfthcsos_receipt_rejects_disagreement_with_official_resource_summary(
    tmp_path, monkeypatch
):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    for index in range(10):
        (artifact / f"angle_k_{index}.kmb").write_bytes(f"angle-{index}".encode())
    np.savez(
        artifact / "submission.npz",
        U=np.zeros((1, 1, 76)),
        W=np.ones((1, 1, 1)),
        H2_I=np.ones((1, 1)),
        H1_I=np.array(0.0),
        Hsym_lower=np.zeros(2926),
        tree_edges=np.column_stack((np.arange(75), np.arange(1, 76))),
    )

    class FakeCircuit:
        @staticmethod
        def from_file(path, *, format):
            return SimpleNamespace(num_qubits=64)

    monkeypatch.setitem(sys.modules, "kickmix", SimpleNamespace(Circuit=FakeCircuit))
    monkeypatch.setattr(
        receipts, "_official_dfthcsos_submission_sha256", lambda *args, **kwargs: "a" * 64
    )
    stdout = json.dumps({
        "status": "PASS",
        "score": 12.5,
        "verified_shots": 254464,
        "num_circuits": 10,
        "submission_sha256": "a" * 64,
        "resources": {"angles_qubits": 65},
        "metrics": {},
    })
    result = _result("DFTHCSOS", artifact, stdout=stdout)
    official_root = tmp_path / "official-assets"
    verifier = _registered_verifier(official_root, "DFTHCSOS")

    with pytest.raises(CandidateReceiptError, match="disagree"):
        write_candidate_receipt(
            result,
            artifact_path=artifact,
            verifier_path=verifier,
            official_root=official_root,
            output_path=tmp_path / "receipt.json",
            full_run=True,
        )


def test_dfthcsos_width_measurement_uses_configured_wsl_kickmix(
    tmp_path, monkeypatch
):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"angle")
    monkeypatch.setattr(
        receipts,
        "_resolve_wsl_python",
        lambda: "/home/test/.venv-kickmix/bin/python",
    )
    monkeypatch.setattr(receipts, "_to_wsl_path", lambda path: str(path))
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return receipts.subprocess.CompletedProcess(
            command, 0, stdout="[64]\\n", stderr=""
        )

    monkeypatch.setattr(receipts.subprocess, "run", fake_run)
    widths = receipts._measure_dfthcsos_angle_qubits(
        artifact,
        official_root=tmp_path / "official",
        use_wsl_runner=True,
    )
    assert widths == (64,)
    assert captured["command"][0:3] == ["wsl.exe", "-e", "env"]
    assert "/home/test/.venv-kickmix/bin/python" in captured["command"]
    assert captured["kwargs"]["timeout"] == 180


def test_dfthcsos_receipt_rejects_mismatched_official_submission_hash(
    tmp_path, monkeypatch
):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    for index in range(10):
        (artifact / f"angle_k_{index}.kmb").write_bytes(f"angle-{index}".encode())
    np.savez(
        artifact / "submission.npz",
        U=np.zeros((1, 1, 76)),
        W=np.ones((1, 1, 1)),
        H2_I=np.ones((1, 1)),
        H1_I=np.array(0.0),
        Hsym_lower=np.zeros(2926),
        tree_edges=np.column_stack((np.arange(75), np.arange(1, 76))),
    )

    class FakeCircuit:
        @staticmethod
        def from_file(path, *, format):
            return SimpleNamespace(num_qubits=64)

    monkeypatch.setitem(sys.modules, "kickmix", SimpleNamespace(Circuit=FakeCircuit))
    monkeypatch.setattr(
        receipts, "_official_dfthcsos_submission_sha256", lambda *args, **kwargs: "a" * 64
    )
    stdout = json.dumps({
        "status": "PASS",
        "score": 12.5,
        "verified_shots": 254464,
        "num_circuits": 10,
        "submission_sha256": "b" * 64,
        "resources": {"angles_qubits": 64},
        "metrics": {},
    })
    result = _result("DFTHCSOS", artifact, stdout=stdout)
    official_root = tmp_path / "official-assets"
    verifier = _registered_verifier(official_root, "DFTHCSOS")

    with pytest.raises(CandidateReceiptError, match="independently recomputed"):
        write_candidate_receipt(
            result,
            artifact_path=artifact,
            verifier_path=verifier,
            official_root=official_root,
            output_path=tmp_path / "receipt.json",
            full_run=True,
        )


def test_official_dfthcsos_hash_is_recomputed_with_wsl_verifier_runtime(
    tmp_path, monkeypatch
):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    monkeypatch.setattr(
        receipts, "_resolve_wsl_python", lambda: "/home/test/.venv-kickmix/bin/python"
    )
    monkeypatch.setattr(receipts, "_to_wsl_path", lambda path: str(path))
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return receipts.subprocess.CompletedProcess(
            command,
            0,
            stdout=json.dumps({"submission_sha256": "c" * 64}) + "\n",
            stderr="",
        )

    monkeypatch.setattr(receipts.subprocess, "run", fake_run)
    digest = receipts._official_dfthcsos_submission_sha256(
        artifact,
        official_root=tmp_path / "official",
        use_wsl_runner=True,
    )
    assert digest == "c" * 64
    assert captured["command"][0:3] == ["wsl.exe", "-e", "env"]
    assert "dfthcsos.verify" in captured["command"][6]
    assert "/home/test/.venv-kickmix/bin/python" in captured["command"]
    assert captured["kwargs"]["timeout"] == 180


def test_receipt_parser_selects_last_complete_json_object_from_logs():
    log = (
        "verifier startup {\"phase\": \"initializing\"}\\n"
        "official summary: "
        + json.dumps({"status": "PASS", "score": 12.5, "verified_shots": 254464})
        + "\\ntrailer"
    )
    assert receipts._json_stdout(log) == {
        "status": "PASS",
        "score": 12.5,
        "verified_shots": 254464,
    }
