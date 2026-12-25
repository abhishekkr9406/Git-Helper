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
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Setup-v1.1.2.exe">⬇️ Download Installer (v1.1.2)</a> &nbsp;·&nbsp;
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper.exe">Standalone .exe</a> &nbsp;·&nbsp;
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Portable-v1.1.2-win64.zip">Portable .zip</a> &nbsp;·&nbsp;
    <a href="https://abhishekkr9406.github.io/Git-Helper/">All Versions Download Page</a>
  </h3>
</div>

---

## What GitHelper Does

GitHelper runs quietly in your Windows System Tray, monitors when modified files are sitting unsaved, reminds you before laptop battery loss or Windows shutdown, and lets you **select files, update from remote, create version tags, sync forks, and push cleanly to GitHub** without opening Command Prompt or PowerShell.

- **Zero Terminal Required:** Initialize Git on plain local folders, create new GitHub repositories (`Publish to GitHub`), pull upstream changes cleanly, auto-fork read-only repositories, and push commits in one click.
- **Self-Healing File Staging & Guided Recovery:** Safely stages filenames with `[1]` brackets, spaces, Unicode, long Windows paths (`core.longpaths=true`), deletions, renames, and fresh 0-commit repos via literal NUL pathspecs (`--pathspec-from-file=- --pathspec-file-nul`). Auto-fills missing local `user.name`/`user.email`, automatically skips transient Office lock/junk files (`~$*.docx`, `Thumbs.db`, `desktop.ini`), and offers 1-click guided fixes + redacted `stderr` details when a file lock, `safe.directory` rule, stale `index.lock`, or nested `.git` folder occurs.
- **Built for Safety:** Never runs `git push --force` or destructive `git reset --hard`. Preserves local commits on network errors for safe retry and warns before staging `.env` files, private keys, or binaries over `50 MB`.
- **Accessible by Design:** Includes 5 live themes—**Dark**, **Light**, **Midnight**, **High Contrast Dark**, and **High Contrast Light**—plus custom animated toggle switches and keyboard navigation.

---

## Screenshots Gallery (`v1.1.2`)

| Repositories, File Selection & Forks | Version History & Non-Destructive Export |
| :---: | :---: |
| ![Repositories View](docs/screenshots/repositories.png) | ![Version History View](docs/screenshots/versions.png) |

| 1-Click Connect GitHub & Simple Tokens | 2x HD Token Setup Visual Guide |
| :---: | :---: |
| ![Connect GitHub Dialog](docs/screenshots/connect-github.png) | ![HD GitHub Token Setup Guide](docs/screenshots/token-guide.png) |

| Smart Reminders, Quiet Hours & Custom Triggers | Crash Recovery & Optional Recuva Add-on |
| :---: | :---: |
| ![Reminders View](docs/screenshots/reminders.png) | ![Recovery View](docs/screenshots/recovery.png) |

| Settings → General, Autostart & Updates | Settings → 5 Live Accessibility Themes | Settings → Global GitHub Account |
| :---: | :---: | :---: |
| ![General Settings and Software Updates](docs/screenshots/settings-general.png) | ![Appearance Themes](docs/screenshots/settings-appearance.png) | ![Account Settings](docs/screenshots/settings-account.png) |

---

## Download & Installation (For Everyone)

