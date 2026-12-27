"""Create content-bound candidate receipts from official verifier results.

The JSON receipt is provenance, not a cryptographic signature. This writer
requires a typed PASS result from VerifierAdapter, binds it to the registered
official verifier and exact artifact bytes, retains raw logs, and requires the
caller to assert that the verifier used its complete official workload.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

from benchmarks.registry import get_benchmark
from evaluation.verifier_adapter import (
    VerificationResult,
    VerificationStatus,
    _resolve_wsl_python,
    _to_wsl_path,
)
from submission.portfolio import _artifact_hash


_ANGLE_PATTERN = re.compile(r"^angle_k_(\d+)\.(kmb|kmx)$")


class CandidateReceiptError(ValueError):
    """Raised when a verifier result cannot safely produce a PASS receipt."""


def _absolute_without_symlinks(path: Path, *, label: str) -> Path:
    raw = Path(path).expanduser()
    if ".." in raw.parts:
        raise CandidateReceiptError(f"{label} path must not contain parent traversal: {raw}")
    absolute = Path(os.path.abspath(raw))
    for component in (absolute, *absolute.parents):
        if component.is_symlink():
            raise CandidateReceiptError(f"{label} path contains a symlink: {component}")
    return absolute


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_text(path: Path, content: str, *, overwrite: bool) -> None:
    path = _absolute_without_symlinks(path, label="Verifier log")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite verifier log: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _atomic_json(path: Path, payload: Mapping[str, Any], *, overwrite: bool) -> None:
    path = _absolute_without_symlinks(path, label="Candidate receipt")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite candidate receipt: {path}")
    # Validate JSON serializability before creating the output directory.
    serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _registered_verifier_path(
    benchmark_id: str, official_root: Path, verifier_path: Path
) -> Path:
    definition = get_benchmark(benchmark_id)
    root = _absolute_without_symlinks(official_root, label="Official asset root")
    if not root.is_dir():
        raise FileNotFoundError(f"Official asset root is missing: {root}")

    relative = Path(definition.verifier_path)
    if relative.parts and relative.parts[0] == "official":
        relative = Path(*relative.parts[1:])
    expected = _absolute_without_symlinks(root / relative, label="Registered verifier")
    supplied = _absolute_without_symlinks(
        verifier_path if Path(verifier_path).is_absolute() else root / verifier_path,
        label="Verifier",
    )
    if supplied != expected:
        raise CandidateReceiptError(
            f"Verifier path does not match the benchmark registry: expected {expected}, got {supplied}"
        )
    if not supplied.is_file() or supplied.stat().st_size <= 0:
        raise FileNotFoundError(f"Registered official verifier is missing or empty: {supplied}")
    return supplied


def _json_stdout(stdout: str) -> dict[str, Any]:
    """Find the last complete JSON object emitted amid verifier log text."""
    decoder = json.JSONDecoder()
    payload: dict[str, Any] | None = None
    parsed_end = -1
    for index, character in enumerate(stdout):
        if character != "{":
            continue
        try:
            value, length = decoder.raw_decode(stdout[index:])
        except json.JSONDecodeError:
            continue
        end = index + length
        if isinstance(value, dict) and end > parsed_end:
            payload = value
            parsed_end = end
    if payload is None:
        raise CandidateReceiptError("Verifier stdout does not contain a complete JSON result")
    return payload


def _angle_circuit_paths(artifact: Path) -> list[Path]:
    circuits: dict[int, Path] = {}
    for child in artifact.iterdir():
        if child.name == "submission.npz":
            continue
        match = _ANGLE_PATTERN.fullmatch(child.name)
        if match is None or child.is_symlink() or not child.is_file():
            raise CandidateReceiptError(
                f"Unexpected or unsafe DFTHCSOS artifact item: {child.name}"
            )
        index = int(match.group(1))
        if index in circuits:
            raise CandidateReceiptError(f"Duplicate ANGLE circuit index: {index}")
        circuits[index] = child

    indices = sorted(circuits)
    if not indices or indices != list(range(len(indices))):
        raise CandidateReceiptError(
            f"DFTHCSOS ANGLE indices must be contiguous from zero; found {indices}"
        )
    return [circuits[index] for index in indices]


def _measure_dfthcsos_angle_qubits(
    artifact: Path,
    *,
    official_root: Path,
    use_wsl_runner: bool | None,
) -> tuple[int, ...]:
    """Read each ANGLE file with the configured native or WSL KickMix runtime."""
    paths = _angle_circuit_paths(artifact)
    use_wsl = os.name == "nt" if use_wsl_runner is None else use_wsl_runner

    if use_wsl:
        kickmix_path = Path(
            os.environ.get(
                "Q_OPTIMUS_KICKMIX_PATH", str(official_root / "kickmix")
            )
        ).expanduser().resolve()
        code = (
            "import json,sys,kickmix as km; "
            "print(json.dumps([int(km.Circuit.from_file(p, "
            "format=p.rsplit('.',1)[-1]).num_qubits) for p in sys.argv[1:]]))"
        )
        command = [
            "wsl.exe",
            "-e",
            "env",
            f"PYTHONPATH={_to_wsl_path(kickmix_path)}",
            _resolve_wsl_python(),
            "-c",
            code,
            *[_to_wsl_path(path) for path in paths],
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
                timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CandidateReceiptError(
                f"Unable to measure DFTHCSOS ANGLE widths in WSL: {exc}"
            ) from exc
        if completed.returncode != 0:
            raise CandidateReceiptError(
                "WSL KickMix ANGLE-width measurement failed: "
                f"{completed.stderr.strip() or completed.stdout.strip()}"
            )
        try:
            widths_raw = json.loads(completed.stdout.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError) as exc:
            raise CandidateReceiptError(
                "WSL KickMix ANGLE-width measurement did not emit JSON"
            ) from exc
        if not isinstance(widths_raw, list) or len(widths_raw) != len(paths):
            raise CandidateReceiptError(
                "WSL KickMix ANGLE-width result does not cover every circuit"
            )
        widths = tuple(int(value) for value in widths_raw)
    else:
        kickmix_path = Path(
            os.environ.get(
                "Q_OPTIMUS_KICKMIX_PATH", str(official_root / "kickmix")
            )
        ).expanduser().resolve()
        kickmix_text = str(kickmix_path)
        if kickmix_text not in sys.path:
            sys.path.insert(0, kickmix_text)
        try:
            import kickmix as km
        except ImportError as exc:
            raise CandidateReceiptError(
                "KickMix is required to measure each DFTHCSOS ANGLE circuit width"
            ) from exc
        widths = tuple(
            int(km.Circuit.from_file(str(path), format=path.suffix[1:]).num_qubits)
            for path in paths
        )

    if any(width <= 0 or width > 128 for width in widths):
        raise CandidateReceiptError(
            f"Every official DFTHCSOS ANGLE circuit must use 1–128 qubits; measured {widths}"
        )
    return widths


def _official_dfthcsos_submission_sha256(
    artifact: Path,
    *,
    official_root: Path,
    use_wsl_runner: bool | None,
) -> str:
    """Recompute the official verifier's canonical circuits+NPZ submission hash."""
    use_wsl = os.name == "nt" if use_wsl_runner is None else use_wsl_runner
    verifier_root = Path(official_root).expanduser().resolve() / "verifiers"
    kickmix_root = Path(
        os.environ.get(
            "Q_OPTIMUS_KICKMIX_PATH",
            str(Path(official_root).expanduser().resolve() / "kickmix"),
        )
    ).expanduser().resolve()

    if use_wsl:
        python_path = _resolve_wsl_python()
        search_path = (
            f"{_to_wsl_path(verifier_root)}:"
            f"{_to_wsl_path(kickmix_root)}"
        )
        code = (
            "import json,sys; from pathlib import Path; "
            "from dfthcsos.verify import load_circuits,load_tree_edges,submission_sha256; "
            "root=Path(sys.argv[1]); circuits=load_circuits(root,format='auto'); "
            "edges=load_tree_edges(None,root); "
            "print(json.dumps({'submission_sha256':submission_sha256("
            "circuits,root/'submission.npz',edges)}))"
        )
        command = [
            "wsl.exe",
            "-e",
            "env",
            f"PYTHONPATH={search_path}",
            python_path,
            "-c",
            code,
            _to_wsl_path(artifact),
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
                timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CandidateReceiptError(
                f"Unable to recompute official DFTHCSOS submission hash in WSL: {exc}"
            ) from exc
        if completed.returncode != 0:
            raise CandidateReceiptError(
                "WSL official DFTHCSOS submission-hash recomputation failed: "
                f"{completed.stderr.strip() or completed.stdout.strip()}"
            )
        try:
            payload = json.loads(completed.stdout.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError) as exc:
            raise CandidateReceiptError(
                "WSL official DFTHCSOS submission-hash recomputation did not emit JSON"
            ) from exc
        digest = payload.get("submission_sha256") if isinstance(payload, dict) else None
    else:
        verifier_text = str(verifier_root)
        kickmix_text = str(kickmix_root)
        for entry in (verifier_text, kickmix_text):
            if entry not in sys.path:
                sys.path.insert(0, entry)
        try:
            from dfthcsos.verify import (
                load_circuits,
                load_tree_edges,
                submission_sha256,
            )
            circuits = load_circuits(artifact, format="auto")
            edges = load_tree_edges(None, artifact)
            digest = submission_sha256(
                circuits, artifact / "submission.npz", edges
            )
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            raise CandidateReceiptError(
                f"Unable to recompute official DFTHCSOS submission hash: {exc}"
            ) from exc

    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise CandidateReceiptError(
            "Official DFTHCSOS verifier did not produce a valid submission SHA-256"
        )
    return digest.lower()


def write_candidate_receipt(
    result: VerificationResult,
    *,
    artifact_path: Path,
    verifier_path: Path,
    official_root: Path,
    output_path: Path,
    full_run: bool,
    source_revision: str | None = None,
    use_wsl_runner: bool | None = None,
    overwrite: bool = False,
) -> Path:
    """Persist raw verifier logs and a PASS receipt bound to the exact inputs.

    `full_run=True` is an explicit assertion by the caller that the request used
    the complete benchmark workload. The result itself must be a typed,
    official VerifierAdapter PASS with zero exit code. This function does not
    turn local tests, structural validation, or partial runs into PASS.
    """
    if not isinstance(result, VerificationResult):
        raise TypeError("result must be a VerificationResult returned by VerifierAdapter")
    if result.status is not VerificationStatus.PASS:
        raise CandidateReceiptError(
            f"Only an official verifier PASS can produce a candidate receipt; got {result.status}"
        )
    if result.official_run is not True:
        raise CandidateReceiptError("VerificationResult is not marked as an official run")
    if full_run is not True:
        raise CandidateReceiptError("A full official workload must be explicitly asserted")
    if isinstance(result.verifier_exit_code, bool) or result.verifier_exit_code != 0:
        raise CandidateReceiptError("Official verifier exit code must be zero")
    if not isinstance(result.benchmark_id, str) or not result.benchmark_id.strip():
        raise CandidateReceiptError("Verifier result has no benchmark identity")
    if not isinstance(result.candidate_id, str) or not result.candidate_id.strip():
        raise CandidateReceiptError("Verifier result has no candidate identity")
    if (
        isinstance(result.official_score, bool)
        or not isinstance(result.official_score, (int, float))
        or not math.isfinite(float(result.official_score))
        or float(result.official_score) <= 0
    ):
        raise CandidateReceiptError("Official verifier score must be finite and positive")
    if (
        isinstance(result.verified_shots, bool)
        or not isinstance(result.verified_shots, int)
        or result.verified_shots <= 0
    ):
        raise CandidateReceiptError("Official verifier must report a positive shot count")
    if not isinstance(result.circuit_sha256, str) or not re.fullmatch(
        r"[0-9a-fA-F]{64}", result.circuit_sha256
    ):
        raise CandidateReceiptError("Verifier result must contain the artifact SHA-256")
    if not isinstance(result.stdout, str) or not isinstance(result.stderr, str):
        raise CandidateReceiptError("Verifier stdout and stderr must be preserved as text")

    task = result.benchmark_id.upper()
    benchmark = get_benchmark(task)
    expected_shots = benchmark.baseline.resource_metrics.get("verified_shots")
    if (
        isinstance(expected_shots, bool)
        or not isinstance(expected_shots, int)
        or expected_shots <= 0
        or result.verified_shots != expected_shots
    ):
        raise CandidateReceiptError(
            f"{task} receipt requires the registered full-run shot count "
            f"{expected_shots}; verifier reported {result.verified_shots}"
        )

    artifact = _absolute_without_symlinks(artifact_path, label="Candidate artifact")
    actual_artifact_sha256 = _artifact_hash(artifact)
    if actual_artifact_sha256 != result.circuit_sha256.lower():
        raise CandidateReceiptError(
            "Verifier result artifact SHA-256 does not match the current artifact bytes: "
            f"result={result.circuit_sha256}, current={actual_artifact_sha256}"
        )

    verifier = _registered_verifier_path(task, official_root, verifier_path)
    verifier_sha256 = _sha256_file(verifier)
    angle_qubit_counts: tuple[int, ...] = ()
    official_submission_sha256: str | None = None
    resource_metrics: dict[str, Any] = dict(result.resource_metrics or {})

    if task == "DFTHCSOS":
        angle_qubit_counts = _measure_dfthcsos_angle_qubits(
            artifact,
            official_root=Path(official_root).expanduser().resolve(),
            use_wsl_runner=use_wsl_runner,
        )
        official_submission_sha256 = _official_dfthcsos_submission_sha256(
            artifact,
            official_root=Path(official_root).expanduser().resolve(),
            use_wsl_runner=use_wsl_runner,
        )
        expected_circuits = benchmark.baseline.resource_metrics.get(
            "number_of_angle_circuits"
        )
        if (
            isinstance(expected_circuits, bool)
            or not isinstance(expected_circuits, int)
            or expected_circuits <= 0
            or len(angle_qubit_counts) != expected_circuits
        ):
            raise CandidateReceiptError(
                "DFTHCSOS ANGLE circuit count does not match the registered "
                f"full-run structure: expected {expected_circuits}, "
                f"measured {len(angle_qubit_counts)}"
            )
        payload = _json_stdout(result.stdout)
        if str(payload.get("status", "")).upper() != "PASS":
            raise CandidateReceiptError("DFTHCSOS stdout does not contain an official PASS")
        reported_score = payload.get("score")
        reported_shots = payload.get("verified_shots")
        if (
            isinstance(reported_score, bool)
            or not isinstance(reported_score, (int, float))
            or not math.isfinite(float(reported_score))
            or not math.isclose(
                float(reported_score), float(result.official_score), rel_tol=1e-12, abs_tol=0.0
            )
        ):
            raise CandidateReceiptError(
                "DFTHCSOS stdout score disagrees with the normalized verifier result"
            )
        if reported_shots != result.verified_shots:
            raise CandidateReceiptError(
                "DFTHCSOS stdout shot count disagrees with the normalized verifier result"
            )
        raw_resources = payload.get("resources")
        if not isinstance(raw_resources, dict):
            raise CandidateReceiptError("DFTHCSOS verifier output has no resource breakdown")
        measured_max = max(angle_qubit_counts)
        reported_max = raw_resources.get("angles_qubits")
        if (
            isinstance(reported_max, bool)
            or not isinstance(reported_max, (int, float))
            or not math.isfinite(float(reported_max))
            or not float(reported_max).is_integer()
        ):
            raise CandidateReceiptError("DFTHCSOS verifier output has no integer ANGLE qubit measurement")
        if int(reported_max) != measured_max:
            raise CandidateReceiptError(
                "KickMix per-circuit widths disagree with the official verifier: "
                f"measured max={measured_max}, reported max={reported_max}"
            )
        reported_submission_sha256 = payload.get("submission_sha256")
        if (
            not isinstance(reported_submission_sha256, str)
            or reported_submission_sha256.lower() != official_submission_sha256
        ):
            raise CandidateReceiptError(
                "Raw official DFTHCSOS submission_sha256 does not match the "
                "independently recomputed canonical submission hash"
            )
        reported_circuits = payload.get("num_circuits")
        if (
            isinstance(reported_circuits, bool)
            or not isinstance(reported_circuits, int)
            or reported_circuits != len(angle_qubit_counts)
        ):
            raise CandidateReceiptError(
                "KickMix circuit count disagrees with the official verifier output"
            )
        resource_metrics = {
            "official_resources": raw_resources,
            "official_metrics": payload.get("metrics", {}),
            "angle_qubit_counts": list(angle_qubit_counts),
        }

    receipt = Path(output_path).expanduser()
    receipt = _absolute_without_symlinks(receipt, label="Candidate receipt")
    stdout_path = Path(str(receipt) + ".stdout.log")
    stderr_path = Path(str(receipt) + ".stderr.log")
    stdout_path = _absolute_without_symlinks(stdout_path, label="Verifier stdout log")
    stderr_path = _absolute_without_symlinks(stderr_path, label="Verifier stderr log")
    output_paths = (receipt, stdout_path, stderr_path)
    if not overwrite:
        existing = [path for path in output_paths if path.exists()]
        if existing:
            raise FileExistsError(
                "Refusing to overwrite verifier evidence: "
                + ", ".join(str(path) for path in existing)
            )

    stdout_sha256 = hashlib.sha256(result.stdout.encode("utf-8")).hexdigest()
    stderr_sha256 = hashlib.sha256(result.stderr.encode("utf-8")).hexdigest()
    metadata = {
        "benchmark_id": task,
        "candidate_id": result.candidate_id,
        "artifact_path": str(artifact),
        "artifact_sha256": actual_artifact_sha256,
        "verification_status": "PASS",
        "official_run": True,
        "full_run": True,
        "verifier_sha256": verifier_sha256,
        "verifier_version": f"sha256:{verifier_sha256}",
        "verifier_exit_code": 0,
        "official_score": float(result.official_score),
        "verified_shots": result.verified_shots,
        "angle_qubit_counts": list(angle_qubit_counts),
        "official_submission_sha256": official_submission_sha256,
        "command": list(result.command),
        "verification_parameters": dict(result.verification_parameters or {}),
        "resource_metrics": resource_metrics,
        "source_revision": source_revision,
        "execution_evidence": {
            "stdout_log": stdout_path.name,
            "stderr_log": stderr_path.name,
            "stdout_sha256": stdout_sha256,
            "stderr_sha256": stderr_sha256,
            "runtime_seconds": result.runtime_seconds,
            "peak_memory_kb": result.peak_memory_kb,
            "full_run_assertion": "caller supplied full_run=True",
        },
    }
    # Ensure metadata is JSON-compatible before writing any evidence files.
    json.dumps(metadata, sort_keys=True)

    _atomic_text(stdout_path, result.stdout, overwrite=overwrite)
    _atomic_text(stderr_path, result.stderr, overwrite=overwrite)
    _atomic_json(receipt, metadata, overwrite=overwrite)
    return receipt


__all__ = ["CandidateReceiptError", "write_candidate_receipt"]
