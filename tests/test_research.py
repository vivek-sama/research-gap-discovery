"""Offline synthesis, counterevidence, rankings, export and integration regressions."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from analysis.synthesis import materialize, source_catalog, synthesize
from analysis.evidence import validate_evidence
from discovery.models import DiscoveryError, Paper
from discovery.pipeline import discover, Options
from discovery.queries import ManualQueries
from extraction.reader import Extractor
from processing.acquisition import PublicPDFDownloader, DownloadError
from extraction.reader import audit_page_layout
from processing.config import data_directory
from processing.records import ProcessingError, ProcessingStore, paper_id
from reporting.excel import export_workbook, literal
from reporting.html import link, render_report
from research.__main__ import main
from research.config import load_environment
from research.demo import FixtureResearchModel, FixtureSource, prepare_demo, run_demo
from research.model import JSONModel
from research.ranking import rank_candidates, review_candidate, score
from research.workflow import build_run, export_run
from verification.engine import answering_source, assess, classify_verification, verify


class ResearchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = ProcessingStore(self.root / "discovery.sqlite3", self.root / "data")
        self.papers, self.analyses = prepare_demo(self.store)
        self.model = FixtureResearchModel()

    def synthesis(self):
        return synthesize(self.analyses[:3], self.store, model=self.model)

    def candidate(self):
        return self.synthesis()["candidates"][0]

    def sources(self):
        return [FixtureSource("openalex", self.papers[3]), FixtureSource("semantic_scholar", self.papers[3])]

    def confirmed(self):
        """The researcher-confirmation path these synthetic PDFs use; each binds one exact hash."""
        return {paper_id(p): a["content_hash"] for p, a in zip(self.papers, self.analyses)}

    def run_record(self):
        return build_run("Synthetic AI/VC", self.store, self.analyses[:3],
            discovery={"papers": [p.to_dict() for p in self.papers[:3]], "counts": {"raw_hits": 3, "unique_in_year_range": 3}},
            model=self.model, sources=self.sources(), verification_approved=True, max_verify=2, synthetic=True, confirmed_identities=self.confirmed())


class SynthesisTests(ResearchTest):
    def test_recurring_questions_keep_papers_and_page_evidence(self):
        result = self.synthesis()
        self.assertEqual(len(result["candidates"]), 2)
        first = result["candidates"][0]
        self.assertEqual(len(first["source_paper_ids"]), 2)
        self.assertTrue(first["adequately_supported"])
        self.assertTrue(all(e["page_number"] == 1 for e in first["supporting_evidence"]))
        self.assertEqual(first["origin"], "cross_paper_AI_inference")

    def test_similar_meaning_can_be_grouped_by_semantic_model(self):
        analyses = deepcopy(self.analyses[:2])
        analyses[1]["gaps"][0]["question"] = "Is confidence independent from improved investment accuracy?"
        catalog = source_catalog(analyses, self.store)
        group = [c for c in catalog["claims"].values() if c["type"] == "gap"][:2]
        template = self.model.generate("cross-paper-v1", "", source_catalog(self.analyses[:3], self.store), {})["candidates"][0]
        template["claim_ids"] = [c["claim_id"] for c in group]
        template["evidence_ids"] = [e for c in group for e in c["evidence_ids"]]
        candidate = materialize(template, catalog, semantic=True)
        self.assertEqual(len(candidate["source_paper_ids"]), 2)

    def test_local_mode_does_not_merge_overlapping_but_different_questions(self):
        analyses = deepcopy(self.analyses[:2])
        analyses[1]["gaps"][0]["question"] = "Does AI change investor confidence without measuring accuracy?"
        result = synthesize(analyses, self.store)
        self.assertEqual(len(result["candidates"]), 3)
        self.assertFalse(any(c["adequately_supported"] for c in result["candidates"]))

    def test_duplicate_questions_are_not_duplicated(self):
        catalog = source_catalog(self.analyses[:3], self.store)
        values = self.model.generate("cross-paper-v1", "", catalog, {})
        values["candidates"] = [values["candidates"][0], values["candidates"][0]]
        model = Mock(model="duplicate-test")
        model.generate.return_value = values
        self.assertEqual(len(synthesize(self.analyses[:3], self.store, model=model)["candidates"]), 1)

    def test_false_verified_labels_are_rechecked_against_pages(self):
        analyses = deepcopy(self.analyses[:2])
        analyses[0]["gaps"][0]["evidence"][0]["quote"] = "Invented passage not in the PDF."
        catalog = source_catalog(analyses, self.store)
        target = next(c for c in catalog["claims"].values() if c["type"] == "gap")
        self.assertEqual(target["evidence_ids"], [])
        self.assertTrue(catalog["warnings"])

    def test_missing_evidence_never_becomes_priority_support(self):
        catalog = source_catalog(self.analyses[:3], self.store)
        value = self.model.generate("cross-paper-v1", "", catalog, {})["candidates"][0]
        value["evidence_ids"] = []
        result = materialize(value, catalog, semantic=True)
        self.assertFalse(result["adequately_supported"])

    def test_unknown_claim_or_evidence_identifier_rejected(self):
        catalog = source_catalog(self.analyses[:3], self.store)
        value = self.model.generate("cross-paper-v1", "", catalog, {})["candidates"][0]
        for name in ("claim_ids", "evidence_ids"):
            invalid = {**value, name: ["fabricated-id"]}
            with self.assertRaises(ProcessingError):
                materialize(invalid, catalog, semantic=True)

    def test_different_methodology_is_not_automatic_contradiction(self):
        catalog = source_catalog(self.analyses[:3], self.store)
        value = self.model.generate("cross-paper-v1", "", catalog, {})["candidates"][0]
        value.update(relationship="contradiction", comparability="different_context")
        self.assertEqual(materialize(value, catalog, semantic=True)["relationship"], "context_difference")
        value["comparability"] = "aligned"
        self.assertEqual(materialize(value, catalog, semantic=True)["relationship"], "potential_contradiction")

    def test_counter_claims_and_inferred_origin_preserved(self):
        catalog = source_catalog(self.analyses[:3], self.store)
        value = self.model.generate("cross-paper-v1", "", catalog, {})["candidates"][0]
        minority = next(c for c in catalog["claims"].values() if c["type"] == "main_findings")
        value["counter_claim_ids"] = [minority["claim_id"]]
        result = materialize(value, catalog, semantic=True)
        self.assertEqual(result["counter_claim_ids"], [minority["claim_id"]])
        self.assertEqual(result["source_gap_kinds"], ["explicit"])
        self.assertEqual(result["origin"], "cross_paper_AI_inference")

    def test_synthesis_cache_avoids_duplicate_submission(self):
        model = Mock(model="cache-test")
        model.generate.side_effect = self.model.generate
        synthesize(self.analyses[:3], self.store, model=model)
        second = synthesize(self.analyses[:3], self.store, model=model)
        self.assertTrue(second["cache_hit"])
        model.generate.assert_called_once()

    def test_synthesis_topic_changes_do_not_reuse_other_topic_context(self):
        model = Mock(model="topic-cache-test")
        model.generate.side_effect = self.model.generate
        synthesize(self.analyses[:3], self.store, model=model, topic="Investor confidence")
        synthesize(self.analyses[:3], self.store, model=model, topic="Startup screening accuracy")
        self.assertEqual(model.generate.call_count, 2)
        self.assertEqual(model.generate.call_args.args[2]["research_topic"], "Startup screening accuracy")

    def test_no_minimum_candidates_with_empty_input(self):
        model = Mock(model="unused")
        result = synthesize([], self.store, model=model)
        self.assertEqual(result["candidates"], [])
        model.generate.assert_not_called()

    def test_duplicate_paper_versions_require_explicit_selection(self):
        with self.assertRaises(ProcessingError):
            source_catalog([self.analyses[0], self.analyses[0]], self.store)

    def test_unsupported_global_absence_claim_flags_candidate(self):
        catalog = source_catalog(self.analyses[:3], self.store)
        value = self.model.generate("cross-paper-v1", "", catalog, {})["candidates"][0]
        value["rationale"] = "No prior studies exist in the entire field."
        self.assertFalse(materialize(value, catalog, semantic=True)["adequately_supported"])


class VerificationTests(ResearchTest):
    def test_full_text_answer_can_classify_already_addressed(self):
        result = verify(self.candidate(), self.store, self.sources(), model=self.model, approved=True, confirmed_identities=self.confirmed())
        self.assertEqual(result["status"], "already_addressed")
        self.assertEqual(result["coverage"]["completed"], 6)
        self.assertFalse(result["assessments"][0]["provisional"])

    def test_partial_answer_remains_partial(self):
        candidate = self.synthesis()["candidates"][1]
        result = verify(candidate, self.store, self.sources(), model=self.model, approved=True, confirmed_identities=self.confirmed())
        self.assertEqual(result["status"], "partially_addressed")

    def test_abstract_only_direct_answer_is_provisional_and_uncertain(self):
        paper = Paper("Synthetic metadata-only answering study", 2025, abstract="The experiment compares accuracy and confidence.")
        source = answering_source(paper, self.store)
        result = assess({"paper_id": paper_id(paper), "relationship": "direct_answer", "rationale": "An apparent answer in the abstract.",
                         "evidence": [{"quote": paper.abstract, "page_number": 0}]}, source)
        self.assertTrue(result["provisional"])
        self.assertIsNone(result["evidence"][0]["page_number"])
        status, _ = classify_verification(self.candidate(), [result], {"completed": 6, "failed": 0, "queries_executed": ["a", "b"]})
        self.assertEqual(status, "uncertain")

    def test_missing_abstract_cannot_establish_answer(self):
        paper = Paper("A promising title alone", 2024)
        source = answering_source(paper, self.store)
        result = assess({"paper_id": paper_id(paper), "relationship": "direct_answer", "rationale": "Title only.", "evidence": []}, source)
        self.assertFalse(result["evidence_located"])
        self.assertTrue(result["provisional"])

    def test_conflicting_full_text_findings_remain_uncertain(self):
        entries = [{"relationship": "direct_answer", "evidence_located": True, "provisional": False},
                   {"relationship": "conflicting", "evidence_located": True, "provisional": False}]
        status, _ = classify_verification(self.candidate(), entries, {"completed": 6, "failed": 0, "queries_executed": ["a", "b"]})
        self.assertEqual(status, "uncertain")

    def test_support_within_searched_literature_needs_reviewed_sources_and_coverage(self):
        entries = [{"relationship": "related", "evidence_located": True, "provisional": False} for _ in range(2)]
        coverage = {"completed": 6, "failed": 0, "queries_executed": ["a", "b"]}
        self.assertEqual(classify_verification(self.candidate(), entries, coverage)[0], "supported_within_searched_literature")
        coverage["failed"] = 1
        self.assertEqual(classify_verification(self.candidate(), entries, coverage)[0], "uncertain")

    def test_provider_rate_limit_preserves_other_results(self):
        good = self.sources()[0]
        bad = Mock()
        bad.name, bad.log = "semantic_scholar", []
        bad.search.side_effect = DiscoveryError("HTTP 429")
        result = verify(self.candidate(), self.store, [good, bad], model=self.model, approved=True)
        self.assertTrue(result["papers"])
        self.assertEqual(result["coverage"]["failed"], 2)
        self.assertEqual(result["coverage"]["completed"], 4)
        self.assertTrue(any(e["status"] == "failed" for e in result["coverage"]["operations"]))

    def test_zero_results_and_failed_searches_never_prove_novelty(self):
        source = Mock()
        source.name, source.log = "semantic_scholar", []
        source.search.return_value = []
        result = verify(self.candidate(), self.store, [source], queries=["counterevidence"], approved=True)
        self.assertEqual(result["status"], "uncertain")
        source.search.side_effect = DiscoveryError("Unavailable")
        result = verify(self.candidate(), self.store, [source], queries=["different countersearch"], approved=True)
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(result["coverage"]["completed"], 0)

    def test_approval_gate_makes_no_model_or_source_calls(self):
        model, source = Mock(model="not-called"), Mock()
        source.name = "semantic_scholar"
        result = verify(self.candidate(), self.store, [source], model=model)
        self.assertEqual(result["status"], "uncertain")
        model.generate.assert_not_called()
        source.search.assert_not_called()

    def test_ssrn_searches_keep_older_studies_unless_a_date_constraint_is_explicit(self):
        source = self.sources()[0]
        old = Paper("Older answering source", 2018, doi="10.9999/synthetic-older-study")
        source.search = Mock(return_value=[self.papers[3], self.papers[3], old])
        result = verify(self.candidate(), self.store, [source], queries=["counter search"], approved=True)
        self.assertEqual({p["title"] for p in result["papers"]}, {self.papers[3].title, "Older answering source"})
        self.assertTrue(any(e["kind"] == "ssrn_search" for e in result["coverage"]["operations"]))
        constrained = verify(self.candidate(), self.store, [source], queries=["counter search"], approved=True, date_constraint={"from": 2020}, refresh=True)
        self.assertEqual([p["title"] for p in constrained["papers"]], [self.papers[3].title])
        self.assertEqual(constrained["coverage"]["date_constraint"], {"from": 2020, "to": None})

    def test_verification_cache_reuse_and_refresh_preserve_attempt_history(self):
        sources = self.sources()
        candidate = self.candidate()
        first = verify(candidate, self.store, sources, model=self.model, approved=True)
        second = verify(candidate, self.store, sources, model=self.model, approved=True)
        self.assertTrue(second["cache_hit"])
        self.assertEqual(len(self.store.events("verification", candidate["candidate_id"])), 1)
        verify(candidate, self.store, sources, model=self.model, approved=True, refresh=True)
        self.assertEqual(len(self.store.events("verification", candidate["candidate_id"])), 2)
        self.assertEqual(first["methodology_version"], second["methodology_version"])

    def test_wrong_page_and_fabricated_quote_do_not_verify(self):
        source = answering_source(self.papers[3], self.store)
        for passage in ({"quote": "Invented response", "page_number": 1}, {"quote": source["evidence"][0]["quote"], "page_number": 99}):
            value = {"paper_id": source["paper_id"], "relationship": "direct_answer", "rationale": "Claim.", "evidence": [passage]}
            self.assertFalse(assess(value, source)["evidence_located"])

    def test_malformed_assessment_leaves_search_records_intact(self):
        model = Mock(model="bad-response")
        model.generate.return_value = {"assessments": [{"paper_id": "made-up"}]}
        result = verify(self.candidate(), self.store, self.sources(), queries=["counter search"], model=model, approved=True)
        self.assertEqual(result["status"], "uncertain")
        self.assertTrue(result["errors"])
        self.assertTrue(result["papers"])


class RankingTests(ResearchTest):
    def test_four_separate_bounded_integer_criteria(self):
        candidate = self.candidate()
        result = score(candidate, {}, self.store)
        self.assertEqual(len(result["scores"]), 4)
        for criterion in result["scores"].values():
            self.assertIs(type(criterion["value"]), int)
            self.assertTrue(1 <= criterion["value"] <= 5)
            self.assertTrue(criterion["reason"])
        self.assertEqual(result["human_review_status"], "pending")
        self.assertFalse(result["scores_are_probabilities"])

    def test_high_importance_and_low_feasibility_remain_independent(self):
        candidate = {**self.candidate(), "importance_basis": "central_investment_decision", "feasibility_basis": "restricted_data"}
        result = score(candidate, {}, self.store)
        self.assertEqual(result["scores"]["academic_importance"]["value"], 5)
        self.assertEqual(result["scores"]["research_feasibility"]["value"], 1)
        self.assertTrue(result["priority_eligible"])

    def test_missing_evidence_and_uncertain_novelty_are_conservative(self):
        candidate = {**self.candidate(), "supporting_evidence": [], "adequately_supported": False}
        result = score(candidate, {}, self.store)
        self.assertEqual(result["scores"]["evidence_strength"]["value"], 1)
        self.assertEqual(result["scores"]["apparent_novelty"]["value"], 1)
        self.assertFalse(result["priority_eligible"])

    def test_answered_candidates_are_retained_but_not_prioritized(self):
        result = score(self.candidate(), {"status": "already_addressed"}, self.store)
        self.assertFalse(result["priority_eligible"])

    def test_approval_rejection_comments_and_history(self):
        candidate = self.candidate()
        with self.assertRaises(ProcessingError):
            review_candidate(self.store, candidate, "rejected", "")
        review_candidate(self.store, candidate, "rejected", "Question too broad")
        self.assertFalse(score(candidate, {}, self.store)["priority_eligible"])
        review_candidate(self.store, candidate, "approved", "Narrowed scope reviewed")
        result = score(candidate, {}, self.store)
        self.assertEqual(result["human_review_status"], "approved")
        self.assertEqual(len(result["review_history"]), 2)
        self.assertEqual(result["review_history"][0]["comment"], "Question too broad")

    def test_ranking_is_deterministic(self):
        candidates = self.synthesis()["candidates"]
        a = rank_candidates(candidates, {}, self.store)
        b = rank_candidates(candidates, {}, self.store)
        self.assertEqual(a, b)

    def test_material_revision_requires_new_approval_but_preserves_rejection(self):
        candidate = self.candidate()
        review_candidate(self.store, candidate, "approved", "Original proposal reviewed")
        revised = {**candidate, "methodology_suggestions": "Materially different method requiring restricted data."}
        self.assertEqual(score(revised, {}, self.store)["human_review_status"], "pending")
        review_candidate(self.store, revised, "rejected", "Restricted data unavailable")
        another_revision = {**revised, "rationale": "A regenerated explanation of the same question."}
        self.assertEqual(score(another_revision, {}, self.store)["human_review_status"], "rejected")


class ReportTests(ResearchTest):
    def test_html_metadata_links_pages_classifications_and_fewer_than_five(self):
        run = self.run_record()
        path = render_report(run, self.root / "report.html")
        content = path.read_text(encoding="utf-8")
        self.assertIn("SYNTHETIC DEMONSTRATION", content)
        self.assertIn("1 priority research question", content)
        self.assertIn("PDF page 1", content)
        self.assertIn("partially_addressed", content)
        self.assertIn("https://example.org/synthetic-study-", content)
        self.assertNotIn("Question 5", content)
        self.assertIn("does not imply peer review", content)

    def test_html_escapes_source_titles_questions_quotes_and_scripts(self):
        run = self.run_record()
        run["topic"] = '<script>alert("bad")</script>'
        run["papers"][0]["title"] = '<img src=x onerror="bad()">'
        path = render_report(run, self.root / "escaped.html")
        content = path.read_text(encoding="utf-8")
        self.assertNotIn("<script>", content)
        self.assertNotIn("<img src=x", content)
        self.assertIn("&lt;script&gt;", content)
        self.assertNotIn('href="javascript:', link("javascript:alert(1)", "unsafe"))
        self.assertNotIn('href="file:', link("file:///private", "unsafe"))

    def test_empty_report_does_not_invent_questions_or_counts(self):
        run = build_run("Empty corpus", self.store, [], synthetic=True)
        content = render_report(run, self.root / "empty.html").read_text(encoding="utf-8")
        self.assertIn("No adequately supported", content)
        self.assertEqual(run["metrics"]["candidate_gaps"], 0)
        self.assertEqual(run["metrics"]["full_text_analyzed"], 0)

    def test_report_generation_needs_no_model_calls_or_analysis_repeats(self):
        run = self.run_record()
        with patch("research.model.JSONModel.generate", side_effect=AssertionError("network forbidden")):
            export_run(run, self.root / "outputs", excel=True)
            export_run(run, self.root / "outputs", excel=True)
        self.assertEqual(len(list((self.root / "outputs").glob("*.html"))), 1)
        self.assertEqual(len(list((self.root / "outputs").glob("*.xlsx"))), 1)

    def test_excel_one_workbook_valid_package_sheets_and_literal_cells(self):
        run = self.run_record()
        run["papers"][0]["title"] = '=HYPERLINK("https://evil.example", "click")'
        path = export_workbook(run, self.root / "research.xlsx")
        with ZipFile(path) as archive:
            names = archive.namelist()
            self.assertIn("[Content_Types].xml", names)
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            sheets = workbook.findall("{*}sheets/{*}sheet")
            self.assertTrue({"Papers", "Individual gaps", "Candidates", "Verification", "Rankings", "Evidence"} <= {s.attrib["name"] for s in sheets})
            for name in names:
                if name.endswith(".xml"):
                    root = ET.fromstring(archive.read(name))
                    self.assertFalse(root.findall(".//{*}f"))
            self.assertIn(b'=HYPERLINK', archive.read("xl/worksheets/sheet1.xml"))

    def test_counts_include_counterstudy_full_text_and_not_metadata_as_full(self):
        run = self.run_record()
        self.assertEqual(run["metrics"]["papers_discovered"], 3)
        self.assertEqual(run["metrics"]["unique_papers"], 4)
        self.assertEqual(run["metrics"]["full_text_analyzed"], 4)
        self.assertEqual(run["metrics"]["candidate_gaps"], 2)
        self.assertEqual(run["metrics"]["verification_searches_completed"], 12)
        self.assertIsNone(run["metrics"]["human_gap_precision"])


class ModelAndConfigurationTests(unittest.TestCase):
    def test_pdf_total_budget_prevents_even_dns_after_exhaustion(self):
        resolver, connection = Mock(), Mock()
        downloader = PublicPDFDownloader(resolver=resolver, connection=connection, max_requests=0)
        with self.assertRaises(DownloadError):
            downloader.download("https://example.org/paper.pdf")
        resolver.assert_not_called()
        connection.assert_not_called()
    def test_empty_quote_and_boolean_page_never_validate(self):
        pages = [{"page_number": 1, "text": "A real source passage"}]
        for item in ({"page_number": 1, "quote": ""}, {"page_number": True, "quote": "A real source passage"}):
            result = validate_evidence([item], pages, "paper", "hash")
            self.assertNotEqual(result[0]["validation_status"], "verified_quote")

    def test_long_excel_cells_explicitly_point_to_canonical_json(self):
        value = literal("x" * 40000)
        self.assertLessEqual(len(value), 32767)
        self.assertIn("CELL LIMIT", value)
    def test_model_requires_approval_sharing_free_tier_and_refuses_paid(self):
        transport = Mock()
        client = JSONModel(transport, "fake", "gemini-test")
        with self.assertRaises(ProcessingError):
            client.generate("test", "instruction", {}, {})
        transport.request.assert_not_called()
        client.approved = client.sharing_authorized = client.free_tier_confirmed = True
        with patch.dict(os.environ, {"ENABLE_PAID_API": "true"}), self.assertRaises(ProcessingError):
            client.generate("test", "instruction", {}, {})
        transport.request.assert_not_called()

    def test_model_rejects_truncated_malformed_and_secret_echoes(self):
        for response in ({}, {"candidates": [None]}, {"candidates": [{"finishReason": "MAX_TOKENS"}]},
                         {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '"fake-key"'}]}}]}):
            client = JSONModel(Mock(request=Mock(return_value=response)), "fake-key", "gemini-test", approved=True, sharing_authorized=True, free_tier_confirmed=True)
            with self.subTest(response=response), self.assertRaises(ProcessingError):
                client.generate("test", "instruction", {}, {})

    def test_explicit_env_loading_does_not_execute_or_print_values(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            path = Path(folder) / ".env"
            path.write_text("GEMINI_API_KEY='private-fake-key'\nGEMINI_MODEL=gemini-test\n", encoding="utf-8")
            load_environment(path)
            self.assertEqual(os.environ["GEMINI_API_KEY"], "private-fake-key")
            path.write_text("UNSUPPORTED=bad\n", encoding="utf-8")
            with self.assertRaises(ProcessingError):
                load_environment(path)

    def test_data_directory_override_preserves_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(data_directory(Path("root")), Path("root/data"))
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"RESEARCH_DATA_DIR": folder}):
            self.assertEqual(data_directory(Path("root")), Path(folder).resolve())


class StorageLayoutAndIntegrationTests(ResearchTest):
    def test_mocked_discovery_through_existing_pdf_stages_to_full_report(self):
        for paper in self.papers[:3]:
            paper.abstract = "We examine AI-assisted venture capital investment decision-making. " + paper.abstract
        source = Mock()
        source.name, source.log = "synthetic-discovery", [{"received": 3, "invalid_records": 0}]
        source.search.return_value = self.papers[:3]
        discovery = discover("Artificial Intelligence in Venture Capital", [], ManualQueries(["AI startup evaluation"]),
                             [source], self.store, Options(expansion_seeds=0))
        path = self.root / "discovery.json"
        self.store.export(discovery, path)
        env = {"GEMINI_API_KEY": "fake", "GEMINI_MODEL": "gemini-test", "FREE_TIER_CONFIRMED": "true", "ENABLE_PAID_API": "false"}
        with patch.dict(os.environ, env), patch("research.__main__.ROOT", self.root), \
             patch("research.__main__.ProcessingStore", return_value=self.store), \
             patch("research.__main__.Extractor", return_value=Extractor(self.store, engine="pypdf")), \
             patch("research.__main__.JSONModel", return_value=self.model), \
             patch("research.__main__.OpenAlex", return_value=self.sources()[0]), \
             patch("research.__main__.SemanticScholar", return_value=self.sources()[1]), \
             patch("research.__main__.Transport", return_value=Mock(requests=0, cache_hits=0)), \
             redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            result = main(["run", "--input", str(path), "--max-verify", "2", "--approve-live", "--authorize-provider-submission", "--confirm-paper-match", "--excel"])
        self.assertEqual(result, 0)
        reports = list((self.root / "reports").glob("*/research-report.html"))
        self.assertEqual(len(reports), 1)
        records = list(self.store.local_path("research-runs").glob("*.json"))
        run = json.loads(records[0].read_text(encoding="utf-8"))
        self.assertEqual(run["metrics"]["candidate_gaps"], 2)
        # The answering study's PDF was never confirmed in this run, so it cannot settle a question.
        self.assertEqual(run["metrics"]["already_addressed_candidates"], 0)
        self.assertEqual({a["scope"] for v in run["verification"].values() for a in v["assessments"]}, {"unconfirmed_pdf_text"})
    def test_layout_flags_repeated_headers_without_removing_source(self):
        text = "Repeated journal header line\n\nLeft text            Right text\nEquation = 4\n"
        pages = [{"page_number": n, "text": text, "warnings": []} for n in (1, 2)]
        result = audit_page_layout(pages)
        self.assertEqual(result["layout_review_pages"], [1, 2])
        self.assertEqual(pages[0]["text"], text)
        self.assertTrue(result["repeated_margin_lines"])

    def test_consistent_backup_and_existing_files_preserved(self):
        destination = self.root / "backup.sqlite3"
        self.store.backup(destination)
        with sqlite3.connect(destination) as db:
            count = db.execute("SELECT count(*) FROM artifacts").fetchone()[0]
        db.close()
        self.assertGreater(count, 0)
        with self.assertRaises(ProcessingError):
            self.store.backup(destination)

    def test_end_to_end_synthetic_pdf_analysis_synthesis_search_reporting(self):
        result = run_demo(self.root / "demo-data", self.root / "demo-reports", excel=True)
        self.assertTrue(result["synthetic"])
        self.assertEqual(result["api_usage"]["real_http_requests"], 0)
        self.assertTrue(Path(result["outputs"]["html"]).exists())
        self.assertTrue(Path(result["outputs"]["excel"]).exists())
        second = run_demo(self.root / "demo-data", self.root / "demo-reports", excel=True)
        run = json.loads(Path(second["run"]).read_text(encoding="utf-8"))
        self.assertTrue(run["synthesis"]["cache_hit"])
        self.assertTrue(all(v["cache_hit"] for v in run["verification"].values()))

    def test_synthesis_failure_falls_back_to_audited_local_grouping(self):
        model = Mock(model="unavailable")
        model.generate.side_effect = DiscoveryError("HTTP 503 capacity")
        run = build_run("AI VC", self.store, self.analyses[:3], model=model, synthetic=True, max_verify=0)
        self.assertTrue(any("Semantic synthesis did not complete" in w for w in run["warnings"]))
        self.assertIsNone(run["synthesis"]["model"])
        self.assertTrue(run["synthesis"]["candidates"])

    def test_rejected_candidate_never_triggers_new_verification(self):
        candidate = self.candidate()
        review_candidate(self.store, candidate, "rejected", "Not feasible for this project")
        run = build_run("AI VC", self.store, self.analyses[:3], model=self.model, sources=self.sources(), verification_approved=True, synthetic=True)
        rejected = run["verification"][candidate["candidate_id"]]
        self.assertEqual(rejected["coverage"]["completed"], 0)

    def test_cli_report_and_human_review_are_offline(self):
        run = self.run_record()
        path = self.root / "run.json"
        path.write_text(json.dumps(run), encoding="utf-8")
        # CLI defaults to root/data/discovery.sqlite3; use the same store explicitly.
        with patch("research.__main__.ROOT", self.root), patch("research.__main__.ProcessingStore", return_value=self.store), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(["review", "--run", str(path), "--candidate-id", run["synthesis"]["candidates"][1]["candidate_id"], "--decision", "rejected", "--comment", "Reviewed scope"]), 0)
            self.assertEqual(main(["report", "--run", str(path), "--excel"]), 0)
        self.assertTrue((self.root / "reports" / run["run_id"] / "research-report.html").exists())


if __name__ == "__main__":
    unittest.main()