Choose any option from the **[Latest GitHub Release (v1.1.2)](https://github.com/abhishekkr9406/Git-Helper/releases/latest)** or browse every historical build on the **[All Versions Download Portal](https://abhishekkr9406.github.io/Git-Helper/)**:

### Option A: Windows Installer (Recommended)
1. Download **[`GitHelper-Setup-v1.1.2.exe`](https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Setup-v1.1.2.exe)**.
2. Run the setup wizard. It installs cleanly per-user (no administrator password required unless you choose system-wide installation) and upgrades existing versions in place with zero duplicate Start Menu or Desktop shortcuts.
3. Choose optional tasks: **Create a desktop shortcut** and **Start GitHelper automatically when Windows starts**.

### Option B: Standalone Executable or Portable ZIP
- **Standalone EXE:** Download **[`GitHelper.exe`](https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper.exe)** directly and run it anywhere.
- **Portable ZIP:** Download **[`GitHelper-Portable-v1.1.2-win64.zip`](https://github.com/abhishekkr9406/Git-Helper/releases/latest/download/GitHelper-Portable-v1.1.2-win64.zip)**, extract to any folder (e.g., `C:\Tools\GitHelper`), and launch `GitHelper.exe`.

### Prerequisite & SHA-256 Checksum Verification
- **Git for Windows** (`git` on `PATH`) is required: [git-scm.com/download/win](https://git-scm.com/download/win). If missing, GitHelper displays a setup banner with a direct download link.
- Verify your download against **`SHA256SUMS.txt`** from the release assets in PowerShell:
  ```powershell
  Get-FileHash .\GitHelper-Setup-v1.1.2.exe -Algorithm SHA256
  # Compare output against SHA256SUMS.txt
  ```

### Upgrading from `v1.0.0`, `v1.1.0`, or `v1.1.1` to `v1.1.2`
- Run `GitHelper-Setup-v1.1.2.exe` directly over your existing installation (or click **Update Now** inside `v1.1.1+`).
- The installer uses a permanent application ID and sends a clean `--quit` signal to any running tray instance so there are **no file-lock prompts**, **no duplicate Start Menu/Desktop shortcuts**, and **zero loss** of your tracked repositories, custom triggers, recovery snapshots, theme choices, or GitHub credentials.

### Windows SmartScreen Note
Because GitHelper is an independent open-source release without a commercial EV code-signing certificate, Windows Defender SmartScreen may show *"Windows protected your PC"* on first launch. After verifying your download hash matches `SHA256SUMS.txt`, click **More info → Run anyway**.

---

## Quick Start (2-Minute Guide)

1. **Launch GitHelper** from the Start Menu, Desktop shortcut, or portable folder.
2. **Connect GitHub:** Click the standalone circular **Account badge** in the top-right corner → **Connect GitHub**. GitHelper opens GitHub's pre-filled token page and displays the 2x HD **Visual Guide** (plus **View Full-Size Guide** zoom preview). Generate your token, click **Paste**, and click **Connect**.
3. **Add a Project Folder:** Click **+ Add Folder** and pick any local folder or existing Git repository.
4. **Select Files & Push:** Review checked files in **Files to Save**, type a short commit message (plus an optional version tag such as `v1.1.2`), and click **Commit & Push**.

---

## Complete Feature & Module Guide

### 1. Repositories, Self-Healing Staging & Guided Error Recovery
- **Bulletproof Staging Engine:** Uses `git --literal-pathspecs -c core.longpaths=true -c core.quotepath=false add --pathspec-from-file=- --pathspec-file-nul` (with automatic 50-file batch fallback for Git `< 2.25`) so filenames containing `[1]`, spaces, Unicode characters, long Windows paths, deletions (`[D]`), renames (`[R]`), and fresh 0-commit (`HEAD`-less) repositories stage cleanly every time.
- **Silent Auto-Healing:**
  - Automatically populates missing local `git config user.name` and `user.email` (`<id>+<username>@users.noreply.github.com` or `<username>@users.noreply.github.com`) from your connected GitHub account so fresh PCs never fail with *"Author identity unknown"*.
  - Automatically excludes transient untracked Office/OS lock files (`~$*.docx`, `~$*.xlsx`, `~$*.pptx`, `~*.tmp` locks, `Thumbs.db`, `desktop.ini`) and vanished untracked entries before staging while preserving tracked deletions.
- **1-Click Guided Recovery & Technical Details:** Whenever an external blocker occurs, the Commit & Push dialog (and inline recovery dialog) shows a plain-English headline, a scrollable redacted Git `stderr` viewer, a **Copy Error Details** button, and instant recovery actions:
  - Locked file in Excel/Word → **Skip Locked File & Commit Rest** / **Retry**
  - Untrusted shared/external drive folder → **Trust This Folder & Retry** (`safe.directory`)
  - Leftover `.git/index.lock` (verified no active `git.exe` process running) → **Clear Stale Lock & Retry**
  - Nested third-party `.git` subfolder → **Exclude Subfolder & Commit Rest**
  - Remote ahead / missing `workflow` token scope → **Update / Pull & Retry Push** / **Reconnect GitHub**
- **Pending Local Commits, Sync Fork & Publish:** Supports pushing existing local commits (`Push (N commits)`), automatic upstream `-u` branch push, safe `git fetch` + `git pull --rebase --autostash` with conflict file listing, **Forked** badge + **Sync Fork**, 1-click **Fork & Push** for read-only third-party repos, **Publish to GitHub** for local folders, and non-crashing recovery cards for moved/deleted/corrupt folders.

### 2. Version History & Safe Non-Destructive Export
Open **Versions / History** inside **Repositories** to review recent commits (short `SHA`, message, date, `Pushed` / `Local only` badge, and version tags), inspect file diffs via **View Changes**, add release tags with **Create Tag**, or click **Export Copy to Folder...** to copy any historical snapshot safely without touching your active working directory.

### 3. Global GitHub Account, 2x HD Visual Guide & Flexible Tokens
- **Persistent Top-Right Account Badge:** Displays green (connected initial), gray (disconnected), or amber (auth attention) across every view, with quick **Test Connection**, **Manage Account**, **Connect GitHub**, and **Disconnect**.
- **Works With All Token Types:** Supports full Classic PATs (`repo`, `workflow`, `read:user`), minimal **`repo`-only Classic PATs**, tightly scoped **Fine-Grained PATs (`github_pat_...` with `Contents: Read and write`**, falling back automatically to `/rate_limit` if `/user` returns `403`), and **OAuth tokens (`gho_...`)**.
- **2x HD Token Guide + Full-Size Zoom Window:** Includes the bundled high-DPI dark-mode 4-step screenshot walkthrough inside the Connect dialog plus a **View Full-Size Guide** button for zoomed full-resolution inspection, alongside 1-click clipboard **Paste**, fallback for existing **SSH / Git Credential Manager / `gh` CLI**, and optional passwordless **GitHub OAuth Device Flow** (`GITHUB_OAUTH_CLIENT_ID` in `src/githelper/common/oauth_config.py`).
- **Strict Account/Repo Isolation:** Switching folders never changes or disconnects your global GitHub account, and **Disconnect** wipes stored keyring tokens and stays disconnected across restarts.

### 4. Seamless In-Place Updates & Silent Auto-Update
Inside **Settings → General → Software Updates**:
- Checks GitHub Releases asynchronously on startup and every 6 hours (or on demand via **Check for Updates**).
- Presents release notes with **Update Now**, **Remind Me Later**, and **Skip This Version**, or updates silently in the background when **Auto-update silently in the background** is enabled.
- Defers automatic restarts cleanly (`is_busy()`) while commits/pushes are running and strictly verifies `SHA256SUMS.txt` before applying installer or standalone EXE updates.

### 5. Smart Reminders, Quiet Hours & Custom Triggers
- **Aligned Sensitivity Slider:** Smoothly adjust **Relaxed**, **Balanced**, and **Frequent** (or intermediate) thresholds with live line-count and time feedback.
- **Built-In Protections & Overnight Quiet Hours:** Monitors uncommitted work risk, Windows shutdown/restart events, low laptop battery (`< 20%`), crash snapshots, and overnight wrap-around Quiet Hours (`22:00`–`08:00` default) plus custom triggers (*Interval with unsaved changes*, *Changed files ≥ N*, or *Daily at HH:MM*).

### 6. Crash Recovery & Optional Recuva Add-on
- **Temporary Recovery Snapshots:** Periodically saves lightweight ZIP snapshots while uncommitted work exists (ignoring `.git`, `.venv`, `node_modules`), alerts on startup after an unclean shutdown, and manages retention days + **Purge Expired Snapshots**.
- **Deep File Recovery (Recuva Add-on):** Optionally detects a user's existing `recuva64.exe` / `recuva.exe` installation or custom path to launch Recuva on demand, or opens Piriform's official download page via **Get Official Recuva**. *Recuva is proprietary software copyrighted by Piriform / Gen Digital Inc. and is never bundled inside GitHelper.*

### 7. Settings, System Tray & Accessibility Themes
- **General (`ToggleSwitch` controls):** Syncs Windows login auto-start (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` → `"<path>\GitHelper.exe" --autostart`), silent tray start (`--autostart` / `--minimized`), close-to-tray behavior, desktop notifications, pre-push confirmation, and safety warnings.
- **Appearance (5 Live Themes):** Instant switching without restart across **Dark**, **Light**, **Midnight**, **High Contrast Dark**, and **High Contrast Light**.

---

## All Versions & Release History

Visit the interactive **[All Versions Download Portal](https://abhishekkr9406.github.io/Git-Helper/)** or download directly from GitHub Releases (full notes in [CHANGELOG.md](CHANGELOG.md)):

| Version | Release Date | Highlights | Release Link |
| :--- | :--- | :--- | :--- |
| **`v1.1.2`** *(Latest)* | 2026-12-25 | Self-healing `git add` (`--literal-pathspecs` + NUL stdin), full redacted `stderr` panel + 1-click guided error recovery, auto `user.name`/`email`, Office lock filtering, 2x HD token guide + zoom preview | [GitHub Release v1.1.2](https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.1.2) |
| **`v1.1.1`** | 2026-12-24 | Seamless in-place upgrades, built-in SHA-256 updater & auto-update toggle, startup/missing-folder crash hardening | [GitHub Release v1.1.1](https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.1.1) |
| **`v1.1.0`** | 2026-12-24 | Simple Classic & Fine-Grained PATs, Visual Connect Guide, Optional Device Flow, Forked Repos & Sync Fork, 5 Themes | [GitHub Release v1.1.0](https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.1.0) |
| **`v1.0.0`** | 2026-12-22 | Initial production release, tray workflows, Version History, Sensitivity Slider, Quiet Hours, Custom Triggers, Recuva Add-on | [GitHub Release v1.0.0](https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.0.0) |

---

## Security & Privacy Highlights

- **Zero Listening Network Ports:** No local HTTP servers, webhooks, or open TCP/UDP sockets; single-instance `QLocalServer` is restricted strictly to the current Windows user (`UserAccessOption`).
- **OS Keyring Storage (DPAPI):** Tokens stay exclusively inside Windows Credential Manager—never plaintext SQLite, INI files, CLI flags, or logs (secret redaction enforced across logs, exceptions, and UI error viewers).
- **Mandatory SHA-256 Update Integrity:** Every updater download is verified against `SHA256SUMS.txt` over verified TLS across allowlisted GitHub domains before launch.
- **Zero Telemetry:** Runs offline locally unless performing user-triggered Git/GitHub actions or user-enabled update checks.

Read the complete threat model and disclosure process in [SECURITY.md](SECURITY.md).

---

## Troubleshooting & FAQ

- **GitHelper reports a locked file or `Permission denied` during Commit:** Close the open Word/Excel/editor file or click **Skip Locked File & Commit Rest** directly inside the Commit & Push error panel.
- **Shared or external folder shows `detected dubious ownership`:** Click **Trust This Folder & Retry** in GitHelper (`safe.directory` is registered automatically—no terminal needed).
- **Commit failed with leftover `.git/index.lock`:** Click **Clear Stale Lock & Retry** (GitHelper checks that no `git.exe` process is running first).
- **Push fails due to missing `workflow` scope or expired token:** Click **Reconnect GitHub**, paste a token with `repo` (plus `workflow` if pushing `.github/workflows/`), and click **Retry Push**—your local commit remains safe.
- **Remote repository has newer commits:** Click **Update / Pull** (or **Update / Pull & Retry Push**) to run `git pull --rebase --autostash` cleanly.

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

# Build GitHelper.exe, GitHelper-Setup-v1.1.2.exe, Portable ZIP & SHA256SUMS.txt
scripts\build.bat
```

Contributions are welcome—see [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request or filing a bug report.

---

## License & Third-Party Notices

Copyright © 2026 Abhishek Kumar.  
GitHelper is licensed under the **GNU Lesser General Public License v3.0 or later (`LGPL-3.0-or-later`)**—see [LICENSE](LICENSE).

For bundled open-source dependency licenses (PySide6, watchdog, psutil, keyring, PyInstaller) and external non-affiliation notices (Git for Windows, optional Piriform Recuva add-on), see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
