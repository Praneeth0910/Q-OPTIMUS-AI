from __future__ import annotations

import pytest

from submission.assemble import main


def test_submission_assembler_module_exposes_cli_help(capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    output = capsys.readouterr().out
    assert "--invsqrt-manifest" in output
    assert "--dqi-manifest" in output
    assert "--dfthcsos-manifest" in output
