"""Bundled runtime asset resolution for GitHelper."""

from __future__ import annotations

import sys
from pathlib import Path


def get_asset_path(filename: str) -> Path:
    """Resolve an asset file path both from source tree and PyInstaller _MEIPASS."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        for candidate in (
            Path(meipass) / "githelper" / "assets" / filename,
            Path(meipass) / "assets" / filename,
        ):
            if candidate.exists():
                return candidate
        return Path(meipass) / "githelper" / "assets" / filename

    return Path(__file__).resolve().parent / filename


def get_token_guide_path() -> Path:
    """Return the path to the bundled visual GitHub token creation guide PNG."""
    return get_asset_path("token_guide.png")
