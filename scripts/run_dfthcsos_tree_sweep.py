"""Screen DFTHCSOS precision/QROM choices across alternate Givens trees.

The source factorization and already-quantized sample angle words are first
decoded with the official reference math. Candidate trees then re-encode those
same unit vectors, so this search changes the Givens representation rather
than the underlying factorization.

Only the optional authorized mode writes candidate artifacts and invokes the
unmodified official verifier. Analytic resource proxies never count as PASS.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import tempfile
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from evaluation.dfthcsos_precision import AnglePrecisionDesign
from evaluation.dfthcsos_trees import (
    encode_vectors_on_tree,
    make_givens_tree,
    validate_givens_tree,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG
FACTOR_KEYS = ("U", "W", "H2_I", "H1_I", "Hsym_lower", "tree_edges")


class DfthcsosTreeSweepError(RuntimeError):
    """Raised when an official tree search cannot safely proceed."""


@dataclass(frozen=True, order=True)
class TreeSearchDesign:
    tree_name: str
    brot: int
    batch_size: int

    def __post_init__(self) -> None:
        if not isinstance(self.tree_name, str) or not self.tree_name.strip():
            raise ValueError("tree_name must be a non-empty string")
        AnglePrecisionDesign(self.brot, self.batch_size)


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
    """Import official verifier, math helper and ANGLE builder from local assets."""
    verifier_root = (official_root / "verifiers").resolve()
    configured_kickmix = os.environ.get("Q_OPTIMUS_KICKMIX_PATH")
    kickmix_root = (
        Path(configured_kickmix).expanduser().resolve()
        if configured_kickmix
        else (official_root / "kickmix").resolve()
    )
    if not (verifier_root / "dfthcsos" / "verify.py").is_file():
        raise FileNotFoundError("Official DFTHCSOS verifier is missing")
    if not (kickmix_root / "kickmix.so").is_file():
        raise FileNotFoundError(f"Official KickMix library is missing: {kickmix_root}")

    for location in (str(verifier_root), str(kickmix_root)):
        if location not in sys.path:
            sys.path.insert(0, location)

    verifier = importlib.import_module("dfthcsos.verify")
    angle_builder = importlib.import_module(
        "dfthcsos.example_submission.angle_k_reference_circuit"
    )
    math_module = importlib.import_module("dfthcsos.scoreinfra.dfthc_math")

    expected_verifier = (verifier_root / "dfthcsos" / "verify.py").resolve()
    expected_builder = (
        verifier_root
        / "dfthcsos"
        / "example_submission"
        / "angle_k_reference_circuit.py"
    ).resolve()
    expected_math = (
        verifier_root / "dfthcsos" / "scoreinfra" / "dfthc_math.py"
    ).resolve()
    for module, expected_path, label in (
        (verifier, expected_verifier, "verifier"),
        (angle_builder, expected_builder, "ANGLE builder"),
        (math_module, expected_math, "DFTHC math"),
    ):
        if Path(module.__file__).resolve() != expected_path:
            raise DfthcsosTreeSweepError(
                f"Imported {label} does not come from the selected asset root"
            )
    return verifier, angle_builder, math_module


def _load_source_bundle(
    factorization_path: Path,
    *,
    source_brot: int,
    verifier: Any,
    math_module: Any,
) -> tuple[dict[str, np.ndarray], np.ndarray, np.ndarray, np.ndarray, Any]:
    path = factorization_path.expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".npz":
        raise ValueError("source factorization must be an existing .npz file")
    with np.load(path, allow_pickle=False) as archive:
        missing = [key for key in (*FACTOR_KEYS, "angle_words") if key not in archive.files]
        if missing:
            raise ValueError(
                "source factorization NPZ is missing: " + ", ".join(missing)
            )
        params = {key: np.array(archive[key]) for key in FACTOR_KEYS}
        source_words = np.array(archive["angle_words"])

    u = np.asarray(params["U"])
    if u.ndim != 3 or u.shape[-1] != int(verifier.ORBITALS):
        raise ValueError(
            f"U must have shape (R, B, {verifier.ORBITALS}), got {u.shape}"
        )
    expected_rows = int(verifier.ORBITALS + u.shape[0] * u.shape[1])
    if source_words.shape != (expected_rows, int(verifier.ORBITALS) - 1):
        raise ValueError(
            "angle_words must have shape "
            f"{(expected_rows, int(verifier.ORBITALS) - 1)}, got {source_words.shape}"
        )
    if not np.issubdtype(source_words.dtype, np.integer) or np.any(source_words < 0):
        raise ValueError("angle_words must be a non-negative integer array")
    if isinstance(source_brot, bool) or not isinstance(source_brot, int):
        raise TypeError("source_brot must be an integer")
    if not 1 <= source_brot <= 16:
        raise ValueError("source_brot must be in [1, 16]")
    if np.any(source_words >= (1 << source_brot)):
        raise ValueError(
            f"source angle words exceed the declared source_brot={source_brot}"
        )

    edges = validate_givens_tree(
        params["tree_edges"],
        num_orbitals=int(verifier.ORBITALS),
    )
    inputs = verifier.load_inputs(path)
    # The source precision is supplied explicitly; never infer it from
    # angle_words because the table can contain zeros.
    source_angles_over_pi = source_words.astype(np.float64) / float(
        1 << (source_brot - 1)
    )
    vectors = math_module.reconstruct_u_vectors(
        source_angles_over_pi,
        edges,
    )
    return params, source_words.astype(np.int64, copy=False), edges, vectors, inputs


def _tree_candidates(
    source_tree: np.ndarray,
    *,
    tree_names: Sequence[str],
    num_orbitals: int,
    random_seed: int,
) -> dict[str, np.ndarray]:
    candidates = {"source-preserved": source_tree.copy()}
    seen = {source_tree.tobytes()}
    for name in tree_names:
        tree = make_givens_tree(
            name,
            num_orbitals=num_orbitals,
            seed=random_seed,
        )
        digest = tree.tobytes()
        if digest in seen:
            continue
        candidates[name] = tree
        seen.add(digest)
    return candidates


def _screen_candidate(
    design: TreeSearchDesign,
    *,
    vectors: np.ndarray,
    source_words: np.ndarray,
    source_tree: np.ndarray,
    tree_edges: np.ndarray,
    source_brot: int,
    inputs: Any,
    verifier: Any,
    angle_builder: Any,
    preserve_source: bool,
) -> tuple[dict[str, Any], tuple[Any, ...] | None, np.ndarray]:
    if preserve_source:
        if design.brot != source_brot:
            raise ValueError("source-preserved tree only supports source_brot")
        words = source_words.copy()
    else:
        words = encode_vectors_on_tree(
            vectors,
            tree_edges,
            brot=design.brot,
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
        raise DfthcsosTreeSweepError("ANGLE builder returned an empty family")
    angle_qubits = max(int(circuit.num_qubits) for circuit in circuits)
    angle_toffolis = sum(
        int(circuit.operation_statistics().num_toffoli_like)
        for circuit in circuits
    )
    width_ok = angle_qubits <= int(verifier.QUBIT_CAP)
    proxy = (
        float(metrics["lambda_eff"])
        * float(heuristic["toffoli"])
        * float(heuristic["qubits"])
        if np.isfinite(metrics["lambda_eff"])
        else None
    )
    record = {
        "candidate_id": (
            f"tree-{design.tree_name}-brot{design.brot:02d}-j{design.batch_size:02d}"
        ),
        "design": asdict(design),
        "tree_edges_sha256": __import__("hashlib").sha256(
            np.asarray(tree_edges, dtype=np.int64).tobytes()
        ).hexdigest(),
        "numerical_metrics": {
            key: float(metrics[key])
            for key in ("error_1", "error_2", "Lambda", "E_gap", "lambda_eff")
            if key in metrics
        },
        "passes_official_numerical_accuracy_gates": passes_accuracy,
        "angle_circuit_count": len(circuits),
        "angle_max_qubits": angle_qubits,
        "angle_within_128_qubit_cap": width_ok,
        "angle_static_toffoli_like_sum": angle_toffolis,
        "analytic_state_prep_and_givens_costs": heuristic,
        "lambda_eff_times_analytic_heuristic_proxy": proxy,
        "proxy_warning": (
            "Proxy excludes measured ANGLE Toffoli cost and shared temporary "
            "workspace integration; it is not the official DFTHCSOS score."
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
    tree_edges: np.ndarray,
    circuits: Sequence[Any],
    angle_builder: Any,
    file_format: str,
) -> dict[str, Any]:
    candidate_dir.mkdir(parents=True, exist_ok=False)
    params = dict(factorization_params)
    params["tree_edges"] = np.asarray(tree_edges, dtype=np.int64)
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


def run_tree_sweep(
    factorization_path: Path,
    *,
    official_root: Path | None = None,
    source_brot: int = 12,
    brot_values: Sequence[int] = (8, 10, 12),
    batch_sizes: Sequence[int] = (4, 8, 12),
    tree_names: Sequence[str] = ("path", "balanced", "star", "random"),
    random_seed: int = 2401,
    authorize_official_verification: bool = False,
    max_official_candidates: int = 3,
    max_designs: int = 48,
    shots_per_address: int = 64,
    salts: Sequence[str] = ("",),
    file_format: str = "kmb",
    runtime_dir: Path = REPOSITORY_ROOT / ".runtime" / "dfthcsos-tree-sweep",
) -> dict[str, Any]:
    """Search equivalent vector encodings on multiple valid Givens trees."""
    if isinstance(source_brot, bool) or not isinstance(source_brot, int):
        raise TypeError("source_brot must be an integer")
    if not 1 <= source_brot <= 16:
        raise ValueError("source_brot must be in [1, 16]")
    for name, value in (
        ("max_official_candidates", max_official_candidates),
        ("max_designs", max_designs),
        ("shots_per_address", shots_per_address),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an integer")
        if value <= 0:
            raise ValueError(f"{name} must be positive")
    if file_format not in {"kmb", "kmx"}:
        raise ValueError("file_format must be kmb or kmx")
    if not salts or any(not isinstance(salt, str) for salt in salts):
        raise ValueError("salts must be a non-empty sequence of strings")
    if isinstance(random_seed, bool) or not isinstance(random_seed, int):
        raise TypeError("random_seed must be an integer")

    root = _resolve_official_root(official_root)
    verifier, angle_builder, math_module = _load_official_components(root)
    factorization = factorization_path.expanduser().resolve(strict=True)
    params, source_words, source_tree, vectors, inputs = _load_source_bundle(
        factorization,
        source_brot=source_brot,
        verifier=verifier,
        math_module=math_module,
    )
    if np.any(source_words >= (1 << source_brot)):
        raise ValueError(
            f"source words exceed the declared source_brot={source_brot}"
        )

    trees = _tree_candidates(
        source_tree,
        tree_names=tree_names,
        num_orbitals=int(verifier.ORBITALS),
        random_seed=random_seed,
    )
    designs: list[tuple[TreeSearchDesign, np.ndarray, bool]] = []
    for tree_name, edges in trees.items():
        preserve = tree_name == "source-preserved"
        precision_values = (source_brot,) if preserve else tuple(brot_values)
        for brot in precision_values:
            for batch_size in batch_sizes:
                designs.append(
                    (
                        TreeSearchDesign(tree_name, int(brot), int(batch_size)),
                        edges,
                        preserve,
                    )
                )
    if len(designs) > max_designs:
        raise ValueError(
            f"tree/precision/batch grid has {len(designs)} designs; "
            f"max_designs={max_designs}"
        )

    records = []
    for design, edges, preserve in designs:
        record, circuits, _ = _screen_candidate(
            design,
            vectors=vectors,
            source_words=source_words,
            source_tree=source_tree,
            tree_edges=edges,
            source_brot=source_brot,
            inputs=inputs,
            verifier=verifier,
            angle_builder=angle_builder,
            preserve_source=preserve,
        )
        records.append(record)
        del circuits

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

    verification_records = []
    if authorize_official_verification:
        runtime_root = runtime_dir.expanduser().resolve()
        runtime_root.mkdir(parents=True, exist_ok=True)
        run_root = runtime_root / (
            datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + "-"
            + uuid.uuid4().hex[:8]
        )
        run_root.mkdir(parents=True, exist_ok=False)
        for record in eligible[:max_official_candidates]:
            design = TreeSearchDesign(**record["design"])
            edges = trees[design.tree_name]
            preserve = design.tree_name == "source-preserved"
            if preserve:
                words = source_words.copy()
            else:
                words = encode_vectors_on_tree(
                    vectors,
                    edges,
                    brot=design.brot,
                )
            circuits = angle_builder.build_angle_k_family(
                words,
                design.brot,
                design.batch_size,
            )
            candidate_dir = run_root / record["candidate_id"]
            try:
                artifact = _write_candidate(
                    candidate_dir,
                    factorization_params=params,
                    angle_words=words,
                    tree_edges=edges,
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
                    "candidate_id": record["candidate_id"],
                    "status": record["official_verifier_status"],
                    "scores_by_salt": salt_results,
                })
            except Exception as exc:
                record["official_verifier_status"] = "BUILD_OR_VERIFY_ERROR"
                record["official_error"] = f"{type(exc).__name__}: {exc}"
                verification_records.append({
                    "candidate_id": record["candidate_id"],
                    "status": "BUILD_OR_VERIFY_ERROR",
                    "error": record["official_error"],
                })
            finally:
                del circuits

    return {
        "schema_version": 1,
        "benchmark": "DFTHCSOS",
        "experiment": "alternate Givens tree representation screen",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_factorization": str(factorization),
        "source_factorization_sha256": _sha256(factorization),
        "source_tree_sha256": __import__("hashlib").sha256(
            source_tree.tobytes()
        ).hexdigest(),
        "source_angle_words_sha256": __import__("hashlib").sha256(
            source_words.tobytes()
        ).hexdigest(),
        "source_brot": source_brot,
        "official_asset_root": str(root),
        "authorized_official_verification": authorize_official_verification,
        "shots_per_address": shots_per_address,
        "salts": list(salts),
        "design_count": len(records),
        "numerical_and_width_feasible_design_count": len(eligible),
        "official_verification_count": len(verification_records),
        "ranking_note": (
            "Ranking uses lambda_eff times analytic state-preparation/Givens "
            "proxy, ANGLE width and static ANGLE Toffoli-like count. The proxy "
            "is not the official score because it excludes measured ANGLE T "
            "and combined workspace. Only full verifier PASS results count."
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
    parser.add_argument("--brot-values", type=int, nargs="+", default=[8, 10, 12])
    parser.add_argument("--batch-sizes", type=int, nargs="+", default=[4, 8, 12])
    parser.add_argument(
        "--tree-names",
        nargs="+",
        choices=("path", "balanced", "star", "random"),
        default=["path", "balanced", "star", "random"],
    )
    parser.add_argument("--random-seed", type=int, default=2401)
    parser.add_argument("--authorize-official-verification", action="store_true")
    parser.add_argument("--max-official-candidates", type=int, default=3)
    parser.add_argument("--max-designs", type=int, default=48)
    parser.add_argument("--shots-per-address", type=int, default=64)
    parser.add_argument("--salt", action="append", dest="salts")
    parser.add_argument("--format", choices=("kmb", "kmx"), default="kmb")
    parser.add_argument(
        "--runtime-dir",
        type=Path,
        default=REPOSITORY_ROOT / ".runtime" / "dfthcsos-tree-sweep",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPOSITORY_ROOT / ".runtime" / "dfthcsos-tree-sweep.json",
    )
    args = parser.parse_args(argv)

    try:
        report = run_tree_sweep(
            args.factorization,
            official_root=args.official_root,
            source_brot=args.source_brot,
            brot_values=args.brot_values,
            batch_sizes=args.batch_sizes,
            tree_names=args.tree_names,
            random_seed=args.random_seed,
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
    except (OSError, ValueError, DfthcsosTreeSweepError, KeyError, ImportError) as exc:
        print(f"DFTHCSOS tree sweep failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, default=str))
    print(f"Receipt: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
