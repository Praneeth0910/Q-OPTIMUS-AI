from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from submission.portfolio import (
    CandidateManifest,
    PortfolioBuildError,
    _hash_directory,
    _hash_file,
    assemble_submission,
)


def _write_scalar(root: Path, name: str, suffix: str = ".kmb") -> Path:
    path = root / f"{name}{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(f"{name}-verified-circuit".encode())
    return path


def _write_dfthcsos(root: Path, *, indices=(0, 1), widths=(64, 128)) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for index in indices:
        (root / f"angle_k_{index}.kmb").write_bytes(f"angle-{index}".encode())
    np.savez(
        root / "submission.npz",
        U=np.zeros((1, 1, 76), dtype=np.float64),
        W=np.ones((1, 1, 1), dtype=np.float64),
        H2_I=np.ones((1, 1), dtype=np.float64),
        H1_I=np.array(0.0, dtype=np.float64),
        Hsym_lower=np.zeros(2926, dtype=np.float64),
        tree_edges=np.column_stack(
            (np.arange(75, dtype=np.int64), np.arange(1, 76, dtype=np.int64))
        ),
    )
    return root


def _manifest(task: str, artifact: Path, *, widths=(), status="PASS"):
    digest = _hash_directory(artifact) if artifact.is_dir() else _hash_file(artifact)
    return CandidateManifest(
        benchmark_id=task,
        candidate_id=f"{task.lower()}-candidate",
        artifact_path=artifact,
        artifact_sha256=digest,
        verification_status=status,
        official_run=True,
        full_run=True,
        verifier_sha256="a" * 64,
        verifier_version="official-verifier-test-fixture",
        verifier_exit_code=0,
        official_score={"INVSQRT": 10.0, "DQI": 20.0, "DFTHCSOS": 30.0}[task],
        verified_shots=100,
        angle_qubit_counts=tuple(widths),
        command=("python", "official_verifier.py"),
        verification_parameters={"test_fixture": True},
        resource_metrics={"test_fixture": True},
        source_revision="test-revision",
    )


def _valid_candidates(tmp_path: Path):
    invsqrt = _write_scalar(tmp_path, "invsqrt")
    dqi = _write_scalar(tmp_path, "dqi", ".kmx")
    dfthcsos = _write_dfthcsos(tmp_path / "dfthcsos")
    return {
        "INVSQRT": _manifest("INVSQRT", invsqrt),
        "DQI": _manifest("DQI", dqi),
        "DFTHCSOS": _manifest("DFTHCSOS", dfthcsos, widths=(64, 128)),
    }


def test_builds_exact_three_task_zip_and_report(tmp_path):
    candidates = _valid_candidates(tmp_path)
    output = tmp_path / "out" / "submission.zip"
    result = assemble_submission(
        candidates,
        output,
        reference_costs={"INVSQRT": 10, "DQI": 20, "DFTHCSOS": 30},
    )

    assert output.is_file()
    assert result.aggregate_score == pytest.approx(1.0)
    with zipfile.ZipFile(output) as archive:
        assert sorted(archive.namelist()) == [
            "dfthcsos/angle_k_0.kmb",
            "dfthcsos/angle_k_1.kmb",
            "dfthcsos/submission.npz",
            "dqi.kmx",
            "invsqrt.kmb",
        ]
        assert archive.testzip() is None
    report = json.loads(result.report_path.read_text(encoding="utf-8"))
    assert report["archive_sha256"] == result.archive_sha256
    assert report["candidates"]["DQI"]["candidate_id"] == "dqi-candidate"
    assert result.report_path.read_text(encoding="utf-8").endswith("\\n")
    assert not list(result.report_path.parent.glob(".*.tmp"))


def test_rejects_missing_task(tmp_path):
    candidates = _valid_candidates(tmp_path)
    del candidates["DQI"]
    with pytest.raises(PortfolioBuildError, match="Exactly three"):
        assemble_submission(candidates, tmp_path / "submission.zip")


