from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

import pytest

from evaluation import verifier_adapter as adapter_module
from evaluation.verifier_adapter import (
    VerificationRequest,
    VerificationStatus,
    VerifierAdapter,
    _digest,
)
from engine.candidate_validator import _directory_hash
from scripts.run_official_baselines import artifact_sha256
from submission.portfolio import _hash_directory


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group termination")
def test_native_timeout_kills_isolated_verifier_process_group(tmp_path, monkeypatch):
    candidate = tmp_path / "candidate.kmb"
    candidate.write_bytes(b"non-executable test artifact")

    class FakeProcess:
        pid = 4242
        returncode = -signal.SIGKILL

        def __init__(self):
            self.communicate_calls = 0
            self.waited = False

        def poll(self):
            return None

        def wait(self):
            self.waited = True
            return self.returncode

        def communicate(self, timeout=None):
            self.communicate_calls += 1
            if timeout is not None:
                raise subprocess.TimeoutExpired("fake-verifier", timeout)
            return "partial stdout", "partial stderr"

    fake_process = FakeProcess()
    spawn_options = {}
    kill_calls = []

    def fake_popen(_command, **kwargs):
        spawn_options.update(kwargs)
        return fake_process

    monkeypatch.setattr(adapter_module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(adapter_module, "psutil", None)
    monkeypatch.setattr(
        adapter_module.os,
        "killpg",
        lambda pgid, sig: kill_calls.append((pgid, sig)),
    )

    adapter = VerifierAdapter()
    monkeypatch.setattr(adapter, "build_command", lambda _request: ("fake-verifier",))
    monkeypatch.setattr(adapter, "_native_environment", lambda: {})

    result = adapter.run(
        VerificationRequest(
            benchmark_id="INVSQRT",
            candidate_id="timeout-regression",
            candidate_artifact=candidate,
            verifier_root=tmp_path,
            timeout_seconds=0.01,
            official=True,
            authorized=True,
            use_wsl_runner=False,
        )
    )

    assert result.status is VerificationStatus.TIMEOUT
    assert result.stdout == "partial stdout"
    assert result.stderr == "partial stderr"
    assert result.verifier_exit_code == -signal.SIGKILL
    assert spawn_options["start_new_session"] is True
    assert kill_calls == [(fake_process.pid, signal.SIGKILL)]
    assert fake_process.waited is True
    assert fake_process.communicate_calls == 2


def test_directory_artifact_digest_is_consistent_across_pipeline(tmp_path):
    artifact = tmp_path / "dfthcsos"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"angle-circuit")
    nested = artifact / "inputs"
    nested.mkdir()
    (nested / "submission.npz").write_bytes(b"npz-payload")

    digests = {
        _digest(artifact),
        _directory_hash(artifact),
        artifact_sha256(artifact),
        _hash_directory(artifact),
    }
    assert len(digests) == 1
