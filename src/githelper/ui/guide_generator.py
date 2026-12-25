"""Generator for the 2x high-DPI offline visual GitHub token setup guide (`token_guide.png`)."""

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
    """Draw a crisp circular numbered callout badge."""
    r = 12.5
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


def _draw_scope_checkbox(
    painter: QPainter,
    x: float,
    y: float,
    label: str,
    desc: str,
    *,
    checked: bool = True,
) -> None:
    """Draw either a checked or intentionally unchecked GitHub token scope row."""
    painter.save()
    box = QRectF(x, y + 2, 16, 16)
    if checked:
        painter.setPen(QPen(QColor("#388bfd"), 1.5))
        painter.setBrush(QColor("#1f6feb"))
        painter.drawRoundedRect(box, 3, 3)

        check_pen = QPen(QColor("#ffffff"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(check_pen)
        painter.drawLine(int(x + 3), int(y + 10), int(x + 7), int(y + 14))
        painter.drawLine(int(x + 7), int(y + 14), int(x + 13), int(y + 6))
    else:
        painter.setPen(QPen(QColor("#484f58"), 1.5))
        painter.setBrush(QColor("#0d1117"))
        painter.drawRoundedRect(box, 3, 3)

    font_lbl = QFont("Consolas", 9)
    font_lbl.setBold(True)
    painter.setFont(font_lbl)
    painter.setPen(QColor("#f0f6fc") if checked else QColor("#8b949e"))
    painter.drawText(int(x + 24), int(y + 14), label)

    font_desc = QFont("Segoe UI", 8)
    painter.setFont(font_desc)
    painter.setPen(QColor("#8b949e") if checked else QColor("#6e7681"))
    painter.drawText(int(x + 136), int(y + 14), desc)
    painter.restore()


def render_token_guide_pixmap(
    width: int = 920,
    height: int = 450,
    scale_factor: float = 2.0,
) -> QPixmap:
    """Render an annotated 2x HD 4-step dark-mode guide matching GitHub's token creation UI."""
    _ = QApplication.instance() or QApplication([])
    px_w = max(width, round(width * scale_factor))
    px_h = max(height, round(height * scale_factor))
    pixmap = QPixmap(px_w, px_h)
    pixmap.fill(QColor("#0d1117"))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if scale_factor > 1.0:
        painter.scale(scale_factor, scale_factor)

    # Outer border card
    outer = QRectF(1, 1, width - 2, height - 2)
    painter.setPen(QPen(QColor("#30363d"), 2))
    painter.setBrush(QColor("#0d1117"))
    painter.drawRoundedRect(outer, 10, 10)

    # Browser top bar
    bar_path = QPainterPath()
    bar_path.addRoundedRect(QRectF(2, 2, width - 4, 38), 9, 9)
    painter.fillPath(bar_path, QColor("#161b22"))
    painter.fillRect(QRectF(2, 24, width - 4, 16), QColor("#161b22"))
    painter.setPen(QPen(QColor("#30363d"), 1))
    painter.drawLine(2, 40, width - 2, 40)

    for idx, col in enumerate(("#f85149", "#d29922", "#3fb950")):
        painter.setBrush(QColor(col))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRectF(16 + idx * 16, 15, 10, 10))

    # URL pill
    url_rect = QRectF(78, 8, width - 96, 24)
    painter.setPen(QPen(QColor("#30363d"), 1))
    painter.setBrush(QColor("#0d1117"))
    painter.drawRoundedRect(url_rect, 6, 6)
    painter.setFont(QFont("Consolas", 9))
    painter.setPen(QColor("#79c0ff"))
    painter.drawText(
        url_rect.adjusted(10, 0, -10, 0),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        "https://github.com/settings/tokens/new?description=GitHelper&scopes=repo,workflow,read:user",
    )

    # Left Column: GitHub New PAT Form Mockup
    title_font = QFont("Segoe UI", 11)
    title_font.setBold(True)
    painter.setFont(title_font)
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(24, 66, "New personal access token (classic)")

    lbl_font = QFont("Segoe UI", 9)
    lbl_font.setBold(True)
    painter.setFont(lbl_font)
    painter.setPen(QColor("#c9d1d9"))
    painter.drawText(24, 90, "Note")
    painter.drawText(254, 90, "Expiration")

    note_rect = QRectF(24, 96, 214, 28)
    painter.setPen(QPen(QColor("#1f6feb"), 1.2))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(note_rect, 6, 6)
    painter.setFont(QFont("Segoe UI", 9))
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(note_rect.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter, "GitHelper")

    exp_rect = QRectF(254, 96, 174, 28)
    painter.setPen(QPen(QColor("#30363d"), 1.2))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(exp_rect, 6, 6)
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(exp_rect.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter, "90 days")
    painter.setPen(QColor("#8b949e"))
    painter.drawText(exp_rect.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "▾")
    _draw_callout_badge(painter, 444, 110, "1")

    # Select scopes card (Step 2)
    scopes_card = QRectF(24, 140, 404, 224)
    painter.setPen(QPen(QColor("#1f6feb"), 1.5))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(scopes_card, 8, 8)

    painter.setFont(lbl_font)
    painter.setPen(QColor("#79c0ff"))
    painter.drawText(38, 162, "Select scopes (pre-checked automatically)")

    _draw_scope_checkbox(painter, 38, 178, "repo", "Full control of repositories", checked=True)
    _draw_scope_checkbox(painter, 38, 206, "workflow", "Update GitHub Action workflows", checked=True)
    _draw_scope_checkbox(painter, 38, 234, "read:user", "Read your GitHub @username", checked=True)

    painter.setPen(QPen(QColor("#30363d"), 1, Qt.PenStyle.DashLine))
    painter.drawLine(38, 266, 412, 266)

    _draw_scope_checkbox(painter, 38, 280, "write:packages", "Leave unchecked (not needed)", checked=False)
    _draw_scope_checkbox(painter, 38, 308, "delete:packages", "Leave unchecked (not needed)", checked=False)
    _draw_callout_badge(painter, 444, 220, "2")

    # Step 3: Generate token button
    gen_btn = QRectF(24, 384, 182, 38)
    painter.setPen(QPen(QColor("#3fb950"), 1.5))
    painter.setBrush(QColor("#238636"))
    painter.drawRoundedRect(gen_btn, 7, 7)
    btn_font = QFont("Segoe UI", 10)
    btn_font.setBold(True)
    painter.setFont(btn_font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(gen_btn, Qt.AlignmentFlag.AlignCenter, "Generate token")

    _draw_callout_badge(painter, 224, 403, "3")
    painter.setFont(QFont("Segoe UI", 9))
    painter.setPen(QColor("#c9d1d9"))
    painter.drawText(246, 407, "Scroll down & click green button")

    # Right Column: Clear Steps 1-4 Guide Cards
    card_title_font = QFont("Segoe UI", 10)
    card_title_font.setBold(True)
    card_body_font = QFont("Segoe UI", 9)

    steps = [
        ("1", "Review Note & Expiration", "Keep Note as GitHelper and set Expiration (e.g., 90 days).", 58, 72, "#30363d"),
        ("2", "Verify Checked Scopes", "Keep repo, workflow, read:user checked (leave delete/packages unchecked).", 140, 74, "#30363d"),
        ("3", "Click Generate token", "Scroll down on GitHub and click Generate token to create your PAT.", 224, 68, "#30363d"),
    ]
    for num, head, body, top_y, card_h, border_col in steps:
        rect = QRectF(474, top_y, 422, card_h)
        painter.setPen(QPen(QColor(border_col), 1))
        painter.setBrush(QColor("#161b22"))
        painter.drawRoundedRect(rect, 8, 8)
        _draw_callout_badge(painter, 498, top_y + 24, num)
        painter.setFont(card_title_font)
        painter.setPen(QColor("#f0f6fc"))
        painter.drawText(522, top_y + 29, head)
        painter.setFont(card_body_font)
        painter.setPen(QColor("#8b949e"))
        painter.drawText(
            QRectF(488, top_y + 40, 394, card_h - 44),
            Qt.TextFlag.TextWordWrap,
            body,
        )

    # Step 4 Card: Copy Token
    c4 = QRectF(474, 304, 422, 120)
    painter.setPen(QPen(QColor("#238636"), 1.6))
    painter.setBrush(QColor("#161b22"))
    painter.drawRoundedRect(c4, 8, 8)
    _draw_callout_badge(painter, 498, 328, "4")
    painter.setFont(card_title_font)
    painter.setPen(QColor("#f0f6fc"))
    painter.drawText(522, 333, "Copy your token & paste into GitHelper")

    tok_box = QRectF(490, 348, 390, 38)
    painter.setPen(QPen(QColor("#2ea043"), 1))
    painter.setBrush(QColor("#0d2818"))
    painter.drawRoundedRect(tok_box, 6, 6)
    painter.setFont(QFont("Consolas", 9))
    painter.setPen(QColor("#56d364"))
    painter.drawText(tok_box.adjusted(10, 0, -82, 0), Qt.AlignmentFlag.AlignVCenter, "ghp_ExampleTokenCopyHere...")

    copy_btn = QRectF(804, 353, 68, 28)
    painter.setPen(QPen(QColor("#388bfd"), 1))
    painter.setBrush(QColor("#1f6feb"))
    painter.drawRoundedRect(copy_btn, 5, 5)
    painter.setFont(lbl_font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(copy_btn, Qt.AlignmentFlag.AlignCenter, "Copy")

    painter.setFont(QFont("Segoe UI", 8))
    painter.setPen(QColor("#8b949e"))
    painter.drawText(
        490,
        408,
        "Supports repo-only Classic & Fine-Grained (Contents: Read & write).",
    )

    painter.end()
    if scale_factor > 1.0:
        pixmap.setDevicePixelRatio(scale_factor)
    return pixmap


def generate_token_guide(output_path: Path | None = None) -> Path:
    """Render and save 2x HD `src/githelper/assets/token_guide.png`."""
    target = output_path or (Path(__file__).resolve().parent.parent / "assets" / "token_guide.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    pixmap = render_token_guide_pixmap()
    pixmap.save(str(target), "PNG")
    return target


if __name__ == "__main__":
    saved = generate_token_guide()
    print(f"Generated 2x HD token guide: {saved}")
