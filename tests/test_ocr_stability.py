import json
import tempfile
import unittest
from pathlib import Path

from ocr_stability import OCRStabilityTracker


class OCRStabilityTests(unittest.TestCase):
    def test_marks_text_repeated_across_three_scans(self):
        tracker = OCRStabilityTracker(window_size=5, stable_min_scans=3)
        tracker.observe(["October", "322"], [0.9, 0.8])
        tracker.observe([" October ", "322"], [0.8, 0.9])
        report = tracker.observe(["OCTOBER", "322"], [0.95, 0.9])
        self.assertIn("REPEATED (3/3): october", report)
        self.assertIn("mean OCR confidence", report)

    def test_single_scan_text_is_marked_new(self):
        tracker = OCRStabilityTracker()
        report = tracker.observe(["Messenger from town is visiting now"], [0.99])
        self.assertIn("NEW THIS WINDOW", report)

    def test_old_text_expires_from_window(self):
        tracker = OCRStabilityTracker(window_size=3, stable_min_scans=3)
        tracker.observe(["same"])
        tracker.observe(["same"])
        tracker.observe(["same"])
        report = tracker.observe(["different"])
        self.assertNotIn("REPEATED", report)
        self.assertIn("NEW THIS WINDOW: different", report)

    def test_empty_and_invalid_scores_are_safe(self):
        tracker = OCRStabilityTracker()
        report = tracker.observe(["", "  ", "label"], ["bad"])
        self.assertIn("NEW THIS WINDOW: label", report)
        self.assertIn("consistency signal only", report)

    def test_duplicate_text_in_one_scan_counts_once(self):
        tracker = OCRStabilityTracker(window_size=3, stable_min_scans=2)
        tracker.observe(["label", "LABEL"])
        report = tracker.observe(["label"])
        self.assertIn("REPEATED (2/2): label", report)

    def test_recent_history_survives_tracker_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ocr_stability_history.json"
            first = OCRStabilityTracker(history_path=path)
            first.observe(["October"], [0.9])
            first.observe(["October"], [0.8])
            restarted = OCRStabilityTracker(history_path=path)
            report = restarted.observe(["October"], [0.95])
            self.assertIn("REPEATED (3/3): october", report)

    def test_history_is_bounded_to_window_size(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            tracker = OCRStabilityTracker(window_size=3, history_path=path)
            for index in range(5):
                tracker.observe([f"label {index}"])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["scans"]), 3)

    def test_corrupt_history_does_not_prevent_tracking(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            path.write_text("{broken", encoding="utf-8")
            tracker = OCRStabilityTracker(history_path=path)
            report = tracker.observe(["fresh"])
            self.assertIn("NEW THIS WINDOW: fresh", report)


if __name__ == "__main__":
    unittest.main()
