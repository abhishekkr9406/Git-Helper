<div align="center">
  <img src="resources/icons/githelper.png" alt="GitHelper Icon" width="84" height="84" />
  <h1>GitHelper</h1>
  <p><strong>Safe, offline-first Windows companion for saving your projects to GitHub — zero terminal required.</strong></p>

  <p>
    <a href="https://github.com/abhishekkr9406/Git-Helper/releases/latest">
      <img src="https://img.shields.io/badge/Download-Latest%20Release%20(Windows)-0284c7?style=for-the-badge&logo=windows" alt="Download Latest Release" />
    </a>
    <img src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20(x64)-1e293b?style=for-the-badge" alt="Windows 10/11 x64" />
    <a href="LICENSE">
      <img src="https://img.shields.io/badge/License-LGPL--3.0--or--later-22c55e?style=for-the-badge" alt="License LGPL-3.0-or-later" />
    </a>
  </p>
</div>

---

## What GitHelper Does

GitHelper runs quietly in your Windows System Tray, tracks when meaningful code or project files are at risk, and lets you **select files, update from remote, commit, tag, and push to GitHub in one click** without opening Command Prompt or PowerShell.

- **Zero Terminal Needed:** Initialize Git, create a new GitHub repository, pull updates, fork external repos, and push commits directly from a clean desktop window.
- **Built for Safety:** Never runs `git push --force` or `git reset --hard`. Preserves local commits if a network push fails and warns before committing `.env` files, private keys, or files over `50 MB`.
- **Works With Any Local Folder:** Works seamlessly with existing Git repositories, plain local folders (`Publish to GitHub` or isolated staging), and **forked repositories**.
- **Accessible & Customizable:** Five live themes—including **Dark**, **Light**, **Midnight**, **High Contrast Dark**, and **High Contrast Light**.

---

## Screenshots Gallery

| Repositories & File Selection | Version History & Safe Export |
| :---: | :---: |
| ![Repositories View](docs/screenshots/repositories.png) | ![Versions History View](docs/screenshots/versions.png) |

| Smart Reminders & Custom Triggers | Recovery & Optional Recuva Add-on |
| :---: | :---: |
| ![Reminders View](docs/screenshots/reminders.png) | ![Recovery View](docs/screenshots/recovery.png) |

| General Settings & Autostart | 5 Live Accessibility Themes | Account & 1-Click Connect |
| :---: | :---: | :---: |
| ![General Settings](docs/screenshots/settings-general.png) | ![Appearance Themes](docs/screenshots/settings-appearance.png) | ![Account Settings](docs/screenshots/settings-account.png) |

---

## Download & Installation (For Everyone)

