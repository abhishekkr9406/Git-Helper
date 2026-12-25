# Third-Party Licenses & Notices

**GitHelper** — Copyright © 2026 Abhishek Kumar  
Licensed under the **GNU Lesser General Public License v3.0 or later (`LGPL-3.0-or-later`)**. See [LICENSE](LICENSE).

---

## Bundled Runtime Dependencies

The Windows standalone executable (`GitHelper.exe`), installer (`GitHelper-Setup-v1.1.1.exe`), and portable archive bundle the following open-source libraries inside the distribution:

| Package | Version | License | Source / Upstream |
| :--- | :--- | :--- | :--- |
| **PySide6 / Qt for Python** (`PySide6`, `PySide6_Essentials`, `PySide6_Addons`, `shiboken6`) | 6.11.1 | `LGPL-3.0-only` (also dual-licensed GPL/Commercial by The Qt Company) | [qt.io/qt-for-python](https://www.qt.io/qt-for-python) |
| **watchdog** | 5.0.3 | `Apache-2.0` | [github.com/gorakhargosh/watchdog](https://github.com/gorakhargosh/watchdog) |
| **psutil** | 6.1.1 | `BSD-3-Clause` | [github.com/giampaolo/psutil](https://github.com/giampaolo/psutil) |
| **keyring** | 25.7.0 | `MIT` | [github.com/jaraco/keyring](https://github.com/jaraco/keyring) |
| **pywin32-ctypes** | 0.2.3 | `BSD-3-Clause` | [github.com/enthought/pywin32-ctypes](https://github.com/enthought/pywin32-ctypes) |
| **jaraco.classes / jaraco.functools / jaraco.context / more-itertools** | 3.4.0 / 4.6.0 / 6.1.2 / 11.2.1 | `MIT` | [github.com/jaraco](https://github.com/jaraco) |
| **Python Standard Library** (`urllib.request`, `ssl`, `sqlite3`, `ctypes`, `winreg`, `zlib`) | Python 3.12+ | `PSF-2.0` | [python.org](https://www.python.org/) |

### LGPL-3.0 Notice (PySide6 / Qt)

GitHelper dynamically loads Qt/PySide6 shared libraries packaged inside the application distribution in accordance with GNU LGPL v3.0 requirements. Users may replace or re-link compatible LGPL-licensed Qt libraries or inspect corresponding source code under Qt's open-source distribution terms at <https://www.qt.io/download-open-source>, while building GitHelper directly from source using standard `pip` / PySide6 wheels as documented in [README.md](README.md).

---

## Packaging & Build Tooling (Build-Time Only)

| Tool | Version | License / Notice | Upstream |
| :--- | :--- | :--- | :--- |
| **PyInstaller** | 6.21.0 | `GPL-2.0-or-later` with PyInstaller Bootloader Exception (permits distributing open-source LGPL/MIT/BSD executables) | [pyinstaller.org](https://pyinstaller.org/) |
| **Inno Setup 6** | 6.x | Inno Setup License (Modified BSD-style installer compiler) | [jrsoftware.org/isinfo.php](https://jrsoftware.org/isinfo.php) |

---

## External Prerequisites & Optional Software (Not Bundled)

GitHelper **does not bundle, copy, download in the background, or redistribute** either of the following external tools:

1. **Git for Windows** (`GPL-2.0`) — Required external CLI tool installed separately by the user from <https://git-scm.com/download/win> and invoked on demand via subprocess (`shell=False`).
2. **Recuva** (Proprietary) — Commercial/proprietary file-recovery software copyrighted by **Piriform Software Ltd / Gen Digital Inc.**
   - **No Affiliation or Redistribution:** GitHelper and its contributors are **not affiliated with, endorsed by, or partnered with Piriform or Gen Digital Inc.** No Recuva binary (`Recuva.exe` / `recuva64.exe`), DLL, or installer asset is included anywhere in this repository, the standalone `.exe`, the installer, or the portable `.zip`.
   - GitHelper only checks standard local installation directories (or a user-selected custom `Recuva.exe` path) and opens Piriform/CCleaner's official website (<https://www.ccleaner.com/recuva/download>) in the user's browser if requested.
