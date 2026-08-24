"""Tests for icon generator."""

from pathlib import Path

from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from githelper.ui.icon_generator import generate_icon_files, render_githelper_icon


def test_render_githelper_icon() -> None:
    """Verify render_githelper_icon produces valid pixmaps."""
    _ = QApplication.instance() or QApplication([])
    pixmap = render_githelper_icon(64)
    assert isinstance(pixmap, QPixmap)
    assert pixmap.width() == 64
    assert pixmap.height() == 64
    assert not pixmap.isNull()


def test_generate_icon_files(tmp_path: Path) -> None:
    """Verify icon files are saved to target directory."""
    png, ico = generate_icon_files(tmp_path)
    assert png.exists()
    assert ico.exists()
    assert png.stat().st_size > 0
    assert ico.stat().st_size > 0
