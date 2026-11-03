"""Offline review contracts using synthetic PDFs and saved provider responses only."""

from contextlib import closing, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from analysis.model_provenance import model_provenance, response_model
from analysis.paper import PaperAnalyzer
from analysis.review import (REVIEW_VERSION, apply_review, artifact_rows, cached_models,
                             draft_document, duplicate_hints, prepare_review)
from analysis.status import REVIEWED_STATUS, latest_analysis, usable_analysis
from analysis.synthesis import source_catalog, synthesize
from discovery.models import DiscoveryError, Paper
from extraction.reader import Extractor
from processing.acquisition import Acquirer
from processing.records import ProcessingError, ProcessingStore, paper_id, stable_id
from reporting.segment_review import render_review_interface, render_segment_report
from reporting.html import render_report
from reporting.excel import export_workbook
from research.demo import FixtureResearchModel, prepare_demo
from research.segment_review import export_review_packet, main
from research.workflow import build_run
from verification.engine import answering_source
from pdf_fixtures import make_pdf


class SegmentReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = ProcessingStore(self.root / "data" / "discovery.sqlite3", self.root / "data")
        # These collaborators never contact a provider. Fail immediately if any
        # newly added review/export behavior tries to access the network.
        self.network = patch("socket.socket.connect", side_effect=AssertionError("Offline review attempted network access"))
        self.network.start()
        self.addCleanup(self.network.stop)
        self.papers, self.analyses = prepare_demo(self.store)
        self.ident = paper_id(self.papers[1])
        self.bundle = prepare_review(self.store, self.ident, segment_chars=12000)

    def document(self):
        value = draft_document(self.bundle)
        value.update(reviewer="Synthetic test reviewer", finalize=True)
        value["attestations"] = {k: True for k in value["attestations"]}
        for role in ("research_objective", "gaps"):
            item = next(i for i in value["items"] if i["role"] == role)
            item.update(decision="select", approved=True)
        return value

    def approve(self):
        return apply_review(self.store, self.document(), approve=True)["analysis"]

    def multisegment(self):
        paper = Paper("SYNTHETIC multi-segment incomplete paper", 2025)
        paragraph = "Future research should test AI investment decision accuracy."
        text = "SYNTHETIC SOFTWARE TEST ONLY. " + ("Investment evaluation with controlled data. " * 12) + paragraph
        path = self.root / "input.pdf"
        path.write_bytes(make_pdf([text] * 4))
        acquisition = Acquirer(self.store).import_pdf(paper, path)
        extracted = Extractor(self.store, engine="pypdf").extract(paper, acquisition)
        replies = []
        for page in range(1, 5):
            evidence = [{"quote": paragraph, "page_number": page}]
            value = {"research_objective": {"text": "Evaluate decision accuracy", "evidence": evidence},
                     "main_findings": [], "limitations": [], "future_research": [],
                     "gaps": [{"question": "Does AI improve decision accuracy on independent investment data?",
                               "kind": "explicit", "reason_unanswered": "Independent data requires further study.", "evidence": evidence}]}
            replies.append({"modelVersion": "gemini-effective-test", "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(value)}]}}]})
        transport = Mock()
        transport.request.side_effect = [*replies, DiscoveryError("HTTP 503 synthetic outage")]
        result = PaperAnalyzer(self.store, transport, "synthetic-key", "gemini-alias-test", segment_chars=1000).analyze(
            paper, extracted, approved=True, free_tier_confirmed=True, submission_authorized=True)
        self.assertEqual(result["status"], "analysis_failed")
        self.assertEqual(transport.request.call_count, 5)
        return paper_id(paper), replies

    def test_loader_preserves_originals_checkpoint_identity_and_page_lineage(self):
        rows = artifact_rows(self.store, "analysis_segment", self.ident)
        source = self.bundle["original_segments"][0]
        self.assertEqual(source["original_response"], rows[0]["record"]["response"])
        self.assertEqual(source["checkpoint_key"], rows[0]["key"])
        self.assertEqual(source["checkpoint_version"], rows[0]["version"])
        self.assertEqual(source["page_fragments"][0]["page_number"], 1)
        self.assertTrue(self.bundle["all_segments_present"])
        self.assertTrue(all(c["checkpoint_keys"] for c in self.bundle["claims"]))
        self.assertTrue(all(e["validation_status"] == "verified_quote" for c in self.bundle["claims"] for e in c["validated"]["evidence"]))
        self.assertEqual(self.bundle["original_ai_analysis_status"], "completed")

    def test_multisegment_outage_can_be_reviewed_without_dropping_passages(self):
        ident, replies = self.multisegment()
        bundle = prepare_review(self.store, ident, segment_chars=1000)
        self.assertEqual(bundle["saved_segments"], 4)
        self.assertEqual(bundle["original_ai_analysis_status"], "consolidation_incomplete")
        self.assertEqual([s["original_response"] for s in bundle["original_segments"]],
                         [json.loads(r["candidates"][0]["content"]["parts"][0]["text"]) for r in replies])
        gaps = [c for c in bundle["claims"] if c["role"] == "gaps"]
        self.assertEqual(len(gaps), 4)  # Four passages exceed automatic union bound.
        self.assertEqual({c["original"]["evidence"][0]["page_number"] for c in gaps}, {1, 2, 3, 4})
        self.assertEqual(len(bundle["duplicate_hints"]), 6)

    def test_partial_checkpoint_coverage_uses_original_segment_numbers(self):
        ident, _ = self.multisegment()
        rows = artifact_rows(self.store, "analysis_segment", ident)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("DELETE FROM artifacts WHERE kind='analysis_segment' AND paper_id=? AND content_hash IN (?,?)",
                       (ident, rows[0]["key"], rows[2]["key"]))
        bundle = prepare_review(self.store, ident, segment_chars=1000)
        self.assertEqual([s["segment_number"] for s in bundle["original_segments"]], [2, 4])
        self.assertFalse(bundle["all_segments_present"])
        self.assertEqual(bundle["expected_segments"], 4)
        self.assertEqual({n for c in bundle["claims"] for n in c["source_segments"]}, {2, 4})

    def test_wrong_segmentation_or_checkpoint_key_does_not_manufacture_claims(self):
        row = artifact_rows(self.store, "analysis_segment", self.ident)[0]
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("DELETE FROM artifacts WHERE kind='analysis_segment' AND paper_id=?", (self.ident,))
        self.store.put("analysis_segment", self.ident, row["version"], "unrelated-content", row["record"])
        bundle = prepare_review(self.store, self.ident, segment_chars=12000)
        self.assertEqual(bundle["status"], "no_segment_results")
        self.assertEqual(bundle["claims"], [])
        self.assertIsNotNone(bundle["extraction_version"])

    def test_multiple_source_models_require_explicit_selection(self):
        row = artifact_rows(self.store, "analysis_segment", self.ident)[0]
        other = row["version"].replace("gemini-synthetic-fixture", "gemini-other")
        self.store.put("analysis_segment", self.ident, other, row["key"], row["record"])
        with self.assertRaisesRegex(ProcessingError, "Several checkpoint versions"):
            prepare_review(self.store, self.ident, segment_chars=12000)
        selected = prepare_review(self.store, self.ident, segment_chars=12000, source_version=other)
        self.assertEqual(selected["source_checkpoint_version"], other)
        self.assertEqual(selected["original_ai_analysis_status"], "consolidation_incomplete")

    def test_source_snapshots_are_stable_and_original_artifacts_unchanged(self):
        before = artifact_rows(self.store, "analysis_segment", self.ident)
        self.assertEqual(prepare_review(self.store, self.ident, segment_chars=12000), self.bundle)
        self.approve()
        self.assertEqual(artifact_rows(self.store, "analysis_segment", self.ident), before)
        self.assertEqual(len(artifact_rows(self.store, "segment_review_source", self.ident)), 1)

    def test_raw_cache_recovers_observed_model_without_rewriting_legacy_checkpoint(self):
        row = artifact_rows(self.store, "analysis_segment", self.ident)[0]
        self.store.cache("legacy-success", {"modelVersion": "gemini-effective-test", "candidates": [{"finishReason": "STOP",
            "content": {"parts": [{"text": json.dumps(row["record"]["response"])}]}}]})
        models = cached_models(self.store)
        self.assertEqual(models[stable_id(row["record"]["response"])], {"gemini-effective-test"})
        other = self.store.get("segment_review_source", self.ident, REVIEW_VERSION, self.bundle["review_source_id"])
        self.assertEqual(other, {"schema_version": 1, **self.bundle})
        self.assertEqual(artifact_rows(self.store, "analysis_segment", self.ident)[0], row)

    def test_provider_model_metadata_captured_and_invalid_values_omitted(self):
        ident, _ = self.multisegment()
        bundle = prepare_review(self.store, ident, segment_chars=1000)
        self.assertTrue(all(s["requested_model"] == "gemini-alias-test" and s["provider_reported_models"] == ["gemini-effective-test"] for s in bundle["original_segments"]))
        for raw in (None, {}, {"modelVersion": "<script>"}, {"modelVersion": "a" * 161}):
            self.assertIsNone(response_model(raw))
        self.assertEqual(model_provenance("alias", {"modelVersion": "actual"})["provider_reported_model"], "actual")

    def test_duplicate_hints_preserve_exact_inferred_and_near_variants(self):
        wording = "Does the proposed framework improve empirical fraud detection performance using independent transaction datasets?"
        claims = [{"claim_id": str(n), "role": "gaps", "original": {"question": q, "kind": k}}
                  for n, (q, k) in enumerate(((wording, "explicit"), (wording, "inferred"),
                    (wording.replace("independent", "real-world"), "explicit"),
                    ("Does AI increase investor confidence?", "explicit"), ("Does AI improve investor accuracy?", "explicit")))]
        original = deepcopy(claims)
        hints = duplicate_hints(claims)
        self.assertTrue(any(h["type"] == "exact_wording" and h["claim_ids"] == ["0", "1"] for h in hints))
        self.assertTrue(any(h["type"] == "possible_wording_overlap" for h in hints))
        self.assertFalse(any(h["claim_ids"] == ["3", "4"] for h in hints))
        self.assertEqual(claims, original)

    def test_drafts_stay_provisional_even_with_finalize_and_item_flags(self):
        result = apply_review(self.store, self.document())
        self.assertEqual(result["status"], "draft_saved")
        self.assertFalse(result["revision"]["approved"])
        self.assertTrue(all(i["review_status"] == "provisional" for i in result["revision"]["items"]))
        self.assertIsNone(self.store.get("analysis_reviewed", self.ident))
        self.assertEqual(source_catalog([self.bundle], self.store)["claims"], {})

    def test_approval_requires_name_attestations_item_approval_and_finalize(self):
        changes = [lambda d: d.update(reviewer=""), lambda d: d.update(finalize=False),
                   lambda d: d["attestations"].update(checked_evidence_and_attribution=False),
                   lambda d: d["items"][0].update(approved=False)]
        for change in changes:
            value = self.document()
            change(value)
            with self.subTest(value=value), self.assertRaises(ProcessingError):
                apply_review(self.store, value, approve=True)
        self.assertIsNone(self.store.get("analysis_reviewed", self.ident))

    def test_approval_keeps_distinct_status_original_completion_and_pending_novelty(self):
        reviewed = self.approve()
        self.assertTrue(usable_analysis(reviewed))
        self.assertEqual(reviewed["status"], REVIEWED_STATUS)
        self.assertEqual(reviewed["analysis_scope"], "researcher_reviewed_segments")
        self.assertEqual(reviewed["original_ai_analysis_status"], "completed")
        self.assertEqual(reviewed["literature_verification_status"], "not_performed")
        self.assertTrue(reviewed["researcher_review"]["approved_at"])
        self.assertEqual(latest_analysis(self.store, self.ident), reviewed)

    def test_edited_interpretation_requires_comment_and_preserves_original(self):
        value = self.document()
        gap = next(i for i in value["items"] if i["role"] == "gaps")
        original = deepcopy(gap["proposed"])
        gap["proposed"].update(question="Which conditions change investment accuracy separately from confidence?", kind="inferred")
        with self.assertRaisesRegex(ProcessingError, "explanation"):
            apply_review(self.store, value, approve=True)
        gap["comment"] = "Synthetic researcher narrows the question and corrects attribution."
        result = apply_review(self.store, value, approve=True)
        self.assertEqual(result["analysis"]["gaps"][0]["kind"], "inferred")
        source = next(c for c in self.bundle["claims"] if c["claim_id"] == gap["source_claim_ids"][0])
        self.assertEqual(source["original"], original)
        self.assertTrue(next(i for i in result["revision"]["items"] if i["role"] == "gaps")["changed_from_model"])

    def test_rejections_need_reason_and_remain_in_history(self):
        value = self.document()
        gap = next(i for i in value["items"] if i["role"] == "gaps")
        gap.update(decision="reject", approved=False)
        with self.assertRaisesRegex(ProcessingError, "Rejections require"):
            apply_review(self.store, value)
        gap["comment"] = "Synthetic rejection: insufficient semantic support."
        result = apply_review(self.store, value, approve=True)
        self.assertEqual(result["analysis"]["gaps"], [])
        self.assertTrue(any(i["decision"] == "reject" for i in self.store.events("segment_review_history", self.ident)[0]["items"]))

    def test_consolidation_preserves_all_selected_source_ids_and_originals(self):
        value = self.document()
        gaps = [i for i in value["items"] if i["role"] == "gaps"]
        gaps[0]["source_claim_ids"] += gaps[1]["source_claim_ids"]
        gaps[0]["comment"] = "Synthetic combined question for manual review, with both original sources retained."
        gaps[0]["proposed"]["evidence"] += gaps[1]["proposed"]["evidence"]
        result = apply_review(self.store, value, approve=True)
        self.assertEqual(len(result["analysis"]["gaps"]), 1)
        self.assertEqual(len(result["analysis"]["gaps"][0]["source_claim_ids"]), 2)
        self.assertEqual(len(result["analysis"]["gaps"][0]["evidence"]), 2)
        self.assertEqual(len([c for c in self.bundle["claims"] if c["role"] == "gaps"]), 2)

    def test_cannot_select_one_original_twice_or_merge_incompatible_roles(self):
        value = self.document()
        value["items"].append(deepcopy(value["items"][0]))
        with self.assertRaisesRegex(ProcessingError, "selected twice"):
            apply_review(self.store, value)
        value = self.document()
        value["items"][0]["source_claim_ids"] += next(i["source_claim_ids"] for i in value["items"] if i["role"] == "gaps")
        with self.assertRaisesRegex(ProcessingError, "same role"):
            apply_review(self.store, value)

    def test_exact_duplicate_questions_and_excess_selections_need_adjudication(self):
        ident, _ = self.multisegment()
        bundle = prepare_review(self.store, ident, segment_chars=1000)
        value = draft_document(bundle)
        value.update(finalize=True, reviewer="Synthetic duplicate adjudicator")
        value["attestations"] = {k: True for k in value["attestations"]}
        next(i for i in value["items"] if i["role"] == "research_objective").update(decision="select", approved=True)
        gaps = [i for i in value["items"] if i["role"] == "gaps"]
        for item in gaps[:2]:
            item.update(decision="select", approved=True)
        with self.assertRaisesRegex(ProcessingError, "duplicate question"):
            apply_review(self.store, value, approve=True)
        for item in gaps:
            item.update(decision="select", approved=True)
        with self.assertRaisesRegex(ProcessingError, "at most three gaps"):
            apply_review(self.store, value, approve=True)

    def test_unknown_source_id_and_wrong_source_bundle_are_rejected(self):
        value = self.document()
        value["items"][0]["source_claim_ids"] = ["invented-claim"]
        with self.assertRaisesRegex(ProcessingError, "unknown original"):
            apply_review(self.store, value)
        value = self.document()
        value["review_source_id"] = "unrelated-review-source"
        with self.assertRaisesRegex(ProcessingError, "persisted source bundle"):
            apply_review(self.store, value)

    def test_merged_report_prefers_selected_edit_over_redundant_pending_card(self):
        value = self.document()
        gaps = [i for i in value["items"] if i["role"] == "gaps"]
        gaps[0]["source_claim_ids"] += gaps[1]["source_claim_ids"]
        gaps[0]["proposed"]["question"] = "Synthetic consolidated interpretation for reviewer comparison?"
        gaps[0]["comment"] = "Two original formulations explicitly consolidated."
        result = apply_review(self.store, value, approve=True)
        report = render_segment_report(self.bundle, self.root / "merged.html", result["revision"]).read_text(encoding="utf-8")
        self.assertIn("Approved consolidated questions: 1", report)
        self.assertEqual(report.count('<b>Researcher approved</b>'), 3)  # Objective + two original source cards.

    def test_cli_does_not_publish_without_approval_flag(self):
        path = self.store.data_dir / "synthetic-approval-request.json"
        path.write_text(json.dumps(self.document()), encoding="utf-8")
        with patch("research.segment_review.ROOT", self.root), redirect_stdout(StringIO()) as output:
            result = main(["--data-dir", str(self.store.data_dir), "apply", "--file", str(path)])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue())["import_status"], "draft_saved")
        self.assertIsNone(self.store.get("analysis_reviewed", self.ident))

    def test_modified_quote_wrong_page_and_empty_evidence_block_approval(self):
        for passages in ([{"quote": "Fabricated phrase absent from the original page.", "page_number": 1}],
                         [{"quote": "Future research", "page_number": 99}], []):
            value = self.document()
            item = next(i for i in value["items"] if i["role"] == "gaps")
            item["proposed"]["evidence"] = passages
            item["comment"] = "Synthetic evidence edit."
            with self.subTest(passages=passages), self.assertRaisesRegex(ProcessingError, "located"):
                apply_review(self.store, value, approve=True)
        self.assertIsNone(self.store.get("analysis_reviewed", self.ident))

    def test_draft_reports_invalid_evidence_without_claiming_verification(self):
        value = self.document()
        item = next(i for i in value["items"] if i["role"] == "gaps")
        item["proposed"]["evidence"][0]["page_number"] = 99
        item["comment"] = "Unfinished synthetic page edit."
        result = apply_review(self.store, value)
        gap = next(i for i in result["revision"]["items"] if i["role"] == "gaps")
        self.assertEqual(gap["validated"]["evidence"][0]["validation_status"], "invalid_page")
        self.assertEqual(gap["review_status"], "provisional")

    def test_changed_source_pdf_invalidates_approval(self):
        path = self.store.local_path(self.bundle["pdf_path"])
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaisesRegex(ProcessingError, "changed"):
            apply_review(self.store, self.document(), approve=True)

    def test_changed_extraction_invalidates_preparation_and_approval(self):
        extracted = self.store.get("extraction", self.ident, self.bundle["extraction_version"], self.bundle["content_hash"])
        extracted["pages"][0]["printed_label"] = "modified label"
        self.store.put("extraction", self.ident, self.bundle["extraction_version"], self.bundle["content_hash"], extracted)
        with self.assertRaisesRegex(ProcessingError, "changed"):
            prepare_review(self.store, self.ident, segment_chars=12000)
        with self.assertRaisesRegex(ProcessingError, "changed"):
            apply_review(self.store, self.document(), approve=True)

    def test_field_wide_novelty_cannot_be_published(self):
        value = self.document()
        gap = next(i for i in value["items"] if i["role"] == "gaps")
        gap["proposed"]["reason_unanswered"] = "No prior studies exist in the entire field."
        gap["comment"] = "Synthetic unsupported assertion."
        with self.assertRaisesRegex(ProcessingError, "novelty"):
            apply_review(self.store, value, approve=True)

    def test_append_only_history_keeps_draft_approval_and_later_draft_distinct(self):
        first = apply_review(self.store, self.document())
        reviewed = self.approve()
        last = apply_review(self.store, self.document())
        history = self.store.events("segment_review_history", self.ident)
        self.assertEqual([h["approved"] for h in history], [False, True, False])
        self.assertEqual(len({h["revision_id"] for h in history}), 3)
        self.assertEqual(len(artifact_rows(self.store, "segment_review_draft", self.ident)), 3)
        self.assertNotEqual(first["revision"]["revision_id"], last["revision"]["revision_id"])
        self.assertEqual(latest_analysis(self.store, self.ident), reviewed)

    def test_pending_or_incomplete_review_is_excluded_from_synthesis(self):
        reviewed = self.approve()
        for change in (lambda a: a["researcher_review"].update(approved=False),
                       lambda a: a["gaps"][0].update(researcher_approved=False),
                       lambda a: a["research_objective"].update(review_revision_id="wrong"),
                       lambda a: a.update(researcher_review=None)):
            invalid = deepcopy(reviewed)
            change(invalid)
            self.assertFalse(usable_analysis(invalid))
            self.assertEqual(source_catalog([invalid], self.store)["claims"], {})

    def test_mixed_automated_reviewed_sources_support_downstream_synthesis(self):
        reviewed = self.approve()
        result = synthesize([self.analyses[0], reviewed], self.store)
        self.assertTrue(any(c["adequately_supported"] for c in result["candidates"]))
        papers = result["catalog"]["papers"]
        self.assertEqual(papers[self.ident]["analysis_status"], REVIEWED_STATUS)
        self.assertEqual(papers[paper_id(self.papers[0])]["analysis_status"], "analyzed")
        claims = [c for c in result["catalog"]["claims"].values() if c["paper_id"] == self.ident]
        self.assertTrue(all(c["researcher_approved"] for c in claims))
        run = build_run("Synthetic review only", self.store, [self.analyses[0], reviewed], max_verify=0)
        self.assertEqual(run["metrics"]["full_text_analyzed"], 1)
        self.assertEqual(run["metrics"]["researcher_reviewed_papers"], 1)
        self.assertTrue(all(v["status"] == "uncertain" for v in run["verification"].values()))
        report = render_report(run, self.root / "mixed-report.html").read_text(encoding="utf-8")
        self.assertIn(REVIEWED_STATUS, report)
        self.assertIn("Synthetic test reviewer", report)
        self.assertIn("Original AI analysis: completed", report)
        with ZipFile(export_workbook(run, self.root / "mixed.xlsx")) as workbook:
            self.assertIn(REVIEWED_STATUS.encode(), workbook.read("xl/worksheets/sheet1.xml"))
            self.assertIn(reviewed["researcher_review"]["revision_id"].encode(), workbook.read("xl/worksheets/sheet2.xml"))

    def test_two_reviewed_papers_support_semantic_synthesis_with_mocked_model(self):
        reviewed = self.approve()
        other = prepare_review(self.store, paper_id(self.papers[0]), segment_chars=12000)
        value = draft_document(other)
        value.update(finalize=True, reviewer="Synthetic second reviewer")
        value["attestations"] = {k: True for k in value["attestations"]}
        for item in value["items"]:
            if item["role"] in {"research_objective", "gaps"}:
                item.update(decision="select", approved=True)
        second = apply_review(self.store, value, approve=True)["analysis"]
        model = Mock(model="synthetic-synthesis")
        fixture = FixtureResearchModel()
        model.generate.side_effect = lambda version, instruction, payload, schema: {
            "candidates": fixture.generate(version, instruction, payload, schema)["candidates"][:1]}
        result = synthesize([reviewed, second], self.store, model=model)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertTrue(result["candidates"][0]["adequately_supported"])
        self.assertTrue(all(p["analysis_status"] == REVIEWED_STATUS for p in result["catalog"]["papers"].values()))
        model.generate.assert_called_once()

    def test_reviewed_answering_study_keeps_conservative_scope(self):
        self.approve()
        source = answering_source(self.papers[1], self.store)
        self.assertEqual(source["analysis_status"], REVIEWED_STATUS)
        self.assertEqual(source["scope"], "researcher_reviewed_segments")

    def test_browser_report_escapes_sources_and_labels_approvals_honestly(self):
        bundle = deepcopy(self.bundle)
        bundle["paper"]["title"] = '</script><img src=x onerror="alert(1)">'
        page = render_review_interface(bundle, draft_document(bundle), self.root / "review.html").read_text(encoding="utf-8")
        self.assertIn("\\u003c/script\\u003e", page)
        self.assertNotIn('<img src=x', page)
        self.assertIn("connect-src 'none'", page)
        self.assertNotIn("fetch(", page)
        self.assertIn("--approve-review", page)
        self.assertIn("No server", page)
        result = apply_review(self.store, self.document())
        report = render_segment_report(self.bundle, self.root / "report.html", result["revision"]).read_text(encoding="utf-8")
        self.assertIn("Provisional", report)
        self.assertIn("Not approved", report)
        self.assertNotIn('<b>Researcher approved</b>', report)
        approved = apply_review(self.store, self.document(), approve=True)
        report = render_segment_report(self.bundle, self.root / "approved.html", approved["revision"]).read_text(encoding="utf-8")
        self.assertIn('<b>Researcher approved</b>', report)
        self.assertIn("not automatically completed AI full-paper", report)

    def test_packet_exports_one_workbook_without_api_credentials_or_ledger_changes(self):
        ledger = self.store.data_dir / "live-budget.json"
        ledger.write_text('{"gemini_attempts":12}', encoding="utf-8")
        before = ledger.read_bytes()
        with patch("research.config.load_environment", side_effect=AssertionError("Credentials must not be loaded")):
            packet = export_review_packet(self.store, [self.ident], self.root / "reports", segment_chars=12000, excel=True)
        self.assertEqual(packet["api_requests"], 0)
        self.assertEqual(ledger.read_bytes(), before)
        self.assertEqual(len(list((self.root / "reports").glob("*.xlsx"))), 1)
        with ZipFile(packet["excel"]) as book:
            xml = book.read("xl/workbook.xml").decode()
            self.assertIn("Provisional segment claims", xml)
            self.assertIn("Segment provenance", xml)
        self.assertTrue(Path(packet["index"]).is_file())

    def test_cli_prepare_uses_local_store_and_preserves_previous_exports(self):
        with patch("research.segment_review.ROOT", self.root), redirect_stdout(StringIO()) as output:
            result = main(["--data-dir", str(self.store.data_dir), "prepare", "--all", "--segment-chars", "12000"])
        self.assertEqual(result, 0)
        packet = json.loads(output.getvalue())
        first = Path(packet["report"])
        before = first.read_bytes()
        with patch("research.segment_review.ROOT", self.root), redirect_stdout(StringIO()):
            self.assertEqual(main(["--data-dir", str(self.store.data_dir), "prepare", "--all", "--segment-chars", "12000"]), 0)
        self.assertEqual(first.read_bytes(), before)
        self.assertEqual(len(list((self.root / "reports" / "segment-review").iterdir())), 2)


if __name__ == "__main__":
    unittest.main()
