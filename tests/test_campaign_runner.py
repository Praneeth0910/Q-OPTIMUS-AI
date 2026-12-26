from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.run_campaign import _load_manifest, run_campaign


def _manifest(tmp_path: Path, candidates: list[dict]) -> Path:
    (tmp_path / "candidate.kmb").write_bytes(b"synthetic candidate")
    path = tmp_path / "campaign.json"
    path.write_text(json.dumps({"schema_version": 1, "campaign": "test", "candidates": candidates}), encoding="utf-8")
    return path


def _candidate(**changes):
    value = {
        "benchmark_id": "INVSQRT",
        "candidate_id": "candidate-001",
        "artifact": "candidate.kmb",
        "strategy": "synthetic-test",
        "timeout_seconds": 30,
        "parameters": {"precision": 24},
        "random_seed": 7,
    }
    value.update(changes)
    return value


def test_manifest_normalizes_and_resolves_artifact(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate(benchmark_id="invsqrt")])
    _, candidates = _load_manifest(path, max_candidates=5)
    assert candidates[0]["benchmark_id"] == "INVSQRT"
    assert candidates[0]["artifact"] == (tmp_path / "candidate.kmb").resolve()


def test_manifest_rejects_absolute_and_traversal_artifacts(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate(artifact="../outside.kmb")])
    with pytest.raises(ValueError, match="escapes"):
        _load_manifest(path, max_candidates=5)
    path = _manifest(tmp_path, [_candidate(artifact=str(tmp_path / "candidate.kmb"))])
    with pytest.raises(ValueError, match="relative"):
        _load_manifest(path, max_candidates=5)


def test_manifest_rejects_duplicate_candidate_identity(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate(), _candidate()])
    with pytest.raises(ValueError, match="Duplicate"):
        _load_manifest(path, max_candidates=5)


def test_manifest_enforces_candidate_budget(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate(), _candidate(candidate_id="candidate-002")])
    with pytest.raises(ValueError, match="limit"):
        _load_manifest(path, max_candidates=1)


def test_manifest_rejects_invalid_timeout_and_benchmark(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate(timeout_seconds=0)])
    with pytest.raises(ValueError, match="timeout"):
        _load_manifest(path, max_candidates=5)
    path = _manifest(tmp_path, [_candidate(benchmark_id="NOT-A-BENCHMARK")])
    with pytest.raises(ValueError, match="unknown benchmark"):
        _load_manifest(path, max_candidates=5)


def test_campaign_requires_explicit_authorization(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate()])
    with pytest.raises(PermissionError, match="authorize"):
        run_campaign(
            path, authorize=False, use_wsl=False,
            runtime_dir=tmp_path / "runtime", output_path=tmp_path / "report.json",
        )


def test_campaign_records_only_runner_results(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate()])
    class FakeResult:
        benchmark_id = "INVSQRT"
        candidate_id = "candidate-001"
        status = type("Status", (), {"value": "PASS"})()
        official_run = True
        official_score = 100.0
        verified_shots = 10
        circuit_sha256 = "a" * 64
        verifier_exit_code = 0
        runtime_seconds = 1.5
        peak_memory_kb = 100
        error = None
    class FakeRunner:
        def evaluate(self, **kwargs):
            assert kwargs["authorized"] is True
            assert kwargs["use_wsl_runner"] is False
            return FakeResult()
    report = run_campaign(
        path, authorize=True, use_wsl=False,
        runtime_dir=tmp_path / "runtime", output_path=tmp_path / "report.json",
        runner=FakeRunner(),
    )
    assert report["all_passed"] is True
    assert report["records"][0]["official_score"] == 100.0
    assert json.loads((tmp_path / "report.json").read_text())["candidate_count"] == 1


def test_campaign_refuses_to_overwrite_report_without_opt_in(tmp_path: Path):
    path = _manifest(tmp_path, [_candidate()])
    output = tmp_path / "report.json"
    output.write_text('{"keep": true}', encoding="utf-8")
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        run_campaign(
            path, authorize=True, use_wsl=False,
            runtime_dir=tmp_path / "runtime", output_path=output,
            runner=object(),
        )
    assert json.loads(output.read_text()) == {"keep": True}
