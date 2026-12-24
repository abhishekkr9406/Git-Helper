"""Generator for the offline visual GitHub token setup guide (token_guide.png)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication


def _draw_callout_badge(painter: QPainter, cx: float, cy: float, number: str) -> None:
    """Draw a crisp circular step number callout."""
    r = 13.0
    painter.save()
    painter.setPen(QPen(QColor("#ffffff"), 2.0))
    painter.setBrush(QColor("#0284c7"))
    painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

    font = QFont("Segoe UI", 10)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(QRectF(cx - r, cy - r, r * 2, r * 2), Qt.AlignmentFlag.AlignCenter, number)
    painter.restore()


def _draw_checkbox(painter: QPainter, x: float, y: float, label: str, desc: str) -> None:
    """Draw a checked GitHub scope row."""
    painter.save()
    box = QRectF(x, y + 2, 16, 16)
    painter.setPen(QPen(QColor("#388bfd"), 1.5))
    painter.setBrush(QColor("#1f6feb"))
    painter.drawRoundedRect(box, 3, 3)

    # Crisp white checkmark
    check_pen = QPen(QColor("#ffffff"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(check_pen)
    painter.drawLine(int(x + 3), int(y + 10), int(x + 7), int(y + 14))
    painter.drawLine(int(x + 7), int(y + 14), int(x + 13), int(y + 6))

    font_lbl = QFont("Consolas", 10)
    font_lbl.setBold(True)
    painter.setFont(font_lbl)
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(int(x + 24), int(y + 15), label)

    font_desc = QFont("Segoe UI", 9)
    painter.setFont(font_desc)
    painter.setPen(QColor("#8b949e"))
    painter.drawText(int(x + 115), int(y + 15), desc)
    painter.restore()


def render_token_guide_pixmap(width: int = 860, height: int = 350) -> QPixmap:
    """Render an annotated 3-step visual guide matching GitHub's token creation screen."""
    _ = QApplication.instance() or QApplication([])
    pixmap = QPixmap(width, height)
    pixmap.fill(QColor("#0d1117"))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    # Outer border card
    outer = QRectF(1, 1, width - 2, height - 2)
    painter.setPen(QPen(QColor("#30363d"), 2))
    painter.setBrush(QColor("#0d1117"))
    painter.drawRoundedRect(outer, 10, 10)

    # Fake browser top bar
    bar_path = QPainterPath()
    bar_path.addRoundedRect(QRectF(2, 2, width - 4, 38), 9, 9)
    painter.fillPath(bar_path, QColor("#161b22"))
    painter.fillRect(QRectF(2, 24, width - 4, 16), QColor("#161b22"))
    painter.setPen(QPen(QColor("#30363d"), 1))
    painter.drawLine(2, 40, width - 2, 40)

    # Window dots
    for idx, col in enumerate(("#f85149", "#d29922", "#3fb950")):
        painter.setBrush(QColor(col))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRectF(16 + idx * 16, 15, 10, 10))

    # URL pill
    url_rect = QRectF(78, 8, width - 96, 24)
    painter.setPen(QPen(QColor("#30363d"), 1))
    painter.setBrush(QColor("#0d1117"))
    painter.drawRoundedRect(url_rect, 6, 6)
    url_font = QFont("Consolas", 9)
    painter.setFont(url_font)
    painter.setPen(QColor("#79c0ff"))
    painter.drawText(
        url_rect.adjusted(10, 0, -10, 0),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        "https://github.com/settings/tokens/new?description=GitHelper&scopes=repo,workflow,read:user",
    )

    # Left Column: GitHub form preview (Note + Pre-selected scopes)
    title_font = QFont("Segoe UI", 11)
    title_font.setBold(True)
    painter.setFont(title_font)
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(26, 66, "New personal access token (classic)")

    # Note input mockup
    lbl_font = QFont("Segoe UI", 9)
    lbl_font.setBold(True)
    painter.setFont(lbl_font)
    painter.setPen(QColor("#c9d1d9"))
    painter.drawText(26, 90, "Note")

    note_rect = QRectF(26, 96, 370, 28)
    painter.setPen(QPen(QColor("#30363d"), 1))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(note_rect, 6, 6)
    painter.setFont(QFont("Segoe UI", 9))
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(note_rect.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter, "GitHelper")

    # Select scopes card (Step 1)
    scopes_card = QRectF(26, 138, 370, 122)
    painter.setPen(QPen(QColor("#1f6feb"), 1.5))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(scopes_card, 8, 8)

    painter.setFont(lbl_font)
    painter.setPen(QColor("#79c0ff"))
    painter.drawText(40, 160, "Pre-selected Scopes (already checked for you)")

    _draw_checkbox(painter, 40, 174, "repo", "Full control of repositories")
    _draw_checkbox(painter, 40, 200, "workflow", "Update GitHub Actions workflows")
    _draw_checkbox(painter, 40, 226, "read:user", "Read your GitHub @username")

    _draw_callout_badge(painter, 412, 198, "1")

    # Bottom-left Step 2 button
    gen_btn = QRectF(26, 282, 176, 38)
    painter.setPen(QPen(QColor("#3fb950"), 1.5))
    painter.setBrush(QColor("#238636"))
    painter.drawRoundedRect(gen_btn, 7, 7)
    btn_font = QFont("Segoe UI", 10)
    btn_font.setBold(True)
    painter.setFont(btn_font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(gen_btn, Qt.AlignmentFlag.AlignCenter, "Generate token")

    _draw_callout_badge(painter, 222, 301, "2")
    painter.setFont(QFont("Segoe UI", 9))
    painter.setPen(QColor("#c9d1d9"))
    painter.drawText(244, 305, "Scroll down & click")

    # Right Column: Step 1 callout explanation + Step 3 copy token preview
    step_card_font = QFont("Segoe UI", 10)
    step_card_font.setBold(True)

    # Callout 1 box
    c1 = QRectF(445, 58, 390, 96)
    painter.setPen(QPen(QColor("#30363d"), 1))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(c1, 8, 8)
    _draw_callout_badge(painter, 470, 84, "1")
    painter.setFont(step_card_font)
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(494, 89, "Boxes are pre-selected automatically")
    painter.setFont(QFont("Segoe UI", 9))
    painter.setPen(QColor("#8b949e"))
    painter.drawText(
        QRectF(460, 104, 360, 44),
        Qt.TextFlag.TextWordWrap,
        "No need to hunt through checkboxes — or bring any simple repo-only / Fine-Grained token.",
    )

    # Callout 3 box (Generated token + copy)
    c3 = QRectF(445, 174, 390, 146)
    painter.setPen(QPen(QColor("#238636"), 1.5))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(c3, 8, 8)
    _draw_callout_badge(painter, 470, 200, "3")
    painter.setFont(step_card_font)
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(494, 205, "Copy your token & paste below")

    # Green token result pill with Copy icon button
    tok_box = QRectF(462, 224, 356, 42)
    painter.setPen(QPen(QColor("#2ea043"), 1))
    painter.setBrush(QColor("#0d2818"))
    painter.drawRoundedRect(tok_box, 6, 6)
    painter.setFont(QFont("Consolas", 10))
    painter.setPen(QColor("#56d364"))
    painter.drawText(tok_box.adjusted(12, 0, -90, 0), Qt.AlignmentFlag.AlignVCenter, "ghp_ExampleTokenCopyHere...")

    copy_btn = QRectF(738, 231, 70, 28)
    painter.setPen(QPen(QColor("#388bfd"), 1))
    painter.setBrush(QColor("#1f6feb"))
    painter.drawRoundedRect(copy_btn, 5, 5)
    painter.setFont(lbl_font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(copy_btn, Qt.AlignmentFlag.AlignCenter, "Copy")

    painter.setFont(QFont("Segoe UI", 9))
    painter.setPen(QColor("#8b949e"))
    painter.drawText(464, 294, "Click Copy, then switch back to GitHelper and click Paste.")

    painter.end()
    return pixmap


def generate_token_guide(output_path: Path | None = None) -> Path:
    """Render and save `src/githelper/assets/token_guide.png`."""
    target = output_path or (Path(__file__).resolve().parent.parent / "assets" / "token_guide.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    pixmap = render_token_guide_pixmap()
    pixmap.save(str(target), "PNG")
    return target


if __name__ == "__main__":
    saved = generate_token_guide()
    print(f"Generated token guide: {saved}")
