"""Historical dashboard reports cannot present invalidated verification conclusions as current.

Regression for the blocker in reports/codex-verification-boundary-release-decision.md section 4:
after a source changed, the dashboard report list, report JSON, HTML and Excel download still
said an answering study was found. Exercised through the real loopback HTTP server.
SYNTHETIC data and scripted providers only; no outbound network.
"""
from contextlib import closing, redirect_stderr, redirect_stdout
from copy import deepcopy
import hashlib
import http.client
from io import StringIO
import json
import os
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

from api.server import LocalServer
from api.service import APIError, ResearchService
from research.workflow import build_run, export_run
from test_verification_boundaries import ADULT, ADULT_ONLY, Scripted, World, html_statuses, workbook_statuses

ROOT = Path(__file__).resolve().parents[1]
ANSWER_BADGE = '<span class="badge">An answering study was found</span>'
SYNTHETIC = ["synthetic_fixture"]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.reports = self.root / "reports"
        connect = socket.socket.connect
        def loopback(sock, address):
            if not isinstance(address, tuple) or address[0] != "127.0.0.1":
                raise AssertionError("ZERO outbound network permitted")
            return connect(sock, address)
        for target, value in (("socket.socket.connect", loopback),):
            guard = patch(target, value); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)
        self.servers = []

    # --- fixtures -------------------------------------------------------------

    def world(self, **kw):
        return World(self.root / "world", status=SYNTHETIC, **kw)

    def saved_report(self, world, model=None, mutate=None, approved=True):
        """A saved run and its exported files, as the CLI or pilot would have left them. mutate simulates an older run."""
        run = build_run("SYNTHETIC infant relapse", world.store, world.analyses, model=model or Scripted(), sources=world.sources(),
                        verification_approved=approved, max_verify=1, synthetic=True)
        if mutate:
            mutate(run)
            world.store.update_run(run)
        folder = self.reports / run["run_id"]
        export_run(run, folder, excel=True, academic=True)
        (folder / "research-result.json").write_text(json.dumps(run), encoding="utf-8")
        return run

    def serve(self, world):
        service = ResearchService(world.store.data_dir, self.reports, synthetic=True)
        dist = self.root / "dist"; dist.mkdir(exist_ok=True); (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
        server = LocalServer(service, 0, dist)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True); thread.start()
        def stop():
            server.shutdown(); server.server_close(); thread.join(timeout=2)
        self.addCleanup(stop)
        return server

    def get(self, server, path, method="GET"):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=60)
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.read(), dict(response.getheaders())

    @staticmethod
    def only(listed):
        assert len(listed) == 1, listed
        return listed[0]

    def view(self, server, entry):
        status, body, _ = self.get(server, f"/api/reports/{entry['report_id']}")
        self.assertEqual(status, 200)
        return json.loads(body)["document"]

    def workbook(self, raw):
        path = self.root / "downloaded.xlsx"; path.write_bytes(raw)
        with ZipFile(path) as archive:
            text = " ".join(archive.read(n).decode("utf-8", "replace") for n in archive.namelist() if n.endswith(".xml"))
        return workbook_statuses(path), text

    def files(self):
        return {str(p.relative_to(self.reports)): digest(p) for p in sorted(self.reports.rglob("*")) if p.is_file()}

    def saved_payloads(self, world):
        with closing(sqlite3.connect(world.store.path)) as db:
            return sorted(r[0] for r in db.execute("SELECT payload FROM runs"))

    def assertHistorical(self, server, entry, state="superseded"):
        """Every read route marks the report historical; none presents the saved full answer as current."""
        self.assertEqual((entry["verification_standing"], entry["historical_verification"]), (state, True))
        self.assertIn("historical", entry["title"])
        document = self.view(server, entry)
        self.assertTrue(document["notice"].startswith("HISTORICAL REPORT"))
        self.assertNotIn("An answering study was found", [o["verification"] for o in document["opportunities"]])
        html = self.get(server, f"/api/reports/{entry['report_id']}/html")[1].decode("utf-8")
        self.assertNotIn(ANSWER_BADGE, html)
        self.assertIn("HISTORICAL REPORT", html)
        status, body, _ = self.get(server, f"/api/reports/{entry['report_id']}/excel")
        self.assertEqual(status, 409)
        self.assertIn("not served as a current export", json.loads(body)["error"])
        self.assertTrue(entry["excel_url"] is None or entry["excel_url"].endswith("/current-excel"))
        return document

    # --- the reproduced defect ----------------------------------------------------

    def test_01_codex_reproduction_report_json_and_html_after_source_change(self):
        world = self.world()
        run = self.saved_report(world)
        server = self.serve(world)
        before = self.only(json.loads(self.get(server, "/api/reports")[1]))
        self.assertEqual(before["verification_standing"], "current")
        self.assertEqual([o["verification"] for o in self.view(server, before)["opportunities"]], ["An answering study was found"])
        world.change_bytes()
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        document = self.assertHistorical(server, entry)
        self.assertEqual([o["verification"] for o in document["opportunities"]], ["Verification pending or inconclusive"])
        change = document["verification_standing"]["changed"][0]
        self.assertEqual((change["saved_status"], change["current_status"]), ("already_addressed", "uncertain"))
        self.assertTrue(any(s.startswith("Saved conclusion for") and "An answering study was found" in s and "Verification pending" in s for s in document["summary"]))
        fields = {f["label"]: f["value"] for f in document["technical_appendix"]["fields"]}
        self.assertIn("superseded", fields["Verification standing when opened"])
        self.assertIn("uncertain", json.dumps(fields))
        self.assertNotIn('"already_addressed"', json.dumps([f for f in document["technical_appendix"]["fields"] if f["label"] != "Verification standing when opened"]))
        self.assertEqual(json.loads((self.reports / run["run_id"] / "research-result.json").read_text(encoding="utf-8"))["verification"][next(iter(run["verification"]))]["status"], "already_addressed")

    def test_02_excel_saved_workbook_is_not_served_and_current_workbook_is_regenerated(self):
        world = self.world()
        run = self.saved_report(world)
        original = digest(self.reports / run["run_id"] / "research-workbook.xlsx")
        world.change_bytes()
        server = self.serve(world)
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        self.assertTrue(entry["excel_url"].endswith("/current-excel"))
        status, raw, headers = self.get(server, entry["excel_url"])
        self.assertEqual(status, 200)
        self.assertIn("research-workbook-current.xlsx", headers["Content-Disposition"])
        statuses, text = self.workbook(raw)
        self.assertEqual(statuses, ["uncertain"])
        self.assertIn("HISTORICAL REPORT", text)
        self.assertIn("not the original saved workbook", text)
        self.assertEqual(digest(self.reports / run["run_id"] / "research-workbook.xlsx"), original)
        self.assertEqual(self.get(server, f"/api/reports/{entry['report_id']}/excel", method="HEAD")[0], 409)

    def test_03_historical_json_file_is_preserved_and_never_served(self):
        world = self.world()
        run = self.saved_report(world)
        world.change_bytes()
        server = self.serve(world)
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        for suffix in ("json", "research-result.json", "../research-result.json"):
            self.assertIn(self.get(server, f"/api/reports/{entry['report_id']}/{suffix}")[0], {400, 404})
        saved = json.loads((self.reports / run["run_id"] / "research-result.json").read_text(encoding="utf-8"))
        self.assertEqual([v["status"] for v in saved["verification"].values()], ["already_addressed"])  # history kept as written
        self.assertEqual(self.view(server, entry)["verification_standing"]["current_already_addressed"], 0)

    def test_04_direct_download_urls_without_dashboard_navigation(self):
        world = self.world()
        self.saved_report(world)
        first = self.serve(world)
        ident = self.only(json.loads(self.get(first, "/api/reports")[1]))["report_id"]
        world.change_bytes()
        # A brand-new server whose first request is the direct URL; nothing is listed or viewed beforehand.
        direct = self.serve(world)
        self.assertEqual(self.get(direct, f"/api/reports/{ident}/excel")[0], 409)
        direct = self.serve(world)
        html = self.get(direct, f"/api/reports/{ident}/html")[1].decode("utf-8")
        self.assertNotIn(ANSWER_BADGE, html); self.assertIn("HISTORICAL REPORT", html)
        direct = self.serve(world)
        self.assertTrue(json.loads(self.get(direct, f"/api/reports/{ident}")[1])["document"]["notice"].startswith("HISTORICAL REPORT"))

    def test_05_missing_verification_provenance(self):
        world = self.world()
        def pre_correction(run):  # a run saved before assessments recorded their source
            for value in run["verification"].values():
                for item in value["assessments"]:
                    item.pop("source_binding")
        self.saved_report(world, mutate=pre_correction)
        server = self.serve(world)  # the source itself is unchanged
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        document = self.assertHistorical(server, entry)
        self.assertIn("no_recorded_source_binding", json.dumps(document["verification_standing"]))

    def test_05b_unvalidated_when_statuses_match_but_provenance_is_missing(self):
        world = self.world(certify=False)
        def pre_correction(run):
            for value in run["verification"].values():
                for item in value["assessments"]:
                    item.pop("source_binding")
        run = self.saved_report(world, mutate=pre_correction)
        self.assertEqual([v["status"] for v in run["verification"].values()], ["uncertain"])
        server = self.serve(world)
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        self.assertHistorical(server, entry, state="unvalidated")
        self.assertIn("not validated", entry["title"])

    def test_06_report_under_an_older_verification_contract(self):
        world = self.world(sentence=ADULT)
        def pre_scope(run):  # the counterevidence-v1 engine called adult-only evidence a full answer
            for value in run["verification"].values():
                value.update(methodology_version="counterevidence-v1", status="already_addressed")
                for item in value["assessments"]:
                    for key in ("model_relationship", "same_outcome", "same_population_or_setting", "scope_checks", "scope_confirmation_required", "flags"):
                        item.pop(key, None)
                    item["relationship"] = "direct_answer"
        self.saved_report(world, model=Scripted(quote=ADULT, scope=ADULT_ONLY), mutate=pre_scope)
        server = self.serve(world)
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        document = self.assertHistorical(server, entry)
        self.assertEqual(document["verification_standing"]["changed"][0]["current_status"], "likely_addressed_scope_confirmation_required")
        world2 = World(self.root / "unknown", status=SYNTHETIC)
        self.reports = self.root / "reports-unknown"
        self.saved_report(world2, mutate=lambda run: [v.update(methodology_version="counterevidence-v0") for v in run["verification"].values()])
        server = self.serve(world2)
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        self.assertEqual(self.assertHistorical(server, entry)["verification_standing"]["changed"][0]["issues"], ["unknown_verification_contract"])

    # --- current reports keep working ----------------------------------------------

    def test_07_current_report_with_valid_evidence_and_passing_scope(self):
        world = self.world()
        run = self.saved_report(world)
        server = self.serve(world)
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        self.assertEqual((entry["verification_standing"], entry["historical_verification"]), ("current", False))
        self.assertNotIn("historical", entry["title"])
        self.assertTrue(entry["excel_url"].endswith("/excel"))
        document = self.view(server, entry)
        self.assertFalse(document["notice"].startswith("HISTORICAL"))
        self.assertEqual([o["verification"] for o in document["opportunities"]], ["An answering study was found"])
        self.assertIn(ANSWER_BADGE, self.get(server, entry["html_url"])[1].decode("utf-8"))
        status, raw, _ = self.get(server, entry["excel_url"])
        self.assertEqual((status, hashlib.sha256(raw).hexdigest()), (200, digest(self.reports / run["run_id"] / "research-workbook.xlsx")))  # the original file, byte for byte
        self.assertEqual(self.workbook(raw)[0], ["already_addressed"])

    def test_08_report_regenerated_under_the_corrected_engine(self):
        world = self.world()
        old = self.saved_report(world)
        world.change_bytes()
        new = self.saved_report(world, approved=False)  # build_run re-checks the saved verification: no model call is permitted here
        self.assertEqual([v["status"] for v in new["verification"].values()], ["uncertain"])
        server = self.serve(world)
        listed = {r["created_at"]: r for r in json.loads(self.get(server, "/api/reports")[1])}
        latest, earlier = listed[new["created_at"]], listed[old["created_at"]]
        self.assertEqual(latest["verification_standing"], "current")
        status, raw, _ = self.get(server, latest["excel_url"])
        self.assertEqual((status, self.workbook(raw)[0]), (200, ["uncertain"]))
        self.assertHistorical(server, earlier)
        # The CLI regeneration path writes a new folder and leaves the earlier export as it was.
        saved_files = self.files()
        path = self.root / "old-run.json"; path.write_text(json.dumps(old), encoding="utf-8")
        from research.__main__ import main
        with patch("research.__main__.ROOT", self.root), patch("research.__main__.ProcessingStore", return_value=world.store), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(["report", "--run", str(path), "--excel"]), 0)
        regenerated = list((self.reports / old["run_id"]).glob("regenerated-*/research-report.html"))
        self.assertEqual(len(regenerated), 1)
        self.assertEqual(html_statuses(regenerated[0]), ["uncertain"])
        self.assertEqual({k: v for k, v in self.files().items() if k in saved_files}, saved_files)

    # --- metrics, restart, preservation -------------------------------------------

    def test_09_dashboard_metrics_use_current_standing(self):
        world = self.world()
        self.saved_report(world)
        world.change_bytes()
        server = self.serve(world)
        dashboard = json.loads(self.get(server, "/api/dashboard")[1])
        self.assertEqual(dashboard["latest_report"]["verification_standing"], "superseded")
        self.assertIn("historical", dashboard["latest_report"]["title"])
        self.assertEqual([o["verification"]["status"] for o in json.loads(self.get(server, "/api/opportunities")[1])["opportunities"]], ["uncertain"])
        document = self.view(server, dashboard["latest_report"])
        self.assertEqual((document["verification_standing"]["saved_already_addressed"], document["verification_standing"]["current_already_addressed"]), (1, 0))

    def test_10_report_viewed_after_application_restart(self):
        world = self.world()
        self.saved_report(world)
        world.change_bytes()
        script = self.root / "restart.py"
        script.write_text(RESTART, encoding="utf-8")
        done = subprocess.run([sys.executable, "-I", str(script), str(ROOT / "src"), str(world.store.data_dir), str(self.reports)], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.strip().splitlines()[-1]), {"standing": "superseded", "excel": 409, "notice": True, "answer_shown": False})

    def test_11_historical_data_preserved(self):
        world = self.world()
        self.saved_report(world)
        files, payloads = self.files(), self.saved_payloads(world)
        cached = world.store.get("verification", next(iter(json.loads(payloads[0])["verification"])))
        world.change_bytes()
        server = self.serve(world)
        entry = self.only(json.loads(self.get(server, "/api/reports")[1]))
        for path in ("/api/reports", f"/api/reports/{entry['report_id']}", entry["html_url"], entry["excel_url"], f"/api/reports/{entry['report_id']}/excel", "/api/dashboard", "/api/opportunities"):
            self.get(server, path)
        self.assertEqual(self.files(), files)
        self.assertEqual(self.saved_payloads(world), payloads)
        self.assertEqual(world.store.get("verification", cached["candidate_id"]), cached)

    # --- research-session exports, the other dashboard download route ---------------

    def test_12_session_export_downloads_are_rechecked(self):
        world = self.world()
        run = self.saved_report(world)
        service = ResearchService(world.store.data_dir, self.reports, synthetic=True)
        sessions = service.sessions
        session = {"session_id": "session-" + "a" * 32, "result_reference": {"origin": "saved_run"}}
        with patch.object(sessions, "detail"), patch.object(sessions, "_get", return_value=session), patch.object(sessions, "_export_source", side_effect=lambda record: deepcopy(run)):
            export = sessions.export(session["session_id"], {})
            export_id = export["excel_url"].split("/")[-2]
            self.assertTrue(sessions.export_file(session["session_id"], export_id, "excel").is_file())
            world.change_bytes()
            for kind in ("html", "excel"):
                with self.assertRaises(APIError) as caught:
                    sessions.export_file(session["session_id"], export_id, kind)
                self.assertEqual(caught.exception.status, 409)
            fresh = sessions.export(session["session_id"], {})  # exporting again gives the current standing
            path = sessions.export_file(session["session_id"], fresh["excel_url"].split("/")[-2], "excel")
            self.assertEqual(workbook_statuses(path), ["uncertain"])
            # An export written before this check recorded no statuses: it is compared with the run as saved.
            world.store.put("session_export", "export-" + "b" * 32, "v1", session["session_id"], {"session_id": session["session_id"], "directory": "exports/legacy"})
            with self.assertRaises(APIError):
                sessions.export_file(session["session_id"], "export-" + "b" * 32, "excel")
        with patch.object(sessions, "detail"), patch.object(sessions, "_get", return_value={**session, "result_reference": None}):
            with self.assertRaises(APIError):
                sessions.export_file(session["session_id"], export_id, "excel")


RESTART = r'''
import json, socket, sys
sys.path.insert(0, sys.argv[1])
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network blocked"))
from api.service import APIError, ResearchService
service = ResearchService(sys.argv[2], sys.argv[3], synthetic=True)
entry = service.reports()[0]
try:
    service.report_file(entry["report_id"], "excel"); excel = 200
except APIError as exc:
    excel = exc.status
document = service.report_view(entry["report_id"])["document"]
print(json.dumps({"standing": entry["verification_standing"], "excel": excel, "notice": document["notice"].startswith("HISTORICAL REPORT"),
                  "answer_shown": "An answering study was found" in [o["verification"] for o in document["opportunities"]]}))
'''


if __name__ == "__main__":
    unittest.main()
