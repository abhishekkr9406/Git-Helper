# Changelog

All notable changes to GitHelper will be documented in this file.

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
