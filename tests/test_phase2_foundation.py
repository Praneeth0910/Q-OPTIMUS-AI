from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from benchmarks.registry import get_baseline, get_benchmark, list_benchmarks, validate_reference_artifact
from engine.candidate_validator import CandidateStatus, validate_candidate
from evaluation.pareto_archive import ParetoArchive
from evaluation.verifier_adapter import (
    VerificationRequest,
    VerificationStatus,
    VerifierAdapter,
)
from agents.strategy.strategy_engine import ResearchOpportunity, StrategyEngine
from storage.experiment_tracker import Experiment, ExperimentTracker


def test_registry_contains_prompt_supplied_baselines():
    assert {item.benchmark_id for item in list_benchmarks()} == {
        "INVSQRT", "DQI", "DFTHCSOS"
    }
    assert get_baseline("INVSQRT").official_score == 2076774.233715282
    assert get_baseline("DQI").verification_parameters["max_workers"] == 1


def test_reference_artifacts_resolve_under_downloaded_kaggle_data(tmp_path):
    expected = (
        "data/google-verifiable-quantum-circuit-compilation/"
        "sample_submission/invsqrt.kmb"
    )
    assert get_baseline("INVSQRT").reference_artifact == expected
    assert get_benchmark("INVSQRT").verifier_path == (
        "official/verifiers/invsqrt/verify_submission_invsqrt.py"
    )
    try:
        validate_reference_artifact("INVSQRT", tmp_path)
    except FileNotFoundError as exc:
        assert expected in str(exc)
    else:
        raise AssertionError("missing fixture reference must fail closed")


def test_candidate_validator_rejects_missing_artifact(tmp_path):
    result = validate_candidate("INVSQRT", "candidate-1", tmp_path / "missing.kmb")
    assert result.status is CandidateStatus.ERROR
    assert result.artifact_sha256 is None


def _write_valid_dfthcsos(root: Path, *, indices=(0, 1)) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for index in indices:
        extension = ".kmx" if index % 2 else ".kmb"
        (root / f"angle_k_{index}{extension}").write_bytes(b"non-empty circuit fixture")
    np.savez(
        root / "submission.npz",
        U=np.eye(2),
        W=np.eye(2),
        H2_I=np.array([1.0, 2.0]),
        H1_I=np.array([1.0, 2.0]),
        Hsym_lower=np.array([1.0, 2.0]),
        tree_edges=np.array([[0, 1]], dtype=np.int64),
    )
    return root


def test_candidate_validator_accepts_dynamic_dfthcsos_count_and_mixed_formats(tmp_path):
    artifact = _write_valid_dfthcsos(tmp_path / "candidate", indices=(0, 1, 2))
    result = validate_candidate("DFTHCSOS", "candidate-1", artifact)
    assert result.status is CandidateStatus.STRUCTURALLY_VALID
    assert result.artifact_sha256


def test_candidate_validator_accepts_scalar_kmx(tmp_path):
    artifact = tmp_path / "candidate.kmx"
    artifact.write_bytes(b"non-empty circuit fixture")
    result = validate_candidate("INVSQRT", "candidate-kmx", artifact)
    assert result.status is CandidateStatus.STRUCTURALLY_VALID
    assert result.artifact_sha256


def test_candidate_validator_rejects_dfthcsos_angle_index_gap(tmp_path):
    artifact = _write_valid_dfthcsos(tmp_path / "gap", indices=(0, 2))
    result = validate_candidate("DFTHCSOS", "candidate-gap", artifact)
    assert result.status is CandidateStatus.ERROR
    assert any("contiguous" in error for error in result.errors)
    assert result.artifact_sha256 is None


def test_candidate_validator_rejects_duplicate_dfthcsos_angle_index(tmp_path):
    artifact = _write_valid_dfthcsos(tmp_path / "duplicate", indices=(0,))
    (artifact / "angle_k_0.kmx").write_bytes(b"duplicate circuit")
    result = validate_candidate("DFTHCSOS", "candidate-duplicate", artifact)
    assert result.status is CandidateStatus.ERROR
    assert any("Duplicate ANGLE circuit index" in error for error in result.errors)


def test_candidate_validator_rejects_unexpected_dfthcsos_file(tmp_path):
    artifact = _write_valid_dfthcsos(tmp_path / "unexpected", indices=(0,))
    (artifact / "README.txt").write_text("unexpected payload", encoding="utf-8")
    result = validate_candidate("DFTHCSOS", "candidate-unexpected", artifact)
    assert result.status is CandidateStatus.ERROR
    assert any("Unexpected item" in error for error in result.errors)


def test_candidate_validator_rejects_missing_npz_arrays(tmp_path):
    artifact = tmp_path / "missing-arrays"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"circuit")
    np.savez(artifact / "submission.npz", U=np.eye(2))
    result = validate_candidate("DFTHCSOS", "candidate-npz", artifact)
    assert result.status is CandidateStatus.ERROR
    assert any("missing required arrays" in error for error in result.errors)


def test_candidate_validator_rejects_corrupt_npz(tmp_path):
    artifact = tmp_path / "corrupt-npz"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"circuit")
    (artifact / "submission.npz").write_bytes(b"not a zip archive")
    result = validate_candidate("DFTHCSOS", "candidate-corrupt", artifact)
    assert result.status is CandidateStatus.ERROR
    assert any("Unable to safely read" in error for error in result.errors)


