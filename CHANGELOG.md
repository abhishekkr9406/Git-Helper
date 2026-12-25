# Changelog

All notable changes to **GitHelper** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [1.1.1] - 2026-12-25

### Added
- **Seamless In-Place Windows Upgrades:** Updated `installer/GitHelper.iss` with strict permanent `AppId` identity (`UsePreviousAppDir=yes`, `UsePreviousGroup=yes`, `UsePreviousTasks=yes`, `AppMutex=GitHelper_SingleInstance_Mutex_Key`, `CloseApplications=force`, `RestartApplications=yes`) and pre-install graceful `--quit` IPC signaling (`QLocalServer`) so upgrades run cleanly with zero duplicate icons, zero file-lock warnings, and preserved `%LOCALAPPDATA%` + Credential Manager data.
- **Built-In Software Updates (`Settings → General` + Auto-Updater):** Added `src/githelper/core/updater.py` and `UpdateAvailableDialog` with asynchronous startup + 6-hour periodic release checks, **Check for Updates**, **Update Now**, **Remind Me Later**, **Skip This Version**, **Notify when a new update is available**, and opt-in **Auto-update silently in the background**.
- **Verified Update Security & Busy Deferral:** Enforced allowlisted HTTPS domains (`github.com`, `objects.githubusercontent.com`) with verified TLS, mandatory SHA-256 verification against `SHA256SUMS.txt`, active-work (`is_busy()`) restart deferral during commits/pushes, atomic portable/standalone replacement, and a one-time post-update toast confirmation.
- **Startup & Folder-Health Resilience:** Added `diagnose_repository_directory()` non-raising folder/Git health inspection, inline `Folder Not Found on Disk` card with **Remove from List** button, explicit handling for plain local folders vs. corrupted `.git` directories, and a global redacted `sys.excepthook` error boundary (`src/githelper/diagnostics/error_boundary.py`).
- **Idempotent Forward SQLite Migrations:** Added `PRAGMA table_info` + schema migration guards preserving tracked repositories, custom triggers, recovery snapshots, and settings across version upgrades.

### Fixed
- Eliminated startup and repository-selection `GitError` / `Not a git repository` crashes when a tracked folder was moved, deleted, non-Git with a stale DB flag, or contained a corrupted `.git` directory.
- Synced repository metadata and release artifacts cleanly across `GitHelper.exe`, `GitHelper-Setup-v1.1.1.exe`, `GitHelper-Portable-v1.1.1-win64.zip`, and `SHA256SUMS.txt`.

---

## [1.1.0] - 2026-12-24

### Added
- **Universal Simple Token Support:** Connected seamlessly with minimal `repo`-only Classic PATs (`ghp_...`), full Classic PATs (`repo,workflow,read:user`), Fine-Grained PATs (`github_pat_...` including `/user` HTTP `403` → `/rate_limit` fallback), and OAuth tokens (`gho_...`).
- **Built-In Visual Connect Dialog:** Bundled offline annotated `token_guide.png` preview with collapsible **Show / Hide Visual Guide**, 1-click **Paste**, live token-type indicator, collapsible **Using a Fine-Grained / Simple Token?** tip, and optional passwordless **GitHub OAuth Device Flow** (`src/githelper/git_integration/device_auth.py`).
- **Full Forked Repository Support:** Added **`Forked`** pill badge (`Forked from owner/repo`), strict push targeting to user `origin` fork, **Sync Fork**, and 1-click **Fork & Push** for read-only third-party repositories.
- **Core Git Mission Upgrades:** Added `Push (N commits)` support when `changed_files == 0`, automatic upstream `-u` branch push, safe **Update / Pull** (`git pull --rebase --autostash` with conflict file listing), 1-click **Publish to GitHub** for local folders, and automatic `user.name`/`user.email` author fallback.
- **5 Live Themes & Modern Controls:** Added custom animated `ToggleSwitch` widgets, standalone top-right Account badge, and instant **Dark**, **Light**, **Midnight**, **High Contrast Dark**, and **High Contrast Light** accessibility themes.

### Fixed
- Fixed startup `TypeError` in `EventBus.recovery_detected` during unclean-shutdown snapshot recovery detection.
- Improved Git push error classification for missing `workflow` PAT scope and hook/policy rejections so they never masquerade as non-fast-forward errors.
- Fixed GitHub **Disconnect** persistence so disconnected state survives refreshes, repo switches, and restarts without silent system-credential re-detection.

---

## [1.0.0] - 2026-12-22

### Added
- Clean initial production architecture with PySide6 desktop interface, system tray controller, single-instance lock, rotating secret-redacted diagnostics logs, debounced file watcher, and thread-safe SQLite store under `%LOCALAPPDATA%\GitHelper`.
- Top-right Chrome-style Account icon dropdown (`Test Connection`, `Manage Account`), 2-tab `Settings`, and direct Windows Registry (`HKCU\...\Run`) `--autostart` sync.
- Sensitivity `QSlider` (0–100) with numeric line/time thresholds, overnight wrap-around Quiet Hours (`22:00`–`08:00` default), shutdown/low-battery alerts, and SQLite-backed **Custom Triggers**.
- **Versions / History** tab with pushed/local status badges, diff inspection, Git tag creation, and non-destructive **Export Copy to Folder...**.
- **Recovery** tab with temporary snapshots retention/purge and optional unbundled **Deep File Recovery (Recuva Add-on)** detector/launcher.
- Standalone `GitHelper.exe`, Inno Setup installer (`installer/GitHelper.iss`), and GitHub Actions release pipeline (`.github/workflows/release.yml`).

### Fixed
- Eliminated forced `Files to Save` popup on `--autostart` / `--minimized` launches; fixed UI overlap on `+ Add Folder`, Qt `&` mnemonics (`&&`), bundled SVG checkmarks/radio dots, and console window flashes on Windows Git subprocesses.

---

[1.1.1]: https://github.com/abhishekkr9406/Git-Helper/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/abhishekkr9406/Git-Helper/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.0.0
