import tempfile
import unittest
from pathlib import Path

from cursor_calibration import (
    format_cursor_calibration, load_cursor_calibration, save_cursor_calibration,
)


class CursorCalibrationTests(unittest.TestCase):
    def test_saves_and_reloads_user_position_without_action(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cursor_calibration.json"
            saved = save_cursor_calibration(path, 1240, 760, "t1")
            loaded = load_cursor_calibration(path)
            self.assertEqual(loaded, saved)
            self.assertEqual(loaded["screen_x"], 1240)
            self.assertEqual(loaded["screen_y"], 760)
            self.assertIn("no_mouse_movement_or_click", loaded["behavior"])
            self.assertIn("no cursor movement", format_cursor_calibration(loaded).lower())

    def test_rejects_negative_and_non_numeric_coordinates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cursor_calibration.json"
            with self.assertRaises(ValueError):
                save_cursor_calibration(path, -1, 10)
            with self.assertRaises(ValueError):
                save_cursor_calibration(path, "left", 10)

    def test_missing_calibration_is_not_assumed(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(load_cursor_calibration(Path(folder) / "missing.json"))
            self.assertIn("not set", format_cursor_calibration(None))


if __name__ == "__main__":
    unittest.main()
