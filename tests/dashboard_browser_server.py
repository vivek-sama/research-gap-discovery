"""Ephemeral, explicitly synthetic backend for browser tests; never uses real data."""

from pathlib import Path
import sys
import tempfile
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from api.server import Handler, LocalServer
from api.service import ResearchService
from processing.records import ProcessingStore
from dashboard_fixtures import populate_dashboard
from external_fixtures import external_fixture
from analysis.external import persist_import


class FixtureHandler(Handler):
    def _route(self):
        if self.path == "/__fixture_grant_mock_execution" and self.command == "POST":
            self._guard(write=True)
            service = self.server.service
            assert service.synthetic and service.label == "Synthetic browser fixture"
            from execution_fixtures import authorize_mock
            body = self._body()
            record = service.sessions._get(body["session_id"])
            from analysis import citation_synthesis as v5
            if record.get("synthesis_contract") == v5.VERSION:
                from citation_fixtures import response
                from research.session_execution import prepare_sources
                prepared = prepare_sources(service, record)
                value = response(prepared["catalog"])
                if body.get("invalid_scope") is True:
                    m = v5.aliases(prepared["catalog"])
                    value["opportunities"][1]["established"]["claim_ids"] = [next(a for a,c in m["claims"].items() if prepared["catalog"]["claims"][c]["paper_id"]==m["papers"]["P3"] and prepared["catalog"]["claims"][c]["role"]=="main_findings")]
                calls, ledger, value = authorize_mock(service, record, value=value)
            else:
                calls, ledger, value = authorize_mock(service, record)
            if body.get("invalid") is True:
                value["opportunities"][0]["established"]["claim_ids"] = ["C999"]
            self._json(200, {"synthetic_only": True})
            return
        if self.path == "/__fixture_reset" and self.command == "POST":
            self._guard(write=True)
            # Test-server-only endpoint: replace the disposable synthetic store,
            # never reset a research database or expose this in the local API.
            assert self.server.service.source["kind"] == "synthetic"
            assert self.server.service.source["label"] == "Synthetic browser fixture"
            body = self._body()
            self.server.service = fixture_service(self.server.fixture_root / str(uuid4()), external=body.get("external") is True, minimal=body.get("minimal") is True, recovery=body.get("recovery") is True)
            if body.get("citation_v5") is True:
                from analysis.citation_synthesis import VERSION
                self.server.service.synthesis_contract = VERSION
            self._json(200, {"reset": True})
            return
        if self.path == "/__fixture_restart" and self.command == "POST":
            self._guard(write=True); self._body()
            old = self.server.service
            assert old.synthetic and old.label == "Synthetic browser fixture"
            self.server.service = ResearchService(old.data_dir, old.reports_dir, synthetic=True, label=old.label, project_root=old.project_root)
            self._json(200, {"reopened": True})
            return
        if self.path == "/__fixture_shutdown" and self.command == "POST":
            self._guard(write=True)
            self._json(200, {"stopped": True})
            Thread(target=self.server.shutdown, daemon=True).start()
            return
        return super()._route()


def fixture_service(root, *, external=False, minimal=False, recovery=False):
    if minimal:
        from minimal_fixtures import minimal_fixture
        service = minimal_fixture(root)
        if recovery:
            from session_recovery_fixtures import failed_session
            from research.session_recovery import recover
            record, plan, _, _ = failed_session(service)
            recover(service.sessions, record["session_id"], plan["request_key"], plan)
        return service
    store = ProcessingStore(root / "data/discovery.sqlite3", root / "data")
    if external:
        document, manifest = external_fixture(store)
        document["papers"]["3"]["analysis"]["limitations"][0]["evidence"][0]["quote"] = "Synthetic mismatched quotation"
        persist_import(store, document, manifest, quarantine_invalid=True)
    else:
        populate_dashboard(store)
    return ResearchService(store.data_dir, root / "reports", synthetic=True, label="Synthetic browser fixture", segment_chars=1000)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="research-dashboard-browser-") as folder:
        root = Path(folder)
        service = fixture_service(root / str(uuid4()))
        server = LocalServer(service, 8766, ROOT / "frontend/dist")
        server.RequestHandlerClass = FixtureHandler
        server.fixture_root = root
        print("Synthetic browser fixture: http://127.0.0.1:8766", flush=True)
        try:
            with patch("socket.socket.connect", side_effect=AssertionError("No outbound network connections")), \
                 patch("research.exploratory.build_opener", side_effect=AssertionError("No live provider opener")), \
                 patch("processing.acquisition.PublicPDFDownloader.download", side_effect=AssertionError("No PDF downloads")):
                server.serve_forever(poll_interval=.1)
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
