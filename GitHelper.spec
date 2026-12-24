# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

block_cipher = None

project_dir = Path(SPECPATH).resolve()

datas = [
    (str(project_dir / "resources"), "resources"),
    (str(project_dir / "src" / "githelper" / "assets"), "githelper/assets"),
]

hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
    "PySide6.QtNetwork",
    "watchdog.observers",
    "watchdog.events",
    "psutil",
    "sqlite3",
    "ctypes",
    "winreg",
    "keyring",
    "keyring.backends",
    "keyring.backends.Windows",
    "win32ctypes",
    "win32ctypes.pywin32",
]

a = Analysis(
    [str(project_dir / "src" / "githelper" / "__main__.py")],
    pathex=[str(project_dir / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="GitHelper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # Windowed desktop app (zero flashing CMD windows)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(project_dir / "resources" / "icons" / "githelper.ico"),
)
