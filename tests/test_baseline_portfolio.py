from __future__ import annotations

import hashlib
import json
import stat
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from evaluation.verifier_adapter import VerificationResult, VerificationStatus
from scripts import run_baseline_portfolio as workflow
from submission import receipts
from submission.portfolio import _artifact_hash


class FakeAdapter:
    def __init__(self, *, fail_stage=None, fail_task=None):
        self.calls = []
        self.fail_stage = fail_stage
        self.fail_task = fail_task

    def run(self, request):
        task = request.benchmark_id
        stage = "baseline" if request.candidate_id.startswith("baseline-reference") else "package"
        self.calls.append((stage, task, Path(request.candidate_artifact)))
        score = {"INVSQRT": 10.0, "DQI": 20.0, "DFTHCSOS": 30.0}[task]
        shots = {"INVSQRT": 100, "DQI": 200, "DFTHCSOS": 300}[task]
        fail = self.fail_stage == stage and self.fail_task == task
        status = VerificationStatus.FAIL if fail else VerificationStatus.PASS
        payload = {
            "status": "PASS" if not fail else "FAIL",
            "score": score,
            "verified_shots": shots,
            "num_circuits": 10 if task == "DFTHCSOS" else 1,
            "submission_sha256": "a" * 64,
            "resources": {"angles_qubits": 64},
            "metrics": {"error_1": 0.001, "error_2": 0.002},
        }
        return VerificationResult(
            benchmark_id=task,
            candidate_id=request.candidate_id,
            status=status,
            official_score=score,
            verified_shots=shots,
            resource_metrics={"fixture": True},
            circuit_sha256=_artifact_hash(Path(request.candidate_artifact)),
            verifier_exit_code=0 if not fail else 1,
            verification_parameters={"fixture_shots": shots},
            runtime_seconds=1.0,
            peak_memory_kb=128,
            stdout=json.dumps(payload),
            stderr="fixture stderr",
            error=None if not fail else "fixture verifier failure",
            official_run=True,
            command=("fake-official-verifier", task),
        )


