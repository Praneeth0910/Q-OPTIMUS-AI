"""Build and optionally verify an INVSQRT candidate against the official baseline.

Build-only mode runs the exhaustive integer-model gate, synthesizes a fresh
KickMix candidate and writes a hash-bound receipt. Official simulation is
opt-in. Baseline and candidate receive the same deterministic seed for each
salt so paired comparisons use identical verifier shot streams.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Sequence

from evaluation.invsqrt_model import InvsqrtDesign

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG
DEFAULT_RUNTIME_ROOT = REPOSITORY_ROOT / ".runtime" / "invsqrt-campaign"
VERIFIER_RELATIVE = Path("verifiers/invsqrt/verify_submission_invsqrt.py")
HELPER_RELATIVE = Path("verifiers/invsqrt/nr_reference_circuit.py")
BASELINE_RELATIVE = Path("sample_submission/invsqrt.kmb")


class InvsqrtCampaignError(RuntimeError):
    """Raised when an INVSQRT candidate campaign cannot proceed safely."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def _resolve_official_root(official_root: Path | None) -> Path:
    raw = official_root or Path(
        os.environ.get("Q_OPTIMUS_OFFICIAL_ROOT", str(DEFAULT_OFFICIAL_ROOT))
    )
    root = raw.expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(
            f"Official competition assets are missing: {root}. "
            "Run scripts/fetch_competition_assets.py first."
        )
    return root


def _safe_asset(root: Path, relative: Path) -> Path:
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise InvsqrtCampaignError(f"Refusing symlinked official asset: {current}")
    resolved = current.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise InvsqrtCampaignError(
            f"Official asset path escapes selected root: {relative.as_posix()}"
        ) from exc
    if not resolved.is_file():
        raise FileNotFoundError(f"Required official asset is missing: {resolved}")
    return resolved


def _manifest_hash(root: Path, relative: Path, actual_hash: str) -> None:
    manifest_path = root / ".asset-manifest.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise FileNotFoundError(f"Official asset manifest is missing: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvsqrtCampaignError(f"Invalid official asset manifest: {exc}") from exc
    records = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(records, list):
        raise InvsqrtCampaignError("Official asset manifest must contain a files array")
    target = relative.as_posix()
    entry = next(
        (
            record
            for record in records
            if isinstance(record, dict) and record.get("path") == target
        ),
        None,
    )
    if entry is None:
        raise InvsqrtCampaignError(f"Manifest has no entry for {target}")
    if entry.get("sha256") != actual_hash:
        raise InvsqrtCampaignError(f"Asset hash differs from manifest for {target}")


def _load_official_runtime(official_root: Path):
    """Verify local assets, then import KickMix and the official verifier."""
    verifier_path = _safe_asset(official_root, VERIFIER_RELATIVE)
    helper_path = _safe_asset(official_root, HELPER_RELATIVE)
    baseline_path = _safe_asset(official_root, BASELINE_RELATIVE)
    kickmix_root = Path(
        os.environ.get("Q_OPTIMUS_KICKMIX_PATH", official_root / "kickmix")
    ).expanduser().resolve()
    kickmix_binary = _safe_asset(kickmix_root, Path("kickmix.so"))

    verifier_hash = _sha256(verifier_path)
    helper_hash = _sha256(helper_path)
    baseline_hash = _sha256(baseline_path)
    _manifest_hash(official_root, VERIFIER_RELATIVE, verifier_hash)
    _manifest_hash(official_root, HELPER_RELATIVE, helper_hash)
    _manifest_hash(official_root, BASELINE_RELATIVE, baseline_hash)

    os.environ["Q_OPTIMUS_OFFICIAL_ROOT"] = str(official_root)
    os.environ["Q_OPTIMUS_KICKMIX_PATH"] = str(kickmix_root)
    for entry in (kickmix_root, official_root / "verifiers"):
        value = str(entry.resolve())
        if value not in sys.path:
            sys.path.insert(0, value)

    km = importlib.import_module("kickmix")
    imported_kickmix = Path(km.__file__).resolve()
    if imported_kickmix.parent != kickmix_root:
        raise InvsqrtCampaignError(
            "Imported KickMix module is not from the selected local asset directory"
        )

    module_name = "q_optimus_official_invsqrt_verifier"
    spec = importlib.util.spec_from_file_location(module_name, verifier_path)
    if spec is None or spec.loader is None:
        raise InvsqrtCampaignError("Could not load official INVSQRT verifier module")
    verifier = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = verifier
    try:
        spec.loader.exec_module(verifier)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    if Path(verifier.__file__).resolve() != verifier_path:
        raise InvsqrtCampaignError("Imported verifier differs from selected official file")

    return km, verifier, {
        "verifier_path": str(verifier_path),
        "verifier_sha256": verifier_hash,
        "reference_helper_path": str(helper_path),
        "reference_helper_sha256": helper_hash,
        "baseline_path": str(baseline_path),
        "baseline_sha256": baseline_hash,
        "kickmix_binary_path": str(kickmix_binary),
        "kickmix_binary_sha256": _sha256(kickmix_binary),
        "kickmix_module_path": str(imported_kickmix),
        "kickmix_module_sha256": _sha256(imported_kickmix),
        "asset_manifest_sha256": _sha256(official_root / ".asset-manifest.json"),
    }


