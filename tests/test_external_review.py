"""Offline external import, review, workspace isolation and reporting contracts."""

from contextlib import closing, redirect_stdout, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from analysis.external import EXTERNAL_VERSION, external_source, persist_import, read_document, validate_import
from analysis.review import apply_review, draft_document, prepare_review
from analysis.status import EXTERNAL_REVIEWED_STATUS, latest_analysis, usable_analysis
from analysis.synthesis import synthesize
from api.service import APIError, ResearchService
from processing.records import ProcessingError, ProcessingStore, digest
from processing.records import paper_from_dict, paper_id
from research.external_review import main
from external_fixtures import external_fixture


class ExternalReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        self.network = patch("socket.socket.connect", side_effect=AssertionError("No research network permitted"))
        self.network.start()
        self.addCleanup(self.network.stop)
        self.document, self.manifest = external_fixture(self.store)
        self.ident = self.document["papers"]["0"]["paper_id"]

    def import_drafts(self, **kwargs):
        return persist_import(self.store, self.document, self.manifest, **kwargs)

    def service(self):
        return ResearchService(self.store.data_dir, self.root / "reports", synthetic=True)

    def approval(self, bundle):
        doc = draft_document(bundle)
        doc.update(reviewer="Synthetic reviewer", finalize=True)
        doc["attestations"] = {k: True for k in doc["attestations"]}
        for item in doc["items"]:
            item.update(decision="select", approved=True)
        return doc

    def test_import_idempotent_no_completed_analyses_no_checkpoints(self):
        before = self.store.list_artifacts("acquisition"), self.store.list_artifacts("extraction")
        bundles = self.import_drafts()
        original = external_source(self.store, self.ident)
        self.import_drafts()
        self.assertEqual(original, external_source(self.store, self.ident))
        self.assertEqual(before, (self.store.list_artifacts("acquisition"), self.store.list_artifacts("extraction")))
        for kind in ("analysis", "analysis_reviewed", "analysis_segment", "segment_review_source"):
            self.assertEqual(self.store.list_artifacts(kind), [])
        self.assertEqual(len(bundles), 4)
        self.assertEqual(len(self.store.list_artifacts("external_review_import")), 1)
        self.assertFalse(usable_analysis(bundles[0]))
        self.assertIsNone(latest_analysis(self.store, self.ident))
        self.assertEqual(bundles[0]["original_segments"], [])

    def test_identity_hash_page_and_schema_failures_are_atomic(self):
        mutations = [lambda p: p.update(paper_id="paper-unknown"), lambda p: p.update(pdf_sha256="0" * 64),
                     lambda p: p.update(pdf_pages=2), lambda p: p.update(pdf_pages=True),
                     lambda p: p["analysis"].update(approved=True),
                     lambda p: p["analysis"].update(gaps=p["analysis"]["gaps"] * 4)]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                bad = deepcopy(self.document)
                mutate(bad["papers"]["3"])
                with self.assertRaises(ProcessingError):
                    persist_import(self.store, bad, self.manifest)
                self.assertEqual(self.store.list_artifacts("external_review_source"), [])

    def test_manifest_identity_and_missing_extraction_rejected(self):
        bad = deepcopy(self.manifest)
        bad["papers"][0]["title"] = "Changed source"
        with self.assertRaises(ProcessingError):
            validate_import(self.store, self.document, bad)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("DELETE FROM artifacts WHERE kind='extraction' AND paper_id=?", (self.ident,))
        with self.assertRaises(ProcessingError):
            self.import_drafts()

    def test_quarantine_preserves_invalid_claim_and_excludes_it_from_approval(self):
        bad = self.document["papers"]["3"]["analysis"]["limitations"][0]
        bad["evidence"][0]["quote"] = "Quotation absent from source"
        with self.assertRaises(ProcessingError):
            self.import_drafts()
        bundles = self.import_drafts(quarantine_invalid=True)
        bundle = bundles[-1]
        self.assertEqual(bundle["quarantined_claims"][0]["original"], bad)
        self.assertFalse(any(c["role"] == "limitations" for c in bundle["claims"]))
        doc = self.approval(bundle)
        doc["items"][0]["source_claim_ids"] = [bundle["quarantined_claims"][0]["claim_id"]]
        with self.assertRaisesRegex(ProcessingError, "unknown original"):
            apply_review(self.store, doc, approve=True)
        self.assertEqual(self.store.list_artifacts("analysis_reviewed"), [])

    def test_wrong_physical_page_and_missing_objective_evidence_block_import(self):
        self.document["papers"]["0"]["analysis"]["research_objective"]["evidence"][0]["page_number"] = 2
        with self.assertRaises(ProcessingError):
            self.import_drafts(quarantine_invalid=True)

    def test_storage_failure_rolls_back_the_entire_import(self):
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("CREATE TRIGGER fail_import BEFORE INSERT ON artifacts WHEN NEW.kind='external_review_import' BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.import_drafts()
        self.assertEqual(self.store.list_artifacts("external_review_source"), [])

    def test_wrong_origin_state_duplicate_ids_and_extraction_version_are_rejected(self):
        mutations = [lambda d: d.update(analysis_origin="Gemini"), lambda d: d.update(state="APPROVED"),
                     lambda d: d["papers"]["0"].update(extraction_version="different-version"),
                     lambda d: d["papers"].update(extra=deepcopy(d["papers"]["0"]))]
        for mutate in mutations:
            bad = deepcopy(self.document); mutate(bad)
            with self.assertRaises(ProcessingError):
                persist_import(self.store, bad, self.manifest)
        self.assertEqual(self.store.list_artifacts("external_review_source"), [])

    def test_source_changes_block_reopening_and_approval(self):
        bundle = self.import_drafts()[0]
        acquired = self.store.get("acquisition", self.ident)
        path = self.store.local_path(acquired["pdf_path"])
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaises(ProcessingError):
            prepare_review(self.store, self.ident)
        with self.assertRaises(ProcessingError):
            apply_review(self.store, self.approval(bundle), approve=True)

    def test_extraction_changes_block_review(self):
        self.import_drafts()
        e = self.store.get("extraction", self.ident)
        e["pages"][0]["text"] += "changed"
        self.store.put("extraction", self.ident, e["extraction_version"], e["content_hash"], e)
        with self.assertRaises(ProcessingError):
            external_source(self.store, self.ident)

    def test_approved_external_source_is_rechecked_before_cached_synthesis(self):
        bundle = self.import_drafts()[0]
        analysis = apply_review(self.store, self.approval(bundle), approve=True)["analysis"]
        synthesize([analysis], self.store)
        path = self.store.local_path(bundle["pdf_path"])
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaises(ProcessingError):
            synthesize([analysis], self.store)

    def test_draft_save_reload_edit_reject_history_and_provenance(self):
        self.import_drafts()
        service = self.service()
        review = service.review(self.ident)
        doc = review["document"]
        gap = next(i for i in doc["items"] if i["role"] == "gaps")
        gap["proposed"]["question"] = "Edited synthetic question?"
        gap.update(comment="Narrowed the research setting", decision="select")
        finding = next(i for i in doc["items"] if i["role"] == "main_findings")
        finding.update(decision="reject", comment="Insufficient interpretation")
        saved = service.save_review(self.ident, {"document": doc, "base_revision": None})
        reloaded = self.service().review(self.ident)
        self.assertEqual(doc, reloaded["document"])
        self.assertFalse(reloaded["finalized"])
        self.assertEqual(len(service.history(self.ident)), 1)
        with self.assertRaises(APIError):
            service.save_review(self.ident, {"document": doc, "base_revision": None})
        self.assertTrue(saved["revision_id"])
        self.assertEqual(external_source(self.store, self.ident)["original_external_record"], self.document["papers"]["0"])

    def test_all_approval_gates_are_preserved(self):
        bundle = self.import_drafts()[0]
        doc = self.approval(bundle)
        mutations = [lambda d: d.update(finalize=False), lambda d: d.update(reviewer=""),
                     lambda d: d["attestations"].update(checked_pdf_identity=False),
                     lambda d: d["attestations"].update(checked_evidence_and_attribution=False),
                     lambda d: d["attestations"].update(understood_literature_verification_pending=False),
                     lambda d: d["items"][0].update(approved=False),
                     lambda d: d["items"][0]["proposed"]["evidence"][0].update(page_number=2)]
        for mutate in mutations:
            bad = deepcopy(doc); mutate(bad)
            with self.assertRaises(ProcessingError):
                apply_review(self.store, bad, approve=True)
        self.assertEqual(self.store.list_artifacts("analysis_reviewed"), [])
        saved = apply_review(self.store, doc, approve=False)
        self.assertFalse(saved["revision"]["approved"])
        self.assertIsNone(latest_analysis(self.store, self.ident))

    def test_merging_requires_comment_and_preserves_source_ids_and_evidence(self):
        analysis = self.document["papers"]["0"]["analysis"]
        analysis["gaps"].append({**deepcopy(analysis["gaps"][0]), "question": "Another synthetic question?"})
        bundle = self.import_drafts()[0]
        doc = self.approval(bundle)
        gaps = [i for i in doc["items"] if i["role"] == "gaps"]
        gaps[0]["source_claim_ids"] += gaps[1]["source_claim_ids"]
        gaps[0]["proposed"]["question"] = "Consolidated synthetic question?"
        gaps[1].update(decision="reject", comment="Consolidated with first question")
        with self.assertRaises(ProcessingError):
            apply_review(self.store, doc, approve=True)
        gaps[0]["comment"] = "Same research setting; retained original supporting passage"
        result = apply_review(self.store, doc, approve=True)["analysis"]
        self.assertEqual(len(result["gaps"]), 1)
        self.assertEqual(len(result["gaps"][0]["source_claim_ids"]), 2)
        self.assertEqual(result["status"], EXTERNAL_REVIEWED_STATUS)
        self.assertTrue(usable_analysis(result))
        self.assertEqual(result["provenance"]["kind"], "external_chatgpt_draft")
        self.assertFalse(self.store.list_artifacts("analysis"))

    def test_approved_sources_enter_synthesis_without_external_directions(self):
        bundles = self.import_drafts()
        self.assertEqual(synthesize(bundles, self.store)["candidates"], [])
        analyses = [apply_review(self.store, self.approval(b), approve=True)["analysis"] for b in bundles[:2]]
        one = synthesize(analyses[:1], self.store)
        self.assertFalse(one["candidates"][0]["adequately_supported"])
        combined = synthesize(analyses, self.store)
        self.assertEqual(len(combined["candidates"][0]["source_paper_ids"]), 2)
        self.assertTrue(combined["candidates"][0]["adequately_supported"])
        self.assertEqual(combined["candidates"][0]["verification_status"], "uncertain")
        self.assertNotIn("UNVALIDATED DIRECTION", json.dumps(combined))
        self.assertTrue(all(p["provenance"]["kind"] == "external_chatgpt_draft" for p in combined["catalog"]["papers"].values()))

    def test_dashboard_counts_reports_and_workspace_isolation(self):
        bundles = self.import_drafts()
        service = self.service()
        counts = service.dashboard()["counts"]
        self.assertEqual((counts["papers_discovered"], counts["acquired_pdfs"], counts["papers_with_external_drafts"]), (4, 4, 4))
        self.assertEqual((counts["papers_analyzed"], counts["papers_with_segments"], counts["approved_questions"]), (0, 0, 0))
        self.assertEqual(counts["candidate_questions"], 4)
        self.assertEqual(service.paper(self.ident)["analysis_status"], "external_draft")
        report = service.generate_report({"excel": True})
        run = json.loads((service.report_file(report["report_id"], "html").parent / "review-run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["metrics"]["provisional_segment_questions"], 0)
        self.assertEqual(run["metrics"]["provisional_external_questions"], 4)
        html = service.report_file(report["report_id"], "html").read_text(encoding="utf-8")
        self.assertIn("External ChatGPT-assisted draft", html)
        with ZipFile(service.report_file(report["report_id"], "excel")) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn("External AI provenance", archive.read("xl/workbook.xml").decode())
            self.assertIn("Pending; literature verification not performed", "".join(archive.read(n).decode() for n in archive.namelist() if n.endswith('.xml')))
        other = ProcessingStore(self.root / "other/discovery.sqlite3", self.root / "other")
        isolated = ResearchService(other.data_dir, service.reports_dir, synthetic=True)
        self.assertEqual(isolated.papers(), [])
        self.assertEqual(isolated.reports(), [])
        with self.assertRaises(APIError):
            isolated.review(self.ident)
        with self.assertRaises(APIError):
            ResearchService(self.store.data_dir, service.reports_dir, synthetic=False)
        apply_review(self.store, self.approval(bundles[0]), approve=True)
        later = service.generate_report({"excel": True})
        self.assertEqual(service.dashboard()["counts"]["reviewed_papers"], 1)
        self.assertEqual(service.report_file(report["report_id"], "html").read_text(encoding="utf-8"), html)
        later_html = service.report_file(later["report_id"], "html").read_text(encoding="utf-8")
        self.assertIn("researcher reviewed", later_html)
        self.assertEqual(service.opportunities()["opportunities"], [])

    def test_new_import_retains_prior_review_and_original_version(self):
        first = self.import_drafts()[0]
        approved = apply_review(self.store, self.approval(first), approve=True)["analysis"]
        self.document["papers"]["0"]["analysis"]["gaps"][0]["question"] = "Revised source question?"
        second = self.import_drafts()[0]
        self.assertNotEqual(first["review_source_id"], second["review_source_id"])
        self.assertEqual(first["review_source_id"], external_source(self.store, self.ident, first["review_source_id"])["review_source_id"])
        self.assertEqual(latest_analysis(self.store, self.ident), approved)
        result = self.service().review(self.ident)
        self.assertFalse(result["finalized"])
        self.assertEqual(result["approved_analysis"], approved)

    def test_manifest_workspace_excludes_older_discovery_records_and_reports(self):
        self.import_drafts()
        unrelated = {"title": "SYNTHETIC unrelated older discovery", "year": 2020, "publication_status": ["synthetic_fixture"]}
        self.store.export({"papers": [unrelated]}, self.store.data_dir / "discovery.json")
        self.assertEqual(len(self.service().papers()), 5)
        ids = [p["paper_id"] for p in self.document["papers"].values()]
        selected = ResearchService(self.store.data_dir, self.root / "reports", synthetic=True, paper_ids=ids)
        self.assertEqual(len(selected.papers()), 4)
        self.assertNotEqual(selected.source_id, self.service().source_id)
        with self.assertRaises(APIError):
            selected.review(paper_id(paper_from_dict(unrelated)))
        report = selected.generate_report({"excel": True})
        self.assertEqual(report["paper_count"], 4)
        self.assertEqual(len(self.service().papers()), 5)
        with self.assertRaises(APIError):
            ResearchService(self.store.data_dir, self.root / "reports", synthetic=True, paper_ids=[ids[0], ids[0]])

    def test_cli_validate_readonly_import_and_bad_json(self):
        draft_path, manifest_path = self.root / "drafts.json", self.root / "papers.json"
        draft_path.write_text(json.dumps(self.document), encoding="utf-8")
        manifest_path.write_text(json.dumps(self.manifest), encoding="utf-8")
        args = ["--data-dir", str(self.store.data_dir), "--papers", str(manifest_path), "--drafts", str(draft_path)]
        before = digest(self.store.path.read_bytes())
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(["validate", *args]), 0)
            self.assertEqual(digest(self.store.path.read_bytes()), before)
            self.assertEqual(main(["import", *args]), 0)
        draft_path.write_text('{"papers": {}, "papers": {}}', encoding="utf-8")
        with self.assertRaises(ProcessingError):
            read_document(draft_path)


if __name__ == "__main__":
    unittest.main()
