"""Quick debug script to test tray icon visibility."""
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)

# Check if system tray is available
print(f"System tray available: {QSystemTrayIcon.isSystemTrayAvailable()}")

# Try loading the .ico file
ico_path = Path(__file__).resolve().parent.parent / "resources" / "icons" / "githelper.ico"
png_path = Path(__file__).resolve().parent.parent / "resources" / "icons" / "githelper.png"

print(f"ICO path: {ico_path}")
print(f"ICO exists: {ico_path.exists()}")
print(f"PNG path: {png_path}")
print(f"PNG exists: {png_path.exists()}")

# Try loading .ico
pix_ico = QPixmap(str(ico_path))
print(f"ICO pixmap null: {pix_ico.isNull()}, size: {pix_ico.width()}x{pix_ico.height()}")

# Try loading .png
pix_png = QPixmap(str(png_path))
print(f"PNG pixmap null: {pix_png.isNull()}, size: {pix_png.width()}x{pix_png.height()}")

# Create a simple bright tray icon to test visibility
tray = QSystemTrayIcon()
menu = QMenu()
quit_action = menu.addAction("Quit")
quit_action.triggered.connect(app.quit)
tray.setContextMenu(menu)

# Use whichever works
if not pix_png.isNull():
    print("Using PNG icon")
    tray.setIcon(QIcon(pix_png))
elif not pix_ico.isNull():
    print("Using ICO icon")
    tray.setIcon(QIcon(pix_ico))
else:
    print("Both null! Creating fallback bright pixmap")
    fallback = QPixmap(32, 32)
    fallback.fill(QColor(0, 200, 80))  # Bright green - unmissable
    tray.setIcon(QIcon(fallback))

tray.setToolTip("GitHelper Debug Test")
tray.show()
print(f"Tray icon visible: {tray.isVisible()}")
print("Tray icon shown. Check your system tray. Will auto-quit in 30 seconds.")

QTimer.singleShot(30000, app.quit)
sys.exit(app.exec())
