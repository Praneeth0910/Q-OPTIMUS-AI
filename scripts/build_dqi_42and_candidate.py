"""Build and optionally verify the DQI reference decoder with the 42-AND multiplier.

All official assets remain local and unmodified. Building is allowed without
running the verifier; simulator execution requires --authorize-official-verification.
When authorized, the script runs the official baseline and optimized circuits
with identical DQI parameters and salts, then writes a hash-bound receipt.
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

COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OFFICIAL_ROOT = REPOSITORY_ROOT / "data" / COMPETITION_SLUG
DEFAULT_OUTPUT = REPOSITORY_ROOT / ".runtime" / "dqi-42and" / "dqi-42and.kmb"
DEFAULT_RECEIPT = REPOSITORY_ROOT / ".runtime" / "dqi-42and" / "verification.json"

EXPECTED_DQI_FILES = {
    "verifiers/dqi/dqi_reference_circuit.py": (
        "2b8e1b80a806157c333a7e308eaf2499ee09de499efbc05875202c327959959e"
    ),
    "verifiers/dqi/verify_submission_dqi.py": (
        "f14274bc0943fb9769ddb01131be6063191a15009fe1caf1d4bdd9fd25194e65"
    ),
}


class Dqi42AndBuildError(RuntimeError):
    """Raised when the local official DQI runtime cannot be loaded safely."""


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


def _load_official_runtime(official_root: Path):
    """Verify pinned DQI sources, then import only from local assets."""
    verifier_root = (official_root / "verifiers").resolve()
    kickmix_location = Path(
        os.environ.get("Q_OPTIMUS_KICKMIX_PATH", str(official_root / "kickmix"))
    ).expanduser().resolve()
    if not (kickmix_location / "kickmix.so").is_file():
        raise FileNotFoundError(
            f"KickMix native library is missing: {kickmix_location / 'kickmix.so'}"
        )

    asset_hashes: dict[str, str] = {}
    for relative, expected in EXPECTED_DQI_FILES.items():
        path = (official_root / relative).resolve()
        try:
            path.relative_to(official_root.resolve())
        except ValueError as exc:
            raise Dqi42AndBuildError(
                f"official DQI path escapes asset root: {relative}"
            ) from exc
        if not path.is_file():
            raise FileNotFoundError(f"required official DQI source is missing: {path}")
        actual = _sha256(path)
        if actual != expected:
            raise Dqi42AndBuildError(
                f"official DQI source fingerprint mismatch for {relative}: "
                f"expected {expected}, got {actual}"
            )
        asset_hashes[relative] = actual

    for location in (str(verifier_root), str(kickmix_location)):
        if location not in sys.path:
            sys.path.insert(0, location)

    km = importlib.import_module("kickmix")
    reference_module = importlib.import_module("dqi.dqi_reference_circuit")
    verifier_module = importlib.import_module("dqi.verify_submission_dqi")

    expected_reference = (
        verifier_root / "dqi" / "dqi_reference_circuit.py"
    ).resolve()
    expected_verifier = (
        verifier_root / "dqi" / "verify_submission_dqi.py"
    ).resolve()
    if Path(reference_module.__file__).resolve() != expected_reference:
        raise Dqi42AndBuildError(
            "the imported DQI reference builder is not from the selected official asset root"
        )
    if Path(verifier_module.__file__).resolve() != expected_verifier:
        raise Dqi42AndBuildError(
            "the imported DQI verifier is not from the selected official asset root"
        )
    return km, reference_module, verifier_module, asset_hashes


def build_42and_circuit(
    *,
    km: Any,
    reference_module: Any,
    m: int = 4095,
    n: int = 70,
    degree: int = 12,
):
    """Build the unmodified Proos-Zalka state machine with a multiplier proxy."""
    from evaluation.dqi_kickmix_emitter import KickMixGf4MultiplierEmitter

    if degree != 12:
        raise ValueError("the 42-AND multiplier is defined only for GF(2^12)")
    field = km.GF2Field(degree)
    builder = km.CircuitBuilder()
    syndromes = [
        builder.create_quantum_register(degree, name=f"S{index}")
        for index in range(n)
    ]
    error_mbuc = [
        builder.create_classical_register(degree, name=f"E{index}")
        for index in range(m)
    ]

    decoder = reference_module.ProosAndZalkaDecoder(n, field)
    proxied_builder = KickMixGf4MultiplierEmitter(builder, km, field)
    decoder.build_syndrome_decoding_mbuc(
        proxied_builder,
        syndromes=syndromes,
        error_mbuc=error_mbuc,
        n_iters=reference_module.default_n_iters(n),
    )
    circuit = proxied_builder.finish_circuit()
    return circuit, proxied_builder.multiplier_and_terms


def _verify_pair(
    *,
    candidate: Any,
    baseline: Any,
    verifier_module: Any,
    m: int,
    n: int,
    degree: int,
    num_shots: int,
    batch_size: int,
    log2_delta: float,
    max_workers: int,
    salts: Sequence[str],
) -> list[dict[str, Any]]:
    spec = verifier_module.ProblemSpecDQI.benchmark_instance(
        m=m,
        n=n,
        degree=degree,
        num_shots=num_shots,
    )
    results = []
    for salt in salts:
        common_seed = int.from_bytes(
            hashlib.sha256(
                b"Q-OPTIMUS-DQI-COMPARISON\\0" + salt.encode("utf-8")
            ).digest()[:8],
            "little",
        )
        row: dict[str, Any] = {"salt": salt, "common_seed": common_seed}
        for label, circuit in (("baseline", baseline), ("candidate_42and", candidate)):
            try:
                summary = verifier_module.verify(
                    circuit,
                    spec,
                    seed=common_seed,
                    salt=salt,
                    batch_size=batch_size,
                    log2_delta=log2_delta,
                    max_workers=max_workers,
                )
                row[label] = {
                    "status": summary["status"],
                    "score": float(summary["score"]),
                    "effective_error_rate": float(summary["effective_error_rate"]),
                    "value_errors": int(summary["value_errors"]),
                    "phase_errors": int(summary["phase_errors"]),
                    "verified_shots": int(summary["verified_shots"]),
                    "toffoli_count": float(summary["toffoli_count"]),
                    "num_qubits": int(summary["num_qubits"]),
                    "reaction_depth": int(summary["reaction_depth"]),
                    "circuit_sha256": summary["circuit_sha256"],
                }
            except Exception as exc:
                row[label] = {
                    "status": "FAIL",
                    "error": f"{type(exc).__name__}: {exc}",
                }

        baseline_score = row.get("baseline", {}).get("score")
        candidate_score = row.get("candidate_42and", {}).get("score")
        row["score_ratio_baseline_over_candidate"] = (
            baseline_score / candidate_score
            if baseline_score and candidate_score and candidate_score > 0
            else None
        )
        results.append(row)
    return results


def build_and_optionally_verify(
    *,
    official_root: Path | None = None,
    output: Path = DEFAULT_OUTPUT,
    receipt: Path = DEFAULT_RECEIPT,
    m: int = 4095,
    n: int = 70,
    degree: int = 12,
    authorize_official_verification: bool = False,
    num_shots: int = 102_400,
    batch_size: int = 256,
    log2_delta: float = -128.0,
    max_workers: int = 1,
    salts: Sequence[str] = ("",),
) -> dict[str, Any]:
    if isinstance(num_shots, bool) or not isinstance(num_shots, int) or num_shots <= 0:
        raise ValueError("num_shots must be a positive integer")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError("batch_size must be a positive integer")
    if num_shots % batch_size:
        raise ValueError("num_shots must be a multiple of batch_size")
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers <= 0:
        raise ValueError("max_workers must be a positive integer")
    if not salts or any(not isinstance(salt, str) for salt in salts):
        raise ValueError("salts must be a non-empty sequence of strings")
    if (
        isinstance(log2_delta, bool)
        or not isinstance(log2_delta, (float, int))
        or log2_delta > 0
    ):
        raise ValueError("log2_delta must be a number <= 0")

    if authorize_official_verification and (m, n, degree) != (4095, 70, 12):
        raise ValueError(
            "official baseline comparison is pinned to the competition instance "
            "(m=4095, n=70, degree=12)"
        )
    if output.suffix.lower() not in {".kmb", ".kmx"}:
        raise ValueError("candidate output suffix must be .kmb or .kmx")

    root = _resolve_official_root(official_root)
    km, reference_module, verifier_module, asset_hashes = _load_official_runtime(root)
    circuit, multiplier_terms = build_42and_circuit(
        km=km,
        reference_module=reference_module,
        m=m,
        n=n,
        degree=degree,
    )

    output_path = output.expanduser().resolve()
    if output_path.exists():
        raise FileExistsError(
            f"refusing to overwrite existing candidate artifact: {output_path}"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    file_format = "kmx" if output_path.suffix.lower() == ".kmx" else "kmb"
    circuit.to_file(str(output_path), format=file_format)
    candidate_hash = _sha256(output_path)
    stats = circuit.operation_statistics()
    payload: dict[str, Any] = {
        "schema_version": 1,
        "benchmark": "DQI",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "official_asset_root": str(root),
        "official_source_hashes": asset_hashes,
        "candidate_artifact": str(output_path),
        "candidate_artifact_sha256": candidate_hash,
        "multiplier": {
            "name": "GF4^6-CRT-42-AND",
            "bilinear_and_terms": multiplier_terms,
            "official_field_degree": degree,
        },
        "build_resources": {
            "num_qubits": int(circuit.num_qubits),
            "num_bits": int(circuit.num_bits),
            "num_toffoli_like": int(stats.num_toffoli_like),
            "reaction_depth": int(circuit.reaction_depth()),
            "num_ops": int(len(circuit)),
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
        baseline_path = (root / "sample_submission" / "dqi.kmb").resolve()
        if not baseline_path.is_file():
            raise FileNotFoundError(
                f"official DQI baseline circuit is missing: {baseline_path}"
            )
        baseline = km.Circuit.from_file(str(baseline_path), format="kmb")
        results = _verify_pair(
            candidate=circuit,
            baseline=baseline,
            verifier_module=verifier_module,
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
        payload["baseline_artifact_sha256"] = _sha256(baseline_path)
        payload["all_salts_passed"] = all(
            row.get("candidate_42and", {}).get("status") == "PASS"
            for row in results
        )

    _atomic_json(receipt.expanduser().resolve(), payload)
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--receipt", type=Path, default=DEFAULT_RECEIPT)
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
        payload = build_and_optionally_verify(
            official_root=args.official_root,
            output=args.output,
            receipt=args.receipt,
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
        print(f"DQI 42-AND build/verification failed: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({
        "candidate_artifact": payload["candidate_artifact"],
        "candidate_artifact_sha256": payload["candidate_artifact_sha256"],
        "build_resources": payload["build_resources"],
        "authorized_official_verification": payload["authorized_official_verification"],
        "all_salts_passed": payload["all_salts_passed"],
        "verification_results": payload["verification_results"],
        "receipt": str(args.receipt.expanduser().resolve()),
    }, indent=2))
    return 0 if payload["all_salts_passed"] in (None, True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
