import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class OCRResult:
    def __init__(self, texts):
        self.txts = texts


class ResourceParserTests(unittest.TestCase):
    def test_zero_missing_and_infinity_remain_distinct(self):
        snapshot = app.parse_resource_snapshot(
            "Wood: Stored=0; Produced=12; Imported=—; Bought=0; "
            "Spent=4; Exported=0; Sold=—; Perished=∞"
        )
        self.assertEqual(len(snapshot), 1)
        values = snapshot[0]["values"]
        self.assertEqual(values["Stored"], 0)
        self.assertIsNone(values["Imported"])
        self.assertEqual(values["Perished"], "infinity")

    def test_resource_review_flags_only_supported_signals(self):
        snapshot = [
            {"resource": "Wood", "values": {"Stored": 0, "Spent": 8, "Perished": 3}},
            {"resource": "Stone", "values": {"Stored": None, "Spent": 5, "Perished": None}},
        ]
        report = app.analyze_resource_snapshot(snapshot)
        self.assertIn("Wood: 3 perished", report)
        self.assertIn("Wood: 0 stored; 8 spent", report)
        self.assertNotIn("Stone: 0 stored", report)


class ResourceTrendTests(unittest.TestCase):

    def test_resource_trends_compare_all_cumulative_counters_without_claiming_rates(self):
        with tempfile.TemporaryDirectory() as folder:
            trend_path = Path(folder) / "resource_trends.json"
            first = [{"resource": "Brick", "values": {
                "Stored": 6540, "Produced": 4000, "Imported": None, "Bought": None,
                "Spent": None, "Exported": None, "Sold": None, "Perished": None,
            }}]
            second = [{"resource": "Brick", "values": {
                "Stored": 5420, "Produced": 4000, "Imported": None, "Bought": None,
                "Spent": 100, "Exported": None, "Sold": None, "Perished": None,
            }}]
            with patch.object(app, "RESOURCE_TREND_FILE", trend_path):
                baseline = app.analyze_resource_trends(first)
                report = app.analyze_resource_trends(second)
            self.assertIn("baseline saved", baseline)
            self.assertIn("Brick: -1,120 stored", report)
            self.assertIn("Brick spent: +100", report)
            self.assertIn("not per-minute rates", report)


class EventRecognitionTests(unittest.TestCase):
    def test_known_events_and_messenger_settlement(self):
        events = app.recognize_game_events(OCRResult([
            "No usable carts for delivery",
            "Messenger from Balakliya is visiting now",
        ]))
        categories = {event["category"] for event in events}
        self.assertIn("DELIVERY CART SHORTAGE", categories)
        messenger = next(event for event in events if event["category"] == "MESSENGER ARRIVAL")
        self.assertEqual(messenger["settlement"], "Balakliya")
        self.assertTrue(messenger["trade_inspection_required"])

    def test_duplicate_ocr_lines_do_not_duplicate_event(self):
        events = app.recognize_game_events(OCRResult([
            "Storage is full", "Storage is full"
        ]))
        self.assertEqual(len(events), 1)


class SharedKnowledgeTests(unittest.TestCase):
    def test_versioned_shared_knowledge_loads_and_counts_verified_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "knowledge_base.json"
            path.write_text(json.dumps({
                "schema_version": 1, "game": "Ostriv",
                "concepts": [{"id": "concept-1"}],
                "ui_elements": [], "mechanics": [],
                "unresolved_questions": [],
            }), encoding="utf-8")
            with patch.object(app, "KNOWLEDGE_BASE_FILE", path):
                knowledge = app.load_shared_knowledge_base()
            summary = app.format_knowledge_summary(knowledge)
            self.assertIn("Verified entries: 1", summary)
            self.assertIn("Concepts: 1", summary)

    def test_invalid_game_bundle_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "knowledge_base.json"
            path.write_text(json.dumps({"schema_version": 1, "game": "Other"}), encoding="utf-8")
            with patch.object(app, "KNOWLEDGE_BASE_FILE", path):
                with self.assertRaises(ValueError):
                    app.load_shared_knowledge_base()


class LearningQueueTests(unittest.TestCase):
    def test_repeated_high_confidence_text_is_queued_without_claiming_meaning(self):
        class PositionedOCRResult:
            txts = ["Building is full", "42", "Low confidence label"]
            scores = [0.91, 0.99, 0.40]
            boxes = [
                [[10, 20], [110, 20], [110, 40], [10, 40]],
                [[5, 5], [25, 5], [25, 15], [5, 15]],
                [[30, 30], [90, 30], [90, 50], [30, 50]],
            ]

        with tempfile.TemporaryDirectory() as folder:
            queue_path = Path(folder) / "learning_queue.json"
            with patch.object(app, "LEARNING_QUEUE_FILE", queue_path):
                first = app.update_learning_queue(PositionedOCRResult())
                second = app.update_learning_queue(PositionedOCRResult())
            self.assertEqual(len(first), 1)
            self.assertEqual(len(second), 1)
            self.assertEqual(second[0]["status"], "unverified")
            self.assertEqual(second[0]["scans_seen"], 2)
            self.assertEqual(second[0]["x"], 60)
            self.assertEqual(second[0]["y"], 30)
            self.assertIn("not understood game concepts", app.format_learning_queue(second))
            self.assertEqual(json.loads(queue_path.read_text(encoding="utf-8"))[0]["scans_seen"], 2)


class EventHistoryTests(unittest.TestCase):
    def test_repeated_event_updates_existing_record(self):
        with tempfile.TemporaryDirectory() as folder:
            history_path = Path(folder) / "event_history.json"
            event = {"severity": "ATTENTION", "category": "STORAGE FULL", "text": "Storage is full"}
            with patch.object(app, "EVENT_HISTORY_FILE", history_path):
                first = app.update_event_history([event])
                second = app.update_event_history([event])
            self.assertEqual(len(first), 1)
            self.assertEqual(len(second), 1)
            self.assertEqual(second[0]["scans_seen"], 2)
            self.assertEqual(second[0]["first_seen"], first[0]["first_seen"])
            self.assertGreaterEqual(second[0]["last_seen"], first[0]["last_seen"])
            self.assertEqual(json.loads(history_path.read_text(encoding="utf-8"))[0]["scans_seen"], 2)


if __name__ == "__main__":
    unittest.main()
