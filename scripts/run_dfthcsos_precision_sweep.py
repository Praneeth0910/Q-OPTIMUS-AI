"""Screen DFTHCSOS ANGLE precision and batch-size choices with official code.

Default mode uses the local official verifier's exact numerical metric and
checks circuit width after building the reference ANGLE family. With the
explicit --authorize-official-verification flag, it writes candidate folders
and runs the unmodified official verifier on each of the top bounded choices.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import tempfile
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from evaluation.dfthcsos_precision import (
    AnglePrecisionDesign,
    build_precision_designs,
    quantize_angle_words,
    validate_angle_word_shape,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG
FACTOR_KEYS = ("U", "W", "H2_I", "H1_I", "Hsym_lower", "tree_edges")


class DfthcsosSweepError(RuntimeError):
    """Raised when a local chemistry precision sweep cannot be started safely."""


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True, default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_official_root(official_root: Path | None) -> Path:
    raw = official_root or Path(
        os.environ.get("Q_OPTIMUS_OFFICIAL_ROOT", str(DEFAULT_OFFICIAL_ROOT))
    )
    root = raw.expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(
            f"Official competition assets are missing: {root}. "
            "Run python scripts/fetch_competition_assets.py first."
        )
    return root


def _load_official_components(official_root: Path):
    """Load verifier and reference ANGLE builder from local official assets."""
    verifier_root = (official_root / "verifiers").resolve()
    kickmix_root = (official_root / "kickmix").resolve()
    if not (verifier_root / "dfthcsos" / "verify.py").is_file():
        raise FileNotFoundError("Official DFTHCSOS verifier is missing")
    if not (kickmix_root / "kickmix.so").is_file():
        raise FileNotFoundError("Official KickMix native library is missing")

    for location in (str(verifier_root), str(kickmix_root)):
        if location not in sys.path:
            sys.path.insert(0, location)

    verifier = importlib.import_module("dfthcsos.verify")
    angle_builder = importlib.import_module(
        "dfthcsos.example_submission.angle_k_reference_circuit"
    )
    expected_verifier = (verifier_root / "dfthcsos" / "verify.py").resolve()
    expected_builder = (
        verifier_root
        / "dfthcsos"
        / "example_submission"
        / "angle_k_reference_circuit.py"
    ).resolve()
    if Path(verifier.__file__).resolve() != expected_verifier:
        raise DfthcsosSweepError(
            "Imported DFTHCSOS verifier does not come from the selected official asset root"
        )
    if Path(angle_builder.__file__).resolve() != expected_builder:
        raise DfthcsosSweepError(
            "Imported ANGLE builder does not come from the selected official asset root"
        )
    return verifier, angle_builder


def _load_factorization(
    path: Path,
    *,
    verifier: Any,
) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray, Any]:
    factorization_path = path.expanduser().resolve(strict=True)
    if not factorization_path.is_file() or factorization_path.suffix.lower() != ".npz":
        raise ValueError("factorization input must be an existing .npz file")

    with np.load(factorization_path, allow_pickle=False) as archive:
        missing = [key for key in (*FACTOR_KEYS, "angle_words") if key not in archive.files]
        if missing:
            raise ValueError(
                "factorization NPZ is missing required entries: " + ", ".join(missing)
            )
        params = {key: np.array(archive[key]) for key in FACTOR_KEYS}
        raw_words = np.array(archive["angle_words"])

    words = validate_angle_word_shape(
        raw_words,
        expected_rows=int(np.shape(params["U"])[0] * np.shape(params["U"])[1] + 76),
        expected_angles=75,
    )
    edges = np.asarray(params["tree_edges"])
    if edges.shape != (75, 2) or not np.issubdtype(edges.dtype, np.integer):
        raise ValueError("tree_edges must be a (75, 2) integer array")
    inputs = verifier.load_inputs(factorization_path)
    if words.shape[0] != inputs.num_vectors:
        raise ValueError(
            f"angle_words has {words.shape[0]} rows but the official loader "
            f"expects {inputs.num_vectors}"
        )
    if words.shape[1] != inputs.num_orbitals - 1:
        raise ValueError("angle_words does not contain one word per Givens rotation")
    return params, words, edges.astype(np.int64, copy=False), inputs


def _screen_design(
    design: AnglePrecisionDesign,
    *,
    source_brot: int,
    source_words: np.ndarray,
    tree_edges: np.ndarray,
    inputs: Any,
    verifier: Any,
    angle_builder: Any,
) -> tuple[dict[str, Any], tuple[Any, ...], np.ndarray]:
    words = quantize_angle_words(
        source_words,
        source_brot=source_brot,
        target_brot=design.brot,
    )
    metrics = verifier.evaluate_words(
        inputs,
        words,
        tree_edges,
        design.brot,
    )
    passes_accuracy = bool(verifier.passes_accuracy(metrics))
    rank_r, bases_b, ensemble_c = inputs.w.shape
    heuristic = verifier.heuristic_costs(
        inputs.num_orbitals,
        rank_r,
        bases_b,
        ensemble_c,
        design.brot,
    )

    circuits = angle_builder.build_angle_k_family(
        words,
        design.brot,
        design.batch_size,
    )
    if not circuits:
        raise DfthcsosSweepError("ANGLE builder returned an empty circuit family")
    angle_qubits = max(int(circuit.num_qubits) for circuit in circuits)
    angle_static_toffolis = sum(
        int(circuit.operation_statistics().num_toffoli_like)
        for circuit in circuits
    )
    width_ok = angle_qubits <= int(verifier.QUBIT_CAP)
    metrics_summary = {
        key: float(metrics[key])
        for key in (
            "error_1",
            "error_2",
            "Lambda",
            "E_gap",
            "lambda_eff",
        )
        if key in metrics
    }
    heuristic_proxy = (
        float(metrics["lambda_eff"])
        * float(heuristic["toffoli"])
        * float(heuristic["qubits"])
        if np.isfinite(metrics["lambda_eff"])
        else None
    )
    record = {
        "design": asdict(design),
        "candidate_id": f"brot{design.brot:02d}-j{design.batch_size:02d}",
        "numerical_metrics": metrics_summary,
        "passes_official_numerical_accuracy_gates": passes_accuracy,
        "angle_circuit_count": len(circuits),
        "angle_max_qubits": angle_qubits,
        "angle_within_128_qubit_cap": width_ok,
        "angle_static_toffoli_like_sum": angle_static_toffolis,
        "analytic_state_prep_and_givens_costs": heuristic,
        "lambda_eff_times_analytic_heuristic_proxy": heuristic_proxy,
        "proxy_warning": (
            "This proxy excludes the measured ANGLE Toffoli cost and the shared "
            "resource interaction. It is not the official chemistry score."
        ),
        "official_verifier_status": "NOT_RUN",
        "official_scores_by_salt": [],
    }
    return record, circuits, words


def _write_candidate(
    candidate_dir: Path,
    *,
    factorization_params: dict[str, np.ndarray],
    angle_words: np.ndarray,
    circuits: Sequence[Any],
    angle_builder: Any,
    file_format: str,
) -> dict[str, Any]:
    candidate_dir.mkdir(parents=True, exist_ok=False)
    params = dict(factorization_params)
    params["angle_words"] = np.asarray(angle_words, dtype=np.int64)
    np.savez(candidate_dir / "submission.npz", **params)
    circuit_paths = angle_builder.write_kmx_family(
        circuits,
        candidate_dir,
        format=file_format,
        overwrite=False,
    )
    return {
        "directory": str(candidate_dir),
        "submission_npz_sha256": _sha256(candidate_dir / "submission.npz"),
        "circuit_files": [
            {
                "path": path.name,
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
            }
            for path in circuit_paths
        ],
    }


def run_precision_sweep(
    factorization_path: Path,
    *,
    official_root: Path | None = None,
    source_brot: int = 12,
    brot_values: Sequence[int] = (7, 9, 12),
    batch_sizes: Sequence[int] = (4, 8, 12, 15),
    authorize_official_verification: bool = False,
    max_official_candidates: int = 3,
    max_designs: int = 24,
    shots_per_address: int = 64,
    salts: Sequence[str] = ("",),
    file_format: str = "kmb",
    runtime_dir: Path = REPOSITORY_ROOT / ".runtime" / "dfthcsos-precision-sweep",
) -> dict[str, Any]:
    """Screen ANGLE designs, optionally persisting and fully verifying the best."""
    if isinstance(max_official_candidates, bool) or not isinstance(
        max_official_candidates, int
    ):
        raise TypeError("max_official_candidates must be an integer")
    if max_official_candidates < 1:
        raise ValueError("max_official_candidates must be positive")
    if isinstance(max_designs, bool) or not isinstance(max_designs, int):
        raise TypeError("max_designs must be an integer")
    if max_designs < 1:
        raise ValueError("max_designs must be positive")
    if isinstance(shots_per_address, bool) or not isinstance(shots_per_address, int):
        raise TypeError("shots_per_address must be an integer")
    if shots_per_address <= 0:
        raise ValueError("shots_per_address must be positive")
    if file_format not in {"kmb", "kmx"}:
        raise ValueError("file_format must be kmb or kmx")
    if not salts:
        raise ValueError("at least one verifier salt is required")
    if any(not isinstance(salt, str) for salt in salts):
        raise TypeError("every verifier salt must be a string")

    root = _resolve_official_root(official_root)
    verifier, angle_builder = _load_official_components(root)
    factorization = factorization_path.expanduser().resolve(strict=True)
    params, source_words, tree_edges, inputs = _load_factorization(
        factorization,
        verifier=verifier,
    )
    if isinstance(source_brot, bool) or not isinstance(source_brot, int):
        raise TypeError("source_brot must be an integer")
    if not 1 <= source_brot <= 16:
        raise ValueError("source_brot must be in [1, 16]")
    if np.any(source_words >= (1 << source_brot)):
        raise ValueError(
            f"source angle words do not fit the declared source_brot={source_brot}"
        )

    designs = build_precision_designs(brot_values, batch_sizes)
    if len(designs) > max_designs:
        raise ValueError(
            f"design grid has {len(designs)} candidates; max_designs={max_designs}"
        )
    records: list[dict[str, Any]] = []
    for design in designs:
        record, circuits, words = _screen_design(
            design,
            source_brot=source_brot,
            source_words=source_words,
            tree_edges=tree_edges,
            inputs=inputs,
            verifier=verifier,
            angle_builder=angle_builder,
        )
        records.append(record)
        # Release each family before building the next; the official ANGLE
        # family can contain many high-address QROM circuits.
        del circuits
        del words

    eligible = [
        record
        for record in records
        if record["passes_official_numerical_accuracy_gates"]
        and record["angle_within_128_qubit_cap"]
    ]
    eligible.sort(
        key=lambda record: (
            float(record["lambda_eff_times_analytic_heuristic_proxy"]),
            record["angle_max_qubits"],
            record["angle_static_toffoli_like_sum"],
            record["candidate_id"],
        )
    )

    verification_records: list[dict[str, Any]] = []
    if authorize_official_verification:
        runtime_root = runtime_dir.expanduser().resolve()
        runtime_root.mkdir(parents=True, exist_ok=True)
        run_stamp = (
            datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + "-"
            + uuid.uuid4().hex[:8]
        )
        run_root = runtime_root / run_stamp
        run_root.mkdir(parents=True, exist_ok=False)
        selected = eligible[:max_official_candidates]
        for record in selected:
            candidate_id = record["candidate_id"]
            design = AnglePrecisionDesign(
                int(record["design"]["brot"]),
                int(record["design"]["batch_size"]),
            )
            words = quantize_angle_words(
                source_words,
                source_brot=source_brot,
                target_brot=design.brot,
            )
            candidate_dir = run_root / candidate_id
            try:
                circuits = angle_builder.build_angle_k_family(
                    words,
                    design.brot,
                    design.batch_size,
                )
                artifact = _write_candidate(
                    candidate_dir,
                    factorization_params=params,
                    angle_words=words,
                    circuits=circuits,
                    angle_builder=angle_builder,
                    file_format=file_format,
                )
                salt_results = []
                for salt in salts:
                    try:
                        result = verifier.verify(
                            candidate_dir,
                            shots_per_address=shots_per_address,
                            salt=salt,
                        )
                        salt_results.append({
                            "salt": salt,
                            "status": result["status"],
                            "score": float(result["score"]),
                            "lambda_eff": float(result["lambda_eff"]),
                            "toffoli_count": float(result["toffoli_count"]),
                            "num_qubits": int(result["num_qubits"]),
                            "verified_shots": int(result["verified_shots"]),
                            "submission_sha256": result["submission_sha256"],
                            "resources": result["resources"],
                            "metrics": result["metrics"],
                            "error": None,
                        })
                    except Exception as exc:
                        salt_results.append({
                            "salt": salt,
                            "status": "FAIL",
                            "score": None,
                            "error": f"{type(exc).__name__}: {exc}",
                        })
                all_passed = bool(salt_results) and all(
                    item["status"] == "PASS" for item in salt_results
                )
                record["official_verifier_status"] = (
                    "PASS_ALL_SALTS" if all_passed else "FAIL_OR_INCOMPLETE"
                )
                record["official_scores_by_salt"] = salt_results
                record["artifact"] = artifact
                verification_records.append({
                    "candidate_id": candidate_id,
                    "directory": str(candidate_dir),
                    "status": record["official_verifier_status"],
                    "scores_by_salt": salt_results,
                })
            except Exception as exc:
                record["official_verifier_status"] = "BUILD_OR_VERIFY_ERROR"
                record["official_error"] = f"{type(exc).__name__}: {exc}"
                verification_records.append({
                    "candidate_id": candidate_id,
                    "directory": str(candidate_dir),
                    "status": "BUILD_OR_VERIFY_ERROR",
                    "error": record["official_error"],
                })

    return {
        "schema_version": 1,
        "benchmark": "DFTHCSOS",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_factorization": str(factorization),
        "source_factorization_sha256": _sha256(factorization),
        "source_brot": source_brot,
        "official_asset_root": str(root),
        "authorized_official_verification": authorize_official_verification,
        "shots_per_address": shots_per_address,
        "salts": list(salts),
        "design_count": len(records),
        "numerical_and_width_feasible_design_count": len(eligible),
        "official_verification_count": len(verification_records),
        "ranking_note": (
            "Feasible designs are ordered by lambda_eff times analytic "
            "state-preparation/Givens cost, ANGLE width, and static ANGLE "
            "Toffoli-like count. This is a bounded screening proxy only. "
            "Only a PASS returned by the unmodified official verifier is an "
            "official score."
        ),
        "best_proxy_candidate_ids": [
            record["candidate_id"] for record in eligible[:10]
        ],
        "verification_records": verification_records,
        "records": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--factorization",
        type=Path,
        default=DEFAULT_OFFICIAL_ROOT
        / "sample_submission"
        / "dfthcsos"
        / "submission.npz",
    )
    parser.add_argument("--official-root", type=Path, default=None)
    parser.add_argument("--source-brot", type=int, default=12)
    parser.add_argument("--brot-values", type=int, nargs="+", default=[7, 9, 12])
    parser.add_argument(
        "--batch-sizes", type=int, nargs="+", default=[4, 8, 12, 15]
    )
    parser.add_argument("--authorize-official-verification", action="store_true")
    parser.add_argument("--max-official-candidates", type=int, default=3)
    parser.add_argument("--max-designs", type=int, default=24)
    parser.add_argument("--shots-per-address", type=int, default=64)
    parser.add_argument("--salt", action="append", dest="salts")
    parser.add_argument("--format", choices=("kmb", "kmx"), default="kmb")
    parser.add_argument(
        "--runtime-dir",
        type=Path,
        default=REPOSITORY_ROOT / ".runtime" / "dfthcsos-precision-sweep",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPOSITORY_ROOT / ".runtime" / "dfthcsos-precision-sweep.json",
    )
    args = parser.parse_args(argv)

    try:
        report = run_precision_sweep(
            args.factorization,
            official_root=args.official_root,
            source_brot=args.source_brot,
            brot_values=args.brot_values,
            batch_sizes=args.batch_sizes,
            authorize_official_verification=args.authorize_official_verification,
            max_official_candidates=args.max_official_candidates,
            max_designs=args.max_designs,
            shots_per_address=args.shots_per_address,
            salts=tuple(args.salts) if args.salts else ("",),
            file_format=args.format,
            runtime_dir=args.runtime_dir,
        )
        output = args.output.expanduser().resolve()
        _atomic_json(output, report)
    except (OSError, ValueError, DfthcsosSweepError, KeyError, ImportError) as exc:
        print(f"DFTHCSOS precision sweep failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, default=str))
    print(f"Receipt: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
