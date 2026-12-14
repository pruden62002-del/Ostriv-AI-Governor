import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from construction_queue import (
    format_construction_queue, normalize_queue_observation, update_construction_queue,
)


class ConstructionQueueTests(unittest.TestCase):
    def test_normalizes_active_paused_and_unclassified_rows(self):
        state = normalize_queue_observation([
            {"text": "House 12", "state": "active", "confidence": 0.96},
            {"text": "Barn", "state": "paused", "confidence": 1.2},
            {"text": "Unknown row", "state": "mystery"},
        ], "2026-12-14T12:00:00-08:00")
        self.assertEqual(state["counts"]["active"], 1)
        self.assertEqual(state["counts"]["paused"], 1)
        self.assertEqual(state["counts"]["unclassified"], 1)
        self.assertFalse(state["complete"])
        self.assertEqual(state["rows"][1]["confidence"], 1.0)

    def test_incomplete_scan_does_not_replace_complete_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "construction_queue.json"
            first = update_construction_queue(path, [
                {"text": "House 12", "state": "active"},
                {"text": "Barn", "state": "paused"},
            ], "t1")
            second = update_construction_queue(path, [
                {"text": "House 12", "state": "active"},
                {"text": "Unclear text", "state": "unclassified"},
            ], "t2")
            self.assertEqual(second["observed_at"], "t1")
            self.assertEqual(second["counts"], first["counts"])
            self.assertEqual(second["last_incomplete_scan_at"], "t2")

    def test_empty_scan_is_not_reported_as_empty_queue(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "construction_queue.json"
            state = update_construction_queue(path, [], "t1")
            self.assertEqual(state["status"], "unclassified")
            report = format_construction_queue(state)
            self.assertIn("CONSTRUCTION QUEUE", report)
            self.assertIn("does not infer queue rows", report)

    def test_unobserved_queue_is_explicit(self):
        state = update_construction_queue(Path("/path/that/does/not/exist/queue.json"), None)
        self.assertIn("NOT YET OBSERVED", format_construction_queue(state))


if __name__ == "__main__":
    unittest.main()
