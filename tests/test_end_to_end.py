"""Only end-to-end integration boundaries; source fixtures, mock providers and no sockets."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from html import unescape
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zipfile import ZipFile

from analysis import exploratory_crosspaper as v4
from analysis.status import usable_analysis
from discovery.clients import OpenAlex, SemanticScholar
from discovery.queries import GeminiQueries
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, ProcessingStore, digest
from reporting.research_report import report_document
from research.end_to_end import run_benchmark
from research.end_to_end_demo import (SimulatedAssessment, SimulatedMetadata, independent_discovery_fixture, synthesis_fixture)
from research import v4_evaluation as evaluation
from research.workflow import exploratory_synthesis
from verification.engine import verify
import test_synthesis_v4 as fixtures
from test_exploratory import provider
from test_model_test import HTTPResponse


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        fixtures.V4Tests.setUp(self)
        context = patch.object(evaluation, "ROOT", self.root)
        context.start(); self.addCleanup(context.stop)
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 18, "pdf_attempts": 5, "metadata_attempts": 0}))
        self.original_ledger = self.ledger_path.read_bytes()
        self.eval_dir = self.root / "data/v4-evaluation-1"

    assert_preserved = fixtures.V4Tests.assert_preserved

    def invoke(self, args):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                code = evaluation.main(args)
            except SystemExit as exc:
                return exc.code, {"argument_error": True}
        self.assertNotIn("synthetic-research-key", output.getvalue())
        return code, json.loads(output.getvalue())

    def prepare_evaluation(self):
        with patch("discovery.transport.Transport.request", side_effect=AssertionError("Preparation cannot contact providers")), \
                patch("research.exploratory.build_opener", side_effect=AssertionError("No HTTP setup")):
            code, result = self.invoke(["prepare", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"])
        self.assertEqual(code, 0, result)
        self.assertFalse(result["live_authorization_granted"])
        return result

    def approved_args(self, key):
        return ["run-once", "--env-file", str(self.env), "--approve-one-gemini-3-5-flash-lite-v4-evaluation",
            "--authorize-benchmark-content-sharing", "--confirm-free-tier-and-billing-disabled", "--input-key", key]

    def test_real_shaped_partial_working_report_does_not_invent_crosspaper_results(self):
        result = run_benchmark(self.root)
        run = json.loads(Path(result["files"]["json"]).read_text(encoding="utf-8"))
        self.assertEqual(result["crosspaper_synthesis"], "not_run")
        self.assertEqual(run["synthesis"]["candidates"], [])
        self.assertFalse(run["contains_simulated_results"])
        self.assertFalse(run["analyses"])
        self.assertEqual(len(run["external_reviews"]), 4)
        document = report_document(run)
        self.assertEqual(document["counts"]["original_question_formulations"], 4)
        self.assertEqual(document["counts"]["approved_questions"], 0)
        self.assertEqual(document["opportunities"], [])
        self.assertIn("have not been executed", document["notice"])
        self.assert_preserved()
        self.assertEqual(self.ledger_path.read_bytes(), self.original_ledger)

    def test_complete_mocked_synthesis_verification_ranking_and_all_exports(self):
        result = run_benchmark(self.root, simulated=True)
        run = json.loads(Path(result["files"]["json"]).read_text(encoding="utf-8"))
        self.assertEqual(result["source_papers"], 4)
        self.assertEqual(run["api_usage"]["real_http_requests"], 0)
        self.assertTrue(run["contains_simulated_results"])
        self.assertEqual(len(run["synthesis"]["candidates"]), 2)
        self.assertEqual(run["analyses"], [])
        self.assertTrue(all(not usable_analysis(b) for b in run["external_reviews"]))
        self.assertEqual(set(run["synthesis"]["catalog"]["claims"]), set(self.catalog["claims"]))
        for candidate in run["synthesis"]["candidates"]:
            self.assertGreaterEqual(len(candidate["source_paper_ids"]), 2)
            for evidence in candidate["supporting_evidence"]:
                self.assertEqual(evidence, self.catalog["evidence"][evidence["evidence_id"]])
            checked = run["verification"][candidate["candidate_id"]]
            self.assertEqual(checked["status"], "uncertain")
            self.assertEqual(checked["execution_mode"], "mocked")
            self.assertEqual(checked["coverage"]["databases"], ["openalex", "semantic_scholar"])
            self.assertEqual(checked["coverage"]["completed"], 6)
            self.assertTrue(all(o["simulated"] for o in checked["coverage"]["operations"]))
            self.assertTrue(all(a["provisional"] and a["scope"] == "abstract_only" for a in checked["assessments"]))
            for assessment in checked["assessments"]:
                self.assertTrue(all(e["page_number"] is None for e in assessment["evidence"]))
        for ranking in run["rankings"]:
            self.assertEqual(set(ranking["scores"]), {"academic_importance", "evidence_strength", "apparent_novelty", "research_feasibility"})
            self.assertEqual(ranking["human_review_status"], "pending")
            self.assertFalse(ranking["scores_are_probabilities"])
            self.assertEqual(ranking["scores"]["apparent_novelty"]["value"], 1)
            self.assertTrue(all(1 <= s["value"] <= 5 and s["reason"] for s in ranking["scores"].values()))
        html = unescape(Path(result["files"]["html"]).read_text(encoding="utf-8"))
        for label in ("OFFLINE INTEGRATION DEMONSTRATION", "SIMULATED search results", "What remains unanswered",
                      "Required data", "Independent literature verification", "Technical Appendix"):
            self.assertIn(label, html)
        for passage in self.catalog["evidence"].values():
            self.assertIn(passage["quote"], html)
        with ZipFile(result["files"]["excel"]) as workbook:
            self.assertIsNone(workbook.testzip())
            xml = "".join(workbook.read(n).decode() for n in workbook.namelist() if n.endswith(".xml"))
            for label in ("Exploratory context", "External AI provenance", "Execution provenance", "Contains simulated results"):
                self.assertIn(label, xml)
            for eid in self.catalog["evidence"]:
                self.assertIn(eid, xml)
        self.assert_preserved()
        self.assertEqual(self.ledger_path.read_bytes(), self.original_ledger)

    def test_independent_discovery_exercises_provider_parsing_years_ssrn_dedup_and_one_hop(self):
        output = ProcessingStore(self.root / "independent/discovery.sqlite3", self.root / "independent")
        result = independent_discovery_fixture(output)
        self.assertEqual(result["execution_mode"], "simulated_independent_topic_only_discovery")
        self.assertEqual(result["keywords"], [])
        self.assertEqual(len(result["papers"]), 5)
        self.assertEqual(result["bounds"]["expansion_rounds"], 1)
        self.assertEqual(result["bounds"]["expanded_seeds"], 1)
        self.assertGreater(result["counts"]["excluded_by_year"], 0)
        self.assertGreater(result["counts"]["duplicates"], 0)
        self.assertTrue(all(p["year"] >= 2020 for p in result["papers"]))
        self.assertEqual(result["relevance_status"], "retrieval_only_not_assessed")
        self.assertTrue(all(p["relevance_assessment"]["uncertainty_status"] == "not_assessed" and p["relevance_score"] < 0.6 for p in result["papers"]))
        self.assertTrue(any(p["pdf_urls"] for p in result["papers"]))
        self.assertTrue(any(not p["pdf_urls"] for p in result["papers"]))
        self.assertTrue(any(e["kind"] == "ssrn_search" for e in result["search_log"]))
        self.assertTrue(any(e.get("round") == 1 for e in result["search_log"]))
        self.assertEqual(result["real_http_requests"], 0)
        prompt = Mock()
        prompt.request.return_value = provider(["AI VC screening", "ML venture investing", "algorithmic startup outcomes", "SSRN AI investment"])
        GeminiQueries(prompt, "fixture", "gemini-3.5-flash-lite", free_tier_confirmed=True).generate(result["topic"])
        body = prompt.request.call_args.kwargs["body"]
        self.assertNotIn("temperature", body["generationConfig"])
        for paper in self.manifest["papers"]:
            self.assertNotIn(paper["title"], json.dumps(body))

    def test_adapter_rejects_invalid_v4_and_never_treats_drafts_as_approved(self):
        result = synthesis_fixture(self.catalog, self.root / "fixture")
        adapted = exploratory_synthesis(result, self.catalog)
        self.assertEqual(adapted["status"], "validated_exploratory_pending_review")
        for change in (lambda r: r.update(researcher_approved=True), lambda r: r.update(version="unknown"),
                       lambda r: r["source_catalog"]["warnings"].append("changed")):
            bad = deepcopy(result); change(bad)
            with self.assertRaises(ProcessingError):
                exploratory_synthesis(bad, self.catalog)

    def test_verification_only_reuses_exact_compatible_cache_and_never_calls_sources_when_unapproved(self):
        result = synthesis_fixture(self.catalog, self.root / "fixture")
        candidate = exploratory_synthesis(result, self.catalog)["candidates"][0]
        work = ProcessingStore(self.root / "verification/discovery.sqlite3", self.root / "verification")
        sources = [OpenAlex(SimulatedMetadata(verification=True)), SemanticScholar(SimulatedMetadata(verification=True))]
        model = SimulatedAssessment()
        first = verify(candidate, work, sources, model=model, queries=candidate["verification_queries"], approved=True)
        self.assertGreater(first["coverage"]["completed"], 0)
        for source in sources:
            source.search = Mock(side_effect=AssertionError("No offline search calls"))
            source.search_ssrn = Mock(side_effect=AssertionError("No offline SSRN calls"))
        model.generate = Mock(side_effect=AssertionError("No offline model calls"))
        destination = ProcessingStore(self.root / "other/discovery.sqlite3", self.root / "other")
        second = verify(candidate, destination, sources, model=model, queries=candidate["verification_queries"],
            cache_store=ReadOnlyStore(work.data_dir))
        self.assertTrue(second["cache_hit"])
        changed = deepcopy(candidate); changed["rationale"] += " different context"
        missing = verify(changed, destination, sources, model=model, queries=candidate["verification_queries"], cache_store=ReadOnlyStore(work.data_dir))
        self.assertFalse(missing["cache_hit"])
        self.assertEqual(missing["coverage"]["completed"], 0)
        self.assertEqual(missing["status"], "uncertain")

    def test_prepared_one_request_record_is_auditable_idempotent_and_not_live_authorization(self):
        prepared = self.prepare_evaluation()
        self.assertEqual(prepared["limits"], {"gemini_attempts": 1})
        self.assertEqual(prepared["original_ledger_sha256"], digest(self.original_ledger))
        before = {p: p.read_bytes() for p in self.eval_dir.iterdir()}
        self.prepare_evaluation()
        code, checked = self.invoke(["preflight", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"])
        self.assertEqual(code, 0, checked)
        self.assertEqual(checked["dedicated_allowance_used"], 0)
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)
        self.assertEqual(self.ledger_path.read_bytes(), self.original_ledger)
        self.assertFalse((self.eval_dir / "attempt.json").exists())

    def test_each_explicit_evaluation_authorization_and_exact_key_required(self):
        prepared = self.prepare_evaluation(); args = self.approved_args(prepared["input_key"])
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No unauthorized HTTP initialization")):
            for flag in ("--approve-one-gemini-3-5-flash-lite-v4-evaluation", "--authorize-benchmark-content-sharing", "--confirm-free-tier-and-billing-disabled"):
                bad = args.copy(); bad.remove(flag)
                code, result = self.invoke(bad)
                self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
            code, result = self.invoke([*args[:-1], "wrong-key"])
            self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
            code, result = self.invoke([*args[:-2]])
            self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
        self.assertFalse((self.eval_dir / "approval.json").exists())
        self.assertEqual(self.ledger_path.read_bytes(), self.original_ledger)

    def evaluation_attempt(self, *, invalid=False, http_error=False):
        prepared = self.prepare_evaluation()
        raw = deepcopy(self.value)
        if invalid:
            raw["opportunities"][0]["relationship"]["claim_ids"] = ["C999"]
        def opening(request, **kwargs):
            self.assertEqual(json.loads((self.eval_dir / "allowance.json").read_text())["gemini_attempts"], 1)
            self.assertTrue((self.eval_dir / "approval.json").exists())
            self.assertTrue((self.eval_dir / "attempt.json").exists())
            self.assertEqual(self.ledger_path.read_bytes(), self.original_ledger)
            if http_error:
                raise HTTPError(request.full_url, 503, "private error", {}, BytesIO(b"private body"))
            return HTTPResponse(json.dumps(provider(raw)).encode())
        opener = Mock(side_effect=opening)
        with patch("research.exploratory.build_opener", return_value=Mock(open=opener)):
            code, outcome = self.invoke(self.approved_args(prepared["input_key"]))
        opener.assert_called_once()
        self.assertTrue(outcome["original_ledger_unchanged"])
        self.assertEqual(outcome["http_attempts"], 1)
        self.assertEqual(outcome["dedicated_allowance_used"], 1)
        self.assertEqual(self.ledger_path.read_bytes(), self.original_ledger)
        before = {p: p.read_bytes() for p in self.eval_dir.iterdir()}
        with patch("research.exploratory.build_opener", side_effect=AssertionError("Never repeat a spent evaluation")):
            repeated, _ = self.invoke(self.approved_args(prepared["input_key"]))
            self.assertEqual(repeated, 2)
            repeated, _ = self.invoke(["prepare", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"])
            self.assertEqual(repeated, 2)
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)
        self.assert_preserved()
        return code, outcome

    def test_one_mock_evaluation_then_consolidated_report_without_additional_provider_calls(self):
        code, outcome = self.evaluation_attempt()
        self.assertEqual(code, 0, outcome)
        self.assertTrue(outcome["live_authorization_granted"])
        self.assertFalse(outcome["research_findings_approved"])
        report = outcome["research_report"]
        self.assertFalse(report["contains_simulated_results"])
        run = json.loads(Path(report["files"]["json"]).read_text(encoding="utf-8"))
        self.assertEqual(len(run["synthesis"]["candidates"]), 1)
        self.assertTrue(all(v["coverage"]["completed"] == 0 and v["status"] == "uncertain" for v in run["verification"].values()))

    def test_invalid_evaluation_is_preserved_in_existing_v4_quarantine(self):
        code, outcome = self.evaluation_attempt(invalid=True)
        self.assertEqual(code, 2)
        self.assertEqual(outcome["error_category"], "unknown_source_alias")
        self.assertEqual(outcome["diagnostics"]["quarantine_status"], "saved")
        self.assertTrue((self.root / "data/synthesis-v4/quarantine" / (outcome["input_key"] + ".json")).is_file())
        self.assertFalse((self.root / "data/synthesis-v4/cache").exists())

    def test_http_503_consumes_only_dedicated_allowance_without_retry(self):
        code, outcome = self.evaluation_attempt(http_error=True)
        self.assertEqual(code, 2)
        self.assertEqual(outcome["http_status"], 503)
        self.assertEqual(outcome["error_category"], "http_503")

    def test_scoped_allowance_or_original_ledger_tampering_prevents_execution(self):
        prepared = self.prepare_evaluation()
        manifest = self.eval_dir / "authorization.json"
        before = manifest.read_bytes()
        value = json.loads(before); value["limits"]["gemini_attempts"] = 2
        manifest.write_text(json.dumps(value), encoding="utf-8")
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No incompatible scope")):
            code, result = self.invoke(self.approved_args(prepared["input_key"]))
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
        manifest.write_bytes(before)
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 17, "pdf_attempts": 5, "metadata_attempts": 0}))
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No changed original ledger")):
            code, result = self.invoke(self.approved_args(prepared["input_key"]))
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
        self.assertFalse((self.eval_dir / "attempt.json").exists())


if __name__ == "__main__":
    unittest.main()
