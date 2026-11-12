"""The relevance stage inside the real pilot: approvals, exact wire, human selection."""
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from discovery.relevance import VERSION
from processing.records import ProcessingError, ProcessingStore, paper_from_dict, paper_id
from research.independent_pilot import Pilot
from research.pilot_demo import FakeProviders, TOPIC, Response, provider, synthetic_approval


class RelevanceProviders(FakeProviders):
    def __init__(self):
        super().__init__(); self.relevance_requests = []; self.fail_relevance = False

    def __call__(self, request, **kw):
        if urlsplit(request.full_url).hostname == "generativelanguage.googleapis.com":
            body = json.loads(request.data); payload = json.loads(body["contents"][0]["parts"][0]["text"])
            if "papers" in payload and "topic" in payload:
                self.calls.append({"host": "generativelanguage.googleapis.com", "body": body}); self.relevance_requests.append(body)
                if self.fail_relevance:
                    from urllib.error import HTTPError
                    raise HTTPError(request.full_url, 503, "synthetic failure", {}, None)
                rows = []
                for index, row in enumerate(payload["papers"]):
                    trap = index == 0
                    rows.append({"ref": row["ref"], "domain_match": "different_domain" if trap else "same_domain",
                                 "intent_match": "none" if trap else "direct", "method_relevance": "none" if trap else "direct",
                                 "lexical_overlap_only": trap, "classification": "irrelevant" if trap else "relevant",
                                 "score": 5 if trap else 75, "explanation": "SYNTHETIC mocked judgment."})
                return Response(json.dumps(provider({"assessments": rows})).encode())
        return super().__call__(request, **kw)


class Base(unittest.TestCase):
    OPTIONS = {"relevance": True, "constraints": ["SYNTHETIC field studies only"]}

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        self.fake = RelevanceProviders()
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)
        self.pilot = Pilot.create(self.store, TOPIC, queries=["soil moisture sensor reliability field plots"], synthetic=True, opener=self.fake,
                                  mocked=True, extraction_engine="pypdf", reports_dir=self.root / "reports", evidence_options=self.OPTIONS)

    def approval(self, stage, pilot=None):
        return synthetic_approval(pilot or self.pilot, stage, self.root)

    def discovered(self):
        return self.pilot.discover(*self.approval("discovery"))


