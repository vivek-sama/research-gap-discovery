"""Offline benchmark integrity: labels are honest, cases are well-formed, results are reproducible."""
import json
from pathlib import Path
import unittest

from research.quality_benchmark import BENCHMARKS, baseline_score, load, paper_of, run_relevance


class RelevanceBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load("relevance_v1.json")
        cls.result = run_relevance()

    def papers(self):
        return [(b, p) for b in self.data["topics"] for p in b["papers"]]

    def test_labels_are_declared_as_ai_assigned_not_human_ground_truth(self):
        provenance = self.data["label_provenance"]
        self.assertFalse(provenance["independent_human_ground_truth"])
        self.assertIn("Claude", provenance["assigned_by"])

    def test_every_title_is_marked_synthetic_and_every_label_has_a_rationale(self):
        for _, row in self.papers():
            self.assertTrue(row["title"].startswith("SYNTHETIC "), row["id"])
            self.assertTrue(row["rationale"].strip(), row["id"])
            self.assertIn(row["label"], self.data["labels"])

    def test_covers_required_domains_and_case_kinds(self):
        self.assertEqual(len(self.data["topics"]), 4)
        for block in self.data["topics"]:
            kinds = {p["kind"] for p in block["papers"]}
            self.assertTrue({"synonym", "deceptive"} <= kinds, block["topic"])
            self.assertTrue(kinds & {"ambiguous", "insufficient_metadata"}, block["topic"])

    def test_benchmark_includes_deliberate_scripted_errors(self):
        self.assertGreaterEqual(sum(bool(p.get("scripted_error")) for _, p in self.papers()), 3)

    def test_reported_failures_are_present_and_real_in_the_baseline(self):
        topic = "Quantitative trading algorithms"
        block = next(b for b in self.data["topics"] if b["topic"] == topic)
        rows = {p["id"]: p for p in block["papers"]}
        self.assertEqual(baseline_score(paper_of(rows["qt-07"]), topic), 1.0)
        self.assertEqual(baseline_score(paper_of(rows["qt-02"]), topic), 0.0)
        self.assertEqual(baseline_score(paper_of(rows["qt-03"]), topic), 0.0)
        health = next(b for b in self.data["topics"] if b["topic"] == "AI in healthcare diagnosis")
        crop = next(p for p in health["papers"] if p["id"] == "hc-05")
        self.assertGreaterEqual(baseline_score(paper_of(crop), health["topic"]), 0.6)

    def test_trading_research_outranks_card_games_in_the_pipeline(self):
        qt = next(t for t in self.result["topics"] if t["topic"] == "Quantitative trading algorithms")
        self.assertEqual(qt["pipeline"]["deceptive_papers_selected"], ["qt-09"])
        self.assertEqual(qt["pipeline"]["top_k"]["3"]["precision"], 1.0)

    def test_results_are_not_claimed_perfect_because_errors_were_scripted(self):
        self.assertLess(self.result["pipeline_overall"]["recall"], 1.0)
        self.assertLess(self.result["pipeline_overall"]["precision"], 1.0)

    def test_inconsistent_scripted_rating_is_caught_by_guard(self):
        pv = next(t for t in self.result["topics"] if t["topic"] == "Perovskite solar cell stability")
        self.assertIn("pv-08", pv["guard_interventions"])
        self.assertEqual(pv["pipeline"]["deceptive_papers_selected"], [])

    def test_result_carries_its_caution(self):
        self.assertIn("does not measure the accuracy", self.result["caution"])
