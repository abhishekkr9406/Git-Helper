"""Centralized Theme Management for GitHelper.

Provides one professional, high-contrast, polished desktop theme (Dark Slate).
Optimized for readability, consistency, low resource usage, and zero runtime switching overhead.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

if TYPE_CHECKING:
    from PySide6.QtCore import QCoreApplication

# Unified Professional Dark Slate Stylesheet
THEME_QSS = """
/* GitHelper Professional Dark Slate Theme */
QWidget {
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    font-size: 13px;
    color: #f1f5f9;
    background-color: #0f172a;
}

QDialog, QMainWindow {
    background-color: #0f172a;
}

/* Group Boxes & Cards */
QGroupBox {
    font-weight: 600;
    border: 1px solid #334155;
    border-radius: 8px;
    margin-top: 14px;
    padding-top: 16px;
    background-color: #1e293b;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: #38bdf8;
}

QFrame#cardFrame, QFrame#sidebarFrame {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
}

/* Navigation List / Sidebar */
QListWidget {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 6px;
}

QListWidget::item {
    padding: 10px 14px;
    border-radius: 6px;
    margin-bottom: 3px;
    color: #cbd5e1;
    font-weight: 500;
}

QListWidget::item:hover {
    background-color: #334155;
    color: #f8fafc;
}

QListWidget::item:selected {
    background-color: #0284c7;
    color: #ffffff;
    font-weight: 600;
}

/* Tab Bar */
QTabWidget::pane {
    border: 1px solid #334155;
    border-radius: 8px;
    background-color: #0f172a;
    top: -1px;
}

QTabBar::tab {
    background-color: #1e293b;
    color: #94a3b8;
    border: 1px solid #334155;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 18px;
    margin-right: 4px;
    font-weight: 500;
}

QTabBar::tab:selected {
    background-color: #0f172a;
    color: #38bdf8;
    border-bottom: 2px solid #38bdf8;
    font-weight: 600;
}

QTabBar::tab:hover:!selected {
    background-color: #334155;
    color: #f1f5f9;
}

/* Buttons */
QPushButton {
    background-color: #334155;
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 7px 16px;
    font-weight: 600;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #475569;
    border-color: #64748b;
}

QPushButton:pressed {
    background-color: #1e293b;
}

QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}

QPushButton#primaryButton {
    background-color: #0284c7;
    border-color: #0369a1;
    color: #ffffff;
}

QPushButton#primaryButton:hover {
    background-color: #0369a1;
    border-color: #075985;
}

QPushButton#primaryButton:disabled {
    background-color: #1e293b;
    border-color: #334155;
    color: #475569;
}

QPushButton#dangerButton {
    background-color: #dc2626;
    border-color: #b91c1c;
    color: #ffffff;
}

QPushButton#dangerButton:hover {
    background-color: #b91c1c;
}

/* Inputs & Form Controls */
QLineEdit, QSpinBox, QTimeEdit, QComboBox {
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 7px 10px;
    selection-background-color: #0284c7;
}

QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus, QComboBox:focus {
    border: 1px solid #38bdf8;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid #475569;
}

QComboBox QAbstractItemView {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #475569;
    selection-background-color: #0284c7;
}

QCheckBox, QRadioButton {
    spacing: 8px;
    color: #f1f5f9;
}

QCheckBox::indicator, QRadioButton::indicator {
    width: 18px;
    height: 18px;
    border: 1px solid #475569;
    border-radius: 4px;
    background-color: #0f172a;
}

QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #0284c7;
}

QRadioButton::indicator {
    border-radius: 9px;
}

QRadioButton::indicator:checked {
    background-color: #0284c7;
    border-color: #0284c7;
}

/* Scroll Area & Sliders */
QScrollBar:vertical {
    border: none;
    background-color: #0f172a;
    width: 10px;
    border-radius: 5px;
}

QScrollBar::handle:vertical {
    background-color: #334155;
    border-radius: 5px;
    min-height: 20px;
}

QScrollBar::handle:vertical:hover {
    background-color: #475569;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

/* Tables & Lists */
QTableWidget, QTreeWidget {
    background-color: #1e293b;
    alternate-background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 8px;
    gridline-color: #334155;
    color: #f8fafc;
}

QHeaderView::section {
    background-color: #0f172a;
    color: #94a3b8;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}

/* Progress Bar */
QProgressBar {
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    background-color: #1e293b;
    color: #f8fafc;
    min-height: 14px;
}

QProgressBar::chunk {
    background-color: #0284c7;
    border-radius: 5px;
}

/* Menus & Tooltips */
QMenu {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 6px;
}

QMenu::item {
    padding: 7px 22px 7px 12px;
    border-radius: 4px;
}

QMenu::item:selected {
    background-color: #0284c7;
    color: #ffffff;
}

QMenu::separator {
    height: 1px;
    background-color: #334155;
    margin: 4px 6px;
}

QToolTip {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 5px 8px;
}
"""


def get_stylesheet() -> str:
    """Return the application stylesheet."""
    return THEME_QSS


def apply_theme(app: QApplication | QCoreApplication | None = None) -> None:
    """Apply unified Dark Slate desktop theme and palette to the application."""
    if app is None:
        app = QApplication.instance()

    if not isinstance(app, QApplication):
        return

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#0f172a"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#1e293b"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#0f172a"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1e293b"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#1e293b"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0284c7"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))

    app.setPalette(palette)
    app.setStyleSheet(THEME_QSS)
