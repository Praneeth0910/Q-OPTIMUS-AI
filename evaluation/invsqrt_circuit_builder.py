"""Build an INVSQRT KickMix circuit from the exhaustive integer design model.

The competition-supplied reference helper and KickMix runtime are loaded from
the owner's local competition asset directory. Neither is copied or modified.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from typing import Any, Sequence

import numpy as np

from evaluation.invsqrt_model import (
    INPUT_WIDTH,
    InvsqrtDesign,
    build_coefficient_table,
    evaluate_full_domain,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
DEFAULT_OFFICIAL_ROOT = (
    REPOSITORY_ROOT / "data" / COMPETITION_SLUG
)
REFERENCE_HELPER_RELATIVE = Path(
    "verifiers" / "invsqrt" / "nr_reference_circuit.py"
)


class InvsqrtBuildError(RuntimeError):
    """Raised when a candidate cannot be built safely."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_official_root(official_root: Path | None) -> Path:
    raw = official_root or Path(
        os.environ.get("Q_OPTIMUS_OFFICIAL_ROOT", str(DEFAULT_OFFICIAL_ROOT))
    )
    root = raw.expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(
            f"Official competition asset root is missing: {root}. "
            "Run python scripts/fetch_competition_assets.py first."
        )
    return root


def _load_official_reference_helper(official_root: Path) -> tuple[ModuleType, Path]:
    """Load the official helper by absolute path without shadowing project modules."""
    helper_path = (official_root / REFERENCE_HELPER_RELATIVE).resolve()
    try:
        helper_path.relative_to(official_root.resolve())
    except ValueError as exc:
        raise InvsqrtBuildError(
            "Official INVSQRT helper resolves outside the competition asset root"
        ) from exc
    if not helper_path.is_file():
        raise FileNotFoundError(
            f"Official INVSQRT circuit helper is missing: {helper_path}"
        )

    spec = importlib.util.spec_from_file_location(
        "q_optimus_official_invsqrt_reference", helper_path
    )
    if spec is None or spec.loader is None:
        raise InvsqrtBuildError(
            f"Could not create an import specification for {helper_path}"
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    required = ("_normalize", "_denormalize", "_add_row")
    missing = [name for name in required if not callable(getattr(module, name, None))]
    if missing:
        raise InvsqrtBuildError(
            "Official helper is missing required circuit primitives: "
            + ", ".join(missing)
        )
    return module, helper_path


def _load_kickmix(official_root: Path):
    """Import KickMix from the official asset tree or an explicitly configured path."""
    configured = os.environ.get("Q_OPTIMUS_KICKMIX_PATH")
    if configured:
        configured_path = Path(configured).expanduser().resolve()
        if not configured_path.is_dir():
            raise FileNotFoundError(
                f"Q_OPTIMUS_KICKMIX_PATH is not a directory: {configured_path}"
            )
        if str(configured_path) not in sys.path:
            sys.path.insert(0, str(configured_path))
    else:
        default_path = (official_root / "kickmix").resolve()
        if default_path.is_dir() and str(default_path) not in sys.path:
            sys.path.insert(0, str(default_path))
    try:
        import kickmix as km
    except ImportError as exc:
        raise InvsqrtBuildError(
            "KickMix could not be imported. Install/use the competition KickMix "
            "runtime and set Q_OPTIMUS_KICKMIX_PATH if its module directory is "
            "not the default official_root/kickmix."
        ) from exc
    return km


def _pack_lookup_table(
    tables: tuple[np.ndarray, ...],
    register_widths: tuple[int, ...],
) -> list[int]:
    """Pack coefficient tables into one little-endian QROM word per address."""
    if not tables or len(tables) != len(register_widths):
        raise ValueError("tables and register_widths must have the same non-zero length")
    if any(width <= 0 for width in register_widths):
        raise ValueError("every coefficient register width must be positive")
    address_count = len(tables[0])
    if any(len(table) != address_count for table in tables):
        raise ValueError("all coefficient tables must have the same address count")
    offsets: list[int] = []
    offset = 0
    for width in register_widths:
        offsets.append(offset)
        offset += width
    packed = [0] * address_count
    for address in range(address_count):
        word = 0
        for index, table in enumerate(tables):
            value = int(table[address])
            if value < 0 or value >= 1 << register_widths[index]:
                raise ValueError(
                    f"coefficient {index} at address {address} does not fit its register"
                )
            word |= value << offsets[index]
        packed[address] = word
    return packed


def _zero_flag(builder, inverse: bool, bits, flag, km) -> None:
    """Compute or uncompute a zero-test flag with measurement-based AND cleanup."""
    bit_list = list(bits)
    if not bit_list:
        raise ValueError("zero-test flag requires at least one bit")
    builder.x(km.array(bit_list))
    if len(bit_list) == 1:
        builder.cx(bit_list[0], flag)
    else:
        chain = builder.alloc_qubits(max(len(bit_list) - 2, 0))
        previous = bit_list[0]
        for index, qubit in enumerate(bit_list[1:-1]):
            builder.init_and(previous, qubit, chain[index])
            previous = chain[index]
        (builder.del_and if inverse else builder.init_and)(
            previous, bit_list[-1], flag
        )
        for index in reversed(range(len(bit_list) - 2)):
            left = chain[index - 1] if index else bit_list[0]
            builder.del_and(left, bit_list[index + 1], chain[index])
        builder.free(chain)
    builder.x(km.array(bit_list))


def _normalize_binary(
    builder, inverse: bool, x, shift_bits, km, *, unit: int = 2
) -> None:
    stages = list(reversed(range(len(shift_bits))))
    for index in (reversed(stages) if inverse else stages):
        shift = unit * (2**index)
        if inverse:
            builder.right_rotate(x, shift, control=shift_bits[index])
            _zero_flag(
                builder, True, x[len(x) - shift :], shift_bits[index], km
            )
        else:
            _zero_flag(
                builder, False, x[len(x) - shift :], shift_bits[index], km
            )
            builder.left_rotate(x, shift, control=shift_bits[index])


def _denormalize_binary(
    builder, inverse: bool, shift_bits, y1, base: int
) -> None:
    stages = list(range(len(shift_bits)))
    reach = base
    lanes = []
    for index in stages:
        reach = min(len(y1), reach + 2**index)
        lanes.append(y1[:reach])
    for index in (reversed(stages) if inverse else stages):
        (builder.right_rotate if inverse else builder.left_rotate)(
            lanes[index], 2**index, control=shift_bits[index]
        )


def _build_circuit(design: InvsqrtDesign, official_root: Path):
    """Synthesize the model's reversible pipeline using KickMix primitives."""
    km = _load_kickmix(official_root)
    nr, helper_path = _load_official_reference_helper(official_root)

    builder = km.CircuitBuilder()
    x = builder.create_quantum_register(INPUT_WIDTH, name="x")
    flags = builder.alloc_qubits(
        5 if design.single_bit_normalization
        else 4 if design.binary_normalization
        else 10
    )
    widths = design.coefficient_widths
    output_width = design.output_fraction_bits
    y1 = builder.alloc_qubits(output_width + 1)
    registers = [y1[: widths[0] + 1]] + [
        builder.alloc_qubits(widths[index])
        for index in range(1, design.degree + 1)
    ]

    spare = list(y1[widths[0] + 1 :])
    scratch_width = max(len(register) for register in registers)
    extra = builder.alloc_qubits(max(scratch_width - len(spare), 0))
    scratch = km.array((spare + list(extra))[:scratch_width])

    tables = build_coefficient_table(design)
    packed = _pack_lookup_table(
        tables, (widths[0] + 1,) + tuple(widths[1:])
    )
    lookup_target = km.array(
        [qubit for register in registers for qubit in register]
    )
    if design.single_bit_normalization:
        address = km.array(
            list(x[INPUT_WIDTH - design.address_bits : INPUT_WIDTH - 1])
            + [flags[0]]
        )
    else:
        address = x[INPUT_WIDTH - design.address_bits :]

    def horner(inverse: bool) -> None:
        steps = list(
            enumerate(range(design.degree - 1, -1, -1))
        )
        ordered_steps = reversed(steps) if inverse else steps
        for step, coefficient_index in ordered_steps:
            accumulator = registers[coefficient_index + 1]
            target = registers[coefficient_index]
            for exponent in design.used_delta_exponents(step):
                control = x[design.mantissa_fraction_bits - exponent]
                shift = (
                    widths[coefficient_index + 1]
                    + exponent
                    - widths[coefficient_index]
                )
                terms = [
                    (accumulator[index], index - shift)
                    for index in range(max(0, shift), len(accumulator))
                    if index - shift < len(target)
                ]
                if not terms:
                    continue
                if design.controlled_adders:
                    low = terms[0][1]
                    source = km.array([qubit for qubit, _ in terms])
                    (builder.iadd if inverse else builder.isub)(
                        source,
                        target=target[low:],
                        control=control,
                    )
                else:
                    nr._add_row(
                        builder,
                        inverse,
                        control,
                        terms,
                        target,
                        scratch,
                        subtract=True,
                    )

    def compute(inverse: bool) -> None:
        if design.single_bit_normalization:
            normalize = lambda inverse_flag: _normalize_binary(
                builder, inverse_flag, x, flags, km, unit=1
            )
            denormalize = lambda inverse_flag: _denormalize_binary(
                builder, inverse_flag, flags[1:], y1, widths[0] + 1
            )
        elif design.binary_normalization:
            normalize = lambda inverse_flag: _normalize_binary(
                builder, inverse_flag, x, flags, km
            )
            denormalize = lambda inverse_flag: _denormalize_binary(
                builder, inverse_flag, flags, y1, widths[0] + 1
            )
        else:
            normalize = lambda inverse_flag: nr._normalize(
                builder, inverse_flag, x, flags
            )
            denormalize = lambda inverse_flag: nr._denormalize(
                builder, inverse_flag, flags, y1
            )

        if not inverse:
            normalize(False)
            builder.init_lookup(
                table=packed, address=address, target=lookup_target
            )
            horner(False)
            denormalize(False)
        else:
            denormalize(True)
            horner(True)
            builder.del_lookup(
                table=packed, address=address, target=lookup_target
            )
            normalize(True)

    compute(False)
    for index in range(design.dropped_phase_bits, len(y1)):
        if index - output_width + 1 < 1:
            builder.z_pow(
                y1[index],
                Fraction(2) ** (index - output_width + 1),
            )
    compute(True)

    builder.free(flags)
    builder.free(y1)
    for register in registers[1:]:
        builder.free(register)
    builder.free(extra)

    circuit = builder.finish_circuit()
    return circuit, km, helper_path


def build_invsqrt_candidate(
    design: InvsqrtDesign,
    output_path: Path,
    *,
    official_root: Path | None = None,
    acceptance_margin: float = 0.985,
    chunk_size: int = 131_072,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Run the exhaustive model gate, synthesize, and write a hash-bound receipt."""
    output = output_path.expanduser().resolve()
    if output.suffix.lower() not in {".kmb", ".kmx"}:
        raise ValueError("output_path must end in .kmb or .kmx")
    if output.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite candidate: {output}")
    receipt_path = output.with_name(output.name + ".build.json")
    if receipt_path.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite build receipt: {receipt_path}")
    output.parent.mkdir(parents=True, exist_ok=True)

    model_result = evaluate_full_domain(
        design,
        chunk_size=chunk_size,
        acceptance_margin=acceptance_margin,
    )
    if not model_result.passed_model_gate:
        raise InvsqrtBuildError(
            "INVSQRT integer model did not pass the full-domain gate: "
            f"maximum error/tolerance ratio={model_result.maximum_ratio:.12g} "
            f"at x={model_result.worst_x}; required < {acceptance_margin}"
        )

    root = _resolve_official_root(official_root)
    circuit, km, helper_path = _build_circuit(design, root)
    stats = circuit.operation_statistics()
    kickmix_module_path = Path(str(getattr(km, "__file__", ""))).resolve()
    kickmix_module_hash = (
        _sha256(kickmix_module_path) if kickmix_module_path.is_file() else None
    )
    asset_manifest_path = root / ".asset-manifest.json"
    asset_manifest_hash = (
        _sha256(asset_manifest_path) if asset_manifest_path.is_file() else None
    )
    metrics = {
        "qubits": int(circuit.num_qubits),
        "toffoli_like_operations": int(stats.num_toffoli_like),
        "rotation_operations": (
            int(stats.num_angle_ops)
            if hasattr(stats, "num_angle_ops")
            else None
        ),
        "model_maximum_error_over_tolerance": model_result.maximum_ratio,
        "model_worst_x": model_result.worst_x,
        "model_inputs_checked": model_result.valid_inputs,
    }

    temporary_output = output.with_name(
        f".{output.stem}.{uuid.uuid4().hex}.tmp{output.suffix.lower()}"
    )
    temporary_receipt = receipt_path.with_name(
        f".{receipt_path.name}.{uuid.uuid4().hex}.tmp"
    )
    try:
        circuit.to_file(
            str(temporary_output),
            format=output.suffix.lower().lstrip("."),
        )
        if not temporary_output.is_file() or temporary_output.stat().st_size == 0:
            raise InvsqrtBuildError("KickMix did not produce a non-empty circuit file")
        artifact_hash = _sha256(temporary_output)
        receipt = {
            "schema_version": 1,
            "benchmark_id": "INVSQRT",
            "candidate_id": output.stem,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "artifact_path": str(output),
            "artifact_format": output.suffix.lower().lstrip("."),
            "artifact_sha256": artifact_hash,
            "design": asdict(design),
            "model_gate": {
                **asdict(model_result),
                "acceptance_margin": acceptance_margin,
                "full_domain": True,
            },
            "static_circuit_metrics": metrics,
            "official_reference_helper": (
                REFERENCE_HELPER_RELATIVE.as_posix()
            ),
            "official_reference_helper_sha256": _sha256(helper_path),
            "builder_source_sha256": _sha256(Path(__file__)),
            "model_source_sha256": _sha256(
                Path(__file__).with_name("invsqrt_model.py")
            ),
            "kickmix_module": str(kickmix_module_path),
            "kickmix_module_sha256": kickmix_module_hash,
            "kickmix_version": getattr(km, "__version__", None),
            "official_asset_manifest_sha256": asset_manifest_hash,
            "official_verifier_run": False,
            "official_verification_status": "NOT_RUN",
            "notes": [
                "A full-domain integer-model gate is not an official circuit verification.",
                "Run the official INVSQRT verifier on this exact artifact hash before promotion.",
                "Do not treat static counts as the official benchmark score.",
            ],
        }
        with temporary_receipt.open("w", encoding="utf-8") as handle:
            json.dump(receipt, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_output, output)
        os.replace(temporary_receipt, receipt_path)
    except BaseException:
        temporary_output.unlink(missing_ok=True)
        temporary_receipt.unlink(missing_ok=True)
        raise
    return receipt


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--official-root", type=Path, default=None)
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
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)

    try:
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
        receipt = build_invsqrt_candidate(
            design,
            args.output,
            official_root=args.official_root,
            acceptance_margin=args.acceptance_margin,
            chunk_size=args.chunk_size,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError, InvsqrtBuildError, ImportError) as exc:
        print(f"INVSQRT build failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
