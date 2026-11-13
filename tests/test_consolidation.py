"""Offline regression tests for checkpoint resumption and approved-call accounting."""

from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

from analysis.consolidation import SELECTION_SCHEMA, make_catalog, materialize_selection, payload_bytes
from analysis.paper import PaperAnalyzer, segments
from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError, Paper
from discovery.transport import Transport
from processing.records import ProcessingError, ProcessingStore, paper_id
from test_processing import PAGES, TEXT, gemini, response_value


def selection(catalog):
    roles = {role: [cid for cid, claim in catalog["claims"].items() if claim["role"] == role]
             for role in ("research_objective", "main_findings", "limitations", "future_research", "gaps")}
    return {"research_objective_id": roles["research_objective"][0], "main_finding_ids": roles["main_findings"][:2],
            "limitation_ids": roles["limitations"][:2], "future_research_ids": roles["future_research"][:2],
            "gap_ids": roles["gaps"][:3], "selection_notes": "Selected source-backed questions; human review remains required."}


class ConsolidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = ProcessingStore(self.root / "local.sqlite3", self.root / "data")
        self.paper = Paper("Synthetic AI investment evaluation", 2025)

    def extraction(self):
        return {"status": "extracted", "pages": [{"page_number": 1, "text": TEXT * 100}, PAGES[1]],
                "content_hash": "synthetic-hash", "extraction_version": "test-version", "analysis_scope": "full_pdf_text"}

    def run_analysis(self, analyzer, extraction=None):
        return analyzer.analyze(self.paper, extraction or self.extraction(), approved=True,
                                free_tier_confirmed=True, submission_authorized=True)

    def test_catalog_deduplicates_passages_and_exact_claims_preserves_attribution(self):
        explicit = response_value()
        inferred = deepcopy(explicit)
        inferred["gaps"][0]["kind"] = "inferred"
        catalog = make_catalog([explicit, inferred])
        self.assertEqual(len(catalog["evidence"]), 3)
        gaps = [c for c in catalog["claims"].values() if c["role"] == "gaps"]
        self.assertEqual({c["kind"] for c in gaps}, {"explicit", "inferred"})
        objective = next(c for c in catalog["claims"].values() if c["role"] == "research_objective")
        self.assertEqual(objective["segments"], [1, 2])
        restored, _ = materialize_selection(selection(catalog), catalog)
        self.assertEqual({gap["kind"] for gap in restored["gaps"]}, {"explicit", "inferred"})

    def test_reference_placeholders_are_coverage_metadata_not_findings(self):
        response = response_value()
        unknown = {"text": "Not established in this segment.", "evidence": []}
        references = {"research_objective": unknown, "main_findings": [unknown], "limitations": [], "future_research": [], "gaps": []}
        catalog = make_catalog([response, references])
        self.assertEqual(catalog["unestablished_segment_roles"]["main_findings"], [2])
        self.assertFalse(any(c.get("text") == unknown["text"] for c in catalog["claims"].values()))

    def test_small_selection_schema_restores_original_quotes_and_pages(self):
        catalog = make_catalog([response_value(), response_value()])
        result, audit = materialize_selection(selection(catalog), catalog)
        self.assertEqual(result, response_value())
        self.assertEqual(audit["format"], "source_id_selection")
        self.assertLess(payload_bytes(SELECTION_SCHEMA), 600)

    def test_repeated_segment_claims_reduce_consolidation_input(self):
        responses = [response_value() for _ in range(4)]
        catalog = make_catalog(responses)
        self.assertLess(payload_bytes(catalog), payload_bytes({"segment_results": responses}))
        self.assertEqual(catalog["source_segments"], 4)

    def test_unknown_ids_wrong_roles_excess_gaps_and_duplicates_rejected(self):
        catalog = make_catalog([response_value()])
        valid = selection(catalog)
        for change in ({"gap_ids": ["invented"]}, {"gap_ids": [valid["research_objective_id"]]},
                       {"gap_ids": valid["gap_ids"] * 4}, {"gap_ids": valid["gap_ids"] * 2}):
            with self.subTest(change=change), self.assertRaises(ProcessingError):
                materialize_selection({**valid, **change}, catalog)

    def test_legacy_output_requires_exact_source_claims(self):
        value = response_value()
        catalog = make_catalog([value, value])
        self.assertEqual(materialize_selection(value, catalog)[0], value)
        changed = deepcopy(value)
        changed["gaps"][0]["question"] = "Invented new question absent from source segments"
        with self.assertRaises(ProcessingError):
            materialize_selection(changed, catalog)

    def test_failed_consolidation_then_success_reuses_all_saved_segments(self):
        extraction = self.extraction()
        count = len(segments(extraction["pages"]))
        first = Mock()
        first.request.side_effect = [*[gemini() for _ in range(count)], DiscoveryError("HTTP 503")]
        failed = self.run_analysis(PaperAnalyzer(self.store, first, "fake", "gemini-test"), extraction)
        self.assertEqual(failed["status"], "analysis_failed")
        self.assertEqual(failed["gaps"], [])  # No mechanical union disguised as a completed analysis.
        catalog = make_catalog([response_value()] * count)
        second = Mock()
        second.request.return_value = gemini(selection(catalog))
        complete = self.run_analysis(PaperAnalyzer(self.store, second, "fake", "gemini-test"), extraction)
        self.assertEqual(complete["status"], "analyzed")
        second.request.assert_called_once()
        call = second.request.call_args.kwargs["body"]
        self.assertNotIn("source_fragments", call["contents"][0]["parts"][0]["text"])
        self.assertNotIn(TEXT * 2, call["contents"][0]["parts"][0]["text"])
        self.assertEqual(call["generationConfig"]["maxOutputTokens"], 4096)
        self.assertEqual(call["generationConfig"]["responseSchema"], SELECTION_SCHEMA)
        self.assertEqual(complete["gaps"][0]["evidence"][0]["validation_status"], "verified_quote")
        offline = Mock()
        offline.request.side_effect = AssertionError("Completed analysis must not call network")
        self.assertTrue(PaperAnalyzer(self.store, offline, "", "gemini-test").analyze(self.paper, extraction)["cache_hit"])

    def test_successful_consolidation_is_cached_independently(self):
        catalog = make_catalog([response_value(), response_value()])
        transport = Mock()
        transport.request.return_value = gemini(selection(catalog))
        analyzer = PaperAnalyzer(self.store, transport, "fake", "gemini-test")
        args = (self.paper, [response_value(), response_value()], paper_id(self.paper), "segment-v1", "source-key")
        _, first = analyzer._consolidate(*args)
        _, second = analyzer._consolidate(*args)
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        transport.request.assert_called_once()

    def test_selected_bad_page_remains_unverified(self):
        response = response_value()
        response["gaps"][0]["evidence"][0]["page_number"] = 999
        extraction = self.extraction()
        count = len(segments(extraction["pages"]))
        catalog = make_catalog([response] * count)
        transport = Mock()
        transport.request.side_effect = [*[gemini(response) for _ in range(count)], gemini(selection(catalog))]
        result = self.run_analysis(PaperAnalyzer(self.store, transport, "fake", "gemini-test"))
        self.assertEqual(result["gaps"][0]["validation_status"], "unverified")


class ApprovedBudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "live-budget.json"
        self.path.write_text(json.dumps({"gemini_attempts": 11, "metadata_attempts": 0, "pdf_attempts": 5}), encoding="utf-8")
        self.ledger = AttemptLedger(self.path, {"gemini_attempts": 18, "metadata_attempts": 8, "pdf_attempts": 8})
        self.store = ProcessingStore(self.root / "cache.sqlite3", self.root / "data")

    def test_existing_counters_are_preserved_and_limit_survives_restart(self):
        for _ in range(7):
            self.ledger.consume("gemini_attempts")
        restarted = AttemptLedger(self.path, {"gemini_attempts": 18, "pdf_attempts": 8})
        with self.assertRaises(DiscoveryError):
            restarted.consume("gemini_attempts")
        self.assertEqual(restarted.snapshot()["gemini_attempts"], 18)
        self.assertEqual(restarted.snapshot()["pdf_attempts"], 5)

    def test_503_reserves_one_attempt_and_stops_without_retry(self):
        opener = Mock(side_effect=HTTPError("url", 503, "busy", {}, BytesIO()))
        transport = Transport(self.store, live=True, opener=opener, sleep=Mock(),
            before_attempt=lambda: self.ledger.consume("gemini_attempts"), max_attempts=1, stop_on_unavailable=True)
        with self.assertRaises(DiscoveryError):
            transport.request("https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent", body={"test": True})
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 12)
        self.assertEqual(opener.call_count, 1)
        with self.assertRaises(DiscoveryError):
            transport.request("https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent", body={"test": "different"})
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 12)

    def test_attempt_is_durable_before_network_and_cache_costs_zero(self):
        def open_request(*args, **kwargs):
            self.assertEqual(json.loads(self.path.read_text())["gemini_attempts"], 12)
            return BytesIO(b'{"ok":true}')
        transport = Transport(self.store, live=True, opener=open_request, sleep=Mock(),
            before_attempt=lambda: self.ledger.consume("gemini_attempts"))
        transport.request("https://api.openalex.org/works")
        transport.request("https://api.openalex.org/works")
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 12)
        self.assertEqual(transport.requests, 1)

    def test_real_503_consolidation_can_resume_successfully_with_same_catalog(self):
        paper = Paper("Synthetic checkpointed paper", 2025)
        responses = [response_value(), response_value()]
        catalog = make_catalog(responses)
        reserve = lambda: self.ledger.consume("gemini_attempts")
        failed = Transport(self.store, live=True, max_attempts=1, stop_on_unavailable=True, before_attempt=reserve,
            opener=Mock(side_effect=HTTPError("url", 503, "busy", {}, BytesIO())), sleep=Mock())
        args = (paper, responses, paper_id(paper), "saved-version", "unchanged-content")
        with self.assertRaises(DiscoveryError):
            PaperAnalyzer(self.store, failed, "fake", "gemini-test")._consolidate(*args)
        succeeded = Transport(self.store, live=True, max_attempts=1, before_attempt=reserve,
            opener=Mock(return_value=BytesIO(json.dumps(gemini(selection(catalog))).encode())), sleep=Mock())
        response, audit = PaperAnalyzer(self.store, succeeded, "fake", "gemini-test")._consolidate(*args)
        self.assertEqual(response, response_value())
        self.assertFalse(audit["cache_hit"])
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 13)
        PaperAnalyzer(self.store, succeeded, "fake", "gemini-test")._consolidate(*args)
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 13)

    def test_missing_invalid_or_locked_ledger_fails_closed(self):
        with self.assertRaises(DiscoveryError):
            AttemptLedger(self.root / "missing.json", {"gemini_attempts": 18})
        self.path.with_name(self.path.name + ".lock").touch()
        with self.assertRaises(DiscoveryError):
            self.ledger.consume("gemini_attempts")
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 11)


if __name__ == "__main__":
    unittest.main()
