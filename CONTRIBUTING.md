# Contributing to GitHelper

Thanks for taking the time to contribute! GitHelper aims to keep everyday Windows GitHub saving simple, offline-first, and non-destructive.

## Development Environment

- **OS:** Windows 10 / 11 (x64)
- **Python:** 3.12+
- **Git:** Git for Windows available on `PATH`

```powershell
git clone https://github.com/abhishekkr9406/Git-Helper.git
cd Git-Helper
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

## Required Quality & Security Checks

Before opening a pull request, ensure all automated checks pass cleanly with zero warnings or type errors:

```powershell
ruff check .
mypy --strict src
pytest -v
```

### Code & Security Guidelines

- Never introduce `shell=True`, `eval()`, `exec()`, `pickle`, or listening network sockets.
- Keep user tokens strictly in Windows Credential Manager (`keyring`), pass git credentials exclusively via process-scoped `GIT_CONFIG_*` environment variables, and run all text/error logs through secret redaction.
- Never force-push (`--force`) or discard local user modifications automatically (`reset --hard`).
- Keep UI text accessible across all 5 themes (including High Contrast Dark and High Contrast Light) and escape single ampersands (`&&`) inside Qt labels/buttons.

## Opening a Pull Request

1. Fork the repository and create a focused branch from `main`.
2. Add or update unit/regression tests in `tests/` covering your change.
3. Run `ruff check .`, `mypy --strict src`, and `pytest -v`.
4. Confirm `git status` contains no `.db`, `.log`, `dist/`, `build/`, secrets, or personal paths, then submit your PR explaining **why** the change is needed and how you tested it.
