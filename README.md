<div align="center">
  <img src="resources/icons/githelper.png" alt="GitHelper Icon" width="88" height="88" />
  <h1>GitHelper</h1>
  <p><strong>Safe, local-first Windows desktop companion for saving your projects to GitHub — zero terminal required.</strong></p>

  <p>
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest"><img src="https://img.shields.io/github/v/release/abhishekkr9406/Git-Helper?label=Latest%20Release&color=0088ff&style=for-the-badge" alt="Latest Release" /></a>
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases"><img src="https://img.shields.io/github/downloads/abhishekkr9406/Git-Helper/total?color=2ea44f&style=for-the-badge" alt="Total Downloads" /></a>
    <img src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20(x64)-1e293b?style=for-the-badge&logo=windows" alt="Windows 10 / 11 x64" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-LGPL--3.0--or--later-22c55e?style=for-the-badge" alt="License LGPL-3.0-or-later" /></a>
    <a href="https://abhishekkr9406.github.io/Git-Helper/"><img src="https://img.shields.io/badge/Downloads-All%20Versions%20Portal-6366f1?style=for-the-badge&logo=githubpages&logoColor=white" alt="All Versions Download Portal" /></a>
  </p>

  <h3>
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Setup-v1.1.1.exe">⬇️ Download Installer (v1.1.1)</a> &nbsp;·&nbsp;
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper.exe">Standalone .exe</a> &nbsp;·&nbsp;
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Portable-v1.1.1-win64.zip">Portable .zip</a> &nbsp;·&nbsp;
    <a href="https://abhishekkr9406.github.io/Git-Helper/">All Versions Download Page</a>
  </h3>
</div>

---

## What GitHelper Does

GitHelper runs quietly in your Windows System Tray, monitors when modified files are sitting unsaved, reminds you before laptop battery loss or Windows shutdown, and lets you **select files, update from remote, create version tags, sync forks, and push cleanly to GitHub** without opening Command Prompt or PowerShell.

- **Zero Terminal Required:** Initialize Git on plain local folders, create new GitHub repositories (`Publish to GitHub`), pull upstream changes cleanly, auto-fork read-only repositories, and push commits with a single click.
- **Safety Preflight Built In:** Never runs `git push --force` or destructive `git reset --hard`. Preserves local commits on network errors for safe retry and warns before staging `.env` files, private keys, or binaries over `50 MB`.
- **Resilient Startup & Local Storage:** Handles moved, deleted, plain non-Git, or broken folders cleanly with inline recovery actions, stores settings locally under `%LOCALAPPDATA%\GitHelper`, and verifies updates with strict `SHA256SUMS.txt` checks.
- **Accessible by Design:** Includes 5 live themes—**Dark**, **Light**, **Midnight**, **High Contrast Dark**, and **High Contrast Light**—plus custom animated toggle switches and keyboard navigation.

---

## Screenshots Gallery (`v1.1.1`)

| Repositories, File Selection & Forks | Version History & Non-Destructive Export |
| :---: | :---: |
| ![Repositories View](docs/screenshots/repositories.png) | ![Version History View](docs/screenshots/versions.png) |

| 1-Click Guided GitHub Token Connect | Smart Reminders, Quiet Hours & Custom Triggers |
| :---: | :---: |
| ![Connect GitHub Dialog](docs/screenshots/connect-github.png) | ![Reminders View](docs/screenshots/reminders.png) |

| Crash Recovery & Optional Recuva Add-on | Settings → General & Software Updates |
| :---: | :---: |
| ![Recovery View](docs/screenshots/recovery.png) | ![General Settings and Software Updates](docs/screenshots/settings-general.png) |

| Settings → 5 Live Accessibility Themes | Settings → Global GitHub Account |
| :---: | :---: |
| ![Appearance Themes](docs/screenshots/settings-appearance.png) | ![Account Settings](docs/screenshots/settings-account.png) |

---

## Download & Installation (For Everyone)

