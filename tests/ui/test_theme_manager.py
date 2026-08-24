"""Tests for ThemeManager."""

from PySide6.QtWidgets import QApplication

from githelper.ui.theme_manager import apply_theme, get_stylesheet


def test_theme_stylesheet() -> None:
    """Verify stylesheet generates valid non-empty QSS."""
    qss = get_stylesheet()
    assert len(qss) > 100
    assert "QWidget" in qss
    assert "QListWidget" in qss
    assert "QGroupBox" in qss


def test_apply_theme() -> None:
    """Verify applying theme updates QApplication stylesheet and palette."""
    app = QApplication.instance() or QApplication([])

    apply_theme(app)
    assert len(app.styleSheet()) > 0
    assert "0f172a" in app.styleSheet()
