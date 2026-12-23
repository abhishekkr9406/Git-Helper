"""Centralized Token-Driven Multi-Theme Management for GitHelper.

Supports 5 themes with instant live switching and zero duplicated QSS:
  - Dark (polished dark blue-slate, default)
  - Light (clean neutral light mode)
  - Midnight (deep charcoal/black low-glare)
  - High Contrast Dark (WCAG AAA pure black/white, #FFD700/#00E5FF accents, 2px borders)
  - High Contrast Light (WCAG AAA pure white/black, #0000EE/#005FCC accents, 2px borders)
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from githelper.domain.models import ThemeMode

if TYPE_CHECKING:
    from PySide6.QtCore import QCoreApplication


@dataclass(frozen=True)
class ThemeTokens:
    """Semantic visual design tokens for a single GitHelper theme."""

    mode: ThemeMode
    name: str
    description: str
    bg_window: str
    bg_surface: str
    bg_card: str
    bg_input: str
    bg_hover: str
    text_primary: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_fg: str
    accent_text: str
    border: str
    border_focus: str
    border_width: int
    danger: str
    danger_hover: str
    danger_fg: str
    success: str
    success_bg: str
    warning: str
    warning_bg: str
    info_bg: str
    toggle_off_bg: str
    toggle_off_border: str
    toggle_thumb: str
    toggle_thumb_on: str
    use_dark_check: bool
    is_high_contrast: bool
    is_dark: bool


THEME_PALETTES: dict[ThemeMode, ThemeTokens] = {
    ThemeMode.DARK: ThemeTokens(
        mode=ThemeMode.DARK,
        name="Dark",
        description="Polished dark blue-slate desktop theme",
        bg_window="#0f172a",
        bg_surface="#162033",
        bg_card="#1e293b",
        bg_input="#0f172a",
        bg_hover="#334155",
        text_primary="#f8fafc",
        text_secondary="#cbd5e1",
        text_muted="#94a3b8",
        accent="#0284c7",
        accent_hover="#0369a1",
        accent_fg="#ffffff",
        accent_text="#38bdf8",
        border="#334155",
        border_focus="#38bdf8",
        border_width=1,
        danger="#dc2626",
        danger_hover="#b91c1c",
        danger_fg="#ffffff",
        success="#22c55e",
        success_bg="#14532d",
        warning="#f59e0b",
        warning_bg="#451a03",
        info_bg="#0c4a6e",
        toggle_off_bg="#334155",
        toggle_off_border="#64748b",
        toggle_thumb="#f8fafc",
        toggle_thumb_on="#ffffff",
        use_dark_check=False,
        is_high_contrast=False,
        is_dark=True,
    ),
    ThemeMode.LIGHT: ThemeTokens(
        mode=ThemeMode.LIGHT,
        name="Light",
        description="Clean neutral light mode with crisp dark text",
        bg_window="#f1f5f9",
        bg_surface="#e2e8f0",
        bg_card="#ffffff",
        bg_input="#ffffff",
        bg_hover="#e2e8f0",
        text_primary="#0f172a",
        text_secondary="#334155",
        text_muted="#475569",
        accent="#0284c7",
        accent_hover="#0369a1",
        accent_fg="#ffffff",
        accent_text="#0369a1",
        border="#cbd5e1",
        border_focus="#0284c7",
        border_width=1,
        danger="#dc2626",
        danger_hover="#b91c1c",
        danger_fg="#ffffff",
        success="#15803d",
        success_bg="#dcfce7",
        warning="#b45309",
        warning_bg="#fef3c7",
        info_bg="#e0f2fe",
        toggle_off_bg="#cbd5e1",
        toggle_off_border="#64748b",
        toggle_thumb="#ffffff",
        toggle_thumb_on="#ffffff",
        use_dark_check=False,
        is_high_contrast=False,
        is_dark=False,
    ),
    ThemeMode.MIDNIGHT: ThemeTokens(
        mode=ThemeMode.MIDNIGHT,
        name="Midnight",
        description="Deep charcoal & black low-glare theme",
        bg_window="#07090e",
        bg_surface="#0d1017",
        bg_card="#121620",
        bg_input="#07090e",
        bg_hover="#1e2536",
        text_primary="#f1f5f9",
        text_secondary="#cbd5e1",
        text_muted="#8b95a8",
        accent="#0ea5e9",
        accent_hover="#0284c7",
        accent_fg="#ffffff",
        accent_text="#38bdf8",
        border="#232b3b",
        border_focus="#38bdf8",
        border_width=1,
        danger="#ef4444",
        danger_hover="#dc2626",
        danger_fg="#ffffff",
        success="#22c55e",
        success_bg="#052e16",
        warning="#f59e0b",
        warning_bg="#422006",
        info_bg="#082f49",
        toggle_off_bg="#1e2536",
        toggle_off_border="#475569",
        toggle_thumb="#e2e8f0",
        toggle_thumb_on="#ffffff",
        use_dark_check=False,
        is_high_contrast=False,
        is_dark=True,
    ),
    ThemeMode.HIGH_CONTRAST_DARK: ThemeTokens(
        mode=ThemeMode.HIGH_CONTRAST_DARK,
        name="High Contrast Dark",
        description="WCAG AAA pure black background with gold/cyan focus accents",
        bg_window="#000000",
        bg_surface="#000000",
        bg_card="#000000",
        bg_input="#000000",
        bg_hover="#1a1a1a",
        text_primary="#ffffff",
        text_secondary="#ffffff",
        text_muted="#e5e5e5",
        accent="#ffd700",
        accent_hover="#ffea00",
        accent_fg="#000000",
        accent_text="#00e5ff",
        border="#ffffff",
        border_focus="#00e5ff",
        border_width=2,
        danger="#ff4d4d",
        danger_hover="#ff1a1a",
        danger_fg="#000000",
        success="#00ff7f",
        success_bg="#003319",
        warning="#ffd700",
        warning_bg="#332b00",
        info_bg="#002b36",
        toggle_off_bg="#000000",
        toggle_off_border="#ffffff",
        toggle_thumb="#ffffff",
        toggle_thumb_on="#000000",
        use_dark_check=True,
        is_high_contrast=True,
        is_dark=True,
    ),
    ThemeMode.HIGH_CONTRAST_LIGHT: ThemeTokens(
        mode=ThemeMode.HIGH_CONTRAST_LIGHT,
        name="High Contrast Light",
        description="WCAG AAA pure white background with crisp black borders",
        bg_window="#ffffff",
        bg_surface="#ffffff",
        bg_card="#ffffff",
        bg_input="#ffffff",
        bg_hover="#e6eef8",
        text_primary="#000000",
        text_secondary="#000000",
        text_muted="#1a1a1a",
        accent="#0000ee",
        accent_hover="#005fcc",
        accent_fg="#ffffff",
        accent_text="#0000ee",
        border="#000000",
        border_focus="#005fcc",
        border_width=2,
        danger="#b00020",
        danger_hover="#8a0019",
        danger_fg="#ffffff",
        success="#006400",
        success_bg="#e6f4ea",
        warning="#7a4100",
        warning_bg="#fff4cc",
        info_bg="#e6f0ff",
        toggle_off_bg="#ffffff",
        toggle_off_border="#000000",
        toggle_thumb="#000000",
        toggle_thumb_on="#ffffff",
        use_dark_check=False,
        is_high_contrast=True,
        is_dark=False,
    ),
}

SELECTABLE_THEMES: tuple[ThemeMode, ...] = (
    ThemeMode.DARK,
    ThemeMode.LIGHT,
    ThemeMode.MIDNIGHT,
    ThemeMode.HIGH_CONTRAST_DARK,
    ThemeMode.HIGH_CONTRAST_LIGHT,
)


class _ThemeNotifier(QObject):
    """Singleton QObject broadcasting live theme changes to custom widgets."""

    theme_changed = Signal(object)  # emits ThemeTokens


_notifier: _ThemeNotifier | None = None
_current_tokens: ThemeTokens = THEME_PALETTES[ThemeMode.DARK]


def get_theme_notifier() -> _ThemeNotifier:
    """Return global theme-change signal emitter."""
    global _notifier
    if _notifier is None:
        _notifier = _ThemeNotifier()
    return _notifier


def _detect_system_theme_mode() -> ThemeMode:
    """Resolve ThemeMode.SYSTEM to DARK or LIGHT based on Windows preference."""
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                0,
                winreg.KEY_READ,
            ) as key:
                apps_use_light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return ThemeMode.LIGHT if int(apps_use_light) == 1 else ThemeMode.DARK
        except Exception:
            pass
    return ThemeMode.DARK


def get_tokens(mode: ThemeMode) -> ThemeTokens:
    """Resolve a ThemeMode into concrete ThemeTokens."""
    resolved = _detect_system_theme_mode() if mode == ThemeMode.SYSTEM else mode
    return THEME_PALETTES.get(resolved, THEME_PALETTES[ThemeMode.DARK])


def get_current_tokens() -> ThemeTokens:
    """Return currently active ThemeTokens."""
    return _current_tokens


def _resolve_icons_dir() -> Path:
    """Resolve the resources/icons directory in both source and frozen PyInstaller builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "resources" / "icons"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent.parent.parent.parent / "resources" / "icons"


