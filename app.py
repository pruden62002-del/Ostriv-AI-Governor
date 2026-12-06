import sys
import time
from pathlib import Path

import mss
from PIL import Image, ImageQt
from pynput import keyboard
from PySide6.QtCore import Qt, QThread, Signal, QObject
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QTextEdit, QVBoxLayout, QWidget, QFileDialog, QMessageBox
)

APP_DIR = Path(__file__).resolve().parent
SCREENSHOT_DIR = APP_DIR / "screenshots"
SCREENSHOT_DIR.mkdir(exist_ok=True)

PREVIEW_FPS = 15
PREVIEW_MAX_SIZE = (960, 540)


class HotkeyBridge(QObject):
    freeze_requested = Signal()


class CaptureWorker(QThread):
    """Captures at 5 FPS away from the GUI thread.

    Full-resolution PIL frames are retained for saving/future analysis.
    Only a downscaled QImage is sent to the live preview.
    """
    frame_ready = Signal(object, object)  # full-resolution PIL image, preview QImage
    capture_error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._paused = False

    def set_paused(self, paused):
        self._paused = paused

    def run(self):
        interval = 1.0 / PREVIEW_FPS
        try:
            with mss.mss() as sct:
                monitor = sct.monitors[1]
                while not self.isInterruptionRequested():
                    started = time.perf_counter()
                    if not self._paused:
                        shot = sct.grab(monitor)
                        full_frame = Image.frombytes("RGB", shot.size, shot.rgb)

                        preview_frame = full_frame.copy()
                        preview_frame.thumbnail(PREVIEW_MAX_SIZE, Image.Resampling.BILINEAR)
                        preview_qimage = ImageQt.ImageQt(preview_frame).copy()
                        self.frame_ready.emit(full_frame, preview_qimage)

                    remaining = interval - (time.perf_counter() - started)
                    if remaining > 0:
                        self.msleep(max(1, int(remaining * 1000)))
        except Exception as exc:
            self.capture_error.emit(str(exc))


class GovernorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Ostriv AI Governor — Observation Prototype")
        self.resize(1100, 760)
        self.latest_frame = None
        self.latest_preview = None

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

        self.pause_button = QPushButton("Pause observation")
        self.pause_button.clicked.connect(self.toggle_observation)
        self.freeze_button = QPushButton("Freeze latest frame (F8)")
        self.freeze_button.clicked.connect(self.freeze_frame)
        self.save_button = QPushButton("Save full-resolution screenshot…")
        self.save_button.clicked.connect(self.save_frame)

        buttons = QHBoxLayout()
        buttons.addWidget(self.pause_button)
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

        self.capture_worker = CaptureWorker(self)
        self.capture_worker.frame_ready.connect(self.on_frame_ready)
        self.capture_worker.capture_error.connect(self.on_capture_error)
        self.capture_worker.start()

        self.listener = keyboard.Listener(on_press=self.on_key_press)
        self.listener.daemon = True
        self.listener.start()
        self.write_log(
            "Started. Preview refresh target: 5 FPS; preview is downscaled to at most "
            "960×540. Full-resolution frames remain available for screenshots."
        )
        self.write_log("Observation only: game recognition and autonomous control are not implemented.")

    def write_log(self, message):
        self.log.append(f"{time.strftime('%H:%M:%S')}  {message}")

    def on_frame_ready(self, full_frame, preview_qimage):
        self.latest_frame = full_frame
        self.latest_preview = preview_qimage
        self.refresh_preview()

    def on_capture_error(self, message):
        self.write_log(f"Capture error: {message}")
        self.status.setText("CAPTURE ERROR — see activity log")

    def refresh_preview(self):
        if self.latest_preview is None:
            return
        pixmap = QPixmap.fromImage(self.latest_preview)
        self.preview.setPixmap(pixmap.scaled(
            self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation
        ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh_preview()

    def on_key_press(self, key):
        try:
            if key == keyboard.Key.f8:
                self.bridge.freeze_requested.emit()
        except Exception:
            pass

    def freeze_frame(self):
        self.capture_worker.set_paused(True)
        self.pause_button.setText("Resume observation")
        self.status.setText("OBSERVATION PAUSED — last full-resolution frame retained")
        self.write_log("Observation paused. Press Resume observation to continue.")

    def toggle_observation(self):
        paused = self.capture_worker._paused
        self.capture_worker.set_paused(not paused)
        if paused:
            self.pause_button.setText("Pause observation")
            self.status.setText("OBSERVATION ONLY — no game controls are active")
            self.write_log("Observation resumed.")
        else:
            self.pause_button.setText("Resume observation")
            self.status.setText("OBSERVATION PAUSED — last full-resolution frame retained")
            self.write_log("Observation paused.")

    def save_frame(self):
        if self.latest_frame is None:
            QMessageBox.information(self, "No frame", "No screenshot has been captured yet.")
            return
        suggested = str(SCREENSHOT_DIR / f"ostriv_{time.strftime('%Y%m%d_%H%M%S')}.png")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save full-resolution screenshot", suggested, "PNG image (*.png)"
        )
        if path:
            self.latest_frame.save(path)
            self.write_log(f"Saved full-resolution screenshot: {path}")

    def closeEvent(self, event):
        try:
            self.capture_worker.requestInterruption()
            self.capture_worker.wait(2000)
        except Exception:
            pass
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
