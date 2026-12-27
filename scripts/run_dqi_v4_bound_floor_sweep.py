"""Sweep DQI v4 register-bound floors and quantify the reliability/resource trade-off.

The sweep reuses one classical simulation sample set for all k_min values,
writes hash-bound bounds profiles, reports the exact probability mass excluded
by each floor, and estimates one-/two-exception frequency from random shots.
Optional --build-circuits compiles each profile with the local KickMix runtime
and records actual Q/T resources. Official verification remains a separate
paired-seed step through scripts/run_dqi_v4_campaign.py.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import importlib
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = REPOSITORY_ROOT / ".runtime" / "dqi-v4-bounds"


class DqiV4BoundsSweepError(RuntimeError):
    """Raised when a DQI v4 bound sweep cannot be completed safely."""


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


def _validate_kmin_values(values: Sequence[int]) -> tuple[int, ...]:
    if not values:
        raise ValueError("kmin_values must be non-empty")
    checked = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("every kmin value must be an integer")
        if not 0 <= value <= 35:
            raise ValueError("kmin values must be in [0, 35]")
        checked.append(value)
    return tuple(sorted(set(checked)))


def _validate_probabilities(probabilities: np.ndarray) -> np.ndarray:
    values = np.asarray(probabilities, dtype=np.float64)
    if values.shape != (36,):
        raise ValueError("weight probabilities must have shape (36,)")
    if (
        not np.isfinite(values).all()
        or (values < 0).any()
        or not np.isclose(values.sum(), 1.0, rtol=0.0, atol=1e-12)
    ):
        raise ValueError("weight probabilities must be finite, non-negative, and sum to one")
    return values


def _build_resources(
    *,
    profile_path: Path,
    decoder_module: Any | None,
    official_root: Path | None,
) -> dict[str, Any]:
    """Build one profile; reload the decoder so it reads this profile's bounds."""
    selected_root = (
        official_root.expanduser().resolve()
        if official_root is not None
        else Path(
            os.environ.get(
                "Q_OPTIMUS_OFFICIAL_ROOT",
                REPOSITORY_ROOT / "data" / "google-verifiable-quantum-circuit-compilation",
            )
        ).expanduser().resolve()
    )
    os.environ["Q_OPTIMUS_OFFICIAL_ROOT"] = str(selected_root)
    selected_kickmix = Path(
        os.environ.get("Q_OPTIMUS_KICKMIX_PATH", selected_root / "kickmix")
    ).expanduser().resolve()
    for entry in (selected_kickmix, selected_root / "verifiers"):
        value = str(entry.resolve())
        if value not in sys.path:
            sys.path.insert(0, value)
    os.environ["Q_OPTIMUS_DQI_V4_BOUNDS_PATH"] = str(profile_path.resolve())

    if decoder_module is None:
        module = importlib.import_module("experiments.dqi_v4.decoder")
        module = importlib.reload(module)
    else:
        module = decoder_module(profile_path)

    circuit = module.build_circuit(m=4095, n=70, degree=12)
    stats = circuit.operation_statistics()
    result = {
        "num_qubits": int(circuit.num_qubits),
        "num_bits": int(circuit.num_bits),
        "num_toffoli_like": int(stats.num_toffoli_like),
        "reaction_depth": int(circuit.reaction_depth()),
        "num_ops": int(len(circuit)),
    }
    del circuit
    gc.collect()
    return result