Visit the **[Latest GitHub Release](https://github.com/abhishekkr9406/Git-Helper/releases/latest)** page and choose either option:

### Option A: Windows Installer (Recommended)
1. Download **`GitHelper-Setup-v1.1.1.exe`**.
2. Double-click to install (installs per-user cleanly—no admin rights required unless you choose system-wide installation, and upgrades existing versions smoothly in place with zero duplicate shortcuts).
3. Optionally enable **Create a desktop shortcut** and **Start GitHelper automatically when Windows starts**.

### Option B: Portable ZIP (No Install Required)
1. Download **`GitHelper-Portable-v1.1.1-win64.zip`**.
2. Extract it to any folder (e.g., `C:\Tools\GitHelper`).
3. Double-click **`GitHelper.exe`** to launch directly.

### Prerequisite & SHA-256 Verification
- **Git for Windows** must be installed (`git` on `PATH`): [git-scm.com/download/win](https://git-scm.com/download/win). If Git is missing on a fresh PC, GitHelper displays a friendly banner with a direct download button.
- Verify your download integrity against **`SHA256SUMS.txt`** from the release page:
  ```powershell
  Get-FileHash GitHelper-Setup-v1.1.1.exe -Algorithm SHA256
  ```

---

## Quick Start (2-Minute Guide)

1. **Launch GitHelper** from the Start Menu or Desktop shortcut.
2. **Connect GitHub:** Click the circular **Account icon** at the top-right → **Connect GitHub**. GitHelper opens GitHub's pre-filled token page (`repo,workflow,read:user`) and shows a step-by-step **Visual Guide** inside the dialog—click **Generate token**, copy it, click **Paste** in GitHelper, and click **Connect** (Classic `repo`-only tokens and Fine-Grained `Contents: Read and write` tokens are also supported).
3. **Add a Project Folder:** Click **+ Add Folder** and pick any local folder or Git repository.
4. **Select Files & Save:** Review checked items in **Files to Save**, enter a short message (plus optional tag like `v1.1.1`), and click **Commit & Push**.

---

## Complete Feature & Module Guide

### 1. Repositories (Commit, Push, Update/Pull, Publish & Forks)
- **Files to Save & Selective Staging:** Expand or collapse changed files (`[M]`, `[A]`, `[D]`, `[??]`), use **Select All / Deselect All**, and commit strictly checked files (handles spaces, renames, deletions, and automatic Git author fallback if `user.name`/`user.email` aren't set).
- **Pending Local Commits:** When uncommitted working changes are `0` and unpushed commits remain, the action button switches to **`Push (N commits)`**—no dummy commit message required.
- **New Branch Push:** Branches without upstream tracking automatically push with `-u origin <branch>`.
- **Safe Update / Pull:** Click **Update / Pull** (or **Update / Pull & Retry** if a push rejects as non-fast-forward) to run `git fetch` + `git pull --rebase --autostash`. If a conflict happens, GitHelper aborts cleanly and lists the exact conflicting files.
- **Publish New Folder to GitHub:** For folders without a GitHub `origin`, click **Publish to GitHub** to create a Private/Public repo via the GitHub API, initialize Git (with a sensible `.gitignore`), commit, and push in one step.
- **Full Forked Repository Support:**
  - Displays a prominent **`Forked`** / **`Forked from owner/repo`** pill badge via GitHub API metadata or local `upstream` detection.
  - Always pushes strictly to your **`origin`** fork—never to `upstream`.
  - Click **Sync Fork** to merge upstream parent changes cleanly.
  - **Automatic Fork on No Write Access:** If you open someone else's repository without push permission, GitHelper offers a 1-click **Fork & Push** flow that forks it to your account, renames the original remote to `upstream`, points `origin` to your fork, and pushes cleanly.

### 2. Version History & Non-Destructive Export
Switch to **Versions / History** to inspect recent commits (`SHA`, message, date, `Pushed` / `Local only` status, and Git tags), inspect line diffs with **View Changes**, add **Create Tag** markers, or use **Export Copy to Folder...** to extract a safe clean copy of any past commit without altering your working directory.

### 3. Smart Reminders & Quiet Hours
- **Reminder Sensitivity:** Smooth slider (`Relaxed`, `Balanced`, `Frequent`, or custom positions) with live line-change and time thresholds.
- **Built-in Risk Triggers:** Smart uncommitted-work monitor, Windows shutdown/restart warning, low laptop battery (`< 20%`) alert, and crash-snapshot notifications.
- **Quiet Hours:** Overnight-aware schedule (`22:00`–`08:00` default) with a live active/inactive badge.
- **Custom Triggers:** Add, edit, toggle On/Off, and delete custom rules (interval with unsaved changes, changed-file threshold, or daily `HH:MM` schedule).

### 4. Crash Recovery & Optional Recuva Add-on
- **Temporary Recovery Snapshots:** Automatically captures lightweight bounded ZIP snapshots while you work (respecting exclusions like `.git`, `.venv`, `node_modules`) and surfaces uncleaned shutdown recovery prompts at startup with configurable retention days and **Purge Expired Snapshots**.
- **Deep File Recovery (Recuva Add-on — Optional & Unbundled):** Detects an existing user installation (`recuva64.exe` / `recuva.exe`) or lets you locate `Recuva.exe` manually to launch it on demand. If not installed, **Get Official Recuva** opens Piriform/CCleaner's official page in your browser—GitHelper never bundles or redistributes proprietary Recuva binaries.

### 5. Companion Integrations & Flexible Authentication
- **Classic, Fine-Grained & OAuth Tokens (OS Keyring):** Works with full Classic tokens (`repo`, `workflow`, `read:user`), minimal `repo`-only Classic tokens, tightly scoped Fine-Grained tokens (`github_pat_...` with `Contents: Read and write`—automatically falling back to `/rate_limit` if `/user` is restricted), and OAuth tokens (`gho_...`). All tokens live strictly in Windows Credential Manager.
- **Built-In Visual Guide & Existing Credentials:** The Connect dialog bundles an offline 3-step visual screenshot guide, instant token-type recognition, 1-click clipboard **Paste**, and explicit fallback for existing **GitHub CLI (`gh`)**, **SSH keys**, or **Git Credential Manager**, plus 1-click **Switch to HTTPS** on SSH remotes.
- **Optional Passwordless Browser Login (OAuth Device Flow):** Maintainers packaging custom builds can set `GITHUB_OAUTH_CLIENT_ID` in `src/githelper/common/oauth_config.py` using any public GitHub OAuth App Client ID (Device Flow requires **no** client secret). When configured, users get a 1-click **Sign in with GitHub in Browser** flow using a short verification code; when empty, the Guided Token Wizard is shown cleanly with zero extra clutter.

### 6. Settings, System Tray & Accessibility Themes
- **General:** Windows auto-startup (`HKCU\...\Run` registering `"<path>\GitHelper.exe" --autostart`), start minimized to tray (`--autostart` / `--minimized`), desktop notifications, pre-push confirmation, safety warnings, tray status dot, and built-in **Software Updates** (startup + 6-hour checks, optional **Notify when available**, optional **Auto-update silently in background**, and mandatory SHA-256 verification before applying updates in place).
- **Appearance:** Instant live switching across **Dark**, **Light**, **Midnight**, **High Contrast Dark** (WCAG AAA pure `#000000`/`#FFFFFF` with `2px` borders and gold/cyan accents), and **High Contrast Light** (WCAG AAA `#FFFFFF`/`#000000` with `2px` borders).
- **Account:** Global GitHub status isolated per-account (switching repos never alters or disconnects your account, and clicking **Disconnect** stays disconnected until you reconnect).

---

## Security & Privacy Architecture

- **Zero Listening Network Ports:** Opens no HTTP server or TCP/UDP socket; single-instance IPC (`QLocalServer`) is restricted to the current local Windows user and accepts only the fixed `ACTIVATE` signal.
- **OS Keyring Credential Storage:** GitHub PATs live strictly in Windows Credential Manager (`keyring` / DPAPI), passed to `git` only via process-scoped `GIT_CONFIG_*` environment variables—never CLI arguments, SQLite, or logs.
- **Zero Telemetry:** Runs locally on your machine with network calls triggered exclusively by your explicit Git/GitHub actions over verified TLS.

See [SECURITY.md](SECURITY.md) for the full threat model and vulnerability reporting guide.

---

## Troubleshooting & FAQ

- **"Git is not installed" banner appears:** Install Git for Windows from [git-scm.com/download/win](https://git-scm.com/download/win) and restart GitHelper.
- **Push fails after token expiration or permission change:** Your local commit stays safe—click **Reconnect GitHub** (or **Retry Push** after updating your PAT with the `repo` scope).
- **Remote repository has newer commits:** Click **Update / Pull** (or **Update / Pull & Retry**) to rebase safely on top of remote commits, then push.
- **Windows SmartScreen warning on unsigned indie build:** Because GitHelper is an open-source community release without a paid EV code-signing certificate, Windows SmartScreen may show *"Windows protected your PC"*. Click **More info → Run anyway** after verifying the file's SHA-256 hash against `SHA256SUMS.txt`.

---

## Building from Source (For Developers)

### Prerequisites
- Windows 10/11 (x64)
- Python 3.12+
- Git for Windows on `PATH`
- Optional for installer builds: [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`ISCC.exe`)

### Setup, Checks & Build

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

# Static checks, type checks, security tests & full suite
ruff check .
mypy --strict src
pytest -v

# Build GitHelper.exe, GitHelper-Setup-v1.1.1.exe, Portable ZIP & SHA256SUMS.txt
scripts\build.bat
```

---

## License

GitHelper is licensed under the **GNU Lesser General Public License v3.0 or later** (`LGPL-3.0-or-later`). See [LICENSE](LICENSE).
