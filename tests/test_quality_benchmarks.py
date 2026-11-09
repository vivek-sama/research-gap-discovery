"""Offline benchmark integrity: labels are honest, cases are well-formed, results are reproducible."""
import json
from pathlib import Path
import unittest

from research.quality_benchmark import BENCHMARKS, baseline_score, load, paper_of, run_novelty, run_relevance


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


class NoveltyBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load("novelty_v1.json")
        cls.result = run_novelty()
        cls.by_id = {c["id"]: c for c in cls.result["cases"]}

    def test_labels_and_fixtures_are_honestly_described(self):
        self.assertFalse(self.data["label_provenance"]["independent_human_ground_truth"])
        self.assertIn("does not show that the system can discover them", self.data["fixture_notice"])
        for case in self.data["cases"]:
            if case["origin"] == "real_derived":
                self.assertTrue(case["source_note"], case["id"])
                for study in case["studies"]:
                    self.assertTrue(study["text"].startswith("Fixture paraphrase"), study["title"])
            else:
                self.assertTrue(case["question"].startswith("SYNTHETIC"), case["id"])

    def test_required_scenarios_exist(self):
        scenarios = {c["scenario"] for c in self.data["cases"]}
        for needed in ("substantially_addressed_by_existing_literature", "partially_addressed", "older_paper_challenges_the_gap", "only_abstract_evidence_available",
                       "superficially_similar_different_outcome", "conflicting_studies_require_human_review", "available_literature_insufficient"):
            self.assertIn(needed, scenarios)

    def test_every_scripted_quote_exists_in_its_text(self):
        for case in self.data["cases"]:
            for study in case["studies"]:
                if study["text"]:
                    self.assertIn(study["scripted"]["quote"], study["text"], study["title"])

    def test_outcomes_match_expected(self):
        for case in self.result["cases"]:
            self.assertTrue(case["matched"], case)
            self.assertFalse(case["forbidden_status"], case)

    def test_older_studies_survive(self):
        self.assertEqual(self.by_id["older-portfolio-objective"]["older_studies_kept"], [2017])
        self.assertEqual(self.by_id["abstract-only-portfolio"]["older_studies_kept"], [2018])

    def test_baseline_misses_are_measured_not_assumed(self):
        self.assertEqual(self.by_id["abstract-only-portfolio"]["baseline_a745f88_status"], "uncertain")
        self.assertEqual(self.by_id["older-portfolio-objective"]["baseline_a745f88_status"], "uncertain")

    def test_no_false_favorable_outcomes(self):
        self.assertEqual(self.result["summary"]["false_favorable_outcomes"], 0)

    def test_unconfirmed_identity_never_substantiates(self):
        self.assertNotEqual(self.by_id["unconfirmed-identity-full-text"]["status"], "substantially_addressed")


class SupportBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from research.quality_benchmark import run_support
        cls.data = load("support_v1.json")
        cls.result = run_support()
        cls.by_id = {c["id"]: c for c in cls.result["cases"]}

    def test_labels_are_declared_as_ai_assigned(self):
        self.assertFalse(self.data["label_provenance"]["independent_human_ground_truth"])

    def test_every_required_scenario_is_present(self):
        self.assertEqual(len([c for c in self.data["cases"] if c["id"][:2].isdigit() and int(c["id"][:2]) <= 16]), 16)

    def test_covers_multiple_fields(self):
        self.assertGreaterEqual(len({c["field"] for c in self.data["cases"]}), 5)

    def test_verifier_error_on_contradiction_does_not_pass(self):
        self.assertNotEqual(self.by_id["16-verifier-wrongly-supports-contradiction"]["scripted_result"], "SUPPORTED")

    def test_false_alarms_are_measured_rather_than_hidden(self):
        self.assertTrue(self.by_id["19-control-strong-paraphrase"]["deterministic_high_flags"])
        self.assertEqual(self.by_id["19-control-strong-paraphrase"]["scripted_result"], "UNCERTAIN")

    def test_backstop_result_is_reported_even_though_it_is_imperfect(self):
        self.assertIn("problem_cases_marked_supported_by_an_always_support_verifier", self.result["summary"])
