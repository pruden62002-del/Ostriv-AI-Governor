import json
import tempfile
import unittest
from pathlib import Path

from town_state import _freshness, format_town_state, parse_hud_fields, update_town_state


class TownStateTests(unittest.TestCase):
    def test_hud_parser_preserves_unknown_values(self):
        parsed = parse_hud_fields(
            "IN-GAME DATE: October 1740     POPULATION: 1,322     TREASURY: 13,967.02"
        )
        self.assertEqual(parsed["game_date"], "October 1740")
        self.assertEqual(parsed["population"], 1322)
        self.assertEqual(parsed["treasury"], 13967.02)
        missing = parse_hud_fields("IN-GAME DATE: — POPULATION: — TREASURY: —")
        self.assertIsNone(missing["population"])
        self.assertIsNone(missing["treasury"])

    def test_state_merges_hud_and_preserves_missing_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "town_state.json"
            first = update_town_state(
                path,
                "IN-GAME DATE: October 1740 POPULATION: 322 TREASURY: 13967.02",
                observed_at="2026-12-14T12:00:00-08:00",
            )
            second = update_town_state(
                path,
                "IN-GAME DATE: — POPULATION: — TREASURY: —",
                observed_at="2026-12-14T12:01:00-08:00",
            )
            self.assertEqual(second["fields"]["population"]["value"], 322)
            self.assertEqual(second["fields"]["population"]["observed_at"], "2026-12-14T12:00:00-08:00")
            self.assertEqual(second["last_scan_at"], "2026-12-14T12:01:00-08:00")

    def test_partial_resource_rows_do_not_replace_last_valid_resource_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "town_state.json"
            complete = [{"resource": "Brick", "values": {
                "Stored": 500, "Produced": 100, "Imported": None, "Bought": None,
                "Spent": 20, "Exported": None, "Sold": None, "Perished": None,
            }}]
            partial = [{"resource": "Brick", "values": {"Stored": 12, "Spent": 4}}]
            first = update_town_state(path, resource_snapshot=complete, observed_at="t1")
            second = update_town_state(path, resource_snapshot=partial, observed_at="t2")
            self.assertEqual(second["resources"], first["resources"])
            self.assertEqual(second["resources"]["items"][0]["values"]["Stored"], 500)

    def test_population_and_treasury_changes_are_recorded_between_scans(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "town_state.json"
            update_town_state(
                path,
                "IN-GAME DATE: October 1740 POPULATION: 322 TREASURY: 13967.02",
                observed_at="t1",
            )
            state = update_town_state(
                path,
                "IN-GAME DATE: October 1740 POPULATION: 326 TREASURY: 14100.50",
                observed_at="t2",
            )
            changes = state["changes"]
            self.assertEqual(len(changes), 2)
            population = next(item for item in changes if item["field"] == "population")
            treasury = next(item for item in changes if item["field"] == "treasury")
            self.assertEqual(population["delta"], 4)
            self.assertAlmostEqual(treasury["delta"], 133.48)
            report = format_town_state(state)
            self.assertIn("population: 322 -> 326 (+4)", report)
            self.assertIn("Changes are scan-to-scan observations, not rates", report)

    def test_repeated_identical_scans_do_not_create_false_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "town_state.json"
            hud = "IN-GAME DATE: October 1740 POPULATION: 322 TREASURY: 13967.02"
            update_town_state(path, hud, observed_at="t1")
            state = update_town_state(path, hud, observed_at="t2")
            self.assertEqual(state["changes"], [])

    def test_freshness_labels_are_age_aware_and_non_destructive(self):
        from datetime import datetime
        now = datetime.fromisoformat("2026-12-14T14:00:00-08:00")
        self.assertEqual(_freshness("2026-12-14T13:59:00-08:00", now), "FRESH, 1m ago")
        self.assertEqual(_freshness("2026-12-14T13:45:00-08:00", now), "AGING, 15m ago")
        self.assertEqual(_freshness("2026-12-14T12:00:00-08:00", now), "STALE, 2h 0m ago")
        self.assertEqual(_freshness(None, now), "NEVER OBSERVED")

    def test_formatter_shows_field_and_resource_freshness(self):
        from datetime import datetime
        state = {
            "fields": {"population": {"value": 322, "observed_at": "2026-12-14T13:59:00-08:00"}},
            "resources": {"resource_count": 4, "observed_at": "2026-12-14T13:45:00-08:00"},
            "events": {"items": [], "observed_at": None},
            "trade": {"summary": "Not detected", "observed_at": None},
            "last_scan_at": "2026-12-14T13:59:00-08:00",
            "changes": [],
        }
        report = format_town_state(state, now=datetime.fromisoformat("2026-12-14T14:00:00-08:00"))
        self.assertIn("Population: 322 [FRESH, 1m ago]", report)
        self.assertIn("Resource rows: 4 [AGING, 15m ago]", report)
        self.assertIn("Current detected events: 0 [NEVER OBSERVED]", report)

    def test_operations_snapshot_separates_workforce_and_construction_signals(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "town_state.json"
            events = [
                {"category": "WORKER SHORTAGE", "severity": "ATTENTION", "text": "Not enough workers"},
                {"category": "ILLNESS", "severity": "URGENT", "text": "Worker has the flu"},
                {"category": "CONSTRUCTION", "severity": "INFO", "text": "Building completed"},
                {"category": "MESSENGER ARRIVAL", "severity": "INFO", "text": "Messenger from X is visiting now"},
            ]
            state = update_town_state(path, events=events, observed_at="t1")
            self.assertEqual(len(state["operations"]["workforce_signals"]), 2)
            self.assertEqual(len(state["operations"]["construction_signals"]), 1)
            self.assertEqual(state["operations"]["construction_signals"][0]["text"], "Building completed")
            self.assertIn("not proof of no issue", state["operations"]["coverage"])

    def test_empty_operational_scan_is_not_claimed_as_healthy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "town_state.json"
            state = update_town_state(path, events=[], observed_at="t1")
            self.assertEqual(state["operations"]["workforce_signals"], [])
            self.assertEqual(state["operations"]["construction_signals"], [])
            report = format_town_state(state)
            self.assertIn("Workforce signals: 0", report)
            self.assertIn("not proof of no issue", report)

    def test_empty_values_are_not_reported_as_zero(self):
        state = {"fields": {}, "resources": {}, "events": {}, "trade": {}}
        report = format_town_state(state)
        self.assertIn("Population: Unknown", report)
        self.assertIn("Treasury: Unknown", report)
        self.assertIn("Missing fields are unknown, not zero", report)


if __name__ == "__main__":
    unittest.main()
