"""Optional external deep file recovery helper (Recuva Add-on).

GitHelper NEVER bundles, copies, redistributes, or silently downloads Recuva
(proprietary software copyrighted by Gen Digital Inc.). Instead, this module
detects an existing user-installed Recuva executable or opens the official
download page on demand.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from githelper.diagnostics.logger import get_logger

logger = get_logger(__name__)

RECUVA_DOWNLOAD_URL = "https://www.ccleaner.com/recuva/download"


def get_standard_recuva_paths() -> list[Path]:
    """Return standard Windows install locations where Recuva may be installed."""
    candidates: list[Path] = []
    seen: set[str] = set()

    roots: list[Path] = []
    for env_key in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        val = os.environ.get(env_key)
        if val:
            roots.append(Path(val))

    if os.name == "nt":
        roots.extend([Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)")])

    for root in roots:
        for exe_name in ("recuva64.exe", "recuva.exe"):
            cand = root / "Recuva" / exe_name
            key = str(cand).lower()
            if key not in seen:
                seen.add(key)
                candidates.append(cand)

    return candidates


def detect_recuva_executable(custom_path: str = "") -> Path | None:
    """Locate an installed Recuva executable via custom path, standard paths, or PATH."""
    if custom_path and custom_path.strip():
        custom = Path(custom_path.strip())
        if custom.is_file() and custom.suffix.lower() == ".exe":
            return custom

    for cand in get_standard_recuva_paths():
        if cand.is_file():
            return cand

    for exe_name in ("recuva64", "recuva"):
        found = shutil.which(exe_name)
        if found:
            p = Path(found)
            if p.is_file():
                return p

    return None


def launch_recuva(exe_path: Path) -> tuple[bool, str]:
    """Launch user-installed Recuva on demand.

    On Windows, uses ShellExecuteW 'runas' because Recuva requires Windows
    administrator elevation to scan drives.
    """
    if not exe_path.is_file() or exe_path.suffix.lower() != ".exe":
        return False, f"Recuva executable not found: {exe_path}"

    if os.name == "nt":
        try:
            import ctypes

            rc = int(
                ctypes.windll.shell32.ShellExecuteW(
                    None,
                    "runas",
                    str(exe_path),
                    None,
                    str(exe_path.parent),
                    1,
                )
            )
            if rc > 32:
                logger.info(f"Launched external Recuva executable: {exe_path}")
                return True, ""
            if rc == 1223:
                return False, "Elevation prompt was cancelled by the user."
            return False, f"Windows could not launch Recuva (ShellExecute code {rc})."
        except Exception as e:
            logger.error(f"Failed launching Recuva with elevation: {e}")
            return False, str(e)

    try:
        subprocess.Popen([str(exe_path)], cwd=str(exe_path.parent))
        return True, ""
    except Exception as e:
        return False, str(e)
