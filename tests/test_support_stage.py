"""Statement support through the real pilot and report, with the human boundary intact."""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from processing.records import ProcessingError, ProcessingStore
from research.evidence_demo import ALL_STAGES, EvidenceProviders, analyzed_pilot, run_demo
from research.independent_pilot import Pilot
from research.pilot_demo import FakeProviders, TOPIC, synthetic_approval
from research.ranking import review_candidate
from research.synthesis_quarantine import signature


class Base(unittest.TestCase):
    OPTIONS = {"support": True}

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        self.fake = EvidenceProviders()
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)
        self.pilot = analyzed_pilot(self.store, self.root, self.fake, options=self.OPTIONS)
        self.fake.evidence_requests.clear()

    def approval(self, stage, pilot=None):
        return synthetic_approval(pilot or self.pilot, stage, self.root)

    def checked(self):
        return self.pilot.check_statements(*self.approval("support_check"))

    def run_record(self):
        return json.loads(Path(self.pilot.report()["json"]).read_text(encoding="utf-8"))

    def artifact_count(self, kind):
        with closing(sqlite3.connect(self.store.path)) as db:
            return db.execute("SELECT count(*) FROM artifacts WHERE kind=?", (kind,)).fetchone()[0]


class StageTests(Base):
    def test_covers_every_cited_statement_with_its_exact_text(self):
        report = self.checked()
        synthesis = self.pilot._synthesis_packet()["model_result"]["synthesis"]
        expected = [o[f]["text"] for o in synthesis["opportunities"] for f in ("relationship", "established", "unanswered")]
        expected += [c["text"] for o in synthesis["opportunities"] for c in o["potential_counterevidence"]]
        expected += [r["explanation"]["text"] for r in synthesis["semantic_relationships"]]
        self.assertEqual(sorted(r["statement_text"] for r in report["results"]), sorted(expected))

    def test_request_contains_no_synthesis_reasoning(self):
        self.checked()
        for payload in self.fake.evidence_requests:
            self.assertEqual(set(payload), {"statements"})
            text = json.dumps(payload)
            self.assertNotIn("verification_searches", text)
            self.assertNotIn("uncertainty", text)
            self.assertNotIn("evidence-", text)

    def test_cited_pages_and_paper_identity_reach_the_verifier(self):
        self.checked()
        row = self.fake.evidence_requests[0]["statements"][0]["evidence"][0]
        self.assertEqual(set(row), {"evidence_ref", "paper_ref", "paper_title", "paper_year", "physical_pdf_page", "claim_role", "quotation", "local_context"})
        self.assertIsInstance(row["physical_pdf_page"], int)

    def test_the_validated_synthesis_is_not_changed(self):
        before = signature(self.pilot._synthesis_packet())
        artifacts = self.artifact_count("execution_result")
        self.checked()
        self.assertEqual(signature(self.pilot._synthesis_packet()), before)
        self.assertEqual(self.artifact_count("execution_result"), artifacts)

    def test_missing_approval_sends_nothing(self):
        with self.assertRaises(ProcessingError):
            self.pilot.check_statements(self.root / "none.json", self.root / "none2.json")
        self.assertEqual(self.fake.evidence_requests, [])

    def test_approval_for_another_stage_cannot_be_used(self):
        approval, ledger = self.approval("support_check")
        value = json.loads(approval.read_text()); value["stage"] = "synthesis"; approval.write_text(json.dumps(value))
        with self.assertRaises(ProcessingError):
            self.pilot.check_statements(approval, ledger)
        self.assertEqual(self.fake.evidence_requests, [])

    def test_exact_wire_is_enforced(self):
        approval = self.approval("support_check")
        preview = self.pilot.preview("support_check")
        with patch("research.evidence_stages.sup.support_request", side_effect=lambda batch: ("v", "changed instruction", {"statements": []}, {})):
            with self.assertRaises(ProcessingError):
                self.pilot.check_statements(*approval)
        self.assertEqual(self.fake.evidence_requests, [])
        self.assertTrue(preview["inputs"]["request_sha256"])

    def test_paid_mode_blocks_the_stage(self):
        approval = self.approval("support_check")
        with patch.dict(os.environ, {"ENABLE_PAID_API": "true"}), self.assertRaises(ProcessingError):
            self.pilot.check_statements(*approval)

    def test_verifier_outage_leaves_every_statement_uncertain(self):
        self.fake.fail_support = True
        report = self.checked()
        self.assertEqual(self.pilot.record()["stages"]["support_check"]["status"], "partial")
        self.assertEqual({r["support_classification"] for r in report["results"]}, {"UNCERTAIN"})
        self.assertEqual({r["verification_status"] for r in report["results"]}, {"verifier_unavailable"})

    def test_completed_stage_makes_no_second_request(self):
        approval = self.approval("support_check")
        self.pilot.check_statements(*approval)
        count = len(self.fake.evidence_requests)
        self.pilot.check_statements(*approval)
        self.assertEqual(len(self.fake.evidence_requests), count)

    def test_advance_requires_its_own_approval(self):
        summary = self.pilot.advance()
        self.assertEqual(summary["continuation"], {"stage": "support_check", "status": "requires_approval", "preview": summary["continuation"]["preview"]})
        self.assertEqual(self.fake.evidence_requests, [])


