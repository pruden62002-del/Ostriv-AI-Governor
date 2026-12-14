import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from tooltip_observations import extract_near_cursor, append_tooltip_observation, format_tooltip_observation

class TooltipObservationTests(unittest.TestCase):
    def test_maps_analysis_coordinates_and_filters_region(self):
        result = SimpleNamespace(txts=["No usable carts", "Far away", "Low confidence"],
            boxes=[[[95,45],[105,45],[105,55],[95,55]], [[500,400],[510,400],[510,410],[500,410]],
                   [[100,45],[110,45],[110,55],[100,55]]], scores=[0.96,0.99,0.1])
        tokens = extract_near_cursor(result, {"screen_x":200,"screen_y":100}, (1920,1080), (960,540),
                                     radius_x=100, radius_y=100)
        self.assertEqual([x["text"] for x in tokens], ["No usable carts"])
        self.assertEqual(tokens[0]["screen_x"], 200)
        self.assertEqual(tokens[0]["screen_y"], 100)

    def test_persists_unverified_observation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tooltip.jsonl"
            record = append_tooltip_observation(path, {"screen_x":10,"screen_y":20,"observed_at":"calibrated"},
                [{"text":"No usable carts","confidence":0.9,"offset_x":2,"offset_y":3}], "scan-time")
            self.assertIn("unverified_tooltip_area_ocr", path.read_text(encoding="utf-8"))
            self.assertIn("not confirmed tooltip text", format_tooltip_observation(record).lower())

    def test_missing_calibration_returns_no_tokens(self):
        self.assertEqual(extract_near_cursor(None, None, (1920,1080), (960,540)), [])

if __name__ == "__main__":
    unittest.main()
