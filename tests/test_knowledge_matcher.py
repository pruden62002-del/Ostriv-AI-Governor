import unittest
import json
import tempfile
from pathlib import Path
from knowledge_matcher import match_observed_tokens, format_knowledge_matches, append_knowledge_match_audit

class KnowledgeMatcherTests(unittest.TestCase):
    def setUp(self):
        self.kb = {"game":"Ostriv","ui_elements":[
            {"id":"ui-1","element":"Go to blocked button","meaning":"Shows blocked entrance.",
             "source_title":"Patch 53","source_url":"https://example.test","version_scope":"Patch 53+",
             "evidence_type":"official_patch_notes","confidence":"high"}],
            "concepts":[],"mechanics":[]}

    def test_direct_label_overlap_returns_cited_candidate(self):
        result = match_observed_tokens([{"text":"Go to blocked button","confidence":0.9}], self.kb)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["knowledge_id"], "ui-1")
        self.assertEqual(result[0]["match_type"], "direct_label_overlap_candidate")
        self.assertIn("Patch 53", format_knowledge_matches(result))

    def test_nearby_unrelated_text_does_not_match(self):
        self.assertEqual(match_observed_tokens([{"text":"No usable carts for delivery"}], self.kb), [])

    def test_audit_persists_unverified_candidate_provenance(self):
        matches = match_observed_tokens([{"text":"Go to blocked button","confidence":0.9}], self.kb)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "audit.jsonl"
            self.assertEqual(append_knowledge_match_audit(path, matches, "2026-12-14T12:00:00-08:00"), 1)
            record = json.loads(path.read_text(encoding="utf-8").strip())
            self.assertEqual(record["status"], "unverified_candidate")
            self.assertEqual(record["knowledge_id"], "ui-1")
            self.assertEqual(record["source_title"], "Patch 53")
            self.assertEqual(record["version_scope"], "Patch 53+")
            self.assertEqual(append_knowledge_match_audit(path, [], "2026-12-14T12:01:00-08:00"), 0)

    def test_deduplicates_repeated_ocr_tokens(self):
        result = match_observed_tokens([{"text":"Go to blocked button"},{"text":"Go to blocked button"}], self.kb)
        self.assertEqual(len(result), 1)

if __name__ == "__main__":
    unittest.main()