def run_bound_floor_sweep(
    *,
    kmin_values: Sequence[int] = (16, 17, 18, 19, 20),
    n_random: int = 20_000,
    n_per_weight: int = 500,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    build_circuits: bool = False,
    official_root: Path | None = None,
    model_module: Any | None = None,
    decoder_builder: Callable[[Path], Any] | None = None,
    weight_probabilities: np.ndarray | None = None,
) -> dict[str, Any]:
    """Create empirical register-bound profiles and report their risk/resource trade-offs."""
    floors = _validate_kmin_values(kmin_values)
    if isinstance(n_random, bool) or not isinstance(n_random, int) or n_random <= 0:
        raise ValueError("n_random must be a positive integer")
    if isinstance(n_per_weight, bool) or not isinstance(n_per_weight, int) or n_per_weight <= 0:
        raise ValueError("n_per_weight must be a positive integer")
    if decoder_builder is not None and not build_circuits:
        raise ValueError("decoder_builder requires build_circuits=True")

    if model_module is None:
        from experiments.dqi_v4.model import bounds as model_module

    if weight_probabilities is None:
        from evaluation.dqi_sampling import optimal_dqi_weight_probabilities

        probabilities = _validate_probabilities(
            optimal_dqi_weight_probabilities()
        )
    else:
        probabilities = _validate_probabilities(weight_probabilities)

    run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    run_dir = output_root.expanduser().resolve() / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    ks, sigma_ok, records, exception_counts = model_module.collect_samples(
        n_random,
        n_per_weight,
        min_fixed_weight=max(0, min(floors) - 2),
    )
    if len(ks) < n_random or len(sigma_ok) != len(ks) or len(exception_counts) != len(ks):
        raise DqiV4BoundsSweepError("bounds model returned inconsistent sample arrays")
    if records.shape[0] != len(ks):
        raise DqiV4BoundsSweepError("bounds record count does not match sample count")

    random_exceptions = exception_counts[:n_random]
    random_sigma_ok = sigma_ok[:n_random]
    observed_exception_one = float(np.mean(random_exceptions >= 1))
    observed_exception_two = float(np.mean(random_exceptions >= 2))
    observed_sigma_model_failure = float(np.mean(~random_sigma_ok))

    profile_records: list[dict[str, Any]] = []
    for kmin in floors:
        selected_count = int(np.count_nonzero(ks >= kmin))
        if selected_count == 0:
            raise DqiV4BoundsSweepError(
                f"no simulated samples satisfy the k_min={kmin} bound floor"
            )
        profile = model_module.bounds(ks, records, kmin=kmin)
        profile["k_min"] = kmin
        profile["sample_counts"] = {
            "random": n_random,
            "fixed_weight": len(ks) - n_random,
            "eligible_for_bounds": selected_count,
            "excluded_from_bounds": len(ks) - selected_count,
        }
        profile["excluded_low_weight_probability"] = float(probabilities[:kmin].sum())
        profile["observed_random_exception_ge_1_rate"] = observed_exception_one
        profile["observed_random_exception_ge_2_rate"] = observed_exception_two
        profile["observed_random_sigma_model_failure_rate"] = observed_sigma_model_failure
        profile["observed_random_exception_ge_2_count"] = int(
            np.count_nonzero(random_exceptions >= 2)
        )
        profile["observed_random_sigma_model_failure_count"] = int(
            np.count_nonzero(~random_sigma_ok)
        )
        profile["conservative_failure_union_bound_proxy"] = min(
            1.0,
            profile["excluded_low_weight_probability"]
            + observed_exception_two
            + observed_sigma_model_failure,
        )
        profile["risk_note"] = (
            "Probability mass is exact for the DQI weight distribution. "
            "Exception and sigma-model rates are empirical estimates from the "
            "random sample, not official verifier confidence bounds. The union "
            "bound proxy may be conservative and is not an official score."
        )

        profile_path = run_dir / f"bounds_k{kmin}.json"
        _atomic_json(profile_path, profile)
        record: dict[str, Any] = {
            "k_min": kmin,
            "profile_path": str(profile_path),
            "profile_sha256": _sha256(profile_path),
            "excluded_low_weight_probability": profile["excluded_low_weight_probability"],
            "observed_random_exception_ge_1_rate": observed_exception_one,
            "observed_random_exception_ge_2_rate": observed_exception_two,
            "observed_random_sigma_model_failure_rate": observed_sigma_model_failure,
            "conservative_failure_union_bound_proxy": profile[
                "conservative_failure_union_bound_proxy"
            ],
            "register_bounds_maxima": {
                name: max(profile[name])
                for name in ("AF", "AG", "W", "R", "VF", "VG", "M2", "W2", "LVF", "LVG")
            },
            "circuit_resources": None,
            "circuit_build_status": "NOT_REQUESTED",
        }

        if build_circuits:
            try:
                resources = _build_resources(
                    profile_path=profile_path,
                    decoder_module=decoder_builder,
                    official_root=official_root,
                )
                record["circuit_resources"] = resources
                record["circuit_build_status"] = "BUILT"
            except Exception as exc:
                record["circuit_build_status"] = "BUILD_FAILED"
                record["circuit_build_error"] = f"{type(exc).__name__}: {exc}"
        profile_records.append(record)

    report = {
        "schema_version": 1,
        "experiment": "DQI v4 register-bound floor sweep",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "run_directory": str(run_dir),
        "kmin_values": list(floors),
        "n_random": n_random,
        "n_per_weight": n_per_weight,
        "fixed_weight_floor": max(0, min(floors) - 2),
        "total_simulated_shots": int(len(ks)),
        "weight_probabilities": probabilities.tolist(),
        "profiles": profile_records,
        "resource_builds_requested": build_circuits,
        "official_verification_performed": False,
        "next_step": (
            "Select promising profiles and run scripts/run_dqi_v4_campaign.py "
            "with --bounds-file and --authorize-official-verification. The "
            "paired official baseline comparison is the only score acceptance gate."
        ),
        "evidence_boundary": (
            "Empirical register maxima are based on the recorded simulation "
            "sample, not a formal proof for all syndromes. Weight-floor exclusion "
            "probability is exact under the configured weight distribution; "
            "exception rates are sample estimates."
        ),
    }
    report_path = run_dir / "bound-floor-sweep.json"
    _atomic_json(report_path, report)
    report["report_path"] = str(report_path)
    report["report_sha256"] = _sha256(report_path)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kmin-values", type=int, nargs="+", default=[16, 17, 18, 19, 20])
    parser.add_argument("--random-shots", type=int, default=20_000)
    parser.add_argument("--shots-per-weight", type=int, default=500)
    parser.add_argument("--build-circuits", action="store_true")
    parser.add_argument("--official-root", type=Path, default=None)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    args = parser.parse_args(argv)

    try:
        report = run_bound_floor_sweep(
            kmin_values=args.kmin_values,
            n_random=args.random_shots,
            n_per_weight=args.shots_per_weight,
            output_root=args.output_root,
            build_circuits=args.build_circuits,
            official_root=args.official_root,
        )
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        print(f"DQI v4 bounds sweep failed: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({
        "run_directory": report["run_directory"],
        "kmin_values": report["kmin_values"],
        "total_simulated_shots": report["total_simulated_shots"],
        "profiles": report["profiles"],
        "report_path": report["report_path"],
        "report_sha256": report["report_sha256"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
