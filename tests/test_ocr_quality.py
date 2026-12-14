import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ocr_quality import append_quality_record, build_quality_record, format_quality_history


class OCRQualityTests(unittest.TestCase):
    def test_builds_confidence_and_parser_coverage_record(self):
        result = SimpleNamespace(txts=["October", "322", "noise"], scores=[0.99, 0.8, 0.2])
        record = build_quality_record(result, "IN-GAME DATE: October 1740\nPOPULATION: 322\nTREASURY: 13967.02", "RESOURCE TABLE: detected\nWheat: Stored=10", observed_at="2026-12-14T12:00:00-08:00")
        self.assertEqual(record["recognized_items"], 3)
        self.assertEqual(record["low_confidence_items"], 1)
        self.assertAlmostEqual(record["average_confidence"], 0.6633, places=3)
        self.assertTrue(record["hud_readable"])
        self.assertTrue(record["resources_readable"])

    def test_missing_ocr_result_is_zero_not_exception(self):
        record = build_quality_record(None, "IN-GAME DATE: —", "RESOURCE TABLE: not detected")
        self.assertEqual(record["recognized_items"], 0)
        self.assertIsNone(record["average_confidence"])
        self.assertFalse(record["hud_readable"])
        self.assertFalse(record["resources_readable"])

    def test_history_is_bounded_and_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "quality.json"
            history = []
            for index in range(105):
                history = append_quality_record(path, {"observed_at": str(index), "recognized_items": index})
            self.assertEqual(len(history), 100)
            self.assertEqual(history[0]["recognized_items"], 5)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), history)


    def test_formatter_reports_rolling_parser_coverage(self):
        history = [
            {"observed_at":"1","recognized_items":5,"average_confidence":0.8,"median_confidence":0.8,"low_confidence_items":0,"hud_readable":True,"resources_readable":False},
            {"observed_at":"2","recognized_items":7,"average_confidence":0.6,"median_confidence":0.6,"low_confidence_items":1,"hud_readable":True,"resources_readable":True},
        ]
        report = format_quality_history(history)
        self.assertIn("HUD readable 2/2", report)
        self.assertIn("resource table readable 1/2", report)
        self.assertIn("Mean per-scan OCR confidence", report)
        self.assertIn("70%", report)

    def test_formatter_handles_missing_coverage_fields(self):
        report = format_quality_history([{"observed_at":"now"}])
        self.assertIn("HUD readable 0/1", report)
        self.assertIn("resource table readable 0/1", report)

    def test_formatter_discloses_confidence_limit(self):
        report = format_quality_history([{"observed_at":"now","recognized_items":4,"average_confidence":0.9,"median_confidence":0.9,"low_confidence_items":0,"hud_readable":True,"resources_readable":False}])
        self.assertIn("not proof", report.lower())
        self.assertIn("HUD readable", report)


if __name__ == "__main__":
    unittest.main()
