"""Database schema definition and migration logic.

Defines the on-disk representation of persisted records (Doc 05 §4.8).
Separate from domain models to allow independent evolution (e.g., schema versioning)
without forcing changes on the domain layer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import sqlite3

# Current schema version. Increment this when making schema changes that require migration.
SCHEMA_VERSION: Final[int] = 3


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
# Initialization
# ---------------------------------------------------------------------------


def initialize_schema(conn: sqlite3.Connection) -> None:
    """Initialize the database schema if it does not exist, and run migrations."""
    conn.execute("PRAGMA foreign_keys = ON;")

    with conn:
        conn.execute(_TABLE_REPOSITORIES)
        conn.execute(_TABLE_STABLE_MARKERS)
        conn.execute(_TABLE_SNAPSHOT_METADATA)
        conn.execute(_TABLE_SNAPSHOT_FILES)
        conn.execute(_TABLE_SETTINGS)
        conn.execute(_TABLE_CUSTOM_TRIGGERS)
        conn.execute(_TABLE_SCHEMA_VERSION)

        _ensure_repository_columns(conn)

        cursor = conn.execute("SELECT version FROM schema_version LIMIT 1")
        row = cursor.fetchone()

        if row is None:
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        else:
            current_version = row[0]
            if current_version < SCHEMA_VERSION:
                _run_migrations(conn, current_version)


def _ensure_repository_columns(conn: sqlite3.Connection) -> None:
    """Ensure newly added columns exist in repositories table."""
    cursor = conn.execute("PRAGMA table_info(repositories)")
    existing_cols = {col["name"] if isinstance(col, dict) else col[1] for col in cursor.fetchall()}

    if "is_git_repo" not in existing_cols:
        conn.execute("ALTER TABLE repositories ADD COLUMN is_git_repo INTEGER NOT NULL DEFAULT 1")
    if "remote_url" not in existing_cols:
        conn.execute("ALTER TABLE repositories ADD COLUMN remote_url TEXT DEFAULT ''")
    if "workspace_id" not in existing_cols:
        conn.execute("ALTER TABLE repositories ADD COLUMN workspace_id TEXT DEFAULT ''")


def _run_migrations(conn: sqlite3.Connection, current_version: int) -> None:
    """Run schema migrations from current_version to SCHEMA_VERSION."""
    if current_version < 2:
        _ensure_repository_columns(conn)
    if current_version < 3:
        conn.execute(_TABLE_CUSTOM_TRIGGERS)

    with conn:
        conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))
