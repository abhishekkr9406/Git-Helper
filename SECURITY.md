# Security Policy

## Supported Versions

Only the latest `1.1.x` release line receives security fixes and verified in-place auto-updates.

| Version | Supported | Notes |
| :--- | :--- | :--- |
| `1.1.x` | **Supported ✓** | Active release line (`v1.1.2` latest) |
| `1.0.x` | Unsupported | Please upgrade in place to `v1.1.2` |

---

## Security & Privacy Architecture

GitHelper is designed as a **local-only, offline-first desktop application** for Windows:

- **Zero Listening Network Ports:** GitHelper never starts any HTTP server, webhook listener, TCP/UDP socket server, or background daemon bound to network interfaces.
- **User-Restricted Local IPC:** The single-instance pipe (`QLocalServer`) is hardened with `QLocalServer.SocketOption.UserAccessOption` (restricted exclusively to the current local Windows user session) and accepts only fixed, non-executing control signals (`ACTIVATE` and `QUIT`). Unexpected payloads are rejected and dropped.
- **Zero Telemetry:** GitHelper includes zero analytics, telemetry, crash-report uploads, or automatic background pings other than explicit user-enabled GitHub release update checks (`api.github.com`) and explicit Git/GitHub actions triggered by the user.
- **OS Keyring Credential Storage (DPAPI):** GitHub Personal Access Tokens and OAuth tokens are stored exclusively in **Windows Credential Manager** via `keyring` (protected by Windows DPAPI)—never in SQLite, JSON/INI config files, environment variables on disk, or temp files.
- **Process-Scoped Authentication & Redaction:** Tokens are never placed on `git` command-line arguments. Git remote authentication is passed exclusively via process-scoped `GIT_CONFIG_*` environment variables (`http.https://github.com/.extraHeader`) for the duration of the command, and a centralized redaction filter strips token prefixes (`ghp_`, `github_pat_`, `gho_`), `Authorization` headers, and private credentials across logs, exceptions, and UI error dialogs.
- **Clean Explicit Disconnect:** Clicking **Disconnect** clears GitHelper-stored keyring tokens, wipes cached account metadata, persists the disconnected state across restarts, and never silently re-authenticates from ambient credentials.
- **Subprocess & Path Safety:** Every `subprocess` invocation enforces `shell=False`, explicit argument lists, `--` option/path separators, control-character/leading-dash ref rejection, `GIT_TERMINAL_PROMPT=0`, and hidden Windows process flags (`CREATE_NO_WINDOW`, `STARTF_USESHOWWINDOW`, `SW_HIDE`). Snapshot archives, snapshot restores, and version exports enforce bounded destination paths to prevent path traversal (`Zip Slip`) and symlink escapes. Code execution primitives (`eval()`, `exec()`, `pickle`, unsafe YAML) are strictly absent.
- **Non-Destructive Git Guarantees:** GitHelper never executes `git push --force` or automatic `git reset --hard`, keeping local commits and working trees intact if a remote push or rebase conflicts.
- **Verified Software Updates:** In-app updates communicate solely over HTTPS with verified TLS (`ssl.create_default_context()`), strict timeouts, and host allowlisting (`github.com`, `api.github.com`, `objects.githubusercontent.com`, blocking unsafe redirects). Every installer or executable download **must pass strict SHA-256 verification against `SHA256SUMS.txt`** before execution, and active-work guards (`is_busy()`) defer restarts while commits or pushes are running.
- **Safe URL Allowlisting:** External browser launches validate `https://` scheme and restrict destinations to expected official hosts (`github.com`, `git-scm.com`, `ccleaner.com`).

---

## Reporting a Vulnerability

If you discover a security vulnerability in GitHelper:

1. **Do not open a public GitHub Issue** with exploit steps, stack traces containing sensitive paths/tokens, or proof-of-concept payloads.
2. Submit a private report using **GitHub Security Advisories**:  
   <https://github.com/abhishekkr9406/Git-Helper/security/advisories/new>
3. Include the affected GitHelper version, Windows version, clear reproduction steps, and redacted diagnostic details.
4. **Expected Response Timeframe:** Reports are typically acknowledged within **48 hours**, investigated promptly, and addressed in an urgent patch release with updated `SHA256SUMS.txt` checksums once verified.