def test_candidate_validator_rejects_nonfinite_npz_values(tmp_path):
    artifact = tmp_path / "nonfinite-npz"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"circuit")
    np.savez(
        artifact / "submission.npz",
        U=np.array([np.nan]),
        W=np.eye(1),
        H2_I=np.array([1.0]),
        H1_I=np.array([1.0]),
        Hsym_lower=np.array([1.0]),
        tree_edges=np.array([[0, 0]], dtype=np.int64),
    )
    result = validate_candidate("DFTHCSOS", "candidate-nan", artifact)
    assert result.status is CandidateStatus.ERROR
    assert any("NaN or infinity" in error for error in result.errors)


def test_tracker_round_trip_and_duplicate_protection(tmp_path):
    tracker = ExperimentTracker(tmp_path / "qoptimus.db")
    experiment = Experiment(
        benchmark_id="INVSQRT",
        candidate_id="candidate-1",
        circuit_artifact_path="candidate.kmb",
        strategy="test",
        parameters={"alpha": 1},
    )
    tracker.create(experiment)
    assert tracker.get(experiment.experiment_id).parameters == {"alpha": 1}
    try:
        tracker.create(experiment)
    except Exception as exc:
        assert "UNIQUE" in str(exc)
    else:
        raise AssertionError("duplicate candidates must not overwrite history")


def test_native_verifier_resolves_from_downloaded_official_asset_root(tmp_path, monkeypatch):
    from evaluation.verifier_adapter import VerificationRequest, VerifierAdapter

    official_root = tmp_path / "competition-assets"
    verifier = official_root / "verifiers" / "invsqrt" / "verify_submission_invsqrt.py"
    verifier.parent.mkdir(parents=True)
    verifier.write_text("print('fixture')\n", encoding="utf-8")
    candidate = tmp_path / "candidate.kmb"
    candidate.write_bytes(b"candidate")
    monkeypatch.setenv("Q_OPTIMUS_OFFICIAL_ROOT", str(official_root))
    request = VerificationRequest(
        benchmark_id="INVSQRT",
        candidate_id="native-path",
        candidate_artifact=candidate,
        verifier_root=tmp_path / "project-root",
        authorized=True,
        use_wsl_runner=False,
    )
    command = VerifierAdapter().build_command(request)
    assert Path(command[1]) == verifier
    env = VerifierAdapter()._native_environment()
    assert env["Q_OPTIMUS_OFFICIAL_ROOT"] == str(official_root.resolve())
    assert str(official_root / "kickmix") in env["PYTHONPATH"].split(os.pathsep)


def test_native_verifier_rejects_missing_official_asset_with_fetch_guidance(tmp_path, monkeypatch):
    from evaluation.verifier_adapter import VerificationRequest, VerifierAdapter

    monkeypatch.setenv("Q_OPTIMUS_OFFICIAL_ROOT", str(tmp_path / "missing-assets"))
    candidate = tmp_path / "candidate.kmb"
    candidate.write_bytes(b"candidate")
    request = VerificationRequest(
        benchmark_id="INVSQRT",
        candidate_id="missing-verifier",
        candidate_artifact=candidate,
        verifier_root=tmp_path / "project-root",
        authorized=True,
        use_wsl_runner=False,
    )
    result = VerifierAdapter().run(request)
    assert result.status is VerificationStatus.ERROR
    assert "fetch_competition_assets.py" in (result.error or "")


def test_verifier_requires_official_status_and_parses_json(tmp_path, monkeypatch):
    verifier = tmp_path / "verifier.py"
    verifier.write_text(
        "import json\nprint(json.dumps({'status': 'PASS', 'score': 3.5}))\n",
        encoding="utf-8",
    )
    candidate = tmp_path / "candidate.kmb"
    candidate.write_bytes(b"candidate")
    monkeypatch.setattr(
        "evaluation.verifier_adapter.get_benchmark",
        lambda _: type(
            "Benchmark",
            (),
            {"benchmark_id": "INVSQRT", "verifier_path": "verifier.py"},
        )(),
    )
    result = VerifierAdapter().run(
        VerificationRequest(
            benchmark_id="INVSQRT",
            candidate_id="candidate-1",
            candidate_artifact=candidate,
            verifier_root=tmp_path,
            official=True,
            authorized=True,
            use_wsl_runner=False,
        )
    )
    assert result.status is VerificationStatus.PASS
    assert result.official_score == 3.5


def test_strategy_ranking_is_explainable():
    opportunity = ResearchOpportunity(
        benchmark_id="INVSQRT",
        hypothesis="reduce arithmetic ancillas",
        expected_cost_reduction=0.1,
        research_hours=2,
        implementation_probability=0.8,
        verification_probability=0.9,
        verifier_hours=1,
        memory_risk=0.1,
        uncertainty=0.2,
        evidence="source-derived baseline resource profile",
        success_criteria="official PASS with lower cost",
        abandonment_criteria="no structural improvement after two trials",
    )
    decision = StrategyEngine().evaluate(opportunity)
    assert decision.expected_log_score_per_hour > 0
    assert "Evidence:" in decision.rationale


def test_archive_rejects_unverified_results():
    archive = ParetoArchive()
    result = type(
        "Result",
        (),
        {
            "status": VerificationStatus.FAIL,
            "official_run": True,
            "official_score": 1.0,
            "candidate_id": "candidate-1",
            "benchmark_id": "INVSQRT",
        },
    )()
    assert archive.promote(result, {"cost": 1}) is False