def test_rejects_failed_or_non_official_receipt(tmp_path):
    candidates = _valid_candidates(tmp_path)
    candidates["DQI"] = _manifest(
        "DQI", candidates["DQI"].artifact_path, status="FAIL"
    )
    with pytest.raises(PortfolioBuildError, match="not verifier-PASS"):
        assemble_submission(candidates, tmp_path / "submission.zip")


def test_rejects_partial_verification(tmp_path):
    candidates = _valid_candidates(tmp_path)
    old = candidates["INVSQRT"]
    candidates["INVSQRT"] = CandidateManifest(
        **{**old.__dict__, "full_run": False}
    )
    with pytest.raises(PortfolioBuildError, match="full official"):
        assemble_submission(candidates, tmp_path / "submission.zip")


def test_rejects_artifact_hash_mismatch(tmp_path):
    candidates = _valid_candidates(tmp_path)
    candidates["INVSQRT"].artifact_path.write_bytes(b"changed-after-verification")
    with pytest.raises(PortfolioBuildError, match="SHA-256 mismatch"):
        assemble_submission(candidates, tmp_path / "submission.zip")


def test_rejects_dfthcsos_angle_index_gap(tmp_path):
    candidates = _valid_candidates(tmp_path)
    artifact = _write_dfthcsos(tmp_path / "gap", indices=(0, 2))
    candidates["DFTHCSOS"] = _manifest(
        "DFTHCSOS", artifact, widths=(64, 64)
    )
    with pytest.raises(PortfolioBuildError, match="contiguous"):
        assemble_submission(candidates, tmp_path / "bad.zip")


def test_rejects_dfthcsos_angle_width_over_128(tmp_path):
    candidates = _valid_candidates(tmp_path)
    artifact = candidates["DFTHCSOS"].artifact_path
    candidates["DFTHCSOS"] = _manifest(
        "DFTHCSOS", artifact, widths=(64, 129)
    )
    with pytest.raises(PortfolioBuildError, match="128"):
        assemble_submission(candidates, tmp_path / "bad.zip")


def test_rejects_npz_missing_required_arrays(tmp_path):
    candidates = _valid_candidates(tmp_path)
    artifact = tmp_path / "bad-npz"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"angle")
    np.savez(artifact / "submission.npz", U=np.eye(2))
    candidates["DFTHCSOS"] = _manifest(
        "DFTHCSOS", artifact, widths=(64,)
    )
    with pytest.raises(PortfolioBuildError, match="missing arrays"):
        assemble_submission(candidates, tmp_path / "bad.zip")


def test_rejects_non_finite_or_object_npz_arrays(tmp_path):
    candidates = _valid_candidates(tmp_path)
    artifact = tmp_path / "nonfinite"
    artifact.mkdir()
    (artifact / "angle_k_0.kmb").write_bytes(b"angle")
    np.savez(
        artifact / "submission.npz",
        U=np.full((1, 1, 76), np.nan),
        W=np.ones((1, 1, 1)),
        H2_I=np.ones((1, 1)),
        H1_I=np.array(0.0),
        Hsym_lower=np.zeros(2926),
        tree_edges=np.column_stack((np.arange(75), np.arange(1, 76))),
    )
    candidates["DFTHCSOS"] = _manifest(
        "DFTHCSOS", artifact, widths=(64,)
    )
    with pytest.raises(PortfolioBuildError, match="NaN or infinity"):
        assemble_submission(candidates, tmp_path / "bad.zip")


def test_rejects_duplicate_angle_index_with_different_extensions(tmp_path):
    candidates = _valid_candidates(tmp_path)
    artifact = tmp_path / "duplicate"
    _write_dfthcsos(artifact, indices=(0,))
    (artifact / "angle_k_0.kmx").write_bytes(b"two")
    candidates["DFTHCSOS"] = _manifest(
        "DFTHCSOS", artifact, widths=(64,)
    )
    with pytest.raises(PortfolioBuildError, match="Duplicate ANGLE"):
        assemble_submission(candidates, tmp_path / "bad.zip")