def build_stylesheet(tokens: ThemeTokens) -> str:
    """Generate complete application QSS from semantic ThemeTokens."""
    icons_dir = _resolve_icons_dir()
    check_name = "check_black.svg" if tokens.use_dark_check else "check.svg"
    radio_name = "radio_dot_black.svg" if tokens.use_dark_check else "radio_dot.svg"
    arrow_name = "arrow_down.svg" if tokens.is_dark else "arrow_down_black.svg"
    check_svg = (icons_dir / check_name).resolve().as_posix()
    radio_svg = (icons_dir / radio_name).resolve().as_posix()
    arrow_svg = (icons_dir / arrow_name).resolve().as_posix()
    bw = tokens.border_width

    return f"""
/* GitHelper Token-Driven Theme: {tokens.name} */
QWidget {{
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    font-size: 13px;
    color: {tokens.text_primary};
}}

QMainWindow, QDialog, QWidget#centralWidget, QStackedWidget, QScrollArea, QWidget#scrollContents {{
    background-color: {tokens.bg_window};
}}

QScrollArea {{
    border: none;
}}

QLabel, QCheckBox, QRadioButton {{
    background-color: transparent;
    border: none;
}}

/* Group Boxes & Cards (generous top margin & title padding so titles never clip) */
QGroupBox {{
    font-weight: 600;
    border: {bw}px solid {tokens.border};
    border-radius: 8px;
    margin-top: 16px;
    padding: 18px 12px 12px 12px;
    background-color: {tokens.bg_card};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    top: 4px;
    padding: 1px 8px;
    color: {tokens.accent_text};
    background-color: {tokens.bg_card};
    border-radius: 4px;
}}

QFrame#cardFrame, QFrame#sidebarFrame, QFrame#accountContainer {{
    background-color: {tokens.bg_card};
    border: {bw}px solid {tokens.border};
    border-radius: 8px;
}}

/* Navigation List / Sidebar (no white focus border) */
QListWidget {{
    background-color: {tokens.bg_card};
    border: {bw}px solid {tokens.border};
    border-radius: 8px;
    padding: 6px;
    outline: none;
}}

QListWidget#navList {{
    border: none;
    padding: 4px;
    outline: 0;
}}

QListWidget::item {{
    padding: 9px 12px;
    border-radius: 6px;
    margin-bottom: 3px;
    color: {tokens.text_secondary};
    font-weight: 500;
    border: none;
    outline: none;
}}

QListWidget::item:hover {{
    background-color: {tokens.bg_hover};
    color: {tokens.text_primary};
}}

QListWidget::item:selected,
QListWidget::item:selected:active,
QListWidget::item:selected:!active,
QListWidget::item:focus {{
    background-color: {tokens.accent};
    color: {tokens.accent_fg};
    font-weight: 600;
    border: none;
    outline: none;
}}

/* Tab Bar */
QTabWidget::pane {{
    border: {bw}px solid {tokens.border};
    border-radius: 8px;
    background-color: {tokens.bg_window};
    top: -1px;
}}

QTabBar::tab {{
    background-color: {tokens.bg_card};
    color: {tokens.text_muted};
    border: {bw}px solid {tokens.border};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 18px;
    margin-right: 4px;
    font-weight: 500;
    outline: none;
}}

QTabBar::tab:selected {{
    background-color: {tokens.bg_window};
    color: {tokens.accent_text};
    border-bottom: 2px solid {tokens.border_focus};
    font-weight: 600;
}}

QTabBar::tab:hover:!selected {{
    background-color: {tokens.bg_hover};
    color: {tokens.text_primary};
}}

/* Buttons */
QPushButton {{
    background-color: {tokens.bg_hover};
    color: {tokens.text_primary};
    border: {bw}px solid {tokens.border};
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
    min-height: 20px;
    outline: none;
}}

QPushButton:hover {{
    border-color: {tokens.border_focus};
}}

QPushButton:focus {{
    border: 2px solid {tokens.border_focus};
}}

QPushButton:pressed {{
    background-color: {tokens.bg_card};
}}

QPushButton:disabled {{
    background-color: {tokens.bg_surface};
    color: {tokens.text_muted};
    border-color: {tokens.border};
}}

QPushButton#primaryButton {{
    background-color: {tokens.accent};
    border: {bw}px solid {tokens.accent};
    color: {tokens.accent_fg};
}}

QPushButton#primaryButton:hover {{
    background-color: {tokens.accent_hover};
    border-color: {tokens.border_focus};
}}

QPushButton#primaryButton:disabled {{
    background-color: {tokens.bg_surface};
    border-color: {tokens.border};
    color: {tokens.text_muted};
}}

QPushButton#secondaryButton {{
    background-color: {tokens.bg_card};
    border: {bw}px solid {tokens.border};
    color: {tokens.text_primary};
}}

QPushButton#secondaryButton:hover {{
    background-color: {tokens.bg_hover};
    border-color: {tokens.border_focus};
}}

QPushButton#dangerButton {{
    background-color: {tokens.danger};
    border: {bw}px solid {tokens.danger};
    color: {tokens.danger_fg};
}}

QPushButton#dangerButton:hover {{
    background-color: {tokens.danger_hover};
}}

/* Inputs & Form Controls */
QLineEdit, QSpinBox, QTimeEdit, QComboBox {{
    background-color: {tokens.bg_input};
    color: {tokens.text_primary};
    border: {bw}px solid {tokens.border};
    border-radius: 6px;
    padding: 6px 10px;
    selection-background-color: {tokens.accent};
    selection-color: {tokens.accent_fg};
}}

QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus, QComboBox:focus {{
    border: 2px solid {tokens.border_focus};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border-left: {bw}px solid {tokens.border};
}}

QComboBox::down-arrow {{
    image: url("{arrow_svg}");
    width: 12px;
    height: 12px;
}}

QComboBox QAbstractItemView {{
    background-color: {tokens.bg_card};
    color: {tokens.text_primary};
    border: {bw}px solid {tokens.border};
    selection-background-color: {tokens.accent};
    selection-color: {tokens.accent_fg};
    outline: none;
}}

/* Checkboxes & Radio Indicators */
QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {tokens.text_primary};
}}

QCheckBox::indicator,
QListWidget::indicator,
QListView::indicator,
QTableWidget::indicator {{
    width: 17px;
    height: 17px;
    border: {bw}px solid {tokens.toggle_off_border};
    border-radius: 4px;
    background-color: {tokens.bg_input};
}}

QCheckBox::indicator:hover,
QListWidget::indicator:hover,
QListView::indicator:hover,
QTableWidget::indicator:hover {{
    border-color: {tokens.border_focus};
}}

QCheckBox::indicator:checked,
QListWidget::indicator:checked,
QListView::indicator:checked,
QTableWidget::indicator:checked {{
    background-color: {tokens.accent};
    border-color: {tokens.accent};
    image: url("{check_svg}");
}}

QRadioButton::indicator {{
    width: 17px;
    height: 17px;
    border: {bw}px solid {tokens.toggle_off_border};
    border-radius: 9px;
    background-color: {tokens.bg_input};
}}

QRadioButton::indicator:hover {{
    border-color: {tokens.border_focus};
}}

QRadioButton::indicator:checked {{
    background-color: {tokens.accent};
    border-color: {tokens.accent};
    image: url("{radio_svg}");
}}

/* Horizontal Slider */
QSlider::groove:horizontal {{
    border: {bw}px solid {tokens.border};
    height: 6px;
    background: {tokens.bg_input};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {tokens.accent};
    border: {bw}px solid {tokens.accent};
    height: 6px;
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: {tokens.border_focus};
    border: 2px solid {tokens.text_primary};
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 9px;
}}

/* Scroll Bars */
QScrollBar:vertical {{
    border: none;
    background-color: {tokens.bg_window};
    width: 10px;
    border-radius: 5px;
}}

QScrollBar::handle:vertical {{
    background-color: {tokens.border};
    border-radius: 5px;
    min-height: 20px;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

/* Tables & Lists */
QTableWidget, QTreeWidget {{
    background-color: {tokens.bg_card};
    alternate-background-color: {tokens.bg_surface};
    border: {bw}px solid {tokens.border};
    border-radius: 8px;
    gridline-color: {tokens.border};
    color: {tokens.text_primary};
    outline: none;
}}

QHeaderView::section {{
    background-color: {tokens.bg_surface};
    color: {tokens.text_secondary};
    padding: 6px;
    border: none;
    border-bottom: {bw}px solid {tokens.border};
    font-weight: 600;
}}

/* Progress Bar */
QProgressBar {{
    border: {bw}px solid {tokens.border};
    border-radius: 6px;
    text-align: center;
    background-color: {tokens.bg_card};
    color: {tokens.text_primary};
    min-height: 14px;
}}

QProgressBar::chunk {{
    background-color: {tokens.accent};
    border-radius: 5px;
}}

/* Menus & Tooltips */
QMenu {{
    background-color: {tokens.bg_card};
    color: {tokens.text_primary};
    border: {bw}px solid {tokens.border};
    border-radius: 8px;
    padding: 6px;
}}

QMenu::item {{
    padding: 7px 22px 7px 12px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {tokens.accent};
    color: {tokens.accent_fg};
}}

QMenu::separator {{
    height: 1px;
    background-color: {tokens.border};
    margin: 4px 6px;
}}

QToolTip {{
    background-color: {tokens.bg_card};
    color: {tokens.text_primary};
    border: {bw}px solid {tokens.border_focus};
    border-radius: 6px;
    padding: 5px 8px;
}}
"""


