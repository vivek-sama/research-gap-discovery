"""Session downloads are re-checked source by source, not only by question status.

Regression for reports/codex-final-dashboard-release-approval.md section 4: when one of two
verified sources answering a question lost its verified identity, the question stayed
`substantially_addressed`, and the old session HTML and Excel still described that source as
identity-verified evidence. Exercised through the real session bootstrap, POST export and GET
download routes on the loopback server. SYNTHETIC data, scripted judgments, no outbound network.
"""
import hashlib
import http.client
import io
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from api.server import LocalServer
from api.service import ResearchService
from session_source_fixtures import QUOTE, pdf_path, remove_identity, set_identity_status, two_source_session

ROOT = Path(__file__).resolve().parents[1]
VERIFIED_HTML = "Located passage in identity-verified full text"
WITHDRAWN = "researcher_identity_review_required"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def verification_rows(raw):
    """The Verification sheet as {candidate: (status, [assessment, ...])}, read from the actual cell values."""
    with ZipFile(io.BytesIO(raw)) as archive:
        for name in sorted(n for n in archive.namelist() if n.startswith("xl/worksheets/")):
            rows = [["".join(t.text or "" for t in c.iter("{%s}t" % NS["m"])) for c in row.findall("m:c", NS)] for row in ET.fromstring(archive.read(name)).iter("{%s}row" % NS["m"])]
            if rows and rows[0][:3] == ["Candidate ID", "Status", "Reason"]:
                return {r[0]: (r[1], json.loads(r[4])) for r in rows[1:]}
    raise AssertionError("Verification sheet missing")


