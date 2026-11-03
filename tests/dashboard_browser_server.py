"""Ephemeral, explicitly synthetic backend for browser tests; never uses real data."""

from pathlib import Path
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from api.server import Handler, LocalServer
from api.service import ResearchService
from processing.records import ProcessingStore
from dashboard_fixtures import populate_dashboard


class FixtureHandler(Handler):
    def _route(self):
        if self.path == "/__fixture_shutdown" and self.command == "POST":
            self._guard(write=True)
            self._json(200, {"stopped": True})
            Thread(target=self.server.shutdown, daemon=True).start()
            return
        return super()._route()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="research-dashboard-browser-") as folder:
        root = Path(folder)
        store = ProcessingStore(root / "data/discovery.sqlite3", root / "data")
        populate_dashboard(store)
        service = ResearchService(store.data_dir, root / "reports", synthetic=True, label="Synthetic browser fixture", segment_chars=1000)
        server = LocalServer(service, 8766, ROOT / "frontend/dist")
        server.RequestHandlerClass = FixtureHandler
        print("Synthetic browser fixture: http://127.0.0.1:8766", flush=True)
        try:
            with patch("discovery.transport.Transport.request", side_effect=AssertionError("No live research requests")), \
                 patch("processing.acquisition.PublicPDFDownloader.download", side_effect=AssertionError("No PDF downloads")):
                server.serve_forever(poll_interval=.1)
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