def get_stylesheet(mode: ThemeMode | None = None) -> str:
    """Return QSS stylesheet for the specified or currently active theme."""
    tokens = get_tokens(mode) if mode is not None else _current_tokens
    return build_stylesheet(tokens)


def apply_theme(
    app: QApplication | QCoreApplication | None = None,
    mode: ThemeMode | None = None,
) -> ThemeTokens:
    """Apply token-driven theme stylesheet and palette live across the application."""
    global _current_tokens

    tokens = get_tokens(mode if mode is not None else _current_tokens.mode)
    _current_tokens = tokens

    if app is None:
        app = QApplication.instance()

    if isinstance(app, QApplication):
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(tokens.bg_window))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(tokens.text_primary))
        palette.setColor(QPalette.ColorRole.Base, QColor(tokens.bg_card))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(tokens.bg_surface))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(tokens.bg_card))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor(tokens.text_primary))
        palette.setColor(QPalette.ColorRole.Text, QColor(tokens.text_primary))
        palette.setColor(QPalette.ColorRole.Button, QColor(tokens.bg_card))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(tokens.text_primary))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(tokens.accent))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(tokens.accent_fg))
        app.setPalette(palette)
        app.setStyleSheet(build_stylesheet(tokens))

    get_theme_notifier().theme_changed.emit(tokens)
    return tokens