def _paired_seed(salt: str) -> int:
    digest = hashlib.sha256(
        b"Q-OPTIMUS-INVSQRT-PAIRED-COMPARISON|" + salt.encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:8], "little")


def _verify_pair(
    *,
    candidate: Any,
    baseline: Any,
    verifier: Any,
    n_p: int,
    shots_per_x: int,
    batch_size: int,
    max_workers: int | None,
    salts: Sequence[str],
) -> list[dict[str, Any]]:
    spec = verifier.ProblemSpecInvSqrt.for_n_p(
        n_p,
        beta=Fraction(1),
        precision_bits=24,
        shots_per_x=shots_per_x,
    )
    if spec.num_shots % batch_size:
        raise ValueError(
            f"INVSQRT num_shots={spec.num_shots} must be divisible by batch_size={batch_size}"
        )

    records: list[dict[str, Any]] = []
    for salt in salts:
        seed = _paired_seed(salt)
        row: dict[str, Any] = {"salt": salt, "paired_seed": seed}
        for label, circuit in (("baseline", baseline), ("candidate", candidate)):
            try:
                result = verifier.verify(
                    circuit,
                    spec,
                    seed=seed,
                    salt=salt,
                    batch_size=batch_size,
                    max_workers=max_workers,
                )
                row[label] = {
                    "status": result["status"],
                    "score": float(result["score"]),
                    "toffoli_equivalent": float(result["toffoli_equivalent"]),
                    "toffoli_count": float(result["toffoli_count"]),
                    "max_toffoli_count": int(result["max_toffoli_count"]),
                    "t_count": float(result["t_count"]),
                    "rotation_count": float(result["rotation_count"]),
                    "rotation_eps": (
                        None if result["rotation_eps"] is None
                        else float(result["rotation_eps"])
                    ),
                    "num_qubits": int(result["num_qubits"]),
                    "reaction_depth": int(result["reaction_depth"]),
                    "num_ops": int(result["num_ops"]),
                    "verified_shots": int(result["verified_shots"]),
                    "worst_error_over_tolerance": float(
                        result["worst_error_over_tolerance"]
                    ),
                    "worst_x": int(result["worst_x"]),
                    "circuit_sha256": result["circuit_sha256"],
                }
            except Exception as exc:
                row[label] = {
                    "status": "FAIL",
                    "error": f"{type(exc).__name__}: {exc}",
                }

        base_score = row.get("baseline", {}).get("score")
        candidate_score = row.get("candidate", {}).get("score")
        row["score_ratio_baseline_over_candidate"] = (
            base_score / candidate_score
            if base_score is not None and candidate_score is not None
            and candidate_score > 0 else None
        )
        records.append(row)
    return records


