"""Logging configuration.

Defines log format, rotation, levels, contextual tagging, and secret redaction.
No sensitive content (tokens, credentials, diffs, commit messages) in logs.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from githelper.common.constants import APP_AUTHOR, APP_NAME

# The default log format includes timestamp, level, thread name, module, and message.
_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | [%(threadName)s] %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# 5 MB max per file, keep 3 backups.
_MAX_BYTES = 5 * 1024 * 1024
_BACKUP_COUNT = 3

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{10,})\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\b(github_pat_[A-Za-z0-9_]{10,})\b"), "[REDACTED_GH_PAT]"),
    (re.compile(r"(?i)(AUTHORIZATION\s*:\s*basic\s+)[A-Za-z0-9+/=]{8,}"), r"\1[REDACTED_BASIC_AUTH]"),
    (re.compile(r"(?i)(\bBasic\s+)[A-Za-z0-9+/=]{16,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9_\-\.=]{10,}"), r"\1[REDACTED]"),
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"(https?://)([^:/\s@]+):([^@/\s]+)@"), r"\1\2:[REDACTED]@"),
    (
        re.compile(r"(?i)\b(token|password|passwd|secret|api_key|apikey)\s*([:=])\s*([^\s,;'\"]+)"),
        r"\1\2[REDACTED]",
    ),
)


def redact_secrets(text: str) -> str:
    """Redact tokens, passwords, and embedded URL credentials from log text."""
    redacted = text
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class SecretRedactionFilter(logging.Filter):
    """Logging filter that strips sensitive tokens and credentials from records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        clean = redact_secrets(rendered)
        if clean != rendered:
            record.msg = clean
            record.args = ()
        return True


def _get_default_log_dir() -> Path:
    """Get the cross-platform default log directory using standard appdata locations."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        return Path(base) / APP_AUTHOR / APP_NAME / "logs"
    if os.name == "posix":
        if sys.platform == "darwin":
            return Path(os.path.expanduser("~/Library/Logs")) / APP_NAME
        return Path(os.path.expanduser("~/.local/state")) / APP_NAME / "logs"
    return Path.cwd() / "logs"


def configure_logging(log_dir: Path | None = None, level: int = logging.INFO) -> None:
    """Configure the root logger with rotation, redaction, and formatting.

    Args:
        log_dir: Optional override for log directory. Defaults to standard OS paths.
        level: Root logging level.
    """
    if log_dir is None:
        log_dir = _get_default_log_dir()

    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "githelper.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    formatter = logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT)
    redaction_filter = SecretRedactionFilter()

    file_handler = RotatingFileHandler(
        filename=str(log_file),
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redaction_filter)
    root_logger.addHandler(file_handler)

    # Console handler only when stderr exists (disabled in --noconsole Windows exe)
    if sys.stderr is not None:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        console_handler.setLevel(level)
        console_handler.addFilter(redaction_filter)
        root_logger.addHandler(console_handler)

    logging.getLogger("watchdog").setLevel(logging.WARNING)
