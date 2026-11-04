"""Offline, synthetic four-checkpoint integration and fail-closed continuation."""

from contextlib import closing, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zipfile import ZipFile

from analysis.consolidation import make_catalog
from analysis.diagnostics import diagnose
from analysis.paper import PaperAnalyzer, analysis_keys, segments
from analysis.review import apply_review, draft_document, prepare_review
from analysis.status import REVIEWED_STATUS, latest_analysis
from api.service import ResearchService
from discovery.budget import AttemptLedger
from discovery.models import Paper
from discovery.transport import Transport
from extraction.reader import Extractor
from processing.acquisition import Acquirer
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, ProcessingStore, paper_id, stable_id
from research.consolidation import ConsolidationOnlyTransport, LIMITS, main
from research.workflow import build_run, export_run
from pdf_fixtures import make_pdf
from test_consolidation import selection
from test_processing import gemini


QUOTE = "Future research should evaluate AI investment decision accuracy across independent datasets."


class PipelineReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data/technical-evaluation"
        self.store = ProcessingStore(self.data / "discovery.sqlite3", self.data)
        self.paper = Paper("SYNTHETIC four-checkpoint AI investment study", 2025, publication_status=["synthetic_fixture"])
        self.ident = paper_id(self.paper)
        self.extraction, self.responses = self.seed(self.paper)
        self.catalog = make_catalog(self.responses)
        self.choice = selection(self.catalog)
        self.ledger_path = self.data / "live-budget.json"
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 12, "pdf_attempts": 5, "metadata_attempts": 0}))
        self.ledger = AttemptLedger(self.ledger_path, LIMITS)
        blocker = patch("socket.socket.connect", side_effect=AssertionError("Tests must never connect to a provider"))
        blocker.start(); self.addCleanup(blocker.stop)

    def seed(self, paper):
        path = self.root / (paper_id(paper) + ".pdf")
        text = "SYNTHETIC SOFTWARE FIXTURE. " + "Controlled investment evaluation. " * 14 + QUOTE
        path.write_bytes(make_pdf([text] * 4))
        acquired = Acquirer(self.store).import_pdf(paper, path)
        extraction = Extractor(self.store, engine="pypdf").extract(paper, acquired)
        chunks = segments(extraction["pages"], size=1000)
        self.assertEqual(len(chunks), 4)
        version, _, key = analysis_keys(paper, extraction, chunks, 1000, "gemini-test")
        responses = []
        for index, chunk in enumerate(chunks):
            evidence = [{"quote": QUOTE, "page_number": index + 1}]
            value = {"research_objective": {"text": f"Synthetic objective {index + 1}.", "evidence": evidence},
                     "main_findings": [{"text": f"Synthetic finding {index + 1}; proposed evaluation, not measured performance.", "evidence": evidence}],
                     "limitations": [], "future_research": [], "gaps": [
                         {"question": "How does AI affect investment decision accuracy on independent data?", "kind": "explicit",
                          "reason_unanswered": "Independent datasets have not been tested in this synthetic paper.", "evidence": evidence}] if index == 0 else []}
            # Real historical checkpoints may contain only their response and paper ID.
            self.store.put("analysis_segment", paper_id(paper), version, stable_id(key, index, chunk), {"response": value})
            responses.append(value)
        return extraction, responses

    def report(self, **kwargs):
        return diagnose(ReadOnlyStore(self.data), self.ident, segment_chars=1000, **kwargs)

    def checkpoints(self):
        return ReadOnlyStore(self.data).artifacts("analysis_segment", self.ident)

    def analyze(self, transport=None, **kwargs):
        transport = transport or Mock(request=Mock(return_value=gemini(self.choice)))
        analyzer = PaperAnalyzer(self.store, transport, "synthetic-key", "gemini-test", segment_chars=1000)
        return analyzer.analyze(self.paper, self.extraction, approved=True, free_tier_confirmed=True, submission_authorized=True, **kwargs)

    def transport(self, opener):
        return Transport(self.store, live=True, max_requests=1, max_attempts=1, stop_on_unavailable=True,
                         before_attempt=lambda: self.ledger.consume("gemini_attempts"), opener=opener, sleep=Mock())

    def args(self):
        report = self.report()
        return ["resume-once", "--data-dir", str(self.data), "--paper-id", self.ident, "--segment-chars", "1000",
                "--source-version", report["source_version"], "--input-key", report["input_key"],
                "--approve-one-consolidation-attempt", "--authorize-provider-submission", "--confirm-paper-match",
                "--confirm-free-tier-and-billing-disabled"]

    def test_readiness_is_read_only_and_reconstructs_four_legacy_checkpoints(self):
        before = self.store.path.read_bytes()
        ledger = self.ledger_path.read_bytes()
        report = self.report()
        self.assertEqual(report["status"], "ready_for_consolidation")
        self.assertEqual(report["successful_checkpoints"], 4)
        self.assertEqual(report["expected_segments"], 4)
        self.assertTrue(report["checkpoint_keys_match"])
        self.assertEqual(report["invalid_citations"], 0)
        self.assertFalse(report["completed_analysis"])
        self.assertNotIn(QUOTE, json.dumps(report))
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.ledger_path.read_bytes(), ledger)
        with self.assertRaises(sqlite3.OperationalError):
            ReadOnlyStore(self.data)._rows("DELETE FROM artifacts")

    def test_mocked_full_pipeline_reuses_four_segments_and_exports_html_and_excel(self):
        before = self.checkpoints()
        transport = Mock(request=Mock(return_value={**gemini(self.choice), "modelVersion": "gemini-synthetic-observed"}))
        result = self.analyze(transport)
        self.assertEqual(result["status"], "analyzed")
        transport.request.assert_called_once()
        payload = json.loads(transport.request.call_args.kwargs["body"]["contents"][0]["parts"][0]["text"])
        self.assertEqual(set(payload), {"paper_title", "catalog"})
        self.assertEqual(self.checkpoints(), before)
        self.assertEqual(result["consolidation"]["selected_ids"], self.choice)
        self.assertEqual(result["gaps"][0]["evidence"][0]["page_number"], 1)
        self.assertEqual(result["gaps"][0]["evidence"][0]["validation_status"], "verified_quote")
        self.assertEqual(result["validation_status"], "human_review_required")
        self.assertIsNotNone(latest_analysis(self.store, self.ident))
        self.assertTrue(self.report()["completed_analysis"])
        offline = Mock(request=Mock(side_effect=AssertionError("No second provider call")))
        replay = PaperAnalyzer(self.store, offline, "", "gemini-test", segment_chars=1000).analyze(self.paper, self.extraction)
        self.assertTrue(replay["cache_hit"])
        self.assertEqual(replay["gaps"], result["gaps"])
        offline.request.assert_not_called()
        run = build_run("Synthetic AI investment research", self.store, [result], synthetic=True, max_verify=0)
        self.assertEqual(run["metrics"]["full_text_analyzed"], 1)
        self.assertEqual(run["metrics"]["gaps_supported_by_multiple_papers"], 0)
        self.assertFalse(run["synthesis"]["candidates"][0]["adequately_supported"])
        self.assertEqual(run["metrics"]["verification_searches_completed"], 0)
        output = export_run(run, self.root / "reports", excel=True)
        self.assertIn(self.paper.title, Path(output["html"]).read_text(encoding="utf-8"))
        with ZipFile(output["excel"]) as workbook:
            self.assertIn("xl/workbook.xml", workbook.namelist())
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 12)  # mocked success, zero HTTP

    def test_successful_selection_survives_local_completion_failure_and_rebuilds_offline(self):
        put = self.store.put
        def fail_completion(kind, *args):
            if kind == "analysis":
                raise ProcessingError("Synthetic local completion write failure")
            return put(kind, *args)
        with patch.object(self.store, "put", side_effect=fail_completion):
            self.assertEqual(self.analyze()["status"], "analysis_failed")
        self.assertIsNone(self.store.get("analysis", self.ident))
        self.assertTrue(self.report()["reusable_consolidation_cache"])
        blocked = Mock(request=Mock(side_effect=AssertionError("Cached success must require no live approval or call")))
        replay = PaperAnalyzer(self.store, blocked, "", "gemini-test", segment_chars=1000).analyze(self.paper, self.extraction)
        self.assertEqual(replay["status"], "analyzed")
        self.assertTrue(replay["consolidation"]["cache_hit"])
        blocked.request.assert_not_called()

    def test_valid_raw_response_recovers_offline_after_consolidation_cache_write_failure(self):
        put = self.store.put
        def fail_cache(kind, *args):
            if kind == "analysis_consolidation":
                raise sqlite3.OperationalError("Synthetic disk failure")
            return put(kind, *args)
        opener = Mock(return_value=BytesIO(json.dumps(gemini(self.choice)).encode()))
        with patch.object(self.store, "put", side_effect=fail_cache):
            result = self.analyze(self.transport(opener))
        self.assertEqual(result["error_category"], "local_storage")
        self.assertEqual(result["failure_stage"], "consolidation")
        self.assertTrue(self.report()["reusable_raw_response"])
        blocked = Mock(request=Mock(side_effect=AssertionError("Raw cache recovery must be offline")))
        replay = PaperAnalyzer(self.store, blocked, "", "gemini-test", segment_chars=1000).analyze(self.paper, self.extraction)
        self.assertEqual(replay["status"], "analyzed")
        self.assertTrue(replay["consolidation"]["raw_cache_hit"])
        blocked.request.assert_not_called()
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 13)

    def test_storage_failure_returns_an_honest_failure_even_when_history_is_unwritable(self):
        with patch.object(self.store, "put", side_effect=sqlite3.OperationalError("Synthetic disk failure")), patch.object(self.store, "event", side_effect=sqlite3.OperationalError("Synthetic disk failure")):
            result = self.analyze()
        self.assertEqual(result["status"], "analysis_failed")
        self.assertEqual(result["error_category"], "local_storage")
        self.assertIn("Failure history could not be saved", result["warnings"][-1])
        self.assertIsNone(self.store.get("analysis", self.ident))

    def test_503_429_and_timeout_are_bounded_and_keep_every_checkpoint(self):
        for status, error, category in ((503, HTTPError("url", 503, "unavailable", {}, BytesIO()), "provider_unavailable"),
                                         (429, HTTPError("url", 429, "quota", {}, BytesIO()), "quota"),
                                         (None, TimeoutError(), "timeout")):
            with self.subTest(status=status):
                before = self.checkpoints()
                opener = Mock(side_effect=error)
                transport = self.transport(opener)
                result = self.analyze(transport)
                self.assertEqual(result["status"], "analysis_failed")
                self.assertEqual(result["failure_stage"], "consolidation")
                self.assertEqual(result["error_category"], category)
                self.assertEqual(result["http_status"], status)
                self.assertEqual(opener.call_count, 1)
                self.assertEqual(self.checkpoints(), before)
                self.assertIsNone(self.store.get("analysis", self.ident))
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 15)

    def test_503_then_explicit_later_continuation_uses_one_request_and_no_segments(self):
        self.assertEqual(self.analyze(self.transport(Mock(side_effect=HTTPError("url", 503, "busy", {}, BytesIO()))))["status"], "analysis_failed")
        opener = Mock(return_value=BytesIO(json.dumps(gemini(self.choice)).encode()))
        self.assertEqual(self.analyze(self.transport(opener))["status"], "analyzed")
        self.assertEqual(opener.call_count, 1)
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 14)

    def test_malformed_truncated_duplicate_key_and_nonfinite_json_are_not_cached(self):
        for payload, category in ((gemini(raw="{invalid"), "invalid_json"), (gemini(finish="MAX_TOKENS"), "truncated_response"),
                                  (gemini(raw='{"gap_ids":[],"gap_ids":[]}'), "invalid_json"), (gemini(raw='{"invalid": NaN}'), "invalid_json"),
                                  (gemini(raw="[" * 1500 + "]" * 1500), ("invalid_json", "response_validation"))):
            with self.subTest(category=category):
                opener = Mock(return_value=BytesIO(json.dumps(payload).encode()))
                result = self.analyze(Transport(self.store, live=True, max_attempts=1, opener=opener, sleep=Mock()))
                self.assertIn(result["error_category"], (category,) if isinstance(category, str) else category)
                self.assertEqual(result["failure_stage"], "consolidation")
                self.assertEqual(ReadOnlyStore(self.data)._rows("SELECT count(*) FROM cache")[0][0], 0)
                self.assertIsNone(self.store.get("analysis", self.ident))
        opener = Mock(return_value=BytesIO(json.dumps(gemini(self.choice)).encode()))
        self.assertEqual(self.analyze(self.transport(opener))["status"], "analyzed")
        opener.assert_called_once()

    def test_unknown_wrong_role_duplicate_ids_and_excess_selections_never_complete(self):
        for change in ({"gap_ids": ["invented"]}, {"gap_ids": [self.choice["research_objective_id"]]},
                       {"gap_ids": self.choice["gap_ids"] * 2}, {"gap_ids": self.choice["gap_ids"] * 4}, {"unexpected": []}):
            with self.subTest(change=change):
                transport = Transport(self.store, live=True, max_attempts=1, sleep=Mock(),
                                      opener=Mock(return_value=BytesIO(json.dumps(gemini({**self.choice, **change})).encode())))
                result = self.analyze(transport)
                self.assertEqual(result["status"], "analysis_failed")
                self.assertEqual(result["failure_stage"], "consolidation")
                self.assertIsNone(self.store.get("analysis", self.ident))
                self.assertEqual(ReadOnlyStore(self.data)._rows("SELECT count(*) FROM cache")[0][0], 0)

    def test_incorrect_evidence_page_cannot_be_persisted_as_a_completion(self):
        row = self.checkpoints()[0]
        value = row["record"]
        value["response"]["gaps"][0]["evidence"][0]["page_number"] = 999
        self.store.put("analysis_segment", self.ident, row["version"], row["key"], value)
        report = self.report()
        self.assertFalse(report["ready_for_consolidation"])
        self.assertEqual(report["invalid_citations"], 1)
        result = self.analyze()
        self.assertEqual(result["status"], "analysis_failed")
        self.assertEqual(result["error_category"], "invalid_citations")
        self.assertIsNone(self.store.get("analysis", self.ident))

    def test_corrupt_checkpoint_lineage_fails_without_resubmission(self):
        row = self.checkpoints()[0]
        row["record"]["source_pdf_hash"] = "wrong-source"
        self.store.put("analysis_segment", self.ident, row["version"], row["key"], row["record"])
        transport = Mock()
        self.assertEqual(self.analyze(transport)["error_category"], "checkpoint_mismatch")
        transport.request.assert_not_called()
        self.assertEqual(self.report()["invalid_segments"], [1])

    def test_changed_pdf_blocks_diagnostic_and_analysis_without_requests(self):
        self.store.local_path(self.extraction["pdf_path"]).write_bytes(b"changed synthetic PDF")
        self.assertFalse(self.report()["pdf_unchanged"])
        transport = Mock()
        self.assertEqual(self.analyze(transport)["status"], "analysis_failed")
        transport.request.assert_not_called()

    def test_incompatible_extraction_and_model_are_reported_without_switching(self):
        version = self.report()["source_version"]
        self.assertEqual(self.report(source_version=version.replace(self.extraction["extraction_version"], "missing-extraction"))["status"], "blocked")
        self.assertEqual(self.report(model="gemini-another")["status"], "blocked")

    def test_consolidation_cache_is_bound_to_its_original_source_ids(self):
        analyzer = PaperAnalyzer(self.store, Mock(request=Mock(return_value=gemini(self.choice))), "synthetic-key", "gemini-test")
        version, _, key = analysis_keys(self.paper, self.extraction, segments(self.extraction["pages"], size=1000), 1000, "gemini-test")
        analyzer._consolidate(self.paper, self.responses, self.ident, version, key)
        row = ReadOnlyStore(self.data).artifacts("analysis_consolidation", self.ident)[0]
        row["record"]["response"]["gaps"][0]["question"] = "Invented cached question?"
        self.store.put("analysis_consolidation", self.ident, row["version"], row["key"], row["record"])
        blocked = Mock()
        self.assertEqual(self.analyze(blocked)["error_category"], "cache_validation")
        blocked.request.assert_not_called()
        self.assertIsNone(self.store.get("analysis", self.ident))

    def test_exhausted_or_locked_ledger_blocks_before_http(self):
        for locked in (False, True):
            with self.subTest(locked=locked):
                self.ledger_path.write_text(json.dumps({"gemini_attempts": 12 if locked else 18, "pdf_attempts": 5, "metadata_attempts": 0}))
                if locked:
                    self.ledger_path.with_suffix(".json.lock").touch()
                opener = Mock()
                result = self.analyze(self.transport(opener))
                self.assertEqual(result["error_category"], "request_budget")
                opener.assert_not_called()
        self.assertEqual(len(self.checkpoints()), 4)

    def test_malformed_attempt_history_is_rejected_without_rewriting_the_ledger(self):
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 12, "pdf_attempts": 5, "metadata_attempts": 0, "attempt_history": {"invalid": True}}))
        original = self.ledger_path.read_bytes()
        with self.assertRaisesRegex(Exception, "ledger is missing or invalid"):
            AttemptLedger(self.ledger_path, LIMITS)
        self.assertEqual(self.ledger_path.read_bytes(), original)

    def test_cli_requires_all_approvals_before_configuration_or_writable_store(self):
        args = self.args()
        for flag in ("--approve-one-consolidation-attempt", "--authorize-provider-submission", "--confirm-paper-match", "--confirm-free-tier-and-billing-disabled"):
            with self.subTest(flag=flag), patch("research.consolidation.ProcessingStore") as store, patch("research.consolidation.load_environment") as env, redirect_stderr(StringIO()):
                self.assertEqual(main([arg for arg in args if arg != flag]), 2)
                store.assert_not_called(); env.assert_not_called()

    def test_cli_missing_checkpoint_cannot_spend_its_one_attempt_on_segment_generation(self):
        args = self.args()
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("DELETE FROM artifacts WHERE kind='analysis_segment' AND content_hash=?", (self.checkpoints()[-1]["key"],))
        with patch("research.consolidation.ROOT", self.root), patch.dict("os.environ", {"GEMINI_API_KEY": "synthetic", "GEMINI_ANALYSIS_MODEL": "gemini-test", "FREE_TIER_CONFIRMED": "true", "ENABLE_PAID_API": "false"}), patch("research.consolidation.ConsolidationOnlyTransport") as transport, redirect_stderr(StringIO()):
            self.assertEqual(main(args), 2)
            transport.assert_not_called()
        self.assertEqual(self.report()["missing_segments"], [4])
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 12)

    def test_cli_sends_exactly_one_mocked_http_attempt_with_original_ledger(self):
        opener = Mock(return_value=BytesIO(json.dumps(gemini(self.choice)).encode()))
        with patch("research.consolidation.ROOT", self.root), patch.dict("os.environ", {"GEMINI_API_KEY": "synthetic", "GEMINI_ANALYSIS_MODEL": "gemini-test", "FREE_TIER_CONFIRMED": "true", "ENABLE_PAID_API": "false"}), patch("discovery.transport.build_opener") as build, redirect_stdout(StringIO()):
            build.return_value.open = opener
            self.assertEqual(main(self.args()), 0)
        opener.assert_called_once()
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 13)
        self.assertEqual(self.ledger.snapshot()["pdf_attempts"], 5)
        self.assertEqual(self.ledger.snapshot()["metadata_attempts"], 0)
        self.assertEqual(len(self.checkpoints()), 4)

    def test_cli_503_stops_after_exactly_one_attempt_without_model_or_stage_fallback(self):
        opener = Mock(side_effect=HTTPError("url", 503, "unavailable", {}, BytesIO()))
        output = StringIO()
        before = self.checkpoints()
        with patch("research.consolidation.ROOT", self.root), patch.dict("os.environ", {"GEMINI_API_KEY": "synthetic", "GEMINI_ANALYSIS_MODEL": "gemini-test", "FREE_TIER_CONFIRMED": "true", "ENABLE_PAID_API": "false"}), patch("discovery.transport.build_opener") as build, redirect_stdout(output):
            build.return_value.open = opener
            self.assertEqual(main(self.args()), 2)
        result = json.loads(output.getvalue())
        self.assertEqual(result["failure_stage"], "consolidation")
        self.assertEqual(result["error_category"], "provider_unavailable")
        self.assertEqual(result["gemini_http_attempts"], 1)
        self.assertEqual(result["remaining_gemini_attempts"], 5)
        self.assertEqual(self.checkpoints(), before)
        self.assertIsNone(self.store.get("analysis", self.ident))
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 13)
        opener.assert_called_once()

    def test_cli_rejects_changed_input_key_new_ledger_and_environment_only_confirmation(self):
        args = self.args()
        mutations = []
        wrong_key = list(args); wrong_key[wrong_key.index("--input-key") + 1] = "changed-input"
        mutations.append(wrong_key)
        other_store = list(args); other_store[other_store.index("--data-dir") + 1] = str(self.root / "new-ledger")
        mutations.append(other_store)
        mutations.append([arg for arg in args if arg != "--confirm-free-tier-and-billing-disabled"])
        for command in mutations:
            with self.subTest(command=command), patch("research.consolidation.ROOT", self.root), patch.dict("os.environ", {"GEMINI_API_KEY": "synthetic", "GEMINI_ANALYSIS_MODEL": "gemini-test", "FREE_TIER_CONFIRMED": "true", "ENABLE_PAID_API": "false"}), patch("research.consolidation.ConsolidationOnlyTransport") as transport, redirect_stderr(StringIO()):
                self.assertEqual(main(command), 2)
                transport.assert_not_called()
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 12)

    def test_transport_refuses_segment_payload_before_spending_allowance(self):
        transport = ConsolidationOnlyTransport(self.store, self.ledger, "gemini-test", stable_id(self.catalog), opener=Mock(), sleep=Mock())
        with self.assertRaises(ProcessingError):
            transport.request(transport.url, body={"contents": [{"parts": [{"text": json.dumps({"source_fragments": []})}]}]})
        transport.opener.assert_not_called()
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 12)

    def test_synthetic_human_review_fallback_remains_distinct_and_usable_downstream(self):
        bundle = prepare_review(self.store, self.ident, segment_chars=1000)
        document = draft_document(bundle)
        document.update(finalize=True, reviewer="Synthetic reliability reviewer")
        document["attestations"] = {k: True for k in document["attestations"]}
        next(i for i in document["items"] if i["role"] == "research_objective").update(decision="select", approved=True)
        next(i for i in document["items"] if i["role"] == "gaps").update(decision="select", approved=True)
        approved = apply_review(self.store, document, approve=True)["analysis"]
        self.assertEqual(approved["status"], REVIEWED_STATUS)
        self.assertIsNone(self.store.get("analysis", self.ident))
        run = build_run("Synthetic review fallback", self.store, [latest_analysis(self.store, self.ident)], synthetic=True, max_verify=0)
        self.assertEqual(run["metrics"]["researcher_reviewed_papers"], 1)
        self.assertEqual(run["metrics"]["full_text_analyzed"], 0)
        self.assertEqual(run["metrics"]["gaps_supported_by_multiple_papers"], 0)
        self.assertTrue(Path(export_run(run, self.root / "review-reports", excel=True)["excel"]).exists())

    def test_two_mocked_usable_papers_support_exact_offline_grouping(self):
        first = self.analyze()
        paper = Paper("SYNTHETIC second investment study", 2025, publication_status=["synthetic_fixture"])
        extraction, responses = self.seed(paper)
        transport = Mock(request=Mock(return_value=gemini(selection(make_catalog(responses)))))
        second = PaperAnalyzer(self.store, transport, "synthetic", "gemini-test", segment_chars=1000).analyze(paper, extraction, approved=True, free_tier_confirmed=True, submission_authorized=True)
        self.assertEqual(second["status"], "analyzed")
        run = build_run("Synthetic two-paper integration", self.store, [first, second], synthetic=True, max_verify=0)
        self.assertEqual(run["metrics"]["full_text_analyzed"], 2)
        candidate = run["synthesis"]["candidates"][0]
        self.assertTrue(candidate["adequately_supported"])
        self.assertEqual(len(candidate["source_paper_ids"]), 2)
        self.assertEqual(candidate["origin"], "exact_question_grouping_no_AI_inference")
        self.assertEqual(candidate["human_review_status"], "pending")
        self.assertEqual(run["metrics"]["verification_searches_completed"], 0)
        self.assertTrue(Path(export_run(run, self.root / "multi-reports", excel=True)["html"]).exists())

    def test_existing_dashboard_and_reports_consume_completion_without_approving_it(self):
        snapshot = prepare_review(self.store, self.ident, segment_chars=1000)
        self.assertEqual(snapshot["original_ai_analysis_status"], "consolidation_incomplete")
        self.assertEqual(self.analyze()["status"], "analyzed")
        service = ResearchService(self.data, self.root / "dashboard-reports", synthetic=True, segment_chars=1000)
        paper = service.paper(self.ident)
        self.assertEqual(paper["analysis_status"], "analyzed")
        self.assertEqual(paper["approved_questions"], 0)
        report = service.generate_report({"excel": True})
        document = service.report_view(report["report_id"])["document"]
        self.assertEqual(document["counts"]["completed_ai_papers"], 1)
        self.assertEqual(document["counts"]["approved_questions"], 0)
        self.assertEqual(len(document["questions"]), 1)
        self.assertEqual(document["opportunities"], [])
        self.assertEqual(prepare_review(self.store, self.ident, segment_chars=1000), snapshot)


if __name__ == "__main__":
    unittest.main()
