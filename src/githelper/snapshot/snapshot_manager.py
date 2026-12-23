"""Snapshot Manager coordinator.

Handles startup recovery detection, restore, and discard. Surfaces snapshot
availability to the Application Layer.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from githelper.diagnostics.logger import get_logger
from githelper.snapshot.rolling_snapshot_service import RollingSnapshotService
from githelper.snapshot.snapshot_storage import SnapshotStorage

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from githelper.domain.models import ChangeStateSummary, SnapshotMetadata
    from githelper.persistence.state_store import StateStore

logger = get_logger(__name__)


class SnapshotManager:
    """Coordinates snapshot creation, retrieval, restoration, and cleanup."""

    def __init__(
        self,
        state_store: StateStore,
        get_repo_state: Callable[[Path], ChangeStateSummary | None],
        on_recovery_needed: Callable[[SnapshotMetadata], None],
    ) -> None:
        self._store = state_store
        self.on_recovery_needed = on_recovery_needed

        self._storage = SnapshotStorage()
        self._rolling_service = RollingSnapshotService(
            get_repo_state=get_repo_state,
            create_snapshot_func=self._storage.create_snapshot,
            on_snapshot_created=self._on_snapshot_created,
        )
        self._is_running = False

    def start(self) -> None:
        """Start the snapshot manager."""
        if self._is_running:
            return

        self._rolling_service.start()
        self._is_running = True
        logger.info("SnapshotManager started.")

    def stop(self) -> None:
        """Stop the snapshot manager."""
        if self._is_running:
            self._rolling_service.stop()
            self._is_running = False
            logger.info("SnapshotManager stopped.")

    def update_repositories(self, repos: list[Path]) -> None:
        """Update the list of repositories being managed."""
        self._rolling_service.update_repositories(repos)

    def perform_startup_check(self) -> None:
        """Check if we need to recover snapshots due to an unclean shutdown."""
        was_clean = self._store.get_clean_shutdown_flag()
        self._store.set_clean_shutdown_flag(False)

        if was_clean:
            self._cleanup_all_snapshots()
            return

        try:
            settings = self._store.load_settings()
            if hasattr(settings, "enable_crash_recovery") and settings.enable_crash_recovery is False:
                logger.info("Crash recovery detection is disabled in settings.")
                return
        except Exception:
            pass

        snapshots = self._store.load_all_snapshot_metadata()
        if not snapshots:
            logger.info("Unclean shutdown detected, but no snapshots available.")
            return

        logger.warning(f"Unclean shutdown detected. Found {len(snapshots)} snapshots.")

        for meta in snapshots:
            zip_path = self._storage.storage_dir / f"{meta.snapshot_id}.zip"
            if zip_path.exists():
                self.on_recovery_needed(meta)
            else:
                logger.warning(f"Snapshot file missing for {meta.repo_path}: {zip_path}")
                self._store.delete_snapshot_metadata(meta.snapshot_id)

    def restore_snapshot(self, snapshot_id: str) -> None:
        """Restore a snapshot and delete it afterwards."""
        meta = self._store.get_snapshot_metadata(snapshot_id)
        if not meta:
            logger.error(f"Cannot restore: Snapshot metadata not found for {snapshot_id}")
            return

        try:
            zip_path = self._storage.storage_dir / f"{snapshot_id}.zip"
            self._storage.restore_snapshot(zip_path, meta.repo_path)
            self.discard_snapshot(snapshot_id)
            logger.info(f"Successfully restored snapshot {snapshot_id}")
        except Exception as e:
            logger.error(f"Failed to restore snapshot {snapshot_id}: {e}")

    def export_snapshot(self, snapshot_id: str, export_dir: Path) -> Path:
        """Extract a snapshot safely into a separate export directory."""
        meta = self._store.get_snapshot_metadata(snapshot_id)
        if not meta:
            raise FileNotFoundError(f"Snapshot metadata not found for {snapshot_id}")

        zip_path = self._storage.storage_dir / f"{snapshot_id}.zip"
        target = export_dir / f"{meta.repo_path.name}_snapshot_{snapshot_id[:8]}"
        target.mkdir(parents=True, exist_ok=True)
        self._storage.restore_snapshot(zip_path, target)
        return target

    def discard_snapshot(self, snapshot_id: str) -> None:
        """Discard a specific snapshot."""
        meta = self._store.get_snapshot_metadata(snapshot_id)
        if meta:
            zip_path = self._storage.storage_dir / f"{snapshot_id}.zip"
            self._storage.delete_snapshot(zip_path)
            self._store.delete_snapshot_metadata(snapshot_id)

    def mark_clean_shutdown(self) -> None:
        """Mark the shutdown as clean and discard all snapshots."""
        self._cleanup_all_snapshots()
        self._store.set_clean_shutdown_flag(True)

    def cleanup_expired_snapshots(self, max_age_days: int | None = None) -> int:
        """Remove expired snapshots (or all snapshots when max_age_days is None)."""
        snapshots = self._store.load_all_snapshot_metadata()
        if max_age_days is None:
            self._cleanup_all_snapshots()
            return len(snapshots)

        cutoff = datetime.now(UTC) - timedelta(days=max(1, max_age_days))
        removed = 0
        kept_zip_paths: set[Path] = set()
        for meta in snapshots:
            zip_path = self._storage.storage_dir / f"{meta.snapshot_id}.zip"
            captured = meta.captured_at
            if captured is None or captured < cutoff or not zip_path.exists():
                self._storage.delete_snapshot(zip_path)
                self._store.delete_snapshot_metadata(meta.snapshot_id)
                removed += 1
            else:
                kept_zip_paths.add(zip_path)

        self._storage.cleanup_old_snapshots(kept_zip_paths)
        return removed

    def _cleanup_all_snapshots(self) -> None:
        """Discard all snapshots and their metadata."""
        snapshots = self._store.load_all_snapshot_metadata()
        for meta in snapshots:
            zip_path = self._storage.storage_dir / f"{meta.snapshot_id}.zip"
            self._storage.delete_snapshot(zip_path)
            self._store.delete_snapshot_metadata(meta.snapshot_id)

        self._storage.cleanup_old_snapshots(set())

    def _on_snapshot_created(self, metadata: SnapshotMetadata) -> None:
        """Callback from RollingSnapshotService when a new snapshot is made."""
        try:
            settings = self._store.load_settings()
            if hasattr(settings, "enable_recovery_snapshots") and settings.enable_recovery_snapshots is False:
                zip_path = self._storage.storage_dir / f"{metadata.snapshot_id}.zip"
                self._storage.delete_snapshot(zip_path)
                return
        except Exception:
            pass

        existing_snaps = self._store.load_all_snapshot_metadata()
        for snap in existing_snaps:
            if snap.repo_path == metadata.repo_path:
                self.discard_snapshot(snap.snapshot_id)

        self._store.save_snapshot_metadata(metadata)