class SessionSourceFreshness(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        connect = socket.socket.connect
        def loopback(sock, address):
            if not isinstance(address, tuple) or address[0] != "127.0.0.1":
                raise AssertionError("ZERO outbound network permitted")
            return connect(sock, address)
        guard = patch("socket.socket.connect", loopback); guard.start(); self.addCleanup(guard.stop)
        # The network boundaries, and every verification entry point that could ask a model for a judgment.
        for target in ("discovery.transport.Transport.request", "processing.acquisition.PublicPDFDownloader.download", "research.exploratory.build_opener",
                       "verification.challenge.assess_candidate", "verification.challenge.run_challenge", "verification.engine.verify"):
            guard = patch(target, side_effect=AssertionError("No external research or model calls")); guard.start(); self.addCleanup(guard.stop)
        self.service, self.fixture = two_source_session(self.root)
        self.a, self.b = self.fixture["paper_ids"]
        self.cid = self.fixture["candidate_id"]
        self.server = self.start(self.service)

    def start(self, service):
        server = LocalServer(service, 0, self.root / "dist")
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True); thread.start()
        def stop():
            server.shutdown(); server.server_close(); thread.join(timeout=2)
        self.addCleanup(stop)
        return server

    def restart(self):
        """A new service and server over the same workspace, as after an application restart."""
        service = ResearchService(self.service.data_dir, self.root / "reports", synthetic=True, label="Synthetic browser fixture", project_root=self.root)
        service.synthesis_contract = self.service.synthesis_contract
        self.server = self.start(service)

    def call(self, path, body=None, method=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=120)
        headers = {"Origin": self.server.origin, "Content-Type": "application/json", "X-Research-CSRF": self.server.csrf_token} if body is not None else {}
        connection.request(method or ("POST" if body is not None else "GET"), path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        response = connection.getresponse()
        raw, status, kind = response.read(), response.status, response.getheader("Content-Type", "")
        connection.close()
        return status, (json.loads(raw) if "application/json" in kind and raw else raw)

    def session(self):
        status, index = self.call("/api/research-sessions")
        self.assertEqual(status, 200)
        self.assertTrue(index["sessions"], index.get("import_warning"))
        return index["sessions"][0]["session_id"]

    def export(self):
        status, urls = self.call(f"/api/research-sessions/{self.session()}/export", {})
        self.assertEqual(status, 200, urls)
        return urls

    def download(self, urls):
        html_status, html = self.call(urls["html_url"])
        excel_status, excel = self.call(urls["excel_url"])
        self.assertEqual((html_status, excel_status), (200, 200), (html, excel))
        return html.decode("utf-8"), excel

    def files(self, urls):
        record = self.service.sessions.store.get("session_export", urls["html_url"].split("/")[-2])
        folder = self.service.sessions.store.local_path(record["directory"])
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()}

    def tiers(self, raw):
        status, assessments = verification_rows(raw)[self.cid]
        return status, {a["paper_id"]: a.get("evidence_tier") for a in assessments}

    def assessment(self, raw, pid):
        return next(a for a in verification_rows(raw)[self.cid][1] if a["paper_id"] == pid)

    def assertRefused(self, urls, status=409, phrase="not served as current"):
        for url in (urls["html_url"], urls["excel_url"], urls["excel_url"].replace("/excel", "/ex%63el")):
            for method in ("GET", "HEAD"):
                code, body = self.call(url, method=method)
                self.assertEqual(code, status, (url, method, body))
                if method == "GET":
                    self.assertIn(phrase, body["error"])

    # --- the reproduced defect ------------------------------------------------------------

    def test_01_one_of_two_sources_loses_identity_question_status_unchanged(self):
        urls = self.export()
        html, excel = self.download(urls)
        self.assertEqual(self.tiers(excel), ("substantially_addressed", {self.a: "verified_source_passage", self.b: "verified_source_passage"}))
        self.assertEqual(html.count(VERIFIED_HTML), 2)
        before = self.files(urls)
        set_identity_status(self.service, self.a, WITHDRAWN)  # Source A's identity is withdrawn for review; B is untouched
        self.assertRefused(urls)
        self.assertEqual(self.files(urls), before)  # the original export is preserved byte for byte
        fresh = self.export()  # the safe regeneration path: export the session again
        html, excel = self.download(fresh)
        status, tiers = self.tiers(excel)
        self.assertEqual((status, tiers[self.b]), ("substantially_addressed", "verified_source_passage"))  # B still answers
        self.assertNotEqual(tiers[self.a], "verified_source_passage")
        a = self.assessment(excel, self.a)
        self.assertEqual((a["provisional"], a["evidence_states"]["novelty_assessment"], a["evidence_states"]["pdf_identity"]),
                         (True, "visible_but_not_counted", "saved_judgment_not_bound_to_current_document"))
        self.assertEqual(html.count(VERIFIED_HTML), 1)
        self.assertNotIn("PDF identity: verified identity record</p>" * 2, html)
        self.assertEqual(self.download(fresh)[1], excel)  # the regenerated export is itself current and downloadable
        # Session JSON in the same workflow carries no stale source assertion.
        self.assertNotIn("verified_source_passage", json.dumps(self.call(f"/api/research-sessions/{self.session()}")[1]))

    def test_02_restart_does_not_restore_the_stale_export(self):
        urls = self.export()
        set_identity_status(self.service, self.a, WITHDRAWN)
        self.restart()
        self.assertRefused(urls)
        done = subprocess.run([sys.executable, "-I", "-c", RESTART, str(ROOT / "src"), str(self.root), urls["excel_url"].split("/")[-2], self.session()],
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip().splitlines()[-1], "409")

    def test_03_same_number_of_verified_sources_but_different_ones(self):
        set_identity_status(self.service, self.b, WITHDRAWN)  # at export time only A is verified
        urls = self.export()
        status, tiers = self.tiers(self.download(urls)[1])
        self.assertEqual((status, list(tiers.values()).count("verified_source_passage"), tiers[self.a]), ("substantially_addressed", 1, "verified_source_passage"))
        set_identity_status(self.service, self.b, "verified")  # B's genuine record restored
        set_identity_status(self.service, self.a, WITHDRAWN)  # now only B: still one verified source, same status
        fresh_status, fresh = self.tiers(self.download(self.export())[1])
        self.assertEqual((fresh_status, list(fresh.values()).count("verified_source_passage"), fresh[self.b]), ("substantially_addressed", 1, "verified_source_passage"))
        self.assertRefused(urls)

    def test_04_missing_source_provenance_fails_conservatively(self):
        urls = self.export()
        remove_identity(self.service, self.a)  # A's identity record is gone
        self.assertRefused(urls)
        a = self.assessment(self.download(self.export())[1], self.a)
        self.assertEqual(a["evidence_states"]["pdf_identity"], "saved_judgment_not_bound_to_current_document")

    def test_05_older_export_without_a_source_level_record_fails_conservatively(self):
        urls = self.export()
        record_id = urls["excel_url"].split("/")[-2]
        store = self.service.sessions.store
        legacy = {k: v for k, v in store.get("session_export", record_id).items() if k not in {"verification_evidence", "schema_version", "paper_id"}}
        # As an 8399ef5 export recorded it: every question's status, matching now, but nothing per source.
        legacy["verification_statuses"] = {cid: row[0] for cid, row in sorted(verification_rows(self.download(urls)[1]).items())}
        store.put("session_export", "export-" + "c" * 32, "v1", self.session(), legacy)
        older = {k: v.replace(record_id, "export-" + "c" * 32) for k, v in urls.items()}
        self.assertRefused(older)  # nothing source-level to compare with, even though no source changed
        self.download(urls)  # the export that recorded its sources is still served

    def test_06_changed_pdf_bytes_or_quotation_are_not_served_either(self):
        urls = self.export()
        acquisition = self.service.store.get("acquisition", self.a)
        with sqlite3.connect(self.service.store.path) as db:  # a re-extraction of the same bytes whose page no longer has the quotation
            for rowid, payload in db.execute("SELECT rowid, payload FROM artifacts WHERE kind='extraction' AND paper_id=? AND content_hash=?", (self.a, acquisition["content_hash"])).fetchall():
                value = json.loads(payload)
                value["pages"] = [{**p, "text": p["text"].replace(QUOTE, "SYNTHETIC replacement sentence.")} for p in value["pages"]]
                db.execute("UPDATE artifacts SET payload=? WHERE rowid=?", (json.dumps(value), rowid))
        db.close()
        # These sources are also the session's own catalog papers, whose existing source check already refuses the session.
        self.assertRefused(urls, status=422, phrase="unavailable or changed")
        path = pdf_path(self.service, self.b); path.write_bytes(path.read_bytes() + b"\n%SYNTHETIC byte change\n")
        self.assertRefused(urls, status=422, phrase="unavailable or changed")

    # --- positive controls -------------------------------------------------------------------

    def test_07_unchanged_valid_export_stays_available_and_identical(self):
        urls = self.export()
        first = self.download(urls)
        files = self.files(urls)
        self.restart()
        again = self.download(urls)
        self.assertEqual(again, first)  # the same bytes as before
        self.assertEqual(self.tiers(again[1])[1], {self.a: "verified_source_passage", self.b: "verified_source_passage"})
        self.assertEqual(self.files(urls), files)

    def test_08_invalidating_one_source_leaves_the_other_and_the_saved_run_alone(self):
        run_bytes = self.fixture["run_path"].read_bytes()
        set_identity_status(self.service, self.a, WITHDRAWN)
        b = self.assessment(self.download(self.export())[1], self.b)
        self.assertEqual((b["evidence_tier"], b["provisional"], b["evidence"][0]["validation_status"], b["evidence"][0]["quote"]),
                         ("verified_source_passage", False, "verified_quote", QUOTE))
        self.assertEqual(self.fixture["run_path"].read_bytes(), run_bytes)  # saved run untouched
        self.assertFalse(self.call(f"/api/research-sessions/{self.session()}")[1]["provenance"]["researcher_approved"])


    def test_09_report_library_uses_the_same_source_level_comparison(self):
        from copy import deepcopy
        from research.workflow import verification_evidence, verification_standing
        saved = json.loads(self.fixture["run_path"].read_text(encoding="utf-8"))
        current = deepcopy(saved)
        for value in current["verification"].values():
            value["reuse_validation"] = {"contract": "verification-reuse-v1", "current": True, "issues": [], "historical": {"status": value["status"]}}
        self.assertEqual(verification_standing(saved, current)["state"], "current")
        a = next(x for x in current["verification"][self.cid]["assessments"] if x["paper_id"] == self.a)
        a.update(evidence_tier="unconfirmed_document", provisional=True)  # one source demoted; the question's status is unchanged
        self.assertEqual(verification_evidence(saved)[self.cid]["status"], verification_evidence(current)[self.cid]["status"])
        standing = verification_standing(saved, current)
        self.assertEqual((standing["state"], standing["historical"], [r["candidate_id"] for r in standing["unvalidated"]]), ("unvalidated", True, [self.cid]))


RESTART = r'''
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from analysis import exploratory_crosspaper as v4
from api.service import APIError, ResearchService
root = Path(sys.argv[2])
service = ResearchService(root / "data", root / "reports", synthetic=True, label="Synthetic browser fixture", project_root=root)
service.synthesis_contract = v4.VERSION
try:
    service.sessions.export_file(sys.argv[4], sys.argv[3], "excel"); print(200)
except APIError as exc:
    print(exc.status)
'''


if __name__ == "__main__":
    unittest.main()
