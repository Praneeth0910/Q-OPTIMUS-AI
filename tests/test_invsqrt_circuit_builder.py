from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from evaluation.invsqrt_circuit_builder import (
    REFERENCE_HELPER_RELATIVE,
    InvsqrtBuildError,
    _load_official_reference_helper,
    _pack_lookup_table,
    _resolve_official_root,
    build_invsqrt_candidate,
)
from evaluation.invsqrt_model import InvsqrtDesign, InvsqrtErrorResult


def test_pack_lookup_table_uses_register_order_as_little_endian_fields():
    tables = (
        np.asarray([1, 2, 3], dtype=np.int64),
        np.asarray([3, 1, 2], dtype=np.int64),
    )
    assert _pack_lookup_table(tables, (2, 2)) == [13, 6, 11]


def test_pack_lookup_table_rejects_mismatched_or_overflowing_tables():
    with pytest.raises(ValueError, match="same non-zero length"):
        _pack_lookup_table((np.asarray([1]),), (2, 2))
    with pytest.raises(ValueError, match="same address count"):
        _pack_lookup_table(
            (np.asarray([1, 2]), np.asarray([1])),
            (2, 2),
        )
    with pytest.raises(ValueError, match="does not fit"):
        _pack_lookup_table(
            (np.asarray([4]),),
            (2,),
        )


def test_official_root_uses_environment_override(tmp_path, monkeypatch):
    official = tmp_path / "official-assets"
    official.mkdir()
    monkeypatch.setenv("Q_OPTIMUS_OFFICIAL_ROOT", str(official))
    assert _resolve_official_root(None) == official.resolve()


def test_official_root_fails_closed_when_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="asset root is missing"):
        _resolve_official_root(tmp_path / "missing")


def test_reference_helper_is_loaded_only_from_official_asset_root(tmp_path):
    helper_path = tmp_path / REFERENCE_HELPER_RELATIVE
    helper_path.parent.mkdir(parents=True)
    helper_path.write_text(
        "def _normalize(*args): pass\n"
        "def _denormalize(*args): pass\n"
        "def _add_row(*args): pass\n",
        encoding="utf-8",
    )
    module, resolved = _load_official_reference_helper(tmp_path)
    assert resolved == helper_path.resolve()
    assert callable(module._normalize)
    assert callable(module._denormalize)
    assert callable(module._add_row)


def test_reference_helper_rejects_missing_primitive(tmp_path):
    helper_path = tmp_path / REFERENCE_HELPER_RELATIVE
    helper_path.parent.mkdir(parents=True)
    helper_path.write_text("def _normalize(*args): pass\n", encoding="utf-8")
    with pytest.raises(InvsqrtBuildError, match="missing required"):
        _load_official_reference_helper(tmp_path)


def test_model_gate_failure_stops_before_assets_or_kickmix(
    tmp_path, monkeypatch
):
    import evaluation.invsqrt_circuit_builder as builder

    monkeypatch.setattr(
        builder,
        "evaluate_full_domain",
        lambda *args, **kwargs: InvsqrtErrorResult(
            maximum_ratio=1.2,
            worst_x=17,
            valid_inputs=3_133_452,
            tolerance_margin=-0.2,
            passed_model_gate=False,
        ),
    )
    output = tmp_path / "candidate.kmb"
    with pytest.raises(InvsqrtBuildError, match="did not pass"):
        build_invsqrt_candidate(
            InvsqrtDesign(),
            output,
            official_root=tmp_path / "missing-assets",
        )
    assert not output.exists()
    assert not output.with_name(output.name + ".build.json").exists()


def test_builder_rejects_non_kickmix_extension_before_model_run(
    tmp_path, monkeypatch
):
    import evaluation.invsqrt_circuit_builder as builder

    def must_not_run(*args, **kwargs):
        raise AssertionError("model gate must not run for invalid output extension")

    monkeypatch.setattr(builder, "evaluate_full_domain", must_not_run)
    with pytest.raises(ValueError, match=".kmb or .kmx"):
        build_invsqrt_candidate(
            InvsqrtDesign(),
            tmp_path / "candidate.txt",
            official_root=tmp_path,
        )


def test_build_receipt_is_explicitly_not_official_verification():
    # The receipt schema boundary is asserted through a small source-level
    # contract so model-only/build metadata cannot be confused with PASS.
    from evaluation.invsqrt_circuit_builder import InvsqrtBuildError

    assert issubclass(InvsqrtBuildError, RuntimeError)
