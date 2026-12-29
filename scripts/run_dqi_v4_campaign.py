"""Build and optionally verify the MIT-attributed DQI v4 two-phase decoder.

The experiment keeps the official verifier and KickMix package local and
unmodified. Build-only mode is the default. Full simulator verification
requires the explicit --authorize-official-verification flag.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG
DEFAULT_OUTPUT = REPOSITORY_ROOT / ".runtime" / "dqi-v4" / "dqi-v4.kmb"
DEFAULT_RECEIPT = REPOSITORY_ROOT / ".runtime" / "dqi-v4" / "campaign.json"
EXPECTED_VERIFIER_SHA256 = (
    "f14274bc0943fb9769ddb01131be6063191a15009fe1caf1d4bdd9fd25194e65"
)


class DqiV4CampaignError(RuntimeError):
    """Raised when the local DQI v4 campaign cannot proceed safely."""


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
            "Run python scripts/fetch_competition_assets.py first."
        )
    return root


def _load_local_runtime(official_root: Path):
    """Verify the local official verifier, then import KickMix and its verifier."""
    verifier_root = (official_root / "verifiers").resolve()
    kickmix_root = Path(
        os.environ.get("Q_OPTIMUS_KICKMIX_PATH", str(official_root / "kickmix"))
    ).expanduser().resolve()
    verifier_path = (verifier_root / "dqi" / "verify_submission_dqi.py").resolve()
    try:
        verifier_path.relative_to(official_root.resolve())
    except ValueError as exc:
        raise DqiV4CampaignError("DQI verifier path escapes the official asset root") from exc
    if not verifier_path.is_file():
        raise FileNotFoundError(f"Official DQI verifier is missing: {verifier_path}")
    verifier_sha256 = _sha256(verifier_path)
    if verifier_sha256 != EXPECTED_VERIFIER_SHA256:
        raise DqiV4CampaignError(
            "Official DQI verifier fingerprint mismatch: "
            f"expected {EXPECTED_VERIFIER_SHA256}, got {verifier_sha256}"
        )
    if not (kickmix_root / "kickmix.so").is_file():
        raise FileNotFoundError(
            f"KickMix native library is missing: {kickmix_root / 'kickmix.so'}"
        )

    for entry in (kickmix_root, verifier_root):
        value = str(entry)
        if value not in sys.path:
            sys.path.insert(0, value)

    km = importlib.import_module("kickmix")
    verifier = importlib.import_module("dqi.verify_submission_dqi")
    if Path(verifier.__file__).resolve() != verifier_path:
        raise DqiV4CampaignError(
            "Imported DQI verifier is not from the selected local official asset root"
        )
    imported_kickmix = Path(km.__file__).resolve()
    if imported_kickmix.parent != kickmix_root.resolve():
        raise DqiV4CampaignError(
            "Imported KickMix module is not from the selected local asset root"
        )
    return km, verifier, {
        "verifier_path": str(verifier_path),
        "verifier_sha256": verifier_sha256,
        "kickmix_library": str(kickmix_root / "kickmix.so"),
        "kickmix_sha256": _sha256(kickmix_root / "kickmix.so"),
        "kickmix_module_path": str(imported_kickmix),
        "kickmix_module_sha256": _sha256(imported_kickmix),
    }


def _paired_seed(salt: str) -> int:
    """Stable seed shared by baseline and candidate for this salt."""
    digest = hashlib.sha256(
        b"Q-OPTIMUS-DQI-V4-COMPARISON|" + salt.encode("utf-8")
    ).digest()
    return int.from_bytes(digest[:8], "little")


def _verify_pair(
    *,
    candidate: Any,
    baseline: Any,
    verifier: Any,
    m: int,
    n: int,
    degree: int,
    num_shots: int,
    batch_size: int,
    log2_delta: float,
    max_workers: int,
    salts: Sequence[str],
) -> list[dict[str, Any]]:
    spec = verifier.ProblemSpecDQI.benchmark_instance(
        m=m,
        n=n,
        degree=degree,
        num_shots=num_shots,
    )
    rows: list[dict[str, Any]] = []
    for salt in salts:
        seed = _paired_seed(salt)
        row: dict[str, Any] = {"salt": salt, "paired_seed": seed}
        for label, circuit in (("baseline", baseline), ("dqi_v4", candidate)):
            try:
                summary = verifier.verify(
                    circuit,
                    spec,
                    seed=seed,
                    salt=salt,
                    batch_size=batch_size,
                    log2_delta=log2_delta,
                    max_workers=max_workers,
                )
                row[label] = {
                    "status": summary["status"],
                    "score": float(summary["score"]),
                    "value_errors": int(summary["value_errors"]),
                    "phase_errors": int(summary["phase_errors"]),
                    "verified_shots": int(summary["verified_shots"]),
                    "effective_error_rate": float(summary["effective_error_rate"]),
                    "repetition_factor": float(summary["repetition_factor"]),
                    "toffoli_count": float(summary["toffoli_count"]),
                    "max_toffoli_count": int(summary["max_toffoli_count"]),
                    "num_qubits": int(summary["num_qubits"]),
                    "reaction_depth": int(summary["reaction_depth"]),
                    "num_ops": int(summary["num_ops"]),
                    "circuit_sha256": summary["circuit_sha256"],
                }
            except Exception as exc:
                row[label] = {
                    "status": "FAIL",
                    "error": f"{type(exc).__name__}: {exc}",
                }
        baseline_score = row.get("baseline", {}).get("score")
        candidate_score = row.get("dqi_v4", {}).get("score")
        row["score_ratio_baseline_over_v4"] = (
            baseline_score / candidate_score
            if baseline_score and candidate_score and candidate_score > 0
            else None
        )
        rows.append(row)
    return rows


def run_v4_campaign(
    *,
    official_root: Path | None = None,
    output: Path = DEFAULT_OUTPUT,
    receipt: Path = DEFAULT_RECEIPT,
    bounds_file: Path | None = None,
    m: int = 4095,
    n: int = 70,
    degree: int = 12,
    authorize_official_verification: bool = False,
    num_shots: int = 102_400,
    batch_size: int = 256,
    log2_delta: float = -128.0,
    max_workers: int = 1,
    salts: Sequence[str] = ("",),
    runtime: tuple[Any, Any, Any] | None = None,
    decoder_module: Any | None = None,
) -> dict[str, Any]:
    """Build the v4 candidate; optionally run baseline and candidate on paired shots."""
    if n != 70 or degree != 12:
        raise ValueError("the published DQI v4 register layout requires n=70 and degree=12")
    if isinstance(m, bool) or not isinstance(m, int) or not 70 <= m <= 4095:
        raise ValueError("m must be an integer in [70, 4095]")
    if isinstance(num_shots, bool) or not isinstance(num_shots, int) or num_shots <= 0:
        raise ValueError("num_shots must be a positive integer")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError("batch_size must be a positive integer")
    if num_shots % batch_size:
        raise ValueError("num_shots must be a multiple of batch_size")
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers <= 0:
        raise ValueError("max_workers must be a positive integer")
    if (
        isinstance(log2_delta, bool)
        or not isinstance(log2_delta, (int, float))
        or log2_delta > 0
    ):
        raise ValueError("log2_delta must be a number <= 0")
    if not salts or any(not isinstance(salt, str) for salt in salts):
        raise ValueError("salts must be a non-empty sequence of strings")
    if not str(output).lower().endswith((".kmb", ".kmx")):
        raise ValueError("candidate output suffix must be .kmb or .kmx")

    if authorize_official_verification and m != 4095:
        raise ValueError(
            "official baseline comparison requires the full m=4095 benchmark; "
            "use build-only mode for reduced-size experiments"
        )

    root = _resolve_official_root(official_root)
    if bounds_file is not None:
        bounds_path = bounds_file.expanduser().resolve(strict=True)
        if not bounds_path.is_file():
            raise FileNotFoundError(f"DQI v4 bounds file is missing: {bounds_path}")
        os.environ["Q_OPTIMUS_DQI_V4_BOUNDS_PATH"] = str(bounds_path)
    else:
        bounds_path = Path(
            os.environ.get(
                "Q_OPTIMUS_DQI_V4_BOUNDS_PATH",
                REPOSITORY_ROOT / "experiments" / "dqi_v4" / "bounds_k20.json",
            )
        ).expanduser().resolve(strict=True)
    if not bounds_path.is_file():
        raise FileNotFoundError(f"DQI v4 bounds file is missing: {bounds_path}")

    output_path = output.expanduser().resolve()
    receipt_path = receipt.expanduser().resolve()
    if output_path == receipt_path:
        raise ValueError("candidate artifact and JSON receipt must use different paths")
    if output_path.exists():
        raise FileExistsError(
            f"refusing to overwrite existing DQI v4 candidate: {output_path}"
        )
    if receipt_path.exists():
        raise FileExistsError(
            f"refusing to overwrite existing DQI v4 receipt: {receipt_path}"
        )

    if runtime is None:
        km, verifier, runtime_hashes = _load_local_runtime(root)
    else:
        km, verifier, runtime_hashes = runtime

    if decoder_module is None:
        decoder_module = importlib.import_module("experiments.dqi_v4.decoder")
        decoder_module = importlib.reload(decoder_module)

    candidate = decoder_module.build_circuit(m=m, n=n, degree=degree)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_format = "kmx" if output_path.suffix.lower() == ".kmx" else "kmb"
    candidate.to_file(str(output_path), format=output_format)

    stats = candidate.operation_statistics()
    payload: dict[str, Any] = {
        "schema_version": 1,
        "experiment": "DQI v4 two-phase packed decoder",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "official_asset_root": str(root),
        "runtime_hashes": runtime_hashes,
        "candidate_artifact": str(output_path),
        "candidate_artifact_sha256": _sha256(output_path),
        "candidate_resources": {
            "num_qubits": int(candidate.num_qubits),
            "num_bits": int(candidate.num_bits),
            "num_toffoli_like": int(stats.num_toffoli_like),
            "reaction_depth": int(candidate.reaction_depth()),
            "num_ops": int(len(candidate)),
        },
        "layout": {
            "syndromes": n,
            "field_degree": degree,
            "codeword_positions": m,
            "packed_polynomial_registers": int(decoder_module.PACKED_LEN),
            "stash_slots": n,
            "exception_register_bits": int(decoder_module.X_BITS),
            "exception_slot_bits": int(
                getattr(decoder_module, "EXCEPTION_SLOT_BITS", decoder_module.X_BITS)
            ),
            "max_exception_slots": int(
                getattr(decoder_module, "MAX_EXCEPTION_SLOTS", 1)
            ),
            "exception_overflow_count_bits": int(
                getattr(decoder_module, "EXCEPTION_COUNT_BITS", 0)
            ),
            "stored_exception_count_bits": int(
                getattr(decoder_module, "STORED_EXCEPTION_COUNT_BITS", 0)
            ),
            "exception_slots_register_bits": int(
                getattr(decoder_module, "EXCEPTION_SLOT_BITS", decoder_module.X_BITS)
                * getattr(decoder_module, "MAX_EXCEPTION_SLOTS", 1)
            ),
            "exception_state_bits": int(decoder_module.X_BITS),
            "register_bounds": str(bounds_path),
            "register_bounds_sha256": _sha256(bounds_path),
            "register_bounds_k_min": json.loads(
                bounds_path.read_text(encoding="utf-8")
            ).get("k_min", 20),
        },
        "authorized_official_verification": authorize_official_verification,
        "verification_parameters": {
            "num_shots": num_shots,
            "batch_size": batch_size,
            "log2_delta": log2_delta,
            "max_workers": max_workers,
            "salts": list(salts),
        },
        "verification_results": [],
        "all_salts_passed": None,
    }

    if authorize_official_verification:
        baseline_source = root / "sample_submission" / "dqi.kmb"
        if baseline_source.is_symlink():
            raise DqiV4CampaignError("official baseline circuit must not be a symlink")
        baseline_path = baseline_source.resolve()
        try:
            baseline_path.relative_to(root)
        except ValueError as exc:
            raise DqiV4CampaignError(
                "official baseline circuit escapes the selected asset root"
            ) from exc
        if not baseline_path.is_file():
            raise FileNotFoundError(
                f"official DQI baseline circuit is missing: {baseline_path}"
            )
        baseline = km.Circuit.from_file(str(baseline_path), format="kmb")
        payload["baseline_artifact_sha256"] = _sha256(baseline_path)
        payload["baseline_resources"] = {
            "num_qubits": int(baseline.num_qubits),
            "num_toffoli_like": int(baseline.operation_statistics().num_toffoli_like),
            "reaction_depth": int(baseline.reaction_depth()),
            "num_ops": int(len(baseline)),
        }
        results = _verify_pair(
            candidate=candidate,
            baseline=baseline,
            verifier=verifier,
            m=m,
            n=n,
            degree=degree,
            num_shots=num_shots,
            batch_size=batch_size,
            log2_delta=float(log2_delta),
            max_workers=max_workers,
            salts=salts,
        )
        payload["verification_results"] = results
        payload["all_salts_passed"] = all(
            row.get("baseline", {}).get("status") == "PASS"
            and row.get("dqi_v4", {}).get("status") == "PASS"
            for row in results
        )

    _atomic_json(receipt_path, payload)
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--receipt", type=Path, default=DEFAULT_RECEIPT)
    parser.add_argument("--bounds-file", type=Path, default=None)
    parser.add_argument("--m", type=int, default=4095)
    parser.add_argument("--n", type=int, default=70)
    parser.add_argument("--degree", type=int, default=12)
    parser.add_argument("--authorize-official-verification", action="store_true")
    parser.add_argument("--num-shots", type=int, default=102_400)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--log2-delta", type=float, default=-128.0)
    parser.add_argument("--max-workers", type=int, default=1)
    parser.add_argument("--salt", action="append", dest="salts")
    args = parser.parse_args(argv)

    try:
        payload = run_v4_campaign(
            official_root=args.official_root,
            output=args.output,
            receipt=args.receipt,
            bounds_file=args.bounds_file,
            m=args.m,
            n=args.n,
            degree=args.degree,
            authorize_official_verification=args.authorize_official_verification,
            num_shots=args.num_shots,
            batch_size=args.batch_size,
            log2_delta=args.log2_delta,
            max_workers=args.max_workers,
            salts=tuple(args.salts) if args.salts else ("",),
        )
    except (OSError, ValueError, RuntimeError, ImportError, KeyError) as exc:
        print(f"DQI v4 campaign failed: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({
        "candidate_artifact": payload["candidate_artifact"],
        "candidate_artifact_sha256": payload["candidate_artifact_sha256"],
        "candidate_resources": payload["candidate_resources"],
        "authorized_official_verification": payload["authorized_official_verification"],
        "all_salts_passed": payload["all_salts_passed"],
        "verification_results": payload["verification_results"],
        "receipt": str(args.receipt.expanduser().resolve()),
    }, indent=2))
    return 0 if payload["all_salts_passed"] in (None, True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
