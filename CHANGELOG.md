# Changelog

All notable changes to GitHelper will be documented in this file.

## [1.1.1] - 2026-12-24

### Added
- Seamless in-place Windows installer upgrades (`UsePreviousAppDir=yes`, `UsePreviousGroup=yes`, `UsePreviousTasks=yes`, `AppMutex=GitHelper_SingleInstance_Mutex_Key`, `CloseApplications=force`, `RestartApplications=yes`) eliminating duplicate icons/entries and pre-install file-lock warnings via `--quit`.
- Built-in update engine (`src/githelper/core/updater.py`) checking GitHub Releases on startup and every 6 hours, plus `Settings → General → Software Updates` controls (**Check for Updates**, **Update Now**, **Notify when a new update is available**, and **Auto-update silently in the background**).
- Mandatory strict SHA-256 verification against `SHA256SUMS.txt` over verified TLS across allowlisted GitHub domains before applying either installed setup upgrades or atomic standalone EXE replacements, plus active-work (`is_busy()`) restart deferral and one-time post-update toast confirmation.
- Idempotent forward SQLite schema migration checks across version upgrades guaranteeing zero loss of repositories, custom triggers, snapshots, settings, or keyring credentials.

## [1.1.0] - 2026-12-24

### Added
- Support for all simple GitHub tokens: minimal `repo`-only Classic PATs, full Classic PATs, Fine-Grained PATs (`github_pat_...` including HTTP `403 /user` -> `/rate_limit` fallback), and OAuth tokens (`gho_...`).
- Visual Guided **Connect GitHub** dialog with bundled offline `token_guide.png` preview, toggleable **Show / Hide Visual Guide**, clipboard **Paste**, live token-type hint, and collapsible Fine-Grained/Simple token tip.
- Optional GitHub OAuth Device Flow (`src/githelper/git_integration/device_auth.py` and `GITHUB_OAUTH_CLIENT_ID` config).
- Full **Forked Repository** support (`Forked` pill badge, push to `origin` fork, **Sync Fork**, and 1-click **Fork & Push** on upstream repos without write access), plus **Publish to GitHub**, **Update / Pull**, and `Push (N commits)` support.
- Five live themes including **Dark**, **Light**, **Midnight**, **High Contrast Dark**, and **High Contrast Light**, custom `ToggleSwitch` controls, and standalone top-right Account badge.

### Fixed
- Fixed startup `TypeError` when `EventBus.recovery_detected` emitted two arguments instead of one `SnapshotMetadata` object during unclean-shutdown crash recovery.
- Fixed Git error classification so missing `workflow` scope and repository policy/hook rejections raise specific messages rather than `GitNonFastForwardError`.
- Fixed explicit GitHub `Disconnect` persisting cleanly across refreshes and restarts without silently re-detecting system credentials.

## [1.0.0] - 2026-12-22

### Added
- Persistent Chrome/Google-style top-right Account profile badge with live status dot (connected / disconnected / auth issue) and quick dropdown (`Test Connection`, `Manage Account`).
- Clean 2-tab `Settings` layout (`General` and `Account`) with immediate Windows `HKCU\...\Run` startup registration (`--autostart`) and live registry sync.
- Sensitivity `QSlider` (0–100) with live numeric line/time threshold feedback and clickable presets.
- Custom Reminder Triggers (`Every X minutes with unsaved changes`, `When changed files >= N`, `Daily time HH:MM`) persisted in SQLite.
- `Versions / History` tab inside `Repositories` with pushed/local badges, change viewer, optional version tags, and non-destructive `Export Copy to Folder`.
- One-click `Initialize Git` flow with default `.gitignore` for non-Git local folders.
- Optional external `Deep File Recovery (Recuva Add-on)` card in `Recovery` (auto-detects standard install paths, custom browse, elevation launch, or official download link — no bundling).
- Missing `git` detection banner with direct download link, missing Git author identity prompt, 50 MB large-file & token preflight warnings, and secret redaction in rotating logs.
- Standalone `GitHelper.exe` spec, Inno Setup per-user installer (`installer/GitHelper.iss`), and automated GitHub Releases workflow (`.github/workflows/release.yml`).

### Fixed
- Silent startup when launched with `--autostart` or `--minimized` (never opens MainWindow or forces `Files to Save`).
- Overnight quiet hours wrap-around (`22:00`–`08:00` default) and equal start/end boundary guard (`00:00`–`00:00` no longer blocks all day).
- Eliminated synthetic `@SSH User` placeholder; strictly resolves real GitHub username and isolates global account from repository switching.
- Fixed `+ Add Folder` overlapping `Project / Repo:` dropdown, escaped `&` as `&&` in Qt controls, bundled SVG checkmarks/radio dots, removed dark boxes behind `QLabel`, and removed thick white focus border on active sidebar items.
