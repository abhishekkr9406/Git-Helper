"""Database schema definition and idempotent forward migration logic.

Defines the on-disk representation of persisted records (Doc 05 §4.8).
Every schema migration checks `PRAGMA table_info` before issuing `ALTER TABLE`
so upgrades across earlier releases preserve all data without errors.
"""

from __future__ import annotations

import sqlite3
from typing import Final

# Current schema version. Increment this when making schema changes that require migration.
SCHEMA_VERSION: Final[int] = 4


# ---------------------------------------------------------------------------
# Schema Definitions
# ---------------------------------------------------------------------------

_TABLE_REPOSITORIES = """
CREATE TABLE IF NOT EXISTS repositories (
    path TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    status TEXT NOT NULL,
    push_pending INTEGER NOT NULL DEFAULT 0,
    last_commit_hash TEXT,
    last_commit_time TIMESTAMP,
    last_reminder_time TIMESTAMP,
    snooze_until TIMESTAMP,
    is_git_repo INTEGER NOT NULL DEFAULT 1,
    remote_url TEXT DEFAULT '',
    workspace_id TEXT DEFAULT ''
);
"""

_TABLE_STABLE_MARKERS = """
CREATE TABLE IF NOT EXISTS stable_markers (
    repo_path TEXT PRIMARY KEY,
    commit_hash TEXT NOT NULL,
    label TEXT NOT NULL,
    marked_at TIMESTAMP NOT NULL,
    FOREIGN KEY(repo_path) REFERENCES repositories(path) ON DELETE CASCADE
);
"""

_TABLE_SNAPSHOT_METADATA = """
CREATE TABLE IF NOT EXISTS snapshot_metadata (
    snapshot_id TEXT PRIMARY KEY,
    repo_path TEXT NOT NULL,
    captured_at TIMESTAMP NOT NULL,
    files_changed INTEGER NOT NULL,
    files_new INTEGER NOT NULL,
    clean_shutdown INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(repo_path) REFERENCES repositories(path) ON DELETE CASCADE
);
"""

_TABLE_SNAPSHOT_FILES = """
CREATE TABLE IF NOT EXISTS snapshot_files (
    snapshot_id TEXT PRIMARY KEY,
    manifest_json TEXT NOT NULL,
    FOREIGN KEY(snapshot_id) REFERENCES snapshot_metadata(snapshot_id) ON DELETE CASCADE
);
"""

_TABLE_SETTINGS = """
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_TABLE_CUSTOM_TRIGGERS = """
CREATE TABLE IF NOT EXISTS custom_triggers (
    trigger_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    trigger_type TEXT NOT NULL,
    threshold_value INTEGER NOT NULL DEFAULT 30,
    time_of_day TEXT NOT NULL DEFAULT '18:00',
    message TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_triggered_at TIMESTAMP
);
"""

_TABLE_SCHEMA_VERSION = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY
);
"""

# ---------------------------------------------------------------------------
# Initialization & Idempotent Forward Migrations
# ---------------------------------------------------------------------------


def initialize_schema(conn: sqlite3.Connection) -> None:
    """Initialize database schema idempotently and run forward migrations safely."""
    conn.execute("PRAGMA foreign_keys = ON;")

    with conn:
        conn.execute(_TABLE_REPOSITORIES)
        conn.execute(_TABLE_STABLE_MARKERS)
        conn.execute(_TABLE_SNAPSHOT_METADATA)
        conn.execute(_TABLE_SNAPSHOT_FILES)
        conn.execute(_TABLE_SETTINGS)
        conn.execute(_TABLE_CUSTOM_TRIGGERS)
        conn.execute(_TABLE_SCHEMA_VERSION)

        _ensure_all_expected_columns(conn)

        cursor = conn.execute("SELECT version FROM schema_version LIMIT 1")
        row = cursor.fetchone()

        if row is None:
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        else:
            current_version = int(row[0])
            if current_version < SCHEMA_VERSION:
                _run_migrations(conn, current_version)


def _get_existing_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    """Return existing column names for a SQLite table using PRAGMA table_info."""
    cursor = conn.execute(f"PRAGMA table_info({table_name})")
    cols: set[str] = set()
    for col in cursor.fetchall():
        if isinstance(col, (sqlite3.Row, dict)):
            cols.add(str(col["name"]))
        else:
            cols.add(str(col[1]))
    return cols


def _add_column_if_missing(
    conn: sqlite3.Connection,
    table_name: str,
    existing_cols: set[str],
    col_name: str,
    col_definition: str,
) -> None:
    """Safely add a column only when absent in PRAGMA table_info."""
    if col_name not in existing_cols:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_definition}")
        existing_cols.add(col_name)


def _ensure_all_expected_columns(conn: sqlite3.Connection) -> None:
    """Verify and add any missing columns across tables without touching user rows."""
    repo_cols = _get_existing_columns(conn, "repositories")
    _add_column_if_missing(conn, "repositories", repo_cols, "is_git_repo", "INTEGER NOT NULL DEFAULT 1")
    _add_column_if_missing(conn, "repositories", repo_cols, "remote_url", "TEXT DEFAULT ''")
    _add_column_if_missing(conn, "repositories", repo_cols, "workspace_id", "TEXT DEFAULT ''")

    trig_cols = _get_existing_columns(conn, "custom_triggers")
    _add_column_if_missing(conn, "custom_triggers", trig_cols, "threshold_value", "INTEGER NOT NULL DEFAULT 30")
    _add_column_if_missing(conn, "custom_triggers", trig_cols, "time_of_day", "TEXT NOT NULL DEFAULT '18:00'")
    _add_column_if_missing(conn, "custom_triggers", trig_cols, "message", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "custom_triggers", trig_cols, "enabled", "INTEGER NOT NULL DEFAULT 1")
    _add_column_if_missing(conn, "custom_triggers", trig_cols, "last_triggered_at", "TIMESTAMP")

    snap_cols = _get_existing_columns(conn, "snapshot_metadata")
    _add_column_if_missing(conn, "snapshot_metadata", snap_cols, "clean_shutdown", "INTEGER NOT NULL DEFAULT 0")


def _run_migrations(conn: sqlite3.Connection, current_version: int) -> None:
    """Run idempotent schema migrations from `current_version` to `SCHEMA_VERSION`."""
    if current_version < 2:
        _ensure_all_expected_columns(conn)
    if current_version < 3:
        conn.execute(_TABLE_CUSTOM_TRIGGERS)
    if current_version < 4:
        _ensure_all_expected_columns(conn)

    conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))
