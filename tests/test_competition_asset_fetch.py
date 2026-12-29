from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.fetch_competition_assets import (
    AssetFetchError,
    MANIFEST_NAME,
    REQUIRED_ASSETS,
    fetch_competition_assets,
)


def _fake_runner_factory(*, omit: str | None = None, fail_on: str | None = None):
    calls = []

    def fake_runner(command, **kwargs):
        calls.append(command)
        joined = " ".join(command)
        if fail_on and fail_on in joined:
            return SimpleNamespace(returncode=1, stdout="", stderr="simulated Kaggle error")
        if command[1:3] == ["competitions", "files"]:
            return SimpleNamespace(returncode=0, stdout="name,size\nkickmix/kickmix.so,100\n", stderr="")
        if command[1:3] == ["competitions", "download"]:
            stage = Path(command[command.index("--path") + 1])
            for relative in REQUIRED_ASSETS:
                if relative == omit:
                    continue
                target = stage / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(("fixture:" + relative).encode())
            return SimpleNamespace(returncode=0, stdout="downloaded", stderr="")
        if command == ["kaggle", "--version"]:
            return SimpleNamespace(returncode=0, stdout="Kaggle CLI test-version", stderr="")
        raise AssertionError(f"Unexpected command: {command}")

    fake_runner.calls = calls
    return fake_runner


def test_downloads_official_assets_and_records_hashes(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    output = project / "data" / "competition"

    result = fetch_competition_assets(
        output,
        project_root=project,
        runner=_fake_runner_factory(),
    )

    assert result == output
    manifest = json.loads((output / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["competition"] == "google-verifiable-quantum-circuit-compilation"
    assert manifest["kaggle_cli_version"] == "Kaggle CLI test-version"
    assert {item["path"] for item in manifest["files"]} >= set(REQUIRED_ASSETS)
    assert (output / "sample_submission/dqi.kmb").is_file()


def test_incomplete_download_is_never_promoted(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    output = project / "data" / "competition"
    runner = _fake_runner_factory(
        omit="verifiers/dfthcsos/scoreinfra/costs_prepare.py"
    )

    with pytest.raises(AssetFetchError, match="required official assets are missing"):
        fetch_competition_assets(output, project_root=project, runner=runner)

    assert not output.exists()


def test_force_refresh_preserves_old_dataset_as_backup(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    output = project / "data" / "competition"
    output.mkdir(parents=True)
    (output / "old.txt").write_text("keep me", encoding="utf-8")

    fetch_competition_assets(
        output, project_root=project, force=True,
        runner=_fake_runner_factory(),
    )

    backups = list(output.parent.glob("competition.backup-*"))
    assert len(backups) == 1
    assert (backups[0] / "old.txt").read_text(encoding="utf-8") == "keep me"
    assert (output / MANIFEST_NAME).is_file()


def test_rejects_output_path_inside_source_tree(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    with pytest.raises(AssetFetchError, match="inside the repository data"):
        fetch_competition_assets(
            project / "docs", project_root=project,
            runner=_fake_runner_factory(),
        )


def test_kaggle_cli_error_does_not_promote_staging_directory(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    output = project / "data" / "competition"

    with pytest.raises(AssetFetchError, match="Kaggle CLI command failed"):
        fetch_competition_assets(
            output, project_root=project,
            runner=_fake_runner_factory(fail_on="competitions files"),
        )

    assert not output.exists()


def test_existing_directory_requires_explicit_force(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    output = project / "data" / "competition"
    output.mkdir(parents=True)
    with pytest.raises(FileExistsError, match="Use --force"):
        fetch_competition_assets(
            output, project_root=project, runner=_fake_runner_factory()
        )
