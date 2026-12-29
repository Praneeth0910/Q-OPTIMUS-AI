from __future__ import annotations

from pathlib import Path

import pytest

from scripts.optimize_kmx import optimize_file, optimize_lines


def test_cancels_adjacent_identical_self_inverse_gates():
    source = ["CX q0 q1\n", "CX q0 q1\n", "CCX q2 q3 q4\n", "CCX q2 q3 q4\n"]
    result, stats = optimize_lines(source)
    assert result == []
    assert stats["removed_self_inverse_pairs"] == 2


def test_self_inverse_cancellation_requires_identical_condition():
    source = ["CX q0 q1 if b0\n", "CX q0 q1 if b1\n"]
    result, stats = optimize_lines(source)
    assert result == source
    assert stats["removed_self_inverse_pairs"] == 0


def test_merges_exact_decimal_rotations_and_preserves_condition():
    source = ["Z_POW q7 0.125 if b3\n", "Z_POW q7 0.375 if b3\n"]
    result, stats = optimize_lines(source)
    assert result == ["Z_POW q7 0.5 if b3\n"]
    assert stats["merged_z_pow_pairs"] == 1


def test_removes_rotation_pair_that_is_exact_identity_modulo_two():
    source = ["Z_POW q1 0.75\n", "Z_POW q1 1.25\n"]
    result, stats = optimize_lines(source)
    assert result == []
    assert stats["removed_identity_rotations"] == 1


def test_does_not_merge_different_targets_or_conditions():
    source = [
        "Z_POW q1 0.25\n",
        "Z_POW q2 0.25\n",
        "Z_POW q1 0.25 if b0\n",
        "Z_POW q1 0.25 if b1\n",
    ]
    result, stats = optimize_lines(source)
    assert result == source
    assert stats["merged_z_pow_pairs"] == 0


def test_comments_blank_lines_and_metadata_are_barriers():
    source = [
        "X q0\n",
        "# explanation\n",
        "X q0\n",
        "\n",
        "REGISTER r0 \"x\"\n",
        "X q0\n",
        "X q0\n",
    ]
    result, stats = optimize_lines(source)
    assert result == source[:5]
    assert stats["removed_self_inverse_pairs"] == 1


def test_preserves_unknown_instructions_and_inline_comments():
    source = ["HMR q2 b0\n", "CX q0 q1 # keep this\n", "CX q0 q1\n"]
    result, stats = optimize_lines(source)
    assert result == source
    assert stats["removed_self_inverse_pairs"] == 0


def test_file_optimizer_writes_new_file_and_reports_hashes(tmp_path: Path):
    source = tmp_path / "input.kmx"
    destination = tmp_path / "output.kmx"
    source.write_text("REGISTER r0 \"x\"\nX q0\nX q0\n", encoding="utf-8")
    report = optimize_file(source, destination)
    assert destination.read_text(encoding="utf-8") == 'REGISTER r0 "x"\n'
    assert report.input_sha256 != report.output_sha256
    assert report.input_qubit_count == 1
    assert report.output_qubit_count == 0
    assert report.removed_self_inverse_pairs == 1


def test_file_optimizer_refuses_in_place_and_overwrite(tmp_path: Path):
    source = tmp_path / "input.kmx"
    source.write_text("X q0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="different"):
        optimize_file(source, source)
    destination = tmp_path / "output.kmx"
    destination.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError, match="Refusing"):
        optimize_file(source, destination)
    assert destination.read_text(encoding="utf-8") == "keep"


def test_file_optimizer_rejects_binary_or_non_kmx_input(tmp_path: Path):
    source = tmp_path / "input.kmb"
    source.write_bytes(b"binary")
    with pytest.raises(ValueError, match="regular .kmx"):
        optimize_file(source, tmp_path / "output.kmx")
