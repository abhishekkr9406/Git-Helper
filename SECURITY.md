# Security Policy

## Local-First Security Architecture

GitHelper is designed as an **offline-first, local-only desktop application** for Windows:

- **Zero External Listening Ports:** GitHelper does not start any HTTP server, TCP/UDP socket listener, webhook endpoint, or remote daemon.
- **User-Restricted Single-Instance IPC:** The local IPC pipe (`QLocalServer`) is configured with `QLocalServer.SocketOption.UserAccessOption` (current local Windows user only) and accepts solely the bounded fixed `ACTIVATE` command.
- **Zero Telemetry:** No analytics, tracking, crash uploads, or background network calls are sent outside explicit user-initiated Git and GitHub actions.
- **Hardware/OS Credential Isolation:** GitHub Personal Access Tokens are stored exclusively in Windows Credential Manager (`keyring` / DPAPI)—never in SQLite databases, `.ini`/JSON files, logs, or temporary files.
- **Process-Scoped Token Delivery:** Tokens are never placed on command-line arguments (`git ...`). Git remote operations receive authentication exclusively via process-scoped `GIT_CONFIG_*` environment variables (`http.https://github.com/.extraheader`), with explicit secret redaction across logs, exceptions, and UI messages.
- **Safe Subprocess & Path Boundaries:** Every `subprocess` call runs with `shell=False`, explicit argument lists, `--` option/path separators, and hidden-window flags (`CREATE_NO_WINDOW`). Snapshot archiving/restoration and commit exports validate bounded paths and block directory traversal (`Zip Slip`) and symlink escapes.
- **Strict Transport & URL Allowlisting:** GitHub API requests enforce HTTPS with verified TLS certificates (`ssl.create_default_context()`) and strict timeouts. External browser launches allow only verified HTTPS URLs on `github.com`, `git-scm.com`, and `ccleaner.com`.
- **Non-Destructive Git Guarantees:** GitHelper never executes `git push --force`, `git reset --hard`, or silent credential reconnection after explicit Disconnect.

## Supported Versions

| Version | Supported |
| --- | --- |
| `1.x` | Yes |

## Reporting a Vulnerability

If you discover a security issue in GitHelper:

1. **Do not open a public issue with exploit details or sensitive traces.**
2. Report privately via **GitHub Security Advisories** (`Security → Advisories → Report a vulnerability`) at <https://github.com/abhishekkr9406/Git-Helper/security/advisories/new>.
3. Include steps to reproduce, affected version, and any relevant redacted details. We aim to acknowledge reports promptly and issue a patch release with updated SHA-256 checksums.