class ReportTests(Base):
    def test_five_checks_are_recorded_separately(self):
        self.checked()
        run = self.run_record()
        self.assertTrue(run["review_statuses"])
        for status in run["review_statuses"].values():
            self.assertEqual(status["structural_validation"], "passed")
            self.assertEqual(status["citation_validation"], "passed_local_checks_only")
            self.assertEqual(status["statement_support_verification"], "checked_by_model_provisional")
            self.assertEqual(status["novelty_verification"], "uncertain")
            self.assertEqual(status["human_academic_approval"], "pending")

    def test_unsupported_statement_is_blocked_and_kept_visible(self):
        report = self.checked()
        self.assertTrue(any(r["review_disposition"] == "blocked_from_academic_acceptance" for r in report["results"]))
        run = self.run_record()
        self.assertTrue(all(not r["priority_eligible"] for r in run["rankings"]))
        self.assertEqual(run["statement_support"]["counts"], report["counts"])
        self.assertTrue(any("proposed cross-study comparison" in r["statement_text"] for r in run["statement_support"]["results"]))

    def test_html_distinguishes_checks_and_labels_the_model_check(self):
        self.checked()
        html = Path(self.pilot.report()["html"]).read_text(encoding="utf-8")
        self.assertIn("Statement support overview", html)
        self.assertIn("is not scholarly verification", html)
        self.assertIn("How to read these results", html)

    def test_workbook_preserves_support_results(self):
        self.checked()
        with ZipFile(self.pilot.report()["excel"]) as archive:
            self.assertIn("Statement support", archive.read("xl/workbook.xml").decode())

    def test_support_does_not_change_candidate_identity_or_review_fingerprint(self):
        pass_through = self.run_record()["synthesis"]["candidates"][0]
        self.assertNotIn("statement_support", pass_through)

    def test_model_support_never_becomes_researcher_approval(self):
        self.fake.support_answer = lambda entry: "SUPPORTED"
        self.checked()
        run = self.run_record()
        self.assertTrue(all(r["human_review_status"] == "pending" for r in run["rankings"]))
        self.assertTrue(all(r["human_academic_approval"] == "pending" for r in run["statement_support"]["results"]))
        self.assertFalse(self.pilot.summary()["researcher_approved"])
        self.assertEqual(run["metrics"]["researcher_reviewed_papers"], 0)

    def test_only_an_explicit_researcher_decision_changes_approval_and_can_override_a_block(self):
        self.checked()
        run = self.run_record()
        candidate = run["synthesis"]["candidates"][0]
        review_candidate(self.store, candidate, "approved", "SYNTHETIC researcher accepted after reading the sources.")
        from research.ranking import rank_candidates
        from verification.support import summarize_by_owner
        rankings = rank_candidates(run["synthesis"]["candidates"], run["verification"], self.store, summarize_by_owner(run["statement_support"]))
        row = next(r for r in rankings if r["candidate_id"] == candidate["candidate_id"])
        self.assertEqual(row["human_review_status"], "approved")
        self.assertTrue(row["statement_support"]["blocked"])
        self.assertTrue(row["priority_eligible"])

    def test_rejected_candidate_stays_ineligible_whatever_the_verifier_says(self):
        self.fake.support_answer = lambda entry: "SUPPORTED"
        self.checked()
        run = self.run_record()
        candidate = run["synthesis"]["candidates"][0]
        review_candidate(self.store, candidate, "rejected", "SYNTHETIC reason.")
        from research.ranking import rank_candidates
        from verification.support import summarize_by_owner
        row = next(r for r in rank_candidates(run["synthesis"]["candidates"], run["verification"], self.store, summarize_by_owner(run["statement_support"])) if r["candidate_id"] == candidate["candidate_id"])
        self.assertFalse(row["priority_eligible"])


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)

    def test_pilot_without_evidence_options_has_an_unchanged_report_shape(self):
        pilot = analyzed_pilot(self.store, self.root, FakeProviders(), options={"relevance": False})
        pilot_record = pilot.record()
        pilot_record.pop("evidence_options"); pilot._save(pilot_record)
        run = json.loads(Path(pilot.report()["json"]).read_text(encoding="utf-8"))
        for key in ("statement_support", "review_statuses"):
            self.assertNotIn(key, run)
        self.assertEqual(run["method_versions"].get("statement_support"), None)
        self.assertEqual(pilot.summary()["literature_verification"], "not_performed")


