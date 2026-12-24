"""State store.

The only module permitted to perform direct I/O against GitHelper's local state store
(Architecture DR-009). Provides a narrow read/write interface using SQLite with WAL mode.
Thread-safe via internal write serialization.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from githelper.domain import risk_engine
from githelper.domain.models import (
    AppSettings,
    CustomReminderTrigger,
    CustomTriggerType,
    FileChangeType,
    PopupPosition,
    ReminderSensitivity,
    RepositoryRecord,
    RepoStatus,
    SnapshotFileEntry,
    SnapshotMetadata,
    StableMarker,
    ThemeMode,
)
from githelper.persistence.schema import initialize_schema

if TYPE_CHECKING:
    from collections.abc import Generator


class StateStore:
    """Thread-safe SQLite wrapper for GitHelper state persistence.

    Uses WAL mode for crash-safety and concurrent reads (REL-001/REL-006).
    Write operations are serialized internally via a lock, avoiding SQLITE_BUSY.
    """

    def __init__(self, db_path: Path | str):
        """Initialize the store and ensure schema is created."""
        self._db_path = str(db_path)
        self._write_lock = threading.Lock()

        with self._get_connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            initialize_schema(conn)

    @contextmanager
    def _get_connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Provide a connection with proper row factory, busy timeout, and timezone handling."""
        conn = sqlite3.connect(
            self._db_path,
            timeout=10.0,
            detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000;")
        try:
            yield conn
        finally:
            conn.close()

    # ---------------------------------------------------------------------------
    # Repositories CRUD
    # ---------------------------------------------------------------------------

    def load_repositories(self) -> list[RepositoryRecord]:
        """Load all watched repositories and project folders."""
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT * FROM repositories")
            repos: list[RepositoryRecord] = []
            for row in cursor:
                cols = set(row.keys())
                is_git = bool(row["is_git_repo"]) if "is_git_repo" in cols else True
                rem_url = str(row["remote_url"] or "") if "remote_url" in cols else ""
                ws_id = str(row["workspace_id"] or "") if "workspace_id" in cols else ""

                repos.append(
                    RepositoryRecord(
                        path=Path(row["path"]),
                        display_name=row["display_name"],
                        status=RepoStatus(row["status"]),
                        push_pending=bool(row["push_pending"]),
                        last_commit_hash=row["last_commit_hash"] or "",
                        last_commit_time=self._ensure_utc(row["last_commit_time"]),
                        last_reminder_time=self._ensure_utc(row["last_reminder_time"]),
                        snooze_until=self._ensure_utc(row["snooze_until"]),
                        stable_marker=None,
                        is_git_repo=is_git,
                        remote_url=rem_url,
                        workspace_id=ws_id,
                    )
                )

            for repo in repos:
                repo.stable_marker = self.get_stable_marker(repo.path)

            return repos

    def save_repository(self, repo: RepositoryRecord) -> None:
        """Insert or update a repository record."""
        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute(
                """
                INSERT INTO repositories (
                    path, display_name, status, push_pending,
                    last_commit_hash, last_commit_time,
                    last_reminder_time, snooze_until,
                    is_git_repo, remote_url, workspace_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    display_name=excluded.display_name,
                    status=excluded.status,
                    push_pending=excluded.push_pending,
                    last_commit_hash=excluded.last_commit_hash,
                    last_commit_time=excluded.last_commit_time,
                    last_reminder_time=excluded.last_reminder_time,
                    snooze_until=excluded.snooze_until,
                    is_git_repo=excluded.is_git_repo,
                    remote_url=excluded.remote_url,
                    workspace_id=excluded.workspace_id
                """,
                (
                    str(repo.path),
                    repo.display_name,
                    repo.status.value,
                    int(repo.push_pending),
                    repo.last_commit_hash or None,
                    repo.last_commit_time,
                    repo.last_reminder_time,
                    repo.snooze_until,
                    1 if repo.is_git_repo else 0,
                    repo.remote_url or "",
                    repo.workspace_id or "",
                ),
            )

    def delete_repository(self, path: Path) -> None:
        """Remove a watched repository and its cascades (markers/snapshots)."""
        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute("DELETE FROM repositories WHERE path = ?", (str(path),))

    # ---------------------------------------------------------------------------
    # Stable Markers CRUD
    # ---------------------------------------------------------------------------

    def get_stable_marker(self, repo_path: Path) -> StableMarker | None:
        """Get the stable marker for a repository, if one exists."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT commit_hash, label, marked_at
                FROM stable_markers
                WHERE repo_path = ?
                """,
                (str(repo_path),),
            )
            row = cursor.fetchone()
            if row:
                return StableMarker(
                    commit_hash=row["commit_hash"],
                    label=row["label"],
                    marked_at=self._ensure_utc(row["marked_at"]),
                    repo_path=repo_path,
                )
            return None

    def save_stable_marker(self, marker: StableMarker) -> None:
        """Insert or update a stable marker."""
        if not marker.repo_path:
            raise ValueError("StableMarker must have a repo_path to be saved.")

        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute(
                """
                INSERT INTO stable_markers (repo_path, commit_hash, label, marked_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(repo_path) DO UPDATE SET
                    commit_hash=excluded.commit_hash,
                    label=excluded.label,
                    marked_at=excluded.marked_at
                """,
                (
                    str(marker.repo_path),
                    marker.commit_hash,
                    marker.label,
                    marker.marked_at or datetime.now(UTC),
                ),
            )

    def delete_stable_marker(self, repo_path: Path) -> None:
        """Delete the stable marker for a repository."""
        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute("DELETE FROM stable_markers WHERE repo_path = ?", (str(repo_path),))

    # ---------------------------------------------------------------------------
    # Custom Reminder Triggers CRUD
    # ---------------------------------------------------------------------------

    def load_custom_triggers(self) -> list[CustomReminderTrigger]:
        """Load all user-defined custom reminder triggers."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT trigger_id, name, trigger_type, threshold_value,
                       time_of_day, message, enabled, last_triggered_at
                FROM custom_triggers
                ORDER BY name COLLATE NOCASE ASC
                """
            )
            triggers: list[CustomReminderTrigger] = []
            for row in cursor:
                try:
                    t_type = CustomTriggerType(row["trigger_type"])
                except ValueError:
                    t_type = CustomTriggerType.INTERVAL_UNSAVED
                triggers.append(
                    CustomReminderTrigger(
                        trigger_id=row["trigger_id"],
                        name=row["name"],
                        trigger_type=t_type,
                        threshold_value=int(row["threshold_value"]),
                        time_of_day=row["time_of_day"] or "18:00",
                        message=row["message"] or "",
                        enabled=bool(row["enabled"]),
                        last_triggered_at=self._ensure_utc(row["last_triggered_at"]),
                    )
                )
            return triggers

    def save_custom_trigger(self, trigger: CustomReminderTrigger) -> None:
        """Insert or update a user-defined custom reminder trigger."""
        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute(
                """
                INSERT INTO custom_triggers (
                    trigger_id, name, trigger_type, threshold_value,
                    time_of_day, message, enabled, last_triggered_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trigger_id) DO UPDATE SET
                    name=excluded.name,
                    trigger_type=excluded.trigger_type,
                    threshold_value=excluded.threshold_value,
                    time_of_day=excluded.time_of_day,
                    message=excluded.message,
                    enabled=excluded.enabled,
                    last_triggered_at=excluded.last_triggered_at
                """,
                (
                    trigger.trigger_id,
                    trigger.name,
                    trigger.trigger_type.value,
                    int(trigger.threshold_value),
                    trigger.time_of_day,
                    trigger.message,
                    1 if trigger.enabled else 0,
                    trigger.last_triggered_at,
                ),
            )

    def delete_custom_trigger(self, trigger_id: str) -> None:
        """Delete a custom reminder trigger by ID."""
        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute("DELETE FROM custom_triggers WHERE trigger_id = ?", (trigger_id,))

    # ---------------------------------------------------------------------------
    # Settings CRUD
    # ---------------------------------------------------------------------------

    def load_settings(self) -> AppSettings:
        """Load all application settings, falling back to defaults."""
        settings = AppSettings()
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT key, value FROM app_settings")
            rows = {row["key"]: row["value"] for row in cursor}

        if "start_at_login" in rows:
            settings.start_at_login = rows["start_at_login"] == "1"
        if "start_minimized" in rows:
            settings.start_minimized = rows["start_minimized"] == "1"
        if "show_notifications" in rows:
            settings.show_notifications = rows["show_notifications"] == "1"
        if "confirm_commit_push" in rows:
            settings.confirm_commit_push = rows["confirm_commit_push"] == "1"
        if "warn_risky_operations" in rows:
            settings.warn_risky_operations = rows["warn_risky_operations"] == "1"
        if "show_tray_status_dot" in rows:
            settings.show_tray_status_dot = rows["show_tray_status_dot"] == "1"
        if "popup_position" in rows:
            with suppress(ValueError):
                settings.popup_position = PopupPosition(rows["popup_position"])
        if "show_metrics_in_popup" in rows:
            settings.show_metrics_in_popup = rows["show_metrics_in_popup"] == "1"

        if "github_username" in rows:
            settings.github_username = rows["github_username"]
        if "github_auth_method" in rows:
            settings.github_auth_method = rows["github_auth_method"]
        if "github_token" in rows:
            settings.github_token = rows["github_token"]
        if "github_disconnected" in rows:
            settings.github_disconnected = rows["github_disconnected"] == "1"

        if "enable_smart_reminders" in rows:
            settings.enable_smart_reminders = rows["enable_smart_reminders"] == "1"
        if "enable_shutdown_reminders" in rows:
            settings.enable_shutdown_reminders = rows["enable_shutdown_reminders"] == "1"
        if "enable_battery_reminders" in rows:
            settings.enable_battery_reminders = rows["enable_battery_reminders"] == "1"
        if "enable_recovery_notifications" in rows:
            settings.enable_recovery_notifications = rows["enable_recovery_notifications"] == "1"
        if "reminder_sensitivity" in rows:
            with suppress(ValueError):
                settings.reminder_sensitivity = ReminderSensitivity(rows["reminder_sensitivity"])
        if "reminder_sensitivity_level" in rows:
            with suppress(ValueError):
                settings.reminder_sensitivity_level = risk_engine.clamp_slider_level(
                    int(rows["reminder_sensitivity_level"])
                )
        elif "reminder_sensitivity" in rows:
            settings.reminder_sensitivity_level = risk_engine.slider_from_sensitivity(
                settings.reminder_sensitivity
            )

        if "quiet_hours_enabled" in rows:
            settings.quiet_hours_enabled = rows["quiet_hours_enabled"] == "1"
        if rows.get("quiet_hours_start"):
            settings.quiet_hours_start = rows["quiet_hours_start"]
        if rows.get("quiet_hours_end"):
            settings.quiet_hours_end = rows["quiet_hours_end"]
        # Heal legacy broken 00:00-00:00 default from earlier builds
        if settings.quiet_hours_start == "00:00" and settings.quiet_hours_end == "00:00":
            settings.quiet_hours_start = "22:00"
            settings.quiet_hours_end = "08:00"

        if "pause_in_fullscreen" in rows:
            settings.pause_in_fullscreen = rows["pause_in_fullscreen"] == "1"

        if "enable_crash_recovery" in rows:
            settings.enable_crash_recovery = rows["enable_crash_recovery"] == "1"
        if "enable_recovery_snapshots" in rows:
            settings.enable_recovery_snapshots = rows["enable_recovery_snapshots"] == "1"
        if "snapshot_retention_days" in rows:
            with suppress(ValueError):
                settings.snapshot_retention_days = int(rows["snapshot_retention_days"])
        if "snapshot_storage_path" in rows:
            settings.snapshot_storage_path = rows["snapshot_storage_path"]
        if "recuva_exe_path" in rows:
            settings.recuva_exe_path = rows["recuva_exe_path"]

        if "theme_mode" in rows:
            with suppress(ValueError):
                settings.theme_mode = ThemeMode(rows["theme_mode"])

        if "notify_on_updates" in rows:
            settings.notify_on_updates = rows["notify_on_updates"] == "1"
        if "auto_update_enabled" in rows:
            settings.auto_update_enabled = rows["auto_update_enabled"] == "1"
        if "skipped_update_version" in rows:
            settings.skipped_update_version = rows["skipped_update_version"]
        if "pending_update_version" in rows:
            settings.pending_update_version = rows["pending_update_version"]

        if "monitoring_paused" in rows:
            settings.monitoring_paused = rows["monitoring_paused"] == "1"

        return settings

    def save_settings(self, settings: AppSettings) -> None:
        """Save application settings."""
        kvs = [
            ("start_at_login", "1" if settings.start_at_login else "0"),
            ("start_minimized", "1" if settings.start_minimized else "0"),
            ("show_notifications", "1" if settings.show_notifications else "0"),
            ("confirm_commit_push", "1" if settings.confirm_commit_push else "0"),
            ("warn_risky_operations", "1" if settings.warn_risky_operations else "0"),
            ("show_tray_status_dot", "1" if settings.show_tray_status_dot else "0"),
            ("popup_position", settings.popup_position.value),
            ("show_metrics_in_popup", "1" if settings.show_metrics_in_popup else "0"),
            ("github_username", settings.github_username),
            ("github_auth_method", settings.github_auth_method),
            ("github_token", settings.github_token),
            ("github_disconnected", "1" if settings.github_disconnected else "0"),
            ("enable_smart_reminders", "1" if settings.enable_smart_reminders else "0"),
            ("enable_shutdown_reminders", "1" if settings.enable_shutdown_reminders else "0"),
            ("enable_battery_reminders", "1" if settings.enable_battery_reminders else "0"),
            ("enable_recovery_notifications", "1" if settings.enable_recovery_notifications else "0"),
            ("reminder_sensitivity", settings.reminder_sensitivity.value),
            ("reminder_sensitivity_level", str(risk_engine.clamp_slider_level(settings.reminder_sensitivity_level))),
            ("quiet_hours_enabled", "1" if settings.quiet_hours_enabled else "0"),
            ("quiet_hours_start", settings.quiet_hours_start),
            ("quiet_hours_end", settings.quiet_hours_end),
            ("pause_in_fullscreen", "1" if settings.pause_in_fullscreen else "0"),
            ("enable_crash_recovery", "1" if settings.enable_crash_recovery else "0"),
            ("enable_recovery_snapshots", "1" if settings.enable_recovery_snapshots else "0"),
            ("snapshot_retention_days", str(settings.snapshot_retention_days)),
            ("snapshot_storage_path", settings.snapshot_storage_path),
            ("recuva_exe_path", settings.recuva_exe_path),
            ("theme_mode", settings.theme_mode.value),
            ("notify_on_updates", "1" if settings.notify_on_updates else "0"),
            ("auto_update_enabled", "1" if settings.auto_update_enabled else "0"),
            ("skipped_update_version", settings.skipped_update_version),
            ("pending_update_version", settings.pending_update_version),
            ("monitoring_paused", "1" if settings.monitoring_paused else "0"),
        ]

        with self._write_lock, self._get_connection() as conn, conn:
            for key, value in kvs:
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value)
                    VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value
                    """,
                    (key, value),
                )

    # ---------------------------------------------------------------------------
    # Snapshot Metadata CRUD & Clean Shutdown Flag
    # ---------------------------------------------------------------------------

    def get_clean_shutdown_flag(self) -> bool:
        """Check whether the previous application exit was clean."""
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT value FROM app_settings WHERE key = 'clean_shutdown'")
            row = cursor.fetchone()
            if row:
                return bool(row["value"] == "1")
            return True

    def set_clean_shutdown_flag(self, clean: bool) -> None:
        """Record whether the application shutdown was clean."""
        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value)
                VALUES ('clean_shutdown', ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                ("1" if clean else "0",),
            )

    def save_snapshot_metadata(self, meta: SnapshotMetadata) -> None:
        """Save snapshot metadata and file manifest."""
        manifest = [
            {
                "relative_path": f.relative_path,
                "change_type": f.change_type.value,
                "size_bytes": f.size_bytes,
            }
            for f in meta.files
        ]
        manifest_json = json.dumps(manifest)

        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute(
                """
                INSERT INTO snapshot_metadata (
                    snapshot_id, repo_path, captured_at, files_changed, files_new, clean_shutdown
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(snapshot_id) DO UPDATE SET
                    repo_path=excluded.repo_path,
                    captured_at=excluded.captured_at,
                    files_changed=excluded.files_changed,
                    files_new=excluded.files_new,
                    clean_shutdown=excluded.clean_shutdown
                """,
                (
                    meta.snapshot_id,
                    str(meta.repo_path),
                    meta.captured_at or datetime.now(UTC),
                    meta.files_changed,
                    meta.files_new,
                    1 if meta.clean_shutdown else 0,
                ),
            )
            conn.execute(
                """
                INSERT INTO snapshot_files (snapshot_id, manifest_json)
                VALUES (?, ?)
                ON CONFLICT(snapshot_id) DO UPDATE SET manifest_json=excluded.manifest_json
                """,
                (meta.snapshot_id, manifest_json),
            )

    def get_snapshot_metadata(self, snapshot_id: str) -> SnapshotMetadata | None:
        """Load metadata for a specific snapshot."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT sm.*, sf.manifest_json
                FROM snapshot_metadata sm
                LEFT JOIN snapshot_files sf ON sm.snapshot_id = sf.snapshot_id
                WHERE sm.snapshot_id = ?
                """,
                (snapshot_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None

            files: list[SnapshotFileEntry] = []
            if row["manifest_json"]:
                with suppress(Exception):
                    for item in json.loads(row["manifest_json"]):
                        files.append(
                            SnapshotFileEntry(
                                relative_path=item["relative_path"],
                                change_type=FileChangeType(item["change_type"]),
                                size_bytes=item.get("size_bytes", 0),
                            )
                        )

            return SnapshotMetadata(
                snapshot_id=row["snapshot_id"],
                repo_path=Path(row["repo_path"]),
                captured_at=self._ensure_utc(row["captured_at"]) or datetime.now(UTC),
                files_changed=row["files_changed"],
                files_new=row["files_new"],
                clean_shutdown=bool(row["clean_shutdown"]),
                files=tuple(files),
            )

    def load_all_snapshot_metadata(self) -> list[SnapshotMetadata]:
        """Load all saved snapshot metadata records."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT sm.*, sf.manifest_json
                FROM snapshot_metadata sm
                LEFT JOIN snapshot_files sf ON sm.snapshot_id = sf.snapshot_id
                ORDER BY sm.captured_at DESC
                """
            )
            results: list[SnapshotMetadata] = []
            for row in cursor:
                files: list[SnapshotFileEntry] = []
                if row["manifest_json"]:
                    with suppress(Exception):
                        for item in json.loads(row["manifest_json"]):
                            files.append(
                                SnapshotFileEntry(
                                    relative_path=item["relative_path"],
                                    change_type=FileChangeType(item["change_type"]),
                                    size_bytes=item.get("size_bytes", 0),
                                )
                            )

                results.append(
                    SnapshotMetadata(
                        snapshot_id=row["snapshot_id"],
                        repo_path=Path(row["repo_path"]),
                        captured_at=self._ensure_utc(row["captured_at"]) or datetime.now(UTC),
                        files_changed=row["files_changed"],
                        files_new=row["files_new"],
                        clean_shutdown=bool(row["clean_shutdown"]),
                        files=tuple(files),
                    )
                )
            return results

    def delete_snapshot_metadata(self, snapshot_id: str) -> None:
        """Delete snapshot metadata and associated file manifest."""
        with self._write_lock, self._get_connection() as conn, conn:
            conn.execute("DELETE FROM snapshot_metadata WHERE snapshot_id = ?", (snapshot_id,))

    # ---------------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------------

    def _ensure_utc(self, dt: datetime | None) -> datetime | None:
        """Ensure a parsed datetime is marked as UTC."""
        if dt is None:
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt


sqlite3.register_adapter(datetime, lambda d: d.astimezone(UTC).isoformat(sep=" "))
sqlite3.register_converter(
    "TIMESTAMP",
    lambda s: datetime.fromisoformat(s.decode("utf-8")).replace(tzinfo=UTC),
)
