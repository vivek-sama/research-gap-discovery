"""Single-command local startup; optional Vite development child process."""

import argparse
import http.client
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from threading import Timer
import webbrowser

from processing.records import ProcessingError, paper_from_dict, paper_id
from .server import LocalServer
from .service import APIError, ResearchService


def main(argv=None):
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Start the offline Research Gap Discovery dashboard on 127.0.0.1.")
    workspace = parser.add_mutually_exclusive_group()
    workspace.add_argument("--data-dir", type=Path)
    workspace.add_argument("--workspace", choices=("technical-evaluation", "benchmark"), default="benchmark",
                           help="Select a fixed local workspace at startup; browser requests cannot change paths")
    parser.add_argument("--reports-dir", type=Path, default=root / "reports")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--label", help="Friendly name of the selected existing data source")
    parser.add_argument("--synthetic", action="store_true", help="Explicitly select a separate synthetic fixture store")
    parser.add_argument("--segment-chars", type=int, default=48000)
    parser.add_argument("--dev", action="store_true", help="Start Vite on 127.0.0.1:5173 as a managed child")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--enable-authorized-research", action="store_true", help="Future live pilots only: still requires a separately recorded, exact-scope budget and explicit UI approval")
    args = parser.parse_args(argv)
    child, server = None, None
    try:
        if not 0 <= args.port <= 65535 or not 1000 <= args.segment_chars <= 96000:
            raise APIError("Use a valid local port and segment size between 1,000 and 96,000 characters.")
        if args.dev and args.port != 8765:
            raise APIError("Development mode uses backend port 8765 and Vite port 5173.")
        frontend = root / "frontend"
        if not args.dev and not (frontend / "dist/index.html").is_file():
            raise APIError("Build the frontend first: npm.cmd --prefix frontend ci, then npm.cmd --prefix frontend run build.")
        data_dir = args.data_dir or root / ("data" if args.workspace == "benchmark" else "data/technical-evaluation")
        label = args.label or ("Four-paper benchmark · external ChatGPT drafts" if not args.data_dir and args.workspace == "benchmark" else None)
        paper_ids = None
        if not args.data_dir and args.workspace == "benchmark":
            from analysis.external import read_document
            manifest = read_document(root / "data/benchmark-papers.json")
            if not isinstance(manifest, dict) or not isinstance(manifest.get("papers"), list):
                raise APIError("The benchmark paper manifest is invalid.")
            paper_ids = [paper_id(paper_from_dict(p)) for p in manifest["papers"]]
        from research.session_execution import ExecutionRuntime
        if args.enable_authorized_research:
            from research.config import load_environment
            load_environment(root / ".env")
        service = ResearchService(data_dir, args.reports_dir, synthetic=args.synthetic, label=label, segment_chars=args.segment_chars, paper_ids=paper_ids,
            execution_runtime=ExecutionRuntime(enabled=args.enable_authorized_research))
        server = LocalServer(service, args.port, frontend / "dist", development=args.dev)
        url = server.origin
        if args.dev:
            vite = frontend / "node_modules/vite/bin/vite.js"
            node = shutil.which("node")
            if not vite.is_file() or not node:
                raise APIError("Development mode needs Node.js and frontend dependencies. Run npm.cmd --prefix frontend ci.")
            # Refuse an occupied frontend port before trusting a separate local
            # origin. Only the Vite process started by this launcher is expected.
            with socket.socket() as probe:
                try:
                    probe.bind(("127.0.0.1", 5173))
                except OSError:
                    raise APIError("Development port 5173 is already in use. Stop the other local app before starting development mode.") from None
            child = subprocess.Popen([node, str(vite), "--host", "127.0.0.1", "--port", "5173", "--strictPort"], cwd=frontend,
                                     creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
            ready = False
            for _ in range(60):
                if child.poll() is not None:
                    raise APIError("Vite could not start. Check Node.js compatibility and reinstall the locked frontend dependencies.")
                connection = http.client.HTTPConnection("127.0.0.1", 5173, timeout=.2)
                try:
                    connection.request("GET", "/")
                    response = connection.getresponse()
                    ready = response.status == 200 and b"Research Gap Discovery" in response.read(65536)
                except OSError:
                    pass
                finally:
                    connection.close()
                if ready:
                    break
                time.sleep(.1)
            if not ready:
                raise APIError("The frontend did not become ready. Check the Vite output and try again.")
            url = "http://127.0.0.1:5173"
        print(f"Research Gap Discovery: {url}\nData source: {service.label} ({service.source['kind']})\nOffline review only. Press Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            timer = Timer(1.5 if args.dev else 0.3, lambda: webbrowser.open(url))
            timer.daemon = True
            timer.start()
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\nDashboard stopped. Saved reviews remain in the local database.")
    except (APIError, ProcessingError) as exc:
        print("Dashboard could not start: " + str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("Dashboard could not start: a local port or file is unavailable. Check the data directory and whether the dashboard is already running.", file=sys.stderr)
        return 2
    finally:
        if server:
            server.server_close()
        if child:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