class EndToEndTests(unittest.TestCase):
    def test_offline_demo_walks_the_whole_path_with_no_network(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with patch("socket.socket.connect", side_effect=AssertionError("ZERO network")), patch("socket.getaddrinfo", side_effect=AssertionError("ZERO network")), \
                    patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}):
                summary = run_demo(Path(folder))
            self.assertEqual(summary["external_requests"], 0)
            self.assertIn("SYNTHETIC SOFTWARE DEMONSTRATION", summary["notice"])
            self.assertEqual({v["status"] for v in summary["literature_challenges"].values()}, {"likely_addressed_fulltext_required"})
            self.assertEqual({v["oldest_study_found"] for v in summary["literature_challenges"].values()}, {2014})
            self.assertEqual(summary["human_academic_approval"], "pending")
            self.assertTrue(Path(summary["report_files"]["html"]).is_file())
            self.assertIn("SYNTHETIC", Path(summary["report_files"]["html"]).read_text(encoding="utf-8"))


class WorkflowContinuationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)

    def test_advance_walks_every_approved_stage_through_to_the_report(self):
        fake = EvidenceProviders()
        pilot = analyzed_pilot(self.store, self.root, fake, options=dict(ALL_STAGES))
        approvals, visited = {}, []
        for _ in range(8):
            summary = pilot.advance(approvals, execute=True)
            state = summary["continuation"]
            if state["status"] != "requires_approval":
                break
            visited.append(state["stage"])
            approvals[state["stage"]] = synthetic_approval(pilot, state["stage"], self.root)
        self.assertEqual(state["status"], "completed_provisional_review_pending")
        self.assertEqual(visited, ["support_check", "verification_queries", "verification_search", "verification_assessment"])
        self.assertFalse(summary["researcher_approved"])
        self.assertEqual(summary["literature_verification"], "bounded_challenge_recorded_provisional")

    def test_partial_review_syntheses_work_with_the_new_stages(self):
        fake = EvidenceProviders()
        fake.invalid_synthesis = True
        pilot = analyzed_pilot(self.store, self.root, fake, options=dict(ALL_STAGES))
        report = pilot.check_statements(*synthetic_approval(pilot, "support_check", self.root))
        self.assertTrue(report["results"])
        run = json.loads(Path(pilot.report()["json"]).read_text(encoding="utf-8"))
        self.assertTrue(all(v["structural_validation"] == "portion_passed_local_checks_in_partial_review" for v in run["review_statuses"].values()))
