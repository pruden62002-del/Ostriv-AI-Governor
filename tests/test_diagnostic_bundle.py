import tempfile
import unittest
import zipfile
from pathlib import Path

from app import create_diagnostic_bundle


class DiagnosticBundleTests(unittest.TestCase):
    def test_includes_queue_and_cursor_calibration_without_screenshots(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source"
            source.mkdir()
            (source / "construction_queue.json").write_text('{"status":"observed"}', encoding="utf-8")
            (source / "cursor_calibration.json").write_text('{"x":100,"y":200}', encoding="utf-8")
            (source / "screenshots").mkdir()
            (source / "screenshots" / "private.png").write_bytes(b"not a real image")
            destination = Path(folder) / "diagnostics.zip"

            included = create_diagnostic_bundle(source, destination)

            self.assertIn("construction_queue.json", included)
            self.assertIn("cursor_calibration.json", included)
            with zipfile.ZipFile(destination) as archive:
                names = set(archive.namelist())
            self.assertIn("diagnostics/construction_queue.json", names)
            self.assertIn("diagnostics/cursor_calibration.json", names)
            self.assertNotIn("diagnostics/screenshots/private.png", names)
            self.assertIn("diagnostics/manifest.json", names)


if __name__ == "__main__":
    unittest.main()
