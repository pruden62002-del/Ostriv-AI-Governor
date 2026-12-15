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
    def test_incomplete_ocr_snapshot_does_not_replace_saved_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            trend_path = Path(folder) / "resource_trends.json"
            saved = {"game_date": "October 1740", "resources": {
                "Brick": {"Stored": 500, "Produced": 100, "Imported": None, "Bought": None,
                          "Spent": 20, "Exported": None, "Sold": None, "Perished": None}
            }}
            trend_path.write_text(json.dumps(saved), encoding="utf-8")
            partial = [{"resource": "Brick", "values": {"Stored": 10, "Spent": 4}}]
            with patch.object(app, "RESOURCE_TREND_FILE", trend_path):
                report = app.analyze_resource_trends(partial, "IN-GAME DATE: October 1740")
            self.assertIn("incomplete OCR snapshot", report)
            self.assertIn("baseline preserved", report)
            self.assertEqual(json.loads(trend_path.read_text(encoding="utf-8")), saved)


    def test_partial_resource_list_does_not_replace_full_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            trend_path = Path(folder) / "resource_trends.json"
            columns = {"Stored": 500, "Produced": 100, "Imported": None, "Bought": None,
                       "Spent": 20, "Exported": None, "Sold": None, "Perished": None}
            saved = {"game_date": "October 1740", "resources": {
                "Brick": dict(columns), "Timber": dict(columns), "Stone": dict(columns)
            }}
            trend_path.write_text(json.dumps(saved), encoding="utf-8")
            partial = [{"resource": "Brick", "values": dict(columns)}]
            with patch.object(app, "RESOURCE_TREND_FILE", trend_path):
                report = app.analyze_resource_trends(partial, "IN-GAME DATE: October 1740")
            self.assertIn("partial resource list detected", report)
            self.assertIn("previous baseline preserved", report)
            self.assertEqual(json.loads(trend_path.read_text(encoding="utf-8")), saved)

    def test_resource_trends_compare_all_cumulative_counters_without_claiming_rates(self):
        with tempfile.TemporaryDirectory() as folder:
            trend_path = Path(folder) / "resource_trends.json"
            first = [{"resource": "Brick", "values": {
                "Stored": 6540, "Produced": 4000, "Imported": None, "Bought": None,
                "Spent": 0, "Exported": None, "Sold": None, "Perished": None,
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


class DiagnosticBundleTests(unittest.TestCase):
    def test_bundle_includes_diagnostics_but_excludes_screenshots(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "data"
            root.mkdir()
            (root / "town_state.json").write_text('{"population": 322}', encoding="utf-8")
            (root / "observations.jsonl").write_text('{"ocr": "October"}', encoding="utf-8")
            (root / "screenshots").mkdir()
            (root / "screenshots" / "private.png").write_bytes(b"not included")
            archive_path = Path(folder) / "diagnostics.zip"
            included = app.create_diagnostic_bundle(root, archive_path)
            import zipfile
            with zipfile.ZipFile(archive_path) as archive:
                names = set(archive.namelist())
                self.assertIn("diagnostics/town_state.json", names)
                self.assertIn("diagnostics/observations.jsonl", names)
                self.assertIn("diagnostics/manifest.json", names)
                self.assertFalse(any("private.png" in name for name in names))
            self.assertEqual(set(included), {"town_state.json", "observations.jsonl"})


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

    def test_food_variety_warning_is_not_mislabeled_as_hunger(self):
        events = app.recognize_game_events(OCRResult([
            "Not enough food variety"
        ]))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["severity"], "ATTENTION")
        self.assertEqual(events[0]["category"], "FOOD VARIETY")
        self.assertNotEqual(events[0]["category"], "HUNGER")

    def test_household_out_of_fuel_is_recognized_as_attention_event(self):
        events = app.recognize_game_events(OCRResult([
            "Family is out of fuel"
        ]))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["severity"], "ATTENTION")
        self.assertEqual(events[0]["category"], "FUEL SHORTAGE")
        self.assertEqual(events[0]["text"], "Family is out of fuel")
        brief = app.build_decision_brief(events, [], "")
        self.assertIn("affected household's fuel supply", brief)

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



    def test_shipped_knowledge_entries_have_unique_ids_and_sources(self):
        path = Path(__file__).resolve().parents[1] / "knowledge_base.json"
        bundle = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(bundle["game"], "Ostriv")
        entries = bundle.get("concepts", []) + bundle.get("ui_elements", []) + bundle.get("mechanics", [])
        ids = [entry.get("id") for entry in entries]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(entry.get("source_title") and entry.get("evidence_type") and entry.get("version_scope") for entry in entries))
        self.assertTrue(all(entry.get("source_url") or entry.get("evidence_type") == "player_confirmed_in_game_observation" for entry in entries))

class LearningNotebookTests(unittest.TestCase):
    def test_answer_saved_as_unverified_local_note(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "answers.jsonl"
            with patch.object(app, "LEARNING_ANSWERS_FILE", target):
                record = app.save_learning_answer("What does this icon mean?", "It indicates a paused project.")
            self.assertEqual(record["status"], "player_note_unverified")
            saved = json.loads(target.read_text(encoding="utf-8").strip())
            self.assertEqual(saved["answer"], "It indicates a paused project.")
            self.assertEqual(saved["question"], "What does this icon mean?")

    def test_empty_learning_answer_is_rejected(self):
        with self.assertRaises(ValueError):
            app.save_learning_answer("", "Some explanation")

    def test_review_queue_filters_hud_noise_and_one_off_text(self):
        queue = [
            {"text": "Alpha 5", "status": "unverified", "scans_seen": 40, "confidence": 1.0},
            {"text": "Town hall", "status": "unverified", "scans_seen": 15, "confidence": 1.0},
            {"text": "No usable carts for delivery", "status": "unverified", "scans_seen": 4, "confidence": 0.98},
            {"text": "One-off label", "status": "unverified", "scans_seen": 1, "confidence": 0.99},
        ]
        report = app.format_learning_queue(queue)
        self.assertIn("No usable carts for delivery", report)
        self.assertNotIn("Alpha 5", report)
        self.assertNotIn("Town hall", report)
        self.assertNotIn("One-off label", report)

    def test_counter_decrease_is_reported_as_possible_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "resource_trends.json"
            baseline = [{"resource": "Orchard produce", "values": {
                "Stored": 0, "Produced": None, "Imported": None, "Bought": None,
                "Spent": 0, "Exported": 1, "Sold": None, "Perished": None,
            }}]
            changed = [{"resource": "Orchard produce", "values": {
                "Stored": 0, "Produced": None, "Imported": None, "Bought": None,
                "Spent": 0, "Exported": 0, "Sold": None, "Perished": None,
            }}]
            with patch.object(app, "RESOURCE_TREND_FILE", target):
                app.analyze_resource_trends(baseline)
                report = app.analyze_resource_trends(changed)
            self.assertIn("COUNTER DECREASES / POSSIBLE RESETS", report)
            self.assertIn("Orchard produce exported: 1 -> 0", report)

if __name__ == "__main__":
    unittest.main()
