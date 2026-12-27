"""Fetch official Google Quantum AI competition assets using Kaggle CLI.

Credentials are read by Kaggle CLI from its supported local auth sources.
This script never accepts, prints, writes, or commits API tokens.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / COMPETITION_SLUG
MANIFEST_NAME = ".asset-manifest.json"
REQUIRED_ASSETS = (
    "kickmix/kickmix.so",
    "kickmix/LICENSE.txt",
    "verifiers/LICENSE.txt",
    "verifiers/invsqrt/verify_submission_invsqrt.py",
    "verifiers/invsqrt/nr_reference_circuit.py",
    "verifiers/dqi/verify_submission_dqi.py",
    "verifiers/dfthcsos/__init__.py",
    "verifiers/dfthcsos/verify.py",
    "verifiers/dfthcsos/SCORING_README.md",
    "verifiers/dfthcsos/FeMoCo76o113e.fixed_shifts.npz",
    "verifiers/dfthcsos/FeMoCo76o113e.fcidump",
    "verifiers/dfthcsos/scoreinfra/__init__.py",
    "verifiers/dfthcsos/scoreinfra/circuits.py",
    "verifiers/dfthcsos/scoreinfra/costs_prepare.py",
    "verifiers/dfthcsos/scoreinfra/dfthc_math.py",
    "verifiers/dfthcsos/scoreinfra/reference.py",
    "verifiers/dfthcsos/example_submission/angle_k_reference_circuit.py",
    "sample_submission/invsqrt.kmb",
    "sample_submission/dqi.kmb",
    "sample_submission/dfthcsos/submission.npz",
    *(f"sample_submission/dfthcsos/angle_k_{i}.kmb" for i in range(10)),
)


class AssetFetchError(RuntimeError):
    """Raised when competition assets cannot be prepared safely."""


Runner = Callable[..., subprocess.CompletedProcess[str]]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(command: Sequence[str], *, runner: Runner, cwd: Path):
    try:
        result = runner(
            list(command), cwd=cwd, capture_output=True, text=True, check=False
        )
    except FileNotFoundError as exc:
        raise AssetFetchError(
            "Kaggle CLI was not found. Install the current Kaggle CLI and retry."
        ) from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise AssetFetchError(
            f"Kaggle CLI command failed (exit {result.returncode}): "
            f"{' '.join(command[:3])} ...\n{detail[-4000:]}"
        )
    return result


def _inventory(root: Path) -> list[dict[str, object]]:
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise AssetFetchError(f"Downloaded tree contains a symlink: {path}")
        if path.is_file() and path.name != MANIFEST_NAME:
            files.append({
                "path": path.relative_to(root).as_posix(),
                "size_bytes": path.stat().st_size,
                "sha256": _sha256(path),
            })
    return files


def fetch_competition_assets(
    output_dir: Path = DEFAULT_OUTPUT,
    *,
    project_root: Path = ROOT,
    force: bool = False,
    runner: Runner | None = None,
) -> Path:
    """Stage, validate and promote a complete official competition download."""
    run = runner or subprocess.run
    project_root = Path(project_root).resolve()
    output_dir = Path(output_dir).expanduser()
    if not output_dir.is_absolute():
        output_dir = (project_root / output_dir).resolve()
    else:
        output_dir = output_dir.resolve()

    if output_dir == project_root or project_root in output_dir.parents:
        try:
            output_dir.relative_to((project_root / "data").resolve())
        except ValueError as exc:
            raise AssetFetchError(
                "output_dir must be inside the repository data/ directory "
                "or outside the repository"
            ) from exc

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    if output_dir.exists() and not force:
        raise FileExistsError(
            f"Asset directory already exists: {output_dir}. Use --force to refresh; "
            "the previous directory will be preserved as a backup."
        )

    staging = Path(tempfile.mkdtemp(
        prefix=f".{COMPETITION_SLUG}.staging-", dir=output_dir.parent
    ))
    backup = None
    try:
        listing = _run([
            "kaggle", "competitions", "files", COMPETITION_SLUG,
            "--page-size", "200", "--csv", "--quiet",
        ], runner=run, cwd=project_root)
        (staging / "competition-files.csv").write_text(
            listing.stdout or "", encoding="utf-8"
        )

        _run([
            "kaggle", "competitions", "download", COMPETITION_SLUG,
            "--path", str(staging), "--unzip", "--quiet",
        ], runner=run, cwd=project_root)

        missing = [
            item for item in REQUIRED_ASSETS if not (staging / item).is_file()
        ]
        if missing:
            raise AssetFetchError(
                "Download is incomplete; required official assets are missing:\n- "
                + "\n- ".join(missing)
                + "\nInspect competition-files.csv and confirm rule acceptance."
            )

        manifest = {
            "schema_version": 1,
            "competition": COMPETITION_SLUG,
            "source": "Kaggle Competition Data API via Kaggle CLI",
            "downloaded_at": datetime.now(timezone.utc).isoformat(),
            "required_assets": list(REQUIRED_ASSETS),
            "files": _inventory(staging),
            "notes": [
                "Byte hashes establish local integrity, not license compliance.",
                "This directory must remain untracked; repository ignores data/*.",
            ],
        }
        try:
            version = run(
                ["kaggle", "--version"], cwd=project_root,
                capture_output=True, text=True, check=False,
            )
            manifest["kaggle_cli_version"] = (
                (version.stdout or "").strip() if version.returncode == 0 else None
            )
        except (FileNotFoundError, OSError):
            manifest["kaggle_cli_version"] = None
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        if output_dir.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup = output_dir.with_name(
                f"{output_dir.name}.backup-{stamp}-{uuid.uuid4().hex[:8]}"
            )
            os.replace(output_dir, backup)
        try:
            os.replace(staging, output_dir)
        except Exception:
            if backup is not None and backup.exists() and not output_dir.exists():
                os.replace(backup, output_dir)
                backup = None
            raise
        return output_dir
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download and hash the official Google Quantum AI competition assets."
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    try:
        destination = fetch_competition_assets(
            args.output_dir, project_root=ROOT, force=args.force
        )
    except (AssetFetchError, FileExistsError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Assets prepared: {destination}")
    print(f"Integrity manifest: {destination / MANIFEST_NAME}")
    print("Read the bundled licenses before reusing or publishing any asset.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