def run_invsqrt_campaign(
    *,
    design: InvsqrtDesign | None = None,
    official_root: Path | None = None,
    output: Path | None = None,
    campaign_receipt: Path | None = None,
    authorize_official_verification: bool = False,
    n_p: int = 10,
    shots_per_x: int = 64,
    batch_size: int = 256,
    max_workers: int | None = None,
    salts: Sequence[str] = ("",),
    acceptance_margin: float = 0.985,
    chunk_size: int = 131_072,
    runtime: tuple[Any, Any] | None = None,
    candidate_builder: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build an INVSQRT candidate and optionally compare it on paired seeds."""
    if n_p != 10:
        raise ValueError("official competition comparison currently requires n_p=10")
    if isinstance(shots_per_x, bool) or not isinstance(shots_per_x, int) or shots_per_x <= 0:
        raise ValueError("shots_per_x must be a positive integer")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError("batch_size must be a positive integer")
    if isinstance(max_workers, bool) or (
        max_workers is not None
        and (not isinstance(max_workers, int) or max_workers <= 0)
    ):
        raise ValueError("max_workers must be a positive integer or None")
    if not salts or any(not isinstance(salt, str) for salt in salts):
        raise ValueError("salts must be a non-empty sequence of strings")
    if len(set(salts)) != len(salts):
        raise ValueError("salts must be unique")
    if (
        isinstance(acceptance_margin, bool)
        or not isinstance(acceptance_margin, (int, float))
        or not 0 < acceptance_margin < 1
    ):
        raise ValueError("acceptance_margin must be in (0, 1)")
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")

    root = _resolve_official_root(official_root)
    run_id = uuid.uuid4().hex[:12]
    output_path = (
        output.expanduser().resolve()
        if output is not None
        else DEFAULT_RUNTIME_ROOT / f"invsqrt-{run_id}.kmb"
    )
    if output_path.suffix.lower() not in {".kmb", ".kmx"}:
        raise ValueError("candidate output suffix must be .kmb or .kmx")
    build_receipt_path = output_path.with_name(output_path.name + ".build.json")
    campaign_path = (
        campaign_receipt.expanduser().resolve()
        if campaign_receipt is not None
        else output_path.with_name(output_path.name + ".campaign.json")
    )
    if len({output_path, build_receipt_path, campaign_path}) != 3:
        raise ValueError("candidate, build receipt and campaign receipt paths must differ")
    for path in (output_path, build_receipt_path, campaign_path):
        if path.exists():
            raise FileExistsError(f"refusing to overwrite existing INVSQRT output: {path}")

    if runtime is None:
        km, verifier, runtime_hashes = _load_official_runtime(root)
    else:
        km, verifier = runtime
        runtime_hashes = {"runtime": "injected-test-runtime"}

    selected_design = design or InvsqrtDesign()
    if candidate_builder is None:
        from evaluation.invsqrt_circuit_builder import build_invsqrt_candidate
        candidate_builder = build_invsqrt_candidate

    build_receipt = candidate_builder(
        selected_design,
        output_path,
        official_root=root,
        acceptance_margin=acceptance_margin,
        chunk_size=chunk_size,
        overwrite=False,
    )
    candidate_path = output_path.resolve(strict=True)
    candidate_hash = _sha256(candidate_path)
    if build_receipt.get("artifact_sha256") != candidate_hash:
        raise InvsqrtCampaignError(
            "Builder receipt artifact hash does not match the generated candidate file"
        )

    payload: dict[str, Any] = {
        "schema_version": 1,
        "benchmark": "INVSQRT",
        "experiment": "paired-seed official INVSQRT campaign",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "official_asset_root": str(root),
        "runtime_hashes": runtime_hashes,
        "design": asdict(selected_design) if hasattr(selected_design, "__dataclass_fields__") else str(selected_design),
        "model_gate": build_receipt.get("model_gate"),
        "candidate_artifact": str(candidate_path),
        "candidate_artifact_sha256": candidate_hash,
        "build_receipt": str(build_receipt_path),
        "authorized_official_verification": authorize_official_verification,
        "verification_parameters": {
            "n_p": n_p,
            "shots_per_x": shots_per_x,
            "num_shots": 3 * (2**n_p - 2) ** 2 * shots_per_x,
            "batch_size": batch_size,
            "max_workers": max_workers,
            "salts": list(salts),
        },
        "verification_results": [],
        "all_salts_passed": None,
    }

    if authorize_official_verification:
        if runtime is None:
            baseline_path = _safe_asset(root, BASELINE_RELATIVE)
        else:
            baseline_path = root / BASELINE_RELATIVE
            if not baseline_path.is_file():
                raise FileNotFoundError(f"test baseline circuit is missing: {baseline_path}")
        baseline = km.Circuit.from_file(str(baseline_path), format="kmb")
        candidate = km.Circuit.from_file(
            str(candidate_path),
            format=candidate_path.suffix.lower().lstrip("."),
        )
        results = _verify_pair(
            candidate=candidate,
            baseline=baseline,
            verifier=verifier,
            n_p=n_p,
            shots_per_x=shots_per_x,
            batch_size=batch_size,
            max_workers=max_workers,
            salts=salts,
        )
        payload["baseline_artifact"] = str(baseline_path)
        payload["baseline_artifact_sha256"] = _sha256(baseline_path)
        payload["baseline_resources"] = {
            "num_qubits": int(baseline.num_qubits),
            "num_toffoli_like": int(baseline.operation_statistics().num_toffoli_like),
            "reaction_depth": int(baseline.reaction_depth()),
            "num_ops": int(len(baseline)),
        }
        payload["verification_results"] = results
        payload["all_salts_passed"] = all(
            row.get("candidate", {}).get("status") == "PASS"
            and row.get("baseline", {}).get("status") == "PASS"
            for row in results
        )

    _atomic_json(campaign_path, payload)
    payload["campaign_receipt"] = str(campaign_path)
    payload["campaign_receipt_sha256"] = _sha256(campaign_path)
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--campaign-receipt", type=Path, default=None)
    parser.add_argument("--authorize-official-verification", action="store_true")
    parser.add_argument("--n-p", type=int, default=10)
    parser.add_argument("--shots-per-x", type=int, default=64)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--salt", action="append", dest="salts")
    parser.add_argument("--acceptance-margin", type=float, default=0.985)
    parser.add_argument("--chunk-size", type=int, default=131_072)
    parser.add_argument("--address-bits", type=int, default=9)
    parser.add_argument("--degree", type=int, default=2)
    parser.add_argument("--coefficient-widths", type=int, nargs="+", default=[30, 22, 13])
    parser.add_argument("--delta-limits", type=int, nargs="+", default=[20, 20])
    parser.add_argument("--dropped-phase-bits", type=int, default=0)
    parser.add_argument("--constant-bias", type=int, default=0)
    parser.add_argument("--controlled-adders", action="store_true")
    parser.add_argument("--binary-normalization", action="store_true")
    parser.add_argument("--single-bit-normalization", action="store_true")
    args = parser.parse_args(argv)

    design = InvsqrtDesign(
        address_bits=args.address_bits,
        degree=args.degree,
        coefficient_widths=tuple(args.coefficient_widths),
        delta_limits=tuple(args.delta_limits),
        dropped_phase_bits=args.dropped_phase_bits,
        constant_bias=args.constant_bias,
        controlled_adders=args.controlled_adders,
        binary_normalization=args.binary_normalization,
        single_bit_normalization=args.single_bit_normalization,
    )
    try:
        result = run_invsqrt_campaign(
            design=design,
            official_root=args.official_root,
            output=args.output,
            campaign_receipt=args.campaign_receipt,
            authorize_official_verification=args.authorize_official_verification,
            n_p=args.n_p,
            shots_per_x=args.shots_per_x,
            batch_size=args.batch_size,
            max_workers=args.max_workers,
            salts=tuple(args.salts) if args.salts else ("",),
            acceptance_margin=args.acceptance_margin,
            chunk_size=args.chunk_size,
        )
    except (OSError, ValueError, RuntimeError, ImportError, KeyError) as exc:
        print(f"INVSQRT campaign failed: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({
        "candidate_artifact": result["candidate_artifact"],
        "candidate_artifact_sha256": result["candidate_artifact_sha256"],
        "authorized_official_verification": result["authorized_official_verification"],
        "all_salts_passed": result["all_salts_passed"],
        "verification_results": result["verification_results"],
        "campaign_receipt": result["campaign_receipt"],
    }, indent=2))
    return 0 if result["all_salts_passed"] in (None, True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
