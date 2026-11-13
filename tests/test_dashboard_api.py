"""Local HTTP/API integration with synthetic sources; no research provider calls."""

from contextlib import closing
from copy import deepcopy
import http.client
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from api.server import LocalServer, MAX_BODY
from api.service import APIError, ResearchService
from processing.records import ProcessingStore
from dashboard_fixtures import populate_dashboard


class DashboardAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        self.ids = populate_dashboard(self.store)
        self.service = ResearchService(self.store.data_dir, self.root / "reports", synthetic=True, segment_chars=1000)
        self.dist = self.root / "frontend/dist"
        self.dist.mkdir(parents=True)
        (self.dist / "index.html").write_text("<!doctype html><title>Synthetic dashboard build</title>", encoding="utf-8")
        self.server = LocalServer(self.service, 0, self.dist)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.origin = self.server.origin
        self.token = self.server.csrf_token
        for target in ("discovery.transport.Transport.request", "processing.acquisition.PublicPDFDownloader.download"):
            patcher = patch(target, side_effect=AssertionError("Dashboard must not call external research services"))
            patcher.start()
            self.addCleanup(patcher.stop)
        original = socket.socket.connect
        def loopback_only(sock, address):
            if not isinstance(address, tuple) or address[0] != "127.0.0.1":
                raise AssertionError("Dashboard attempted an external network connection")
            return original(sock, address)
        patcher = patch("socket.socket.connect", loopback_only)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def call(self, path, body=None, *, headers=None, raw=None, method=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        request_headers = {}
        if body is not None or raw is not None:
            request_headers = {"Origin": self.origin, "Content-Type": "application/json", "X-Research-CSRF": self.token}
        request_headers.update(headers or {})
        value = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        connection.request(method or ("POST" if value is not None else "GET"), path, body=value, headers=request_headers)
        response = connection.getresponse()
        result = response.read()
        status = response.status
        returned_headers = dict(response.getheaders())
        connection.close()
        if "application/json" in returned_headers.get("Content-Type", ""):
            result = json.loads(result)
        return status, result, returned_headers

    def review(self):
        return self.call(f"/api/papers/{self.ids[0]}/review")[1]

    def approval(self):
        review = self.review()
        doc = deepcopy(review["document"])
        doc.update(finalize=True, reviewer="Synthetic API reviewer")
        doc["attestations"] = {k: True for k in doc["attestations"]}
        for role in ("research_objective", "gaps"):
            next(i for i in doc["items"] if i["role"] == role).update(decision="select", approved=True)
        return {"document": doc, "base_revision": review["revision_id"], "confirm_final_approval": True}

    def test_actual_contract_counts_from_saved_synthetic_segments(self):
        status, value, _ = self.call("/api/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual(value["counts"], {"papers_discovered": 2, "acquired_pdfs": 2, "papers_analyzed": 0, "papers_with_segments": 1, "papers_with_external_drafts": 0,
            "candidate_questions": 5, "awaiting_review": 5, "approved_questions": 0, "reviewed_papers": 0})
        self.assertEqual(value["source"]["kind"], "synthetic")

    def test_missing_analysis_keeps_pdf_and_has_no_invented_findings(self):
        status, value, _ = self.call(f"/api/papers/{self.ids[1]}")
        self.assertEqual(status, 200)
        self.assertTrue(value["pdf_available"])
        self.assertEqual(value["question_count"], 0)
        self.assertIsNone(value["review"]["document"])
        self.assertEqual(value["review"]["bundle"]["claims"], [])

    def test_real_source_refuses_synthetic_records(self):
        with self.assertRaisesRegex(APIError, "synthetic"):
            ResearchService(self.store.data_dir, self.root / "reports")

    def test_session_exposes_only_local_csrf_and_source_settings(self):
        status, value, headers = self.call("/api/session")
        self.assertEqual(status, 200)
        self.assertEqual(set(value), {"csrf_token", "source", "settings"})
        self.assertFalse(value["settings"]["external_requests"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_dashboard_pages_and_history_do_not_spend_or_load_credentials(self):
        ledger = self.store.data_dir / "live-budget.json"
        ledger.write_bytes(b'{"gemini_attempts":12}')
        original = ledger.read_bytes()
        with patch("research.config.load_environment", side_effect=AssertionError("No credentials should be loaded")):
            for path in ("/api/session", "/api/dashboard", "/api/papers", "/api/questions", "/api/opportunities", "/api/reports",
                         f"/api/papers/{self.ids[0]}/analysis", f"/api/papers/{self.ids[0]}/history"):
                with self.subTest(path=path):
                    self.assertEqual(self.call(path)[0], 200)
        self.assertEqual(ledger.read_bytes(), original)

    def test_save_and_reload_draft_preserves_history_without_approval(self):
        review = self.review()
        doc = review["document"]
        gap = next(i for i in doc["items"] if i["role"] == "gaps")
        gap["decision"] = "select"
        status, saved, _ = self.call(f"/api/papers/{self.ids[0]}/review/draft", {"document": doc, "base_revision": None})
        self.assertEqual(status, 200)
        self.assertFalse(saved["finalized"])
        self.assertEqual(self.review()["document"], doc)
        self.assertIsNone(self.store.get("analysis_reviewed", self.ids[0]))
        self.assertEqual(len(self.service.history(self.ids[0])), 1)

    def test_edit_is_retained_separately_from_original_checkpoint(self):
        review = self.review()
        original = deepcopy(review["bundle"]["original_segments"])
        doc = review["document"]
        gap = next(i for i in doc["items"] if i["role"] == "gaps")
        gap["proposed"].update(question="Synthetic edited research question?", kind="inferred")
        gap["comment"] = "Synthetic researcher narrowed the interpretation."
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/draft", {"document": doc, "base_revision": None})[0], 200)
        saved = self.review()
        self.assertEqual(saved["bundle"]["original_segments"], original)
        self.assertEqual(next(i for i in saved["document"]["items"] if i["role"] == "gaps")["proposed"]["question"], "Synthetic edited research question?")

    def test_substantive_edits_and_rejections_need_explanations(self):
        for change in ("edit", "reject"):
            doc = self.review()["document"]
            gap = next(i for i in doc["items"] if i["role"] == "gaps")
            if change == "edit":
                gap["proposed"]["question"] = "Synthetic changed interpretation?"
            else:
                gap["decision"] = "reject"
            status, value, _ = self.call(f"/api/papers/{self.ids[0]}/review/draft", {"document": doc, "base_revision": None})
            self.assertEqual(status, 422)
            self.assertTrue("explanation" in value["error"] or "reason" in value["error"])

    def test_merge_preserves_source_ids_evidence_and_all_originals(self):
        review = self.review()
        doc = review["document"]
        gaps = [i for i in doc["items"] if i["role"] == "gaps"]
        first, second = gaps[0], gaps[2]
        first["source_claim_ids"] += second["source_claim_ids"]
        first["proposed"]["evidence"] += second["proposed"]["evidence"]
        first.update(decision="select", comment="Synthetic consolidation with both source contexts preserved.")
        doc["items"].remove(second)
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/draft", {"document": doc, "base_revision": None})[0], 200)
        saved = self.review()
        merged = next(i for i in saved["document"]["items"] if len(i["source_claim_ids"]) == 2)
        self.assertEqual(len(merged["proposed"]["evidence"]), 2)
        self.assertEqual(saved["bundle"]["original_segments"], review["bundle"]["original_segments"])

    def test_optimistic_revision_conflicts_do_not_overwrite_newer_draft(self):
        doc = self.review()["document"]
        path = f"/api/papers/{self.ids[0]}/review/draft"
        self.assertEqual(self.call(path, {"document": doc, "base_revision": None})[0], 200)
        status, value, _ = self.call(path, {"document": doc, "base_revision": None})
        self.assertEqual(status, 409)
        self.assertIn("newer review", value["error"])
        self.assertEqual(len(self.service.history(self.ids[0])), 1)

    def test_draft_route_cannot_publish_final_approval(self):
        body = self.approval()
        body.pop("confirm_final_approval")
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/draft", body)[0], 422)
        self.assertIsNone(self.store.get("analysis_reviewed", self.ids[0]))

    def test_final_approval_requires_explicit_request_name_and_each_approval(self):
        for edit in (lambda b: b.update(confirm_final_approval=False), lambda b: b["document"].update(reviewer=""),
                     lambda b: b["document"]["items"][0].update(approved=False),
                     lambda b: b["document"]["attestations"].update(checked_pdf_identity=False)):
            body = self.approval()
            edit(body)
            self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/finalize", body)[0], 422)
        self.assertIsNone(self.store.get("analysis_reviewed", self.ids[0]))

    def test_synthetic_final_approval_preserves_distinct_status(self):
        status, saved, _ = self.call(f"/api/papers/{self.ids[0]}/review/finalize", self.approval())
        self.assertEqual(status, 200)
        self.assertTrue(saved["finalized"])
        self.assertEqual(saved["status"], "researcher_reviewed_from_segment_results")
        self.assertTrue(self.review()["finalized"])
        counts = self.service.dashboard()["counts"]
        self.assertEqual(counts["approved_questions"], 1)
        self.assertEqual(counts["reviewed_papers"], 1)
        self.assertIsNone(self.store.get("analysis", self.ids[0]))

    def test_later_draft_does_not_hide_an_earlier_published_question(self):
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/finalize", self.approval())[0], 200)
        saved = self.review()
        doc = saved["document"]
        doc["finalize"] = False
        doc["items"][0]["approved"] = False
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/draft", {"document": doc, "base_revision": saved["revision_id"]})[0], 200)
        questions = self.call("/api/questions")[1]["questions"]
        published = [q for q in questions if q.get("published_version")]
        self.assertEqual(len(published), 1)
        self.assertTrue(published[0]["researcher_approved"])
        self.assertEqual(len([q for q in questions if not q["researcher_approved"]]), 5)

    def test_partial_storage_failure_never_appears_as_published_analysis(self):
        original = self.store.put
        def fail_publish(kind, *args, **kwargs):
            if kind == "analysis_reviewed":
                raise sqlite3.OperationalError("Synthetic interrupted final write")
            return original(kind, *args, **kwargs)
        with patch.object(self.service.store, "put", side_effect=fail_publish):
            self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/finalize", self.approval())[0], 503)
        self.assertFalse(self.review()["finalized"])
        self.assertEqual(self.service.dashboard()["counts"]["approved_questions"], 0)
        self.assertFalse(any(q["researcher_approved"] for q in self.service.questions()["questions"]))

    def test_draft_confirmations_are_strict_bools_from_the_engine_contract(self):
        doc = self.review()["document"]
        doc["attestations"]["checked_pdf_identity"] = "true"
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/draft", {"document": doc, "base_revision": None})[0], 422)

    def test_saved_cross_paper_opportunities_keep_existing_scores_and_evidence(self):
        from research.demo import prepare_demo
        from research.workflow import build_run
        store = ProcessingStore(self.root / "other/discovery.sqlite3", self.root / "other")
        _, analyses = prepare_demo(store)
        run = build_run("Synthetic opportunity fixture", store, analyses[:2], max_verify=0, synthetic=True)
        original = self.server.service
        self.server.service = ResearchService(store.data_dir, self.root / "other-reports", synthetic=True)
        try:
            status, value, _ = self.call("/api/opportunities")
            self.assertEqual(status, 200)
            self.assertEqual(len(value["opportunities"]), 1)
            candidate = value["opportunities"][0]
            self.assertEqual(len(candidate["source_paper_ids"]), 2)
            ranking = next(r for r in run["rankings"] if r["candidate_id"] == candidate["candidate_id"])
            self.assertEqual(candidate["ranking"]["scores"], ranking["scores"])
            self.assertTrue(candidate["supporting_evidence"])
        finally:
            self.server.service = original

    def test_report_source_modes_cannot_be_mixed_by_manifest_edit(self):
        report = self.service.generate_report({"excel": False})
        path = self.service.report_file(report["report_id"], "html").parent / "review-run.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["synthetic"] = False
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(self.call("/api/reports")[1], [])

    def test_final_approval_enforces_maximum_three_questions(self):
        body = self.approval()
        for item in body["document"]["items"]:
            if item["role"] == "gaps":
                item.update(decision="select", approved=True)
        status, value, _ = self.call(f"/api/papers/{self.ids[0]}/review/finalize", body)
        self.assertEqual(status, 422)
        self.assertIn("three", value["error"])

    def test_invalid_quotation_or_page_cannot_be_approved(self):
        for change in ({"page_number": 99}, {"quote": "A fabricated quotation absent from the source."}):
            body = self.approval()
            gap = next(i for i in body["document"]["items"] if i["role"] == "gaps")
            gap["proposed"]["evidence"][0].update(change)
            gap["comment"] = "Synthetic evidence edit for integrity test."
            status, value, _ = self.call(f"/api/papers/{self.ids[0]}/review/finalize", body)
            self.assertEqual(status, 422)
            self.assertIn("located", value["error"])

    def test_evidence_preview_checks_without_saving_or_approving(self):
        quote = self.review()["document"]["items"][0]["proposed"]["evidence"][0]
        good = self.call(f"/api/papers/{self.ids[0]}/evidence/validate", {"evidence": [quote]})[1]
        bad = self.call(f"/api/papers/{self.ids[0]}/evidence/validate", {"evidence": [{**quote, "page_number": 99}]})[1]
        self.assertEqual(good["evidence"][0]["validation_status"], "verified_quote")
        self.assertEqual(bad["evidence"][0]["validation_status"], "invalid_page")
        self.assertEqual(self.service.history(self.ids[0]), [])

    def test_page_text_includes_exact_highlight_and_physical_number(self):
        quote = self.review()["document"]["items"][0]["proposed"]["evidence"][0]
        from urllib.parse import quote as encode
        status, value, _ = self.call(f"/api/papers/{self.ids[0]}/pages/1?quote={encode(quote['quote'])}")
        self.assertEqual(status, 200)
        left, right = value["highlight"]
        self.assertEqual(" ".join(value["text"][left:right].split()), quote["quote"])
        self.assertEqual(value["page_number"], 1)

    def test_missing_pdf_page_returns_helpful_not_found(self):
        status, value, _ = self.call(f"/api/papers/{self.ids[0]}/pages/999")
        self.assertEqual(status, 404)
        self.assertIn("physical PDF page", value["error"])

    def test_pdf_is_verified_and_supports_native_viewer_byte_ranges(self):
        path = f"/api/papers/{self.ids[0]}/pdf"
        status, full, _ = self.call(path)
        self.assertEqual(status, 200)
        self.assertTrue(full.startswith(b"%PDF-"))
        status, part, headers = self.call(path, headers={"Range": "bytes=0-4"})
        self.assertEqual(status, 206)
        self.assertEqual(part, b"%PDF-")
        self.assertTrue(headers["Content-Range"].startswith("bytes 0-4/"))
        self.assertEqual(self.call(path, headers={"Range": "bytes=99999999-"})[0], 416)

    def test_changed_pdf_and_path_traversal_cannot_expose_files(self):
        path = self.service.pdf(self.ids[0])
        path.write_bytes(path.read_bytes() + b"changed")
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/pdf")[0], 409)
        for name in ("/.env", "/%2e%2e/.env", "/assets/%2e%2e/.env", "/api/papers/../../.env/pdf", "/api/files?path=.env"):
            with self.subTest(name=name):
                self.assertIn(self.call(name)[0], {400, 404})

    def test_unknown_paper_and_arbitrary_filesystem_query_are_rejected(self):
        self.assertEqual(self.call("/api/papers/paper-" + "0" * 32 + "/pdf")[0], 404)
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/pdf?path=C:/Windows/win.ini")[0], 400)

    def test_cross_origin_and_dns_rebinding_requests_are_blocked(self):
        for headers in ({"Origin": "https://unrelated.example"}, {"Origin": "null"}, {"Host": "unrelated.example"}, {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                self.assertEqual(self.call("/api/session", headers=headers)[0], 403)
        self.assertEqual(self.call("/api/session", method="OPTIONS")[0], 403)

    def test_mutations_require_origin_json_and_session_token(self):
        doc = self.review()["document"]
        for headers in ({"Origin": ""}, {"X-Research-CSRF": "invalid"}, {"Content-Type": "text/plain"}):
            self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/draft", {"document": doc, "base_revision": None}, headers=headers)[0], 403)
        self.assertEqual(self.service.history(self.ids[0]), [])

    def test_strict_json_body_rejects_unknown_flags_and_non_json_values(self):
        path = f"/api/papers/{self.ids[0]}/review/draft"
        doc = self.review()["document"]
        self.assertEqual(self.call(path, {"document": doc, "base_revision": None, "approved": True})[0], 422)
        for raw in (b'{}{}', b'{"document":null,"document":{}}', b'{"x":NaN}'):
            self.assertEqual(self.call(path, raw=raw)[0], 400)
        for _ in range(3):  # Windows must receive the rejection, not a connection reset.
            self.assertEqual(self.call(path, raw=b"x" * (MAX_BODY + 1))[0], 413)
        self.assertEqual(self.service.history(self.ids[0]), [])

    def test_no_raw_or_forged_provenance_fields_are_accepted(self):
        body = self.approval()
        body["document"]["items"][0]["researcher_approved"] = True
        self.assertEqual(self.call(f"/api/papers/{self.ids[0]}/review/finalize", body)[0], 422)

    def test_existing_opportunities_are_not_fabricated(self):
        value = self.call("/api/opportunities")[1]
        self.assertEqual(value["opportunities"], [])

    def test_report_generation_uses_existing_modules_and_separates_synthetic_mode(self):
        status, report, _ = self.call("/api/reports", {"excel": True})
        self.assertEqual(status, 201)
        self.assertEqual(report["source"]["kind"], "synthetic")
        html_status, html, headers = self.call(report["html_url"])
        self.assertEqual(html_status, 200)
        self.assertIn(b"SYNTHETIC DEMONSTRATION", html)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.call(report["excel_url"])[0], 200)
        self.assertEqual(len(self.call("/api/reports")[1]), 1)
        first = self.service.report_file(report["report_id"], "html").read_bytes()
        self.assertEqual(self.call("/api/reports", {"excel": False})[0], 201)
        self.assertEqual(self.service.report_file(report["report_id"], "html").read_bytes(), first)

    def test_reports_without_matching_saved_source_provenance_are_not_served(self):
        path = self.root / "reports/unrelated/research-report.html"
        path.parent.mkdir(parents=True)
        path.write_text("Unrelated private report", encoding="utf-8")
        self.assertEqual(self.call("/api/reports")[1], [])
        self.assertEqual(self.call("/api/reports/report-" + "0" * 32 + "/html")[0], 404)

    def test_report_view_endpoint_and_export_are_read_only_saved_snapshot_presentations(self):
        report = self.service.generate_report({"excel": True})
        original = self.service.report_file(report["report_id"], "html").read_bytes()
        db = self.store.path.read_bytes()
        status, value, _ = self.call("/api/reports/" + report["report_id"])
        self.assertEqual(status, 200)
        self.assertEqual(value["document"]["counts"]["original_question_formulations"], 5)
        self.assertEqual(value["document"]["counts"]["approved_questions"], 0)
        status, html, _ = self.call(report["html_url"])
        self.assertEqual(status, 200)
        self.assertIn(b"Executive summary", html)
        self.assertIn(b"Physical PDF page", html)
        self.assertEqual(self.store.path.read_bytes(), db)
        self.assertEqual(self.service.report_file(report["report_id"], "html").read_bytes(), original)
        self.assertEqual(len(self.service.reports()), 1)

    def test_report_view_unknown_id_is_not_a_filesystem_lookup(self):
        self.assertEqual(self.call("/api/reports/report-" + "0" * 32)[0], 404)

    def test_serves_only_built_frontend_assets(self):
        (self.dist / "assets").mkdir()
        (self.dist / "assets/.env").write_text("SYNTHETIC_SECRET=must-not-be-served", encoding="utf-8")
        self.assertEqual(self.call("/")[0], 200)
        self.assertEqual(self.call("/assets/.env")[0], 404)
        self.assertEqual(self.call("/src/api/service.py")[0], 404)
        self.assertEqual(self.call("/node_modules/package.json")[0], 404)
        self.assertEqual(self.server.server_address[0], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
