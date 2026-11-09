"""Literature challenge through the real pilot: approvals, wire scope, report and history."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from processing.records import ProcessingError, ProcessingStore, paper_from_dict, paper_id
from research.evidence_demo import ALL_STAGES, OLDER_TITLE, EvidenceProviders, _connection, analyzed_pilot, older_pdf
from research.independent_pilot import Pilot
from research.pilot_demo import FakeProviders, TOPIC, synthetic_approval


class Base(unittest.TestCase):
    OPTIONS = {**ALL_STAGES, "support": False}

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        self.fake = EvidenceProviders()
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)
        self.pilot = analyzed_pilot(self.store, self.root, self.fake, options=self.OPTIONS)
        self.fake.evidence_requests.clear()

    def approval(self, stage):
        return synthetic_approval(self.pilot, stage, self.root)

    def planned(self):
        return self.pilot.plan_challenges(*self.approval("verification_queries"))

    def searched(self):
        self.planned()
        return self.pilot.search_challenges(*self.approval("verification_search"))

    def assessed(self):
        self.searched()
        return self.pilot.assess_challenges(*self.approval("verification_assessment"))

    def receipts(self, stage):
        with closing(sqlite3.connect(self.store.path)) as db:
            rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM artifacts WHERE kind='pilot_request'")]
        return [r for r in rows if r["stage"] == stage]


class StageTests(Base):
    def test_query_requests_contain_only_the_question(self):
        self.planned()
        self.assertTrue(self.fake.evidence_requests)
        for payload in self.fake.evidence_requests:
            self.assertEqual(set(payload), {"research_question", "maximum_queries"})

    def test_plans_record_their_independence(self):
        plans = self.planned()
        for plan in plans.values():
            self.assertEqual(plan["independence"]["synthesis_suggested_queries_used"], 0)
            self.assertGreaterEqual(len(plan["facets_covered"]), 3)

    def test_searches_have_no_year_floor_and_keep_older_studies(self):
        searches = self.searched()
        self.assertTrue(self.fake.challenge_searches)
        self.assertTrue(all("from_publication_date" not in url for url in self.fake.challenge_searches))
        years = [p["year"] for s in searches.values() for p in s["papers"]]
        self.assertIn(2014, years)

    def test_explicit_date_constraint_reaches_the_request(self):
        self.pilot.configure_evidence(date_constraint={"from": 2019})
        self.planned()
        self.assertEqual(self.pilot.preview("verification_search")["inputs"]["date_constraint"], {"from": 2019, "to": None})

    def test_abstract_challenge_is_provisional_and_recorded(self):
        results = self.assessed()
        statuses = {r["status"] for r in results.values()}
        self.assertEqual(statuses, {"likely_addressed_fulltext_required"})
        for result in results.values():
            older = next(a for a in result["assessments"] if a["paper_title"] == OLDER_TITLE)
            self.assertEqual(older["evidence_tier"], "abstract_level")
            self.assertTrue(older["provisional"])
            self.assertTrue(result["human_confirmation_required"])

    def test_every_stage_has_durable_receipts(self):
        self.assessed()
        for stage in ("verification_queries", "verification_search", "verification_assessment"):
            self.assertTrue(self.receipts(stage), stage)

    def test_stages_refuse_missing_approvals(self):
        with self.assertRaises(ProcessingError):
            self.pilot.plan_challenges(self.root / "none.json", self.root / "none2.json")
        self.assertEqual(self.fake.evidence_requests, [])

    def test_search_cannot_exceed_its_approved_queries(self):
        self.planned()
        approval = self.approval("verification_search")
        record = self.pilot.record()
        plan = next(iter(record["stages"]["verification_queries"]["output"].values()))
        plan["queries"][0]["query"] = "changed after approval"
        self.pilot._save(record)
        with self.assertRaises(ProcessingError):
            self.pilot.search_challenges(*approval)
        self.assertEqual(self.fake.challenge_searches, [])

    def test_model_failure_records_no_judgment_and_stops(self):
        self.searched()
        self.fake.fail_assessment = True
        before = len(self.receipts("verification_assessment"))
        results = self.pilot.assess_challenges(*self.approval("verification_assessment"))
        self.assertEqual(self.pilot.record()["stages"]["verification_assessment"]["status"], "partial")
        self.assertEqual(len(self.receipts("verification_assessment")) - before, 1)
        self.assertEqual({r["status"] for r in results.values()}, {"insufficient_evidence"})

    def test_paid_mode_blocks_every_stage(self):
        approval = self.approval("verification_queries")
        with patch.dict(os.environ, {"ENABLE_PAID_API": "true"}), self.assertRaises(ProcessingError):
            self.pilot.plan_challenges(*approval)
        self.assertEqual(self.fake.evidence_requests, [])

    def test_advance_pauses_at_each_gate_and_never_completes_on_its_own(self):
        summary = self.pilot.advance()
        self.assertEqual(summary["continuation"]["stage"], "verification_queries")
        self.assertEqual(summary["continuation"]["status"], "requires_approval")
        self.assertEqual(self.fake.evidence_requests, [])

    def test_report_integrates_results_without_new_requests(self):
        self.assessed()
        calls = len(self.fake.calls)
        files = self.pilot.report()
        self.assertEqual(len(self.fake.calls), calls)
        run = json.loads(Path(files["json"]).read_text(encoding="utf-8"))
        self.assertEqual({v["status"] for v in run["verification"].values()}, {"likely_addressed_fulltext_required"})
        self.assertEqual(run["metrics"]["already_addressed_candidates"], 0)
        html = Path(files["html"]).read_text(encoding="utf-8")
        self.assertIn("Likely addressed: full-text confirmation required", html)
        self.assertIn("SIMULATED", html)
        self.assertEqual(self.pilot.summary()["literature_verification"], "bounded_challenge_recorded_provisional")
        self.assertFalse(self.pilot.summary()["researcher_approved"])

    def test_challenged_questions_are_not_listed_as_priority(self):
        self.assessed()
        run = json.loads(Path(self.pilot.report()["json"]).read_text(encoding="utf-8"))
        self.assertTrue(run["rankings"])
        self.assertTrue(all(not r["priority_eligible"] for r in run["rankings"]))

    def test_no_verification_step_approves_anything(self):
        self.assessed()
        run = json.loads(Path(self.pilot.report()["json"]).read_text(encoding="utf-8"))
        self.assertTrue(all(r["human_review_status"] == "pending" for r in run["rankings"]))


class FullTextFollowupTests(Base):
    OPTIONS = {**ALL_STAGES, "support": False, "fulltext_followup": True, "max_followups": 1}

    def prepared(self):
        self.assessed()
        return self.pilot.prepare_fulltext_followup()

    def test_plan_requires_a_frozen_list_before_preview(self):
        self.assessed()
        with self.assertRaises(ProcessingError):
            self.pilot.preview("verification_fulltext")

    def test_followup_targets_the_challenging_study(self):
        rows = self.prepared()
        self.assertEqual([r["title"] for r in rows], [OLDER_TITLE])
        self.assertEqual(rows[0]["status"], "download_candidate")

    def download(self, content):
        self.pilot.downloader_options = {"resolver": lambda *a, **k: [(None, None, None, None, ("8.8.8.8", 443))], "connection": _connection(content)}
        return self.pilot.acquire_challenge_fulltext(*self.approval("verification_fulltext"))

    def test_verified_full_text_upgrades_to_a_located_passage_under_a_new_approval(self):
        self.prepared(); self.download(older_pdf())
        self.assertNotEqual(self.pilot.preview("verification_assessment")["scope_key"], self.pilot.record()["stages"]["verification_assessment"]["scope_key"])
        results = self.pilot.assess_challenges(*self.approval("verification_assessment"))
        self.assertEqual({r["status"] for r in results.values()}, {"substantially_addressed"})
        item = next(a for r in results.values() for a in r["assessments"] if a["paper_title"] == OLDER_TITLE)
        self.assertEqual(item["evidence_tier"], "verified_source_passage")
        self.assertTrue(item["human_confirmation_required"])

    def test_wrong_document_is_held_for_review_and_abstract_challenge_stands(self):
        from research.demo import synthetic_pdf
        self.prepared()
        rows = self.download(synthetic_pdf("SYNTHETIC an entirely different document about something else."))
        self.assertNotEqual(rows[0]["status"], "verified")
        self.assertIn("private_review_path", rows[0])
        self.assertIsNone(self.store.get("acquisition", rows[0]["paper_id"]))
        results = self.pilot._stage_output("verification_assessment")
        self.assertEqual({r["status"] for r in results.values()}, {"likely_addressed_fulltext_required"})

    def test_download_failure_retains_the_abstract_challenge(self):
        self.prepared()
        self.pilot.downloader_options = {"resolver": lambda *a, **k: [], "connection": _connection(b"")}
        rows = self.pilot.acquire_challenge_fulltext(*self.approval("verification_fulltext"))
        self.assertNotEqual(rows[0]["status"], "verified")
        self.assertEqual({r["status"] for r in self.pilot._stage_output("verification_assessment").values()}, {"likely_addressed_fulltext_required"})

    def test_a_url_is_never_attempted_twice(self):
        self.prepared(); approval = self.approval("verification_fulltext")
        self.pilot.downloader_options = {"resolver": lambda *a, **k: [(None, None, None, None, ("8.8.8.8", 443))], "connection": _connection(older_pdf())}
        self.pilot.acquire_challenge_fulltext(*approval)
        record = self.pilot.record(); first = len(self.receipts("verification_fulltext"))
        self.pilot.acquire_challenge_fulltext(*approval)
        self.assertEqual(len(self.receipts("verification_fulltext")), first)

    def test_followup_needs_an_explicit_option(self):
        pilot = Pilot(self.store, self.pilot.ident, reports_dir=self.root / "reports", opener=self.fake, mocked=True)
        self.assessed()
        pilot.configure_evidence(fulltext_followup=False)
        with self.assertRaises(ProcessingError):
            pilot.preview("verification_fulltext")

    def test_selected_research_papers_are_unaffected_by_followup_papers(self):
        before = dict(self.pilot.record()["identities"])
        self.prepared(); self.download(older_pdf())
        self.assertEqual(self.pilot.record()["identities"], before)


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)

    def test_pilot_without_options_skips_every_evidence_stage(self):
        fake = FakeProviders()
        pilot = Pilot.create(self.store, TOPIC, queries=["soil moisture sensor reliability field plots"], synthetic=True, opener=fake, mocked=True, extraction_engine="pypdf", reports_dir=self.root / "reports")
        self.assertNotIn("evidence_options", pilot.record())
        self.assertNotIn("evidence_stages", pilot.summary())
        self.assertEqual(pilot.summary()["literature_verification"], "not_performed")
        with self.assertRaises(ProcessingError):
            pilot.preview("verification_queries")
