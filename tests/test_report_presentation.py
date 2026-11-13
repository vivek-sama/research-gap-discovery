"""Presentation contracts for immutable saved snapshots, not new research analysis."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from api.service import ResearchService
from processing.records import ProcessingStore
from reporting.research_report import report_document, standalone_html
from dashboard_fixtures import populate_dashboard, QUOTE


class ReportPresentationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        self.ids = populate_dashboard(self.store)
        self.service = ResearchService(self.store.data_dir, self.root / "reports", synthetic=True, segment_chars=1000)
        for target in ("socket.socket.connect", "discovery.transport.Transport.request", "processing.acquisition.PublicPDFDownloader.download"):
            patcher = patch(target, side_effect=AssertionError("Report presentation must remain offline"))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.report = self.service.generate_report({"excel": True})
        self.path = self.service.report_file(self.report["report_id"], "html").parent
        self.run = json.loads((self.path / "review-run.json").read_text(encoding="utf-8"))

    def document(self):
        return self.service.report_view(self.report["report_id"])["document"]

    def test_report_has_actual_snapshot_counts_and_no_final_conclusions(self):
        doc = self.document()
        self.assertEqual(doc["counts"]["papers"], 2)
        self.assertEqual(doc["counts"]["acquired_pdfs"], 2)
        self.assertEqual(doc["counts"]["saved_segments"], 4)
        self.assertEqual(doc["counts"]["segment_papers"], 1)
        self.assertEqual(doc["counts"]["original_question_formulations"], 5)
        self.assertEqual(doc["counts"]["approved_questions"], 0)
        self.assertEqual(doc["counts"]["completed_ai_papers"], 0)
        self.assertEqual(doc["state"], "Research review in progress")
        self.assertTrue(any("No final researcher-approved conclusions" in s for s in doc["summary"]))
        self.assertEqual(doc["opportunities"], [])

    def test_provisional_questions_preserve_quotations_physical_pages_and_attribution(self):
        doc = self.document()
        self.assertEqual(len(doc["questions"]), 5)
        self.assertTrue(all(q["review_label"] == "Provisional interpretation" for q in doc["questions"]))
        self.assertTrue(all(q["evidence"][0]["quote"] == QUOTE for q in doc["questions"]))
        self.assertEqual({q["evidence"][0]["page_number"] for q in doc["questions"]}, {1, 2, 3, 4})
        self.assertEqual({q["attribution"] for q in doc["questions"]}, {"Author-stated candidate", "Inferred interpretation"})

    def test_missing_analysis_does_not_acquire_manufactured_findings(self):
        doc = self.document()
        missing = next(p for p in doc["papers"] if p["paper_id"] == self.ids[1])
        self.assertEqual(missing["status"], "Analysis not available")
        self.assertIn("no saved findings or questions", missing["note"])
        self.assertFalse(any(e["paper_id"] == self.ids[1] for e in doc["findings"] + doc["questions"]))

    def test_technical_audit_is_collapsed_and_only_inside_appendix(self):
        doc = self.document()
        html = standalone_html(doc)
        primary, appendix = html.split('<details class="technical-appendix">', 1)
        source = next(b for b in self.run["segment_reviews"] if b["claims"])
        for sensitive_detail in (source["content_hash"], source["extraction_version"], source["pdf_path"], source["source_checkpoint_version"]):
            self.assertNotIn(sensitive_detail, primary)
            self.assertIn(sensitive_detail, appendix)
        self.assertNotIn('<details class="technical-appendix" open', html)
        self.assertNotIn("<pre>", html)

    def test_projection_does_not_mutate_input_or_lookup_live_reviews(self):
        before = deepcopy(self.run)
        report_document(self.run)
        self.assertEqual(self.run, before)
        old = self.document()
        review = self.service.review(self.ids[0])
        doc = review["document"]
        doc.update(finalize=True, reviewer="Synthetic report reviewer")
        doc["attestations"] = {k: True for k in doc["attestations"]}
        for role in ("research_objective", "gaps"):
            next(i for i in doc["items"] if i["role"] == role).update(decision="select", approved=True)
        self.service.save_review(self.ids[0], {"document": doc, "base_revision": review["revision_id"], "confirm_final_approval": True}, approve=True)
        self.assertEqual(self.document(), old)
        new = self.service.generate_report({"excel": False})
        new_doc = self.service.report_view(new["report_id"])["document"]
        self.assertEqual(new_doc["counts"]["approved_questions"], 1)
        self.assertEqual(sum(q["approved"] for q in new_doc["questions"]), 1)
        self.assertEqual(new_doc["counts"]["completed_ai_papers"], 0)
        self.assertEqual(new_doc["state"], "Researcher-reviewed interpretations available")

    def test_viewing_exporting_and_listing_leave_database_and_original_files_unchanged(self):
        db = self.store.path.read_bytes()
        files = {p: p.read_bytes() for p in self.path.iterdir() if p.is_file()}
        for _ in range(2):
            self.service.reports()
            self.document()
            self.service.report_html(self.report["report_id"])
        self.assertEqual(self.store.path.read_bytes(), db)
        self.assertTrue(all(p.read_bytes() == value for p, value in files.items()))

    def test_duplicate_versions_get_matching_content_signature_without_deletion(self):
        old = self.report
        new = self.service.generate_report({"excel": False})
        self.assertEqual(old["history_group"], new["history_group"])
        self.assertEqual(old["content_signature"], new["content_signature"])
        self.assertEqual(len(self.service.reports()), 2)
        self.assertTrue(self.service.report_file(old["report_id"], "html").is_file())

    def test_kinds_distinguish_technical_evaluation_and_synthetic_material(self):
        self.assertEqual(self.document()["kind"], "synthetic")
        value = deepcopy(self.run)
        value["synthetic"] = False
        doc = report_document(value)
        self.assertEqual(doc["kind"], "technical")
        self.assertIn("technical evaluation", doc["title"])
        self.assertNotIn("SYNTHETIC DEMONSTRATION", standalone_html(doc))

    def test_escaping_covers_titles_questions_notes_and_audit_fields(self):
        value = deepcopy(self.run)
        attack = '<script>alert("synthetic")</script>'
        value["papers"][0]["title"] = attack
        source = next(b for b in value["segment_reviews"] if b["claims"])
        source["claims"][0]["original"]["text"] = attack
        source["warnings"] = [attack]
        html = standalone_html(report_document(value))
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_export_is_self_contained_printable_and_preserves_excel(self):
        html = self.service.report_html(self.report["report_id"]).decode()
        for required in ("<style>", "@media print", "@page", "break-inside:avoid", "Executive summary", "Methodology", "Limitations", "Physical PDF page"):
            self.assertIn(required, html)
        for external_dependency in ("127.0.0.1", "localhost", '<script', '<link', '<iframe', '<img'):
            self.assertNotIn(external_dependency, html)
        self.assertTrue(self.service.report_file(self.report["report_id"], "excel").read_bytes().startswith(b"PK"))


if __name__ == "__main__":
    unittest.main()
