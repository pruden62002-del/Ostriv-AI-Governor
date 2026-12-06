import sys
import time
from pathlib import Path

import mss
from PIL import Image, ImageQt
from pynput import keyboard
from PySide6.QtCore import Qt, QTimer, Signal, QObject
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMainWindow,
                               QPushButton, QTextEdit, QVBoxLayout, QWidget,
                               QFileDialog, QMessageBox)

APP_DIR = Path(__file__).resolve().parent
SCREENSHOT_DIR = APP_DIR / "screenshots"
SCREENSHOT_DIR.mkdir(exist_ok=True)


class HotkeyBridge(QObject):
    freeze_requested = Signal()


class GovernorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Ostriv AI Governor — Observation Prototype")
        self.resize(1100, 760)
        self.latest_frame = None
        self.bridge = HotkeyBridge()
        self.bridge.freeze_requested.connect(self.freeze_frame)

        self.preview = QLabel("Waiting for screen capture…")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(640, 360)
        self.preview.setStyleSheet("background:#20242a;color:#eee;border:1px solid #555")

        self.status = QLabel("OBSERVATION ONLY — no game controls are active")
        self.status.setStyleSheet("font-weight:bold;color:#b36b00")
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(150)

        self.freeze_button = QPushButton("Freeze latest frame (F8)")
        self.freeze_button.clicked.connect(self.freeze_frame)
        self.save_button = QPushButton("Save screenshot…")
        self.save_button.clicked.connect(self.save_frame)

        buttons = QHBoxLayout()
        buttons.addWidget(self.freeze_button)
        buttons.addWidget(self.save_button)
        layout = QVBoxLayout()
        layout.addWidget(self.status)
        layout.addWidget(self.preview, 1)
        layout.addLayout(buttons)
        layout.addWidget(QLabel("Activity log"))
        layout.addWidget(self.log)
        root = QWidget()
        root.setLayout(layout)
        self.setCentralWidget(root)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.capture_frame)
        self.timer.start(700)
        self.listener = keyboard.Listener(on_press=self.on_key_press)
        self.listener.daemon = True
        self.listener.start()
        self.write_log("Started. Screen capture only; autonomous control is not implemented.")

    def write_log(self, message):
        self.log.append(f"{time.strftime('%H:%M:%S')}  {message}")

    def capture_frame(self):
        try:
            with mss.mss() as sct:
                monitor = sct.monitors[1]
                shot = sct.grab(monitor)
                self.latest_frame = Image.frombytes("RGB", shot.size, shot.rgb)
            qimage = ImageQt.ImageQt(self.latest_frame)
            pixmap = QPixmap.fromImage(qimage)
            self.preview.setPixmap(pixmap.scaled(
                self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        except Exception as exc:
            self.write_log(f"Capture error: {exc}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.latest_frame is not None:
            qimage = ImageQt.ImageQt(self.latest_frame)
            self.preview.setPixmap(QPixmap.fromImage(qimage).scaled(
                self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def on_key_press(self, key):
        try:
            if key == keyboard.Key.f8:
                self.bridge.freeze_requested.emit()
        except Exception:
            pass

    def freeze_frame(self):
        self.timer.stop()
        self.write_log("Frame frozen. Resume capture by restarting the app.")
        self.status.setText("FRAME FROZEN — observation only")

    def save_frame(self):
        if self.latest_frame is None:
            QMessageBox.information(self, "No frame", "No screenshot has been captured yet.")
            return
        suggested = str(SCREENSHOT_DIR / f"ostriv_{time.strftime('%Y%m%d_%H%M%S')}.png")
        path, _ = QFileDialog.getSaveFileName(self, "Save screenshot", suggested, "PNG image (*.png)")
        if path:
            self.latest_frame.save(path)
            self.write_log(f"Saved screenshot: {path}")

    def closeEvent(self, event):
        self.timer.stop()
        try:
            self.listener.stop()
        except Exception:
            pass
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = GovernorWindow()
    window.show()
    sys.exit(app.exec())