class RelevanceStageTests(Base):
    def test_pilot_without_options_is_unchanged(self):
        pilot = Pilot.create(self.store, TOPIC, queries=["soil"], synthetic=True, opener=self.fake, mocked=True)
        self.assertNotIn("evidence_options", pilot.record())
        pilot.discover(*self.approval("discovery", pilot))
        self.assertTrue(pilot.candidates())
        self.assertEqual(self.fake.relevance_requests, [])

    def test_discovery_alone_offers_nothing_to_select(self):
        self.discovered()
        self.assertEqual(self.pilot.candidates(), [])
        with self.assertRaises(ProcessingError):
            self.pilot.select(["paper-x", "paper-y"], "SYNTHETIC reason")

    def test_preview_makes_no_request_and_records_exact_bodies(self):
        self.discovered()
        preview = self.pilot.preview("relevance")
        self.assertEqual(self.fake.relevance_requests, [])
        self.assertEqual(preview["request_ceiling"], 1)
        self.assertEqual(len(preview["inputs"]["request_sha256"]), 1)
        self.assertFalse(preview["approval_created"])

    def test_stage_refuses_a_missing_approval(self):
        self.discovered()
        with self.assertRaises(ProcessingError):
            self.pilot.assess_relevance(self.root / "absent.json", self.root / "absent-ledger.json")
        self.assertEqual(self.fake.relevance_requests, [])

    def test_stage_requires_model_sharing_and_billing_confirmation(self):
        self.discovered(); approval, ledger = self.approval("relevance")
        value = json.loads(approval.read_text()); value["source_sharing_authorized"] = False; approval.write_text(json.dumps(value))
        with self.assertRaises(ProcessingError):
            self.pilot.assess_relevance(approval, ledger)
        self.assertEqual(self.fake.relevance_requests, [])

    def test_assessment_requires_researcher_selection_afterward(self):
        self.discovered()
        output = self.pilot.assess_relevance(*self.approval("relevance"))
        self.assertEqual(len(self.fake.relevance_requests), 1)
        self.assertEqual(output["report"]["version"], VERSION)
        self.assertEqual(self.pilot.record()["selected"], [])
        self.assertEqual(self.pilot.advance()["continuation"]["status"], "requires_researcher_selection")

    def test_excluded_papers_cannot_be_selected_and_positive_papers_can(self):
        self.discovered(); output = self.pilot.assess_relevance(*self.approval("relevance"))
        excluded = paper_id(paper_from_dict(output["excluded"][0]))
        included = [paper_id(paper_from_dict(p)) for p in output["papers"]][:2]
        with self.assertRaises(ProcessingError):
            self.pilot.select([excluded, included[0]], "SYNTHETIC reason")
        self.pilot.select(included, "SYNTHETIC reason")
        self.assertEqual(self.pilot.record()["selected"], sorted(included))

    def test_changed_candidates_invalidate_the_approval(self):
        self.discovered(); approval = self.approval("relevance")
        record = self.pilot.record(); record["stages"]["discovery"]["output"]["papers"][0]["abstract"] = "SYNTHETIC changed abstract after approval."
        self.pilot._save(record)
        with self.assertRaises(ProcessingError):
            self.pilot.assess_relevance(*approval)
        self.assertEqual(self.fake.relevance_requests, [])

    def test_provider_failure_is_recorded_and_judges_nothing(self):
        self.discovered(); self.fake.fail_relevance = True
        output = self.pilot.assess_relevance(*self.approval("relevance"))
        self.assertEqual(self.pilot.record()["stages"]["relevance"]["status"], "partial")
        self.assertEqual(output["papers"], [])
        self.assertTrue(all(p["relevance_assessment"]["uncertainty_status"] == "model_unavailable" for p in output["needs_relevance_review"]))

    def test_every_attempt_has_a_durable_receipt(self):
        self.discovered(); self.pilot.assess_relevance(*self.approval("relevance"))
        with closing(sqlite3.connect(self.store.path)) as db:
            rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM artifacts WHERE kind='pilot_request'")]
        self.assertEqual(sum(r["stage"] == "relevance" for r in rows), 1)

    def test_completed_stage_reuses_its_result_without_a_new_request(self):
        self.discovered(); approval = self.approval("relevance"); self.pilot.assess_relevance(*approval)
        self.pilot.assess_relevance(*approval)
        self.assertEqual(len(self.fake.relevance_requests), 1)

    def test_paid_mode_blocks_the_stage(self):
        self.discovered(); approval = self.approval("relevance")
        with patch.dict(os.environ, {"ENABLE_PAID_API": "true"}), self.assertRaises(ProcessingError):
            self.pilot.assess_relevance(*approval)
        self.assertEqual(self.fake.relevance_requests, [])

    def test_relevance_cannot_be_enabled_after_selection(self):
        pilot = Pilot.create(self.store, TOPIC, queries=["soil"], synthetic=True, opener=self.fake, mocked=True)
        pilot.discover(*self.approval("discovery", pilot))
        ids = [paper_id(paper_from_dict(p)) for p in pilot.candidates()][:2]
        pilot.select(ids, "SYNTHETIC reason")
        with self.assertRaises(ProcessingError):
            pilot.configure_evidence(relevance=True)

    def test_unknown_option_is_rejected(self):
        with self.assertRaises(ProcessingError):
            Pilot.create(self.store, TOPIC, queries=["soil"], synthetic=True, opener=self.fake, mocked=True, evidence_options={"auto_approve": True})