def _fixtures(tmp_path, monkeypatch):
    official_root = tmp_path / "official"
    kickmix = official_root / "kickmix"
    kickmix.mkdir(parents=True)
    (kickmix / "kickmix.so").write_bytes(b"fake-kickmix-runtime")

    definitions = {}
    samples = official_root / "sample_submission"
    samples.mkdir()
    for task, filename in (("INVSQRT", "invsqrt.kmb"), ("DQI", "dqi.kmb")):
        artifact = samples / filename
        artifact.write_bytes(f"{task}-baseline-circuit".encode())
        verifier = official_root / "verifiers" / task.lower() / "verify.py"
        verifier.parent.mkdir(parents=True, exist_ok=True)
        verifier.write_text(f"# {task} verifier fixture\n", encoding="utf-8")
        definitions[task] = SimpleNamespace(
            benchmark_id=task,
            verifier_path=f"official/verifiers/{task.lower()}/verify.py",
            baseline=SimpleNamespace(
                reference_artifact=(
                    f"data/{workflow.COMPETITION_SLUG}/sample_submission/{filename}"
                ),
                reference_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
                official_score={"INVSQRT": 10.0, "DQI": 20.0}[task],
                resource_metrics={"verified_shots": {"INVSQRT": 100, "DQI": 200}[task]},
            ),
        )

    dfth = samples / "dfthcsos"
    dfth.mkdir()
    for index in range(10):
        (dfth / f"angle_k_{index}.kmb").write_bytes(f"angle-{index}".encode())
    np.savez(
        dfth / "submission.npz",
        U=np.zeros((1, 1, 76)),
        W=np.ones((1, 1, 1)),
        H2_I=np.ones((1, 1)),
        H1_I=np.array(0.0),
        Hsym_lower=np.zeros(2926),
        tree_edges=np.column_stack((np.arange(75), np.arange(1, 76))),
    )
    verifier = official_root / "verifiers" / "dfthcsos" / "verify.py"
    verifier.parent.mkdir(parents=True, exist_ok=True)
    verifier.write_text("# DFTHCSOS verifier fixture\n", encoding="utf-8")
    definitions["DFTHCSOS"] = SimpleNamespace(
        benchmark_id="DFTHCSOS",
        verifier_path="official/verifiers/dfthcsos/verify.py",
        baseline=SimpleNamespace(
            reference_artifact=(
                f"data/{workflow.COMPETITION_SLUG}/sample_submission/dfthcsos"
            ),
            reference_sha256="not-applicable-directory-reference",
            official_score=30.0,
            resource_metrics={"verified_shots": 300, "number_of_angle_circuits": 10},
        ),
    )

    required_assets = [
        "kickmix/kickmix.so",
        "sample_submission/invsqrt.kmb",
        "sample_submission/dqi.kmb",
        "sample_submission/dfthcsos/submission.npz",
        *(f"sample_submission/dfthcsos/angle_k_{index}.kmb" for index in range(10)),
        "verifiers/invsqrt/verify.py",
        "verifiers/dqi/verify.py",
        "verifiers/dfthcsos/verify.py",
    ]
    monkeypatch.setattr(workflow, "REQUIRED_ASSETS", tuple(required_assets))
    inventory = []
    for path in sorted(official_root.rglob("*")):
        if path.is_file() and path.name != workflow.MANIFEST_NAME:
            inventory.append(
                {
                    "path": path.relative_to(official_root).as_posix(),
                    "size_bytes": path.stat().st_size,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
    asset_manifest = {
        "schema_version": 1,
        "competition": workflow.COMPETITION_SLUG,
        "source": "synthetic test fixture",
        "required_assets": required_assets,
        "files": inventory,
    }
    (official_root / workflow.MANIFEST_NAME).write_text(
        json.dumps(asset_manifest, sort_keys=True), encoding="utf-8"
    )

    monkeypatch.setenv("Q_OPTIMUS_KICKMIX_PATH", str(kickmix))
    monkeypatch.delenv("Q_OPTIMUS_WSL_PYTHON", raising=False)
    monkeypatch.setattr(workflow, "list_benchmarks", lambda: tuple(definitions.values()))
    monkeypatch.setattr(
        receipts,
        "get_benchmark",
        lambda task: definitions[task.upper()],
    )
    monkeypatch.setattr(
        receipts,
        "_official_dfthcsos_submission_sha256",
        lambda *args, **kwargs: "a" * 64,
    )

    class FakeCircuit:
        @staticmethod
        def from_file(path, *, format):
            assert Path(path).suffix[1:] == format
            return SimpleNamespace(num_qubits=64)

    monkeypatch.setitem(sys.modules, "kickmix", SimpleNamespace(Circuit=FakeCircuit))
    repository_root = tmp_path / "repo"
    (repository_root / "benchmarks").mkdir(parents=True)
    return official_root, repository_root


def test_baseline_portfolio_verifies_repackages_and_reverifies_all_tasks(
    tmp_path, monkeypatch
):
    official_root, repository_root = _fixtures(tmp_path, monkeypatch)
    adapter = FakeAdapter()
    output_dir = tmp_path / "run"

    report = workflow.run_baseline_portfolio(
        official_root=official_root,
        output_dir=output_dir,
        repository_root=repository_root,
        authorize_official_verification=True,
        use_wsl_runner=False,
        adapter=adapter,
    )

    assert report["status"] == "BASELINE_ZIP_FULL_REVERIFICATION_PASS"
    assert report["portfolio_score"] == pytest.approx(1.0)
    assert len(report["baseline_verifications"]) == 3
    assert len(report["package_verifications"]) == 3
    assert [task for _, task, _ in adapter.calls] == [
        "INVSQRT", "DQI", "DFTHCSOS", "INVSQRT", "DQI", "DFTHCSOS"
    ]
    archive = output_dir / "submission.zip"
    assert archive.is_file()
    assert json.loads(
        (output_dir / "baseline-portfolio-report.json").read_text(encoding="utf-8")
    )["status"] == "BASELINE_ZIP_FULL_REVERIFICATION_PASS"
    for task in ("invsqrt", "dqi", "dfthcsos"):
        receipt = output_dir / "receipts" / f"{task}.json"
        assert receipt.is_file()
        assert Path(str(receipt) + ".stdout.log").is_file()
        assert Path(str(receipt) + ".stderr.log").is_file()


def test_baseline_portfolio_requires_explicit_authorization(tmp_path):
    with pytest.raises(PermissionError, match="requires authorize_official_verification"):
        workflow.run_baseline_portfolio(
            official_root=tmp_path / "official",
            output_dir=tmp_path / "not-created",
            repository_root=tmp_path,
            authorize_official_verification=False,
        )
    assert not (tmp_path / "not-created").exists()


def test_missing_assets_write_not_ready_report_without_running_verifiers(tmp_path):
    adapter = FakeAdapter()
    output_dir = tmp_path / "not-ready"
    report = workflow.run_baseline_portfolio(
        official_root=tmp_path / "missing-official",
        output_dir=output_dir,
        repository_root=tmp_path,
        authorize_official_verification=True,
        use_wsl_runner=False,
        adapter=adapter,
    )
    assert report["status"] == "NOT_READY"
    assert "competition assets" in report["error"].lower()
    assert adapter.calls == []
    assert (output_dir / "baseline-portfolio-report.json").is_file()
    assert not (output_dir / "submission.zip").exists()


def test_failed_reference_verification_prevents_zip_assembly(tmp_path, monkeypatch):
    official_root, repository_root = _fixtures(tmp_path, monkeypatch)
    adapter = FakeAdapter(fail_stage="baseline", fail_task="DQI")
    output_dir = tmp_path / "failed-baseline"
    report = workflow.run_baseline_portfolio(
        official_root=official_root,
        output_dir=output_dir,
        repository_root=repository_root,
        authorize_official_verification=True,
        use_wsl_runner=False,
        adapter=adapter,
    )
    assert report["status"] == "BASELINE_VERIFICATION_FAILED"
    assert not (output_dir / "submission.zip").exists()


def test_failed_packaged_reverification_prevents_final_pass(tmp_path, monkeypatch):
    official_root, repository_root = _fixtures(tmp_path, monkeypatch)

    class FailOnlyPackagedDqi(FakeAdapter):
        def run(self, request):
            task = request.benchmark_id
            stage = "baseline" if request.candidate_id.startswith("baseline-reference") else "package"
            if stage == "package" and task == "DQI":
                return self._failed(request)
            return super().run(request)

        def _failed(self, request):
            result = super().run(request)
            return VerificationResult(
                **{
                    **result.__dict__,
                    "status": VerificationStatus.FAIL,
                    "verifier_exit_code": 1,
                    "error": "packaged DQI verifier failure",
                }
            )

    adapter = FailOnlyPackagedDqi()
    output_dir = tmp_path / "failed-package"
    report = workflow.run_baseline_portfolio(
        official_root=official_root,
        output_dir=output_dir,
        repository_root=repository_root,
        authorize_official_verification=True,
        use_wsl_runner=False,
        adapter=adapter,
    )
    assert report["status"] == "PACKAGE_REVERIFICATION_FAILED"
    assert (output_dir / "submission.zip").is_file()
    assert report["failures"]


def test_partial_reference_pass_does_not_create_full_run_receipt(tmp_path, monkeypatch):
    official_root, repository_root = _fixtures(tmp_path, monkeypatch)

    class PartialReferenceDqi(FakeAdapter):
        def run(self, request):
            result = super().run(request)
            if (
                request.candidate_id.startswith("baseline-reference")
                and request.benchmark_id == "DQI"
            ):
                return VerificationResult(
                    **{**result.__dict__, "verified_shots": result.verified_shots - 1}
                )
            return result

    output_dir = tmp_path / "partial-reference"
    report = workflow.run_baseline_portfolio(
        official_root=official_root,
        output_dir=output_dir,
        repository_root=repository_root,
        authorize_official_verification=True,
        use_wsl_runner=False,
        adapter=PartialReferenceDqi(),
    )
    assert report["status"] == "BASELINE_VERIFICATION_FAILED"
    assert not (output_dir / "receipts" / "dqi.json").exists()
    assert not (output_dir / "submission.zip").exists()


def test_partial_package_pass_does_not_count_as_final_portfolio_pass(tmp_path, monkeypatch):
    official_root, repository_root = _fixtures(tmp_path, monkeypatch)

    class PartialPackageDqi(FakeAdapter):
        def run(self, request):
            result = super().run(request)
            if (
                request.candidate_id.startswith("baseline-zip-recheck")
                and request.benchmark_id == "DQI"
            ):
                return VerificationResult(
                    **{**result.__dict__, "verified_shots": result.verified_shots - 1}
                )
            return result

    output_dir = tmp_path / "partial-package"
    report = workflow.run_baseline_portfolio(
        official_root=official_root,
        output_dir=output_dir,
        repository_root=repository_root,
        authorize_official_verification=True,
        use_wsl_runner=False,
        adapter=PartialPackageDqi(),
    )
    assert report["status"] == "PACKAGE_REVERIFICATION_FAILED"
    assert report["portfolio_score"] is None
    assert (output_dir / "submission.zip").is_file()


@pytest.mark.parametrize("member", ["../outside.txt", "C:/outside.txt", "nested/../../outside.txt"])
def test_safe_extract_rejects_zip_path_traversal(tmp_path, member):
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr(member, b"must not escape")
    destination = tmp_path / "extract"
    destination.mkdir()

    with pytest.raises(workflow.BaselinePortfolioError, match="Unsafe ZIP member"):
        workflow._safe_extract_archive(archive, destination, (member,))
    assert not (tmp_path / "outside.txt").exists()


def test_safe_extract_rejects_symlink_zip_entries(tmp_path):
    archive = tmp_path / "symlink.zip"
    info = zipfile.ZipInfo("payload.kmb")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr(info, "../outside.kmb")
    destination = tmp_path / "extract"
    destination.mkdir()

    with pytest.raises(workflow.BaselinePortfolioError, match="Unsafe ZIP member"):
        workflow._safe_extract_archive(archive, destination, ("payload.kmb",))
    assert not (tmp_path / "outside.kmb").exists()


def test_package_round_trip_fails_if_official_dfthcsos_hash_changes(
    tmp_path, monkeypatch
):
    official_root, repository_root = _fixtures(tmp_path, monkeypatch)
    calls = 0

    def changing_hash(*args, **kwargs):
        nonlocal calls
        calls += 1
        return "a" * 64 if calls == 1 else "b" * 64

    monkeypatch.setattr(receipts, "_official_dfthcsos_submission_sha256", changing_hash)
    output_dir = tmp_path / "changed-official-hash"
    report = workflow.run_baseline_portfolio(
        official_root=official_root,
        output_dir=output_dir,
        repository_root=repository_root,
        authorize_official_verification=True,
        use_wsl_runner=False,
        adapter=FakeAdapter(),
    )
    assert report["status"] == "PACKAGE_REVERIFICATION_FAILED"
    assert any("submission_sha256" in failure for failure in report["failures"])
    dfth_row = next(
        row for row in report["package_verifications"]
        if row["benchmark_id"] == "DFTHCSOS"
    )
    assert dfth_row["official_submission_hash_status"] == "ERROR"


def test_asset_manifest_rejects_modified_official_file(tmp_path, monkeypatch):
    official_root, _ = _fixtures(tmp_path, monkeypatch)
    artifact = official_root / "sample_submission" / "invsqrt.kmb"
    artifact.write_bytes(b"changed after asset download")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        workflow._verify_downloaded_asset_manifest(official_root)


def test_asset_manifest_rejects_unlisted_extra_file(tmp_path, monkeypatch):
    official_root, _ = _fixtures(tmp_path, monkeypatch)
    (official_root / "unlisted.bin").write_bytes(b"not in the download manifest")
    with pytest.raises(ValueError, match="unlisted files"):
        workflow._verify_downloaded_asset_manifest(official_root)


def test_asset_manifest_rejects_traversal_paths(tmp_path, monkeypatch):
    official_root, _ = _fixtures(tmp_path, monkeypatch)
    manifest_path = official_root / workflow.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0]["path"] = "../outside.bin"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="not canonical"):
        workflow._verify_downloaded_asset_manifest(official_root)


def test_asset_manifest_requires_the_fetchers_exact_required_asset_contract(
    tmp_path, monkeypatch
):
    official_root, _ = _fixtures(tmp_path, monkeypatch)
    manifest_path = official_root / workflow.MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["required_assets"].pop()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="required_assets does not match"):
        workflow._verify_downloaded_asset_manifest(official_root)
