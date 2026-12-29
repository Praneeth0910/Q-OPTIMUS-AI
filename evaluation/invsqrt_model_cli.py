"""Run the exhaustive INVSQRT fixed-point numerical model."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from evaluation.invsqrt_model import InvsqrtDesign, evaluate_full_domain


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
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
    result = evaluate_full_domain(
        design,
        chunk_size=args.chunk_size,
        acceptance_margin=args.acceptance_margin,
    )
    print(json.dumps({"design": asdict(design), "result": asdict(result)}, indent=2, sort_keys=True))
    return 0 if result.passed_model_gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
