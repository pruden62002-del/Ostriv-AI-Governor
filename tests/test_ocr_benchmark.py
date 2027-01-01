import json
import tempfile
import unittest
from pathlib import Path

from ocr_benchmark import compare_fields, load_manifest, summarize_cases


class OCRBenchmarkTests(unittest.TestCase):
    def test_field_comparison_normalizes_case_whitespace_and_numeric_format(self):
        result = compare_fields(
            {"game_date": "August 1741", "population": "322", "treasury": 18302.94},
            {"game_date": " august   1741 ", "population": 322, "treasury": 18302.94},
        )
        self.assertTrue(all(item["match"] for item in result.values()))

    def test_missing_fields_are_counted_as_misses(self):
        result = compare_fields({"population": 0, "treasury": 12.5}, {"population": None})
        self.assertFalse(result["population"]["match"])
        self.assertFalse(result["treasury"]["match"])

    def test_summary_reports_field_weighted_accuracy(self):
        summary = summarize_cases([
            {"id": "one", "fields": {"a": {"match": True}, "b": {"match": False}}},
            {"id": "two", "fields": {"a": {"match": True}}},
        ])
        self.assertEqual(summary["case_count"], 2)
        self.assertEqual(summary["field_count"], 3)
        self.assertEqual(summary["matched_fields"], 2)
        self.assertAlmostEqual(summary["accuracy"], 2 / 3)

    def test_manifest_requires_existing_image_and_supported_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "town.png").write_bytes(b"fixture")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "schema_version": 1,
                "cases": [{
                    "id": "town-1920x1080",
                    "image": "town.png",
                    "expected": {"game_date": "August 1741", "population": 322},
                }],
            }), encoding="utf-8")
            cases = load_manifest(manifest)
            self.assertEqual(cases[0]["id"], "town-1920x1080")
            self.assertEqual(cases[0]["expected"]["population"], 322)

    def test_manifest_rejects_paths_outside_its_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "schema_version": 1,
                "cases": [{"id": "escape", "image": "../town.png", "expected": {"population": 5}}],
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "stay inside"):
                load_manifest(manifest)


if __name__ == "__main__":
    unittest.main()


