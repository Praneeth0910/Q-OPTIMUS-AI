"""Conservative, semantics-preserving peephole optimization for Kickmix .kmx files.

Only adjacent identical self-inverse gates and adjacent same-target Z_POW
rotations are rewritten. Unknown instructions and all barriers are preserved.
The output still requires the official benchmark verifier before promotion.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
import tempfile
from pathlib import Path
from typing import Sequence

_GATE_LINE = re.compile(r"^(?P<indent>[ \t]*)(?P<body>[^#]*?)(?P<comment>[ \t]+#.*)?$")
_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
_QUBIT = re.compile(r"^q[0-9]+$")
_BIT = re.compile(r"^b[0-9]+$")
_EXPONENT = re.compile(r"^[+-]?[0-9]+\\.[0-9]+$")
_SELF_INVERSE = {"X", "CX", "CCX", "SWAP", "CSWAP", "Z", "CZ", "CCZ"}
_ARITY = {
    "X": 1, "CX": 2, "CCX": 3, "SWAP": 2, "CSWAP": 3,
    "Z": 1, "CZ": 2, "CCZ": 3, "Z_POW": 1,
}


@dataclass(frozen=True)
class OptimizationReport:
    input_path: str
    output_path: str
    input_sha256: str
    output_sha256: str
    input_instruction_count: int
    output_instruction_count: int
    removed_self_inverse_pairs: int
    merged_z_pow_pairs: int
    removed_identity_rotations: int
    input_qubit_count: int
    output_qubit_count: int


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _line_ending(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    if line.endswith("\r"):
        return "\r"
    return ""


def _parse_gate_line(line: str) -> tuple[str, list[str], str] | None:
    """Return (indent, tokens, ending) for a simple supported gate line."""
    ending = _line_ending(line)
    content = line[: len(line) - len(ending)] if ending else line
    if not content.strip() or content.lstrip().startswith("#"):
        return None
    match = _GATE_LINE.match(content)
    if match is None or match.group("comment") is not None:
        return None
    body = match.group("body").strip()
    if not body:
        return None
    tokens = body.split()
    name = tokens[0]
    if not _NAME.fullmatch(name) or name not in _ARITY:
        return None
    if name == "Z_POW":
        if len(tokens) not in (3, 5):
            return None
        if not _QUBIT.fullmatch(tokens[1]):
            return None
        if not _EXPONENT.fullmatch(tokens[2]):
            return None
        try:
            exponent = Decimal(tokens[2])
            if not exponent.is_finite():
                return None
        except InvalidOperation:
            return None
        if len(tokens) == 5 and (tokens[3] != "if" or not _BIT.fullmatch(tokens[4])):
            return None
    else:
        if len(tokens) not in (_ARITY[name], _ARITY[name] + 2):
            return None
        operands = tokens[1 : 1 + _ARITY[name]]
        if not all(_QUBIT.fullmatch(token) for token in operands):
            return None
        if len(tokens) == _ARITY[name] + 2:
            if tokens[-2] != "if" or not _BIT.fullmatch(tokens[-1]):
                return None
    return match.group("indent"), tokens, ending


def _instruction_count(lines: Sequence[str]) -> int:
    count = 0
    for line in lines:
        parsed = _parse_gate_line(line)
        if parsed is not None:
            count += 1
        else:
            content = line.split("#", 1)[0].strip()
            if content and _NAME.fullmatch(content.split()[0]):
                count += 1
    return count


def _qubit_count(lines: Sequence[str]) -> int:
    highest = -1
    for line in lines:
        content = line.split("#", 1)[0]
        for token in content.split():
            if _QUBIT.fullmatch(token):
                highest = max(highest, int(token[1:]))
    return highest + 1


def optimize_lines(lines: Sequence[str]) -> tuple[list[str], dict[str, int]]:
    """Apply only local exact identities; do not cross comments or metadata."""
    output: list[str] = []
    stats = {
        "removed_self_inverse_pairs": 0,
        "merged_z_pow_pairs": 0,
        "removed_identity_rotations": 0,
    }
    index = 0
    while index < len(lines):
        current = _parse_gate_line(lines[index])
        following = _parse_gate_line(lines[index + 1]) if index + 1 < len(lines) else None
        if current is not None and following is not None:
            indent, tokens, ending = current
            next_indent, next_tokens, next_ending = following
            if tokens[0] in _SELF_INVERSE and tokens == next_tokens:
                stats["removed_self_inverse_pairs"] += 1
                index += 2
                continue
            if tokens[0] == "Z_POW" and next_tokens[0] == "Z_POW":
                # A condition is part of the operation's identity. Never merge
                # rotations that are controlled by different classical bits.
                if tokens[1] == next_tokens[1] and tokens[3:] == next_tokens[3:]:
                    precision = len(tokens[2]) + len(next_tokens[2]) + 4
                    with localcontext() as context:
                        context.prec = precision
                        total = (Decimal(tokens[2]) + Decimal(next_tokens[2])) % Decimal(2)
                    stats["merged_z_pow_pairs"] += 1
                    if total == 0:
                        stats["removed_identity_rotations"] += 1
                        index += 2
                        continue
                    replacement = f"{indent}Z_POW {tokens[1]} {format(total, 'f')}"
                    if len(tokens) == 5:
                        replacement += f" if {tokens[4]}"
                    output.append(replacement + (next_ending or ending))
                    index += 2
                    continue
        output.append(lines[index])
        index += 1
    return output, stats


def optimize_file(input_path: Path, output_path: Path, *, overwrite: bool = False) -> OptimizationReport:
    source = input_path.expanduser().resolve(strict=True)
    destination = output_path.expanduser().resolve()
    if not source.is_file() or source.suffix != ".kmx":
        raise ValueError("Input must be a regular .kmx file")
    if destination == source:
        raise ValueError("Input and output paths must be different")
    if destination.suffix != ".kmx":
        raise ValueError("Output must use the .kmx extension")
    if destination.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing output: {destination}")
    raw = source.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Kickmix .kmx files must be UTF-8") from exc
    lines = text.splitlines(keepends=True)
    optimized, stats = optimize_lines(lines)
    result = "".join(optimized).encode("utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=destination.name + ".",
            suffix=".tmp",
            dir=destination.parent,
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(result)
            handle.flush()
            os.fsync(handle.fileno())
        if destination.exists() and not overwrite:
            raise FileExistsError(f"Refusing to overwrite existing output: {destination}")
        os.replace(temporary_path, destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return OptimizationReport(
        input_path=str(source),
        output_path=str(destination),
        input_sha256=_sha256(raw),
        output_sha256=_sha256(result),
        input_instruction_count=_instruction_count(lines),
        output_instruction_count=_instruction_count(optimized),
        removed_self_inverse_pairs=stats["removed_self_inverse_pairs"],
        merged_z_pow_pairs=stats["merged_z_pow_pairs"],
        removed_identity_rotations=stats["removed_identity_rotations"],
        input_qubit_count=_qubit_count(lines),
        output_qubit_count=_qubit_count(optimized),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="input .kmx circuit")
    parser.add_argument("--output", type=Path, required=True, help="new optimized .kmx path")
    parser.add_argument("--overwrite", action="store_true", help="replace output intentionally")
    args = parser.parse_args(argv)
    try:
        report = optimize_file(args.input, args.output, overwrite=args.overwrite)
    except (OSError, ValueError) as exc:
        print(f"Optimization refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report.__dict__, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
