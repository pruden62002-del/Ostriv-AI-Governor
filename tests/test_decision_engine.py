import unittest

from decision_engine import build_town_review, format_town_review


class TownReviewTests(unittest.TestCase):
    def test_urgent_events_rank_before_attention_and_info(self):
        review = build_town_review([
            {"severity": "INFO", "category": "MESSENGER ARRIVAL", "text": "Messenger arrived", "settlement": "Balakliya"},
            {"severity": "ATTENTION", "category": "STORAGE FULL", "text": "Storage is full"},
            {"severity": "URGENT", "category": "ILLNESS", "text": "A resident is ill"},
        ], [])
        self.assertEqual(review["findings"][0]["priority"], "URGENT")
        self.assertEqual(review["findings"][0]["title"], "ILLNESS")

    def test_unknown_stock_is_not_treated_as_zero(self):
        review = build_town_review([], [
            {"resource": "Wood", "values": {"Stored": None, "Spent": 20, "Perished": None}}
        ])
        self.assertEqual(review["finding_count"], 0)

    def test_explicit_zero_with_spending_is_flagged(self):
        review = build_town_review([], [
            {"resource": "Wood", "values": {"Stored": 0, "Spent": 20, "Perished": 0}}
        ])
        self.assertEqual(review["finding_count"], 1)
        self.assertIn("Possible stockout: Wood", review["findings"][0]["title"])

    def test_spoilage_is_separate_and_cumulative(self):
        review = build_town_review([], [
            {"resource": "Beetroot", "values": {"Stored": 50, "Spent": 0, "Perished": 127}}
        ])
        finding = review["findings"][0]
        self.assertIn("Recorded spoilage", finding["title"])
        self.assertIn("cumulative", finding["next_check"])

    def test_review_never_offers_automatic_game_actions(self):
        review = build_town_review([
            {"severity": "ATTENTION", "category": "DELIVERY CART SHORTAGE", "text": "No usable carts for delivery"}
        ], [])
        self.assertTrue(all(item["mode"] == "inspect_only" for item in review["findings"]))
        rendered = format_town_review(review)
        self.assertIn("No game controls are active", rendered)
        self.assertIn("inspection only", rendered)

    def test_category_totals_are_not_summed(self):
        review = build_town_review([], [
            {"resource": "Total food", "values": {"Stored": 100, "Spent": 0, "Perished": 0}},
            {"resource": "Bread", "values": {"Stored": 60, "Spent": 0, "Perished": 0}},
            {"resource": "Meat", "values": {"Stored": 40, "Spent": 0, "Perished": 0}},
        ])
        self.assertEqual(review["finding_count"], 0)
        self.assertEqual(len(review["findings"]), 0)


if __name__ == "__main__":
    unittest.main()
