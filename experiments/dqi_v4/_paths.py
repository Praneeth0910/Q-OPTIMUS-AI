"""Resolve the owner's local competition assets for the DQI v4 experiment."""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
COMPETITION_SLUG = "google-verifiable-quantum-circuit-compilation"
OFFICIAL_ROOT = Path(
    os.environ.get(
        "Q_OPTIMUS_OFFICIAL_ROOT",
        REPOSITORY_ROOT / "data" / COMPETITION_SLUG,
    )
).expanduser().resolve()
KICKMIX_ROOT = Path(
    os.environ.get("Q_OPTIMUS_KICKMIX_PATH", OFFICIAL_ROOT / "kickmix")
).expanduser().resolve()
VERIFIERS_ROOT = (OFFICIAL_ROOT / "verifiers").resolve()

for entry in (KICKMIX_ROOT, VERIFIERS_ROOT):
    text_path = str(entry)
    if text_path not in sys.path:
        sys.path.insert(0, text_path)