Choose any option from the **[Latest GitHub Release (v1.1.1)](https://github.com/abhishekkr9406/Git-Helper/releases/latest)** or browse every historical build on the **[All Versions Download Portal](https://abhishekkr9406.github.io/Git-Helper/)**:

### Option A: Windows Installer (Recommended)
1. Download **[`GitHelper-Setup-v1.1.1.exe`](https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Setup-v1.1.1.exe)**.
2. Run the setup wizard. It installs cleanly per-user (no administrator password required unless you choose system-wide installation) and upgrades existing versions in place with zero duplicate Start Menu or Desktop shortcuts.
3. Choose optional tasks: **Create a desktop shortcut** and **Start GitHelper automatically when Windows starts**.

### Option B: Standalone Executable or Portable ZIP
- **Standalone EXE:** Download **[`GitHelper.exe`](https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper.exe)** directly and run it anywhere.
- **Portable ZIP:** Download **[`GitHelper-Portable-v1.1.1-win64.zip`](https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Portable-v1.1.1-win64.zip)**, extract to any folder (e.g., `C:\Tools\GitHelper`), and launch `GitHelper.exe`.

### Prerequisite & SHA-256 Checksum Verification
- **Git for Windows** (`git` on `PATH`) is required: [git-scm.com/download/win](https://git-scm.com/download/win). If missing, GitHelper displays a setup banner with a direct download link.
- Verify your download against **`SHA256SUMS.txt`** from the release assets in PowerShell:
  ```powershell
  Get-FileHash .\GitHelper-Setup-v1.1.1.exe -Algorithm SHA256
  # Compare output against SHA256SUMS.txt
  ```

### Upgrading from `v1.0.0` or `v1.1.0` to `v1.1.1`
- Simply run `GitHelper-Setup-v1.1.1.exe` directly over your existing installation (or click **Update Now** inside `v1.1.1+`).
- The installer uses a permanent application ID and sends a clean `--quit` signal to any running tray instance so there are **no file-lock prompts**, **no duplicate Start Menu/Desktop shortcuts**, and **zero loss** of your tracked repositories, custom triggers, recovery snapshots, theme choices, or GitHub credentials.

### Windows SmartScreen Note
Because GitHelper is an independent open-source release without a commercial EV code-signing certificate, Windows Defender SmartScreen may show *"Windows protected your PC"* on first launch. After verifying your download hash matches `SHA256SUMS.txt`, click **More info → Run anyway**.

---

## Quick Start (2-Minute Guide)

1. **Launch GitHelper** from the Start Menu, Desktop shortcut, or portable folder.
2. **Connect GitHub:** Click the standalone circular **Account badge** in the top-right corner → **Connect GitHub**. GitHelper opens GitHub's pre-filled token page and displays the built-in **Visual Guide**. Generate your token, click **Paste**, and click **Connect**.
3. **Add a Project Folder:** Click **+ Add Folder** and pick any local folder or existing Git repository.
4. **Select Files & Push:** Review checked files in **Files to Save**, type a short commit message (plus an optional version tag such as `v1.1.1`), and click **Commit & Push**.

---

## Complete Feature & Module Guide

### 1. Repositories (Files to Save, Update / Pull, Publish & Forks)
- **Selective File Staging:** Lists modified (`[M]`), added (`[A]`), deleted (`[D]`), renamed, and untracked (`[??]`) files with **Select All / Deselect All** controls—only checked paths are staged and committed (including spaces and deletions), and automatic `user.name`/`user.email` author fallbacks prevent `Author identity unknown` errors.
- **Unpushed Local Commits (`Push (N commits)`):** When you have `0` changed working files but unpushed local commits (`ahead > 0`), GitHelper keeps the primary action active as **`Push (N commits)`**—no empty commit required.
- **Safe Update / Pull & Conflict Detection:** Click **Update / Pull** (or **Update / Pull & Retry** after a rejected push) to run `git fetch` + `git pull --rebase --autostash`. If a rebase conflict occurs, GitHelper aborts cleanly, leaves your changes intact, lists the exact conflicting files, and blocks accidental commits until conflicts are resolved and **Refresh**ed.
- **New Folders (`Publish to GitHub`) & Branch Setup:** Plain folders offer one-click Git initialization (with a sensible `.gitignore`) or **Publish to GitHub** (Private or Public repo creation via API). Branches without upstream tracking automatically push with `-u <remote> <branch>`.
- **Full Forked Repository Support:**
  - Automatically displays a prominent **`Forked`** / **`Forked from owner/repo`** badge from GitHub metadata or local `upstream` detection.
  - Always pushes strictly to your **`origin`** fork—never to `upstream`.
  - Use **Sync Fork** to merge upstream parent commits safely, or click **Fork & Push** if you clone someone else's repo without write permissions.
- **Missing / Corrupted Folder Recovery:** If a previously added folder is moved, deleted, or has a damaged `.git` folder, GitHelper never crashes—it displays an inline status card with **Remove from List**.

### 2. Version History & Safe Non-Destructive Export
Open the **Versions / History** tab inside **Repositories** to review recent commits (short `SHA`, message, date, `Pushed` / `Local only` badge, and version tags), inspect file diffs via **View Changes**, add release tags with **Create Tag**, or click **Export Copy to Folder...** to copy any historical snapshot safely into another folder without modifying your live working directory.

### 3. Global GitHub Account & Top-Right Account Badge
- **Always-Visible Top-Right Profile Badge:** Shows green (connected initial), gray (disconnected), or amber (auth attention) across every view (`Repositories`, `Reminders`, `Recovery`, `Settings`), with quick actions (**Test Connection**, **Manage Account**, **Connect GitHub** / **Disconnect**).
- **Flexible Token Support:** Accepts full Classic PATs (`repo`, `workflow`, `read:user`), minimal **`repo`-only Classic PATs**, tightly scoped **Fine-Grained PATs (`github_pat_...` with `Contents: Read and write`**, falling back automatically to `/rate_limit` if `/user` returns `403`), and **OAuth tokens (`gho_...`)**.
- **Built-In Visual Guide & Optional Device Flow:** Includes an offline annotated screenshot walkthrough (`Visual Guide`), instant token-prefix feedback, 1-click clipboard **Paste**, fallback for existing **SSH / Git Credential Manager / `gh`** credentials, 1-click **Switch to HTTPS** on SSH remotes, and optional passwordless **GitHub OAuth Device Flow** (when maintainers set a public `GITHUB_OAUTH_CLIENT_ID` in `src/githelper/common/oauth_config.py`).
- **Strict Isolation & Clean Disconnect:** Switching folders never changes or disconnects your global GitHub account, and clicking **Disconnect** wipes stored keyring tokens and stays disconnected across restarts.

### 4. Seamless In-Place Updates & Silent Auto-Update
Inside **Settings → General → Software Updates**:
- Checks GitHub Releases asynchronously on startup and every 6 hours (or manually via **Check for Updates**).
- Displays `UpdateAvailableDialog` with version comparison (`v1.1.1 → vX.Y.Z`), release notes, **Update Now**, **Remind Me Later**, and **Skip This Version**, or runs silently in the background when **Auto-update silently in the background** is enabled.
- Defers automatic restarts cleanly (`is_busy()`) while any Commit, Push, Pull, or Fork operation is active, verifies `SHA256SUMS.txt` strictly before launch, applies installer/portable updates in place, and preserves all local state and credentials.

### 5. Smart Reminders, Quiet Hours & Custom Triggers
- **Aligned Sensitivity Slider:** Slide smoothly between **Relaxed**, **Balanced**, and **Frequent** (or any intermediate threshold) with live numeric line-count and minute thresholds shown above the bar.
- **Built-In Protections:** Monitors uncommitted work risk, Windows shutdown/restart events, low laptop battery (`< 20%`), and crash-snapshot notifications.
- **Overnight Quiet Hours & Custom Triggers:** Suppresses popups overnight (e.g., `22:00`–`08:00` with live active/inactive status pill) and lets you add, edit, toggle, and delete custom triggers (*Every X minutes with unsaved changes*, *Changed files ≥ N*, or *Daily at HH:MM*).

### 6. Crash Recovery & Optional Recuva Add-on
- **Temporary Recovery Snapshots:** Periodically saves lightweight ZIP snapshots while uncommitted work exists (ignoring `.git`, `.venv`, `node_modules`), prompts on startup after an unexpected shutdown, and lets you configure retention days or **Purge Expired Snapshots**.
- **Deep File Recovery (Recuva Add-on):** Optionally detects a user's existing `recuva64.exe` / `recuva.exe` installation or custom path to launch Recuva on demand, or opens Piriform's official download page via **Get Official Recuva**. *Recuva is proprietary software copyrighted by Piriform / Gen Digital Inc. and is never bundled inside GitHelper.*

### 7. Settings, System Tray & Accessibility Themes
- **General (`ToggleSwitch` controls):** Syncs real Windows login auto-start (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` → `"<path>\GitHelper.exe" --autostart`), silent tray start (`--autostart` / `--minimized`), close-to-tray behavior, desktop notifications, pre-push confirmation, and safety warnings.
- **Appearance (5 Live Themes):** Instant switching without restart across **Dark**, **Light**, **Midnight**, **High Contrast Dark** (`#000000`/`#FFFFFF`, `2px` crisp borders, `#FFD700`/`#00E5FF` accents), and **High Contrast Light** (`#FFFFFF`/`#000000`, `2px` black borders).

---

## All Versions & Release History

Visit the interactive **[All Versions Download Portal](https://abhishekkr9406.github.io/Git-Helper/)** or download directly from GitHub Releases (full history in [CHANGELOG.md](CHANGELOG.md)):

| Version | Release Date | Highlights | Release Link |
| :--- | :--- | :--- | :--- |
| **`v1.1.1`** *(Latest)* | 2026-12-25 | Seamless in-place upgrades, built-in SHA-256 updater & auto-update toggle, startup/missing-folder crash hardening | [GitHub Release v1.1.1](https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.1.1) |
| **`v1.1.0`** | 2026-12-24 | Simple Classic & Fine-Grained PATs, Visual Connect Guide, Optional Device Flow, Forked Repos & Sync Fork, 5 Themes | [GitHub Release v1.1.0](https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.1.0) |
| **`v1.0.0`** | 2026-12-22 | Initial production release, tray workflows, Version History, Sensitivity Slider, Quiet Hours, Custom Triggers, Recuva Add-on | [GitHub Release v1.0.0](https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.0.0) |

---

## Security & Privacy Highlights

- **Zero Listening Network Ports:** No local HTTP servers, webhooks, or open TCP/UDP sockets; single-instance `QLocalServer` is restricted strictly to the current Windows user (`UserAccessOption`).
- **OS Keyring Storage (DPAPI):** Tokens stay exclusively inside Windows Credential Manager—never plaintext SQLite, INI files, CLI flags, or logs (secret redaction enforced everywhere).
- **Mandatory SHA-256 Update Integrity:** Every updater download is checked against `SHA256SUMS.txt` over verified TLS across allowlisted GitHub domains before running.
- **Zero Telemetry:** Runs offline locally unless performing user-triggered Git/GitHub actions or user-enabled update checks.

Read the complete threat model and disclosure process in [SECURITY.md](SECURITY.md).

---

## Troubleshooting & FAQ

- **GitHelper reports Git is missing:** Install Git for Windows from [git-scm.com/download/win](https://git-scm.com/download/win) and restart GitHelper.
- **Push fails due to expired/missing token scope:** Your local commit stays safely saved—click **Reconnect GitHub**, generate/paste a token with `repo` (or Fine-Grained `Contents: Read and write`; include `workflow` only when editing `.github/workflows/`), and click **Retry Push**.
- **Remote repository is ahead of local branch:** Click **Update / Pull** (or **Update / Pull & Retry**) to run `git pull --rebase --autostash` cleanly. If merge conflicts occur, resolve the listed conflicting files and click **Refresh**.
- **Cloning or opening someone else's repository without push access:** Click **Fork & Push** when prompted—GitHelper forks it to your GitHub account, keeps `upstream` pointed at the original repo, and pushes cleanly to your `origin` fork.
- **Tracked folder was moved or deleted:** GitHelper opens normally and offers an inline **Remove from List** button without crashing.

---

## Building from Source (For Developers)

### Requirements
- Windows 10/11 (x64)
- Python 3.12+
- Git for Windows on `PATH`
- Optional for building the Windows installer: [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`ISCC.exe`)

### Setup, Checks & Packaging Build

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

# Code style, strict static typing & automated test suite
ruff check .
mypy --strict src
pytest -v

# Build GitHelper.exe, GitHelper-Setup-v1.1.1.exe, Portable ZIP & SHA256SUMS.txt
scripts\build.bat
```

Contributions are welcome—see [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request or filing a bug report.

---

## License & Third-Party Notices

Copyright © 2026 Abhishek Kumar.  
GitHelper is licensed under the **GNU Lesser General Public License v3.0 or later (`LGPL-3.0-or-later`)**—see [LICENSE](LICENSE).

For bundled open-source dependency licenses (PySide6, watchdog, psutil, keyring, PyInstaller) and external non-affiliation notices (Git for Windows, optional Piriform Recuva add-on), see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
