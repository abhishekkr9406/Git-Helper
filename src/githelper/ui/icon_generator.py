"""Icon generator for GitHelper.

Generates high-resolution application icons (.ico and .png) programmatically
using PySide6 QPainter — bold "H" on a rounded blue background.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication


def render_githelper_icon(size: int = 256) -> QPixmap:
    """Render a bold 'H' brand icon at the given size."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    # Rounded background
    margin = size * 0.04
    radius = size * 0.22
    bg_path = QPainterPath()
    bg_path.addRoundedRect(
        QRectF(margin, margin, size - 2 * margin, size - 2 * margin),
        radius,
        radius,
    )

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor(14, 165, 233))   # Sky 500
    grad.setColorAt(1.0, QColor(2, 132, 199))     # Sky 600
    painter.fillPath(bg_path, QBrush(grad))

    # Subtle border
    border_pen = QPen(QColor(56, 189, 248, 100), 2.0 * (size / 256))
    painter.strokePath(bg_path, border_pen)

    # Bold white "H"
    font = QFont("Segoe UI", int(size * 0.55))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QPen(QColor(255, 255, 255)))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "H")

    painter.end()
    return pixmap


def get_githelper_icon(size: int = 32) -> QIcon:
    """Return a QIcon for GitHelper at the given size."""
    return QIcon(render_githelper_icon(size))


def generate_icon_files(output_dir: Path) -> tuple[Path, Path]:
    """Generate githelper.png and githelper.ico in target directory."""
    _ = QApplication.instance() or QApplication([])

    output_dir.mkdir(parents=True, exist_ok=True)
    png_path = output_dir / "githelper.png"
    ico_path = output_dir / "githelper.ico"

    # 256x256 PNG
    pixmap_256 = render_githelper_icon(256)
    pixmap_256.save(str(png_path), "PNG")

    # Multi-resolution ICO (Windows standard: 16, 32, 48, 64, 128, 256)
    icon = QIcon()
    for s in [16, 32, 48, 64, 128, 256]:
        p = render_githelper_icon(s)
        icon.addPixmap(p)

    # Save ICO
    pixmap_256.save(str(ico_path), "ICO")

    return png_path, ico_path


if __name__ == "__main__":
    icons_dir = Path(__file__).resolve().parent.parent.parent.parent / "resources" / "icons"
    p, i = generate_icon_files(icons_dir)
    print(f"Generated icons:\n  {p}\n  {i}")