def test_refuses_overwrite_by_default(tmp_path):
    candidates = _valid_candidates(tmp_path)
    output = tmp_path / "submission.zip"
    output.write_bytes(b"previous-portfolio")
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        assemble_submission(candidates, output)
    assert output.read_bytes() == b"previous-portfolio"


def test_manifest_loader_resolves_relative_paths(tmp_path):
    artifact = _write_scalar(tmp_path, "invsqrt")
    manifest = _manifest("INVSQRT", artifact)
    manifest_path = tmp_path / "invsqrt.json"
    manifest_path.write_text(
        json.dumps(
            {
                "benchmark_id": manifest.benchmark_id,
                "candidate_id": manifest.candidate_id,
                "artifact_path": artifact.name,
                "artifact_sha256": manifest.artifact_sha256,
                "verification_status": manifest.verification_status,
                "official_run": manifest.official_run,
                "full_run": manifest.full_run,
                "verifier_sha256": manifest.verifier_sha256,
                "verifier_version": manifest.verifier_version,
                "verifier_exit_code": manifest.verifier_exit_code,
                "official_score": manifest.official_score,
                "verified_shots": manifest.verified_shots,
            }
        ),
        encoding="utf-8",
    )
    loaded = CandidateManifest.from_dict(
        json.loads(manifest_path.read_text()), base_dir=tmp_path
    )
    assert loaded.artifact_path == artifact


def test_rejects_dfthcsos_factorization_with_wrong_official_shapes(tmp_path):
    candidates = _valid_candidates(tmp_path)
    artifact = tmp_path / "wrong-shape"
    _write_dfthcsos(artifact, indices=(0,))
    np.savez(
        artifact / "submission.npz",
        U=np.zeros((1, 76)),  # Official loader requires (R, B, 76).
        W=np.ones((1, 1, 1)),
        H2_I=np.ones((1, 1)),
        H1_I=np.array(0.0),
        Hsym_lower=np.zeros(2926),
        tree_edges=np.column_stack((np.arange(75), np.arange(1, 76))),
    )
    candidates["DFTHCSOS"] = _manifest("DFTHCSOS", artifact, widths=(64,))
    with pytest.raises(PortfolioBuildError, match="U and W must have shapes"):
        assemble_submission(candidates, tmp_path / "bad.zip")


def test_rejects_dfthcsos_non_integer_tree_edges(tmp_path):
    candidates = _valid_candidates(tmp_path)
    artifact = tmp_path / "float-tree"
    _write_dfthcsos(artifact, indices=(0,))
    np.savez(
        artifact / "submission.npz",
        U=np.zeros((1, 1, 76)),
        W=np.ones((1, 1, 1)),
        H2_I=np.ones((1, 1)),
        H1_I=np.array(0.0),
        Hsym_lower=np.zeros(2926),
        tree_edges=np.zeros((75, 2), dtype=np.float64),
    )
    candidates["DFTHCSOS"] = _manifest("DFTHCSOS", artifact, widths=(64,))
    with pytest.raises(PortfolioBuildError, match="tree_edges must use an integer"):
        assemble_submission(candidates, tmp_path / "bad.zip")


def test_invalid_reference_costs_fail_before_creating_output_directory(tmp_path):
    candidates = _valid_candidates(tmp_path)
    output = tmp_path / "not-created" / "submission.zip"
    with pytest.raises(PortfolioBuildError, match="finite and positive"):
        assemble_submission(
            candidates,
            output,
            reference_costs={"INVSQRT": 1, "DQI": 2, "DFTHCSOS": 0},
        )
    assert not output.parent.exists()
    assert not output.exists()


def test_refuses_symlinked_manifest_sidecar_even_with_overwrite(tmp_path):
    candidates = _valid_candidates(tmp_path)
    output = tmp_path / "submission.zip"
    report = output.with_suffix(".zip.manifest.json")
    outside = tmp_path / "outside.json"
    outside.write_text("keep me", encoding="utf-8")
    try:
        report.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are unavailable")
    with pytest.raises(PortfolioBuildError, match="symlink"):
        assemble_submission(candidates, output, overwrite=True)
    assert outside.read_text(encoding="utf-8") == "keep me"
    assert not output.exists()
