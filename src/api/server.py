"""Loopback-only HTTP transport with same-origin writes and named file routes."""

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import secrets
import sqlite3
from urllib.parse import parse_qs, unquote, urlsplit

from processing.records import ProcessingError, digest
from .service import APIError


MAX_BODY = 1024 * 1024


def no_duplicate_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Repeated JSON field")
        value[key] = item
    return value


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, service, port, frontend_dist, *, development=False):
        self.service = service
        self.frontend_dist = Path(frontend_dist).resolve()
        self.csrf_token = secrets.token_urlsafe(32)
        self.development = development
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.allowed_origins = {self.origin}
        if development:
            self.allowed_origins.add("http://127.0.0.1:5173")


class Handler(BaseHTTPRequestHandler):
    server_version = "ResearchDashboard"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, format, *args):
        pass  # Avoid recording source quotations, browser headers or request bodies.

    def _guard(self, write=False):
        hosts = self.headers.get_all("Host", [])
        if hosts != [f"127.0.0.1:{self.server.server_port}"]:
            raise APIError("Open the application using its 127.0.0.1 address.", 403)
        origins = self.headers.get_all("Origin", [])
        if len(origins) > 1 or (origins and origins[0] not in self.server.allowed_origins):
            raise APIError("Requests from other websites are blocked.", 403)
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise APIError("Requests from other websites are blocked.", 403)
        if write:
            if not origins or self.headers.get("Content-Type", "").split(";", 1)[0].strip() != "application/json":
                raise APIError("Changes must be submitted from the local research application as JSON.", 403)
            tokens = self.headers.get_all("X-Research-CSRF", [])
            if len(tokens) != 1 or not hmac.compare_digest(tokens[0], self.server.csrf_token):
                raise APIError("The local session changed. Refresh the application before saving.", 403)

    def _headers(self, status, content_type, length, *, extra=None, report=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'" if report else
                         "default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'self'; object-src 'self'; base-uri 'none'; frame-ancestors 'self'")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _json(self, status, value):
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        try:
            self._headers(status, "application/json; charset=utf-8", len(raw))
            if self.command != "HEAD":
                self.wfile.write(raw)
        except (ConnectionError, TimeoutError):
            self.close_connection = True  # Navigation/React cancellation is normal.

    def _body(self):
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not lengths[0].isdigit():
            raise APIError("A single bounded JSON body is required.", 400)
        length = int(lengths[0])
        if length > MAX_BODY:
            # Closing with unread upload bytes can discard the 413 response on
            # Windows. Drain only the bounded limit plus one byte, never decode
            # or accept it; arbitrarily large/slow uploads remain bounded.
            remaining = MAX_BODY + 1
            while remaining:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)
            raise APIError("The review is too large. Submit at most 1 MB of structured review data.", 413)
        if not length:
            raise APIError("A JSON request body is required.", 400)
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"), object_pairs_hook=no_duplicate_keys,
                              parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        except (ValueError, UnicodeError, RecursionError):
            raise APIError("The request is not valid JSON.", 400) from None

    def _file(self, path, content_type, *, pdf=False, report=False, expected_hash=None):
        raw = path.read_bytes()
        if pdf and digest(raw) != expected_hash:
            raise APIError("The PDF changed while it was being opened. Reimport the original source.", 409)
        headers = {"Content-Disposition": "inline" if pdf or report else f'attachment; filename="{path.name}"'}
        start, end, status = 0, len(raw) - 1, 200
        if pdf:
            headers["Accept-Ranges"] = "bytes"
            requested = self.headers.get("Range")
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                if not match or not any(match.groups()):
                    raise APIError("The requested PDF byte range is invalid.", 416)
                left, right = match.groups()
                if left:
                    start = int(left)
                    end = min(int(right), end) if right else end
                else:
                    start = max(0, len(raw) - int(right))
                if start > end or start >= len(raw):
                    raise APIError("The requested PDF byte range is outside this file.", 416)
                status = 206
                headers["Content-Range"] = f"bytes {start}-{end}/{len(raw)}"
        body = raw[start:end + 1]
        self._headers(status, content_type, len(body), extra=headers, report=report)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _route(self):
        self._guard(write=self.command == "POST")
        if len(self.path) > 8192:
            raise APIError("The request URL is too long.", 414)
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        if "\\" in path or "\x00" in path or any(p in {".", ".."} for p in path.split("/")):
            raise APIError("That resource is not available.", 404)
        params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=4)
        if params and (not re.fullmatch(r"/api/papers/paper-[a-f0-9]{32}/pages/\d+", path) or set(params) != {"quote"} or len(params["quote"]) != 1):
            raise APIError("Unsupported request parameters.", 400)
        service = self.server.service
        if self.command in {"GET", "HEAD"}:
            if path == "/api/session":
                return self._json(200, {"csrf_token": self.server.csrf_token, "source": service.source,
                                       "settings": {"local_only": True, "external_requests": bool(getattr(service.execution_runtime, "enabled", False)), "version": "research-dashboard-v1"}})
            routes = {"/api/dashboard": service.dashboard, "/api/papers": service.papers,
                      "/api/questions": service.questions, "/api/opportunities": service.opportunities, "/api/reports": service.reports}
            if path in routes:
                return self._json(200, routes[path]())
            if path == "/api/research-sessions":
                return self._json(200, service.sessions.index())
            if match := re.fullmatch(r"/api/research-sessions/(session-[a-f0-9]{32})", path):
                return self._json(200, service.sessions.detail(match.group(1)))
            if match := re.fullmatch(r"/api/research-sessions/(session-[a-f0-9]{32})/execution", path):
                record = service.sessions._get(match.group(1))
                if not record.get("execution_id"):
                    raise APIError("This session has no execution preview.", 404)
                return self._json(200, service.sessions.execution.public(record["execution_id"], record["session_id"]))
            if match := re.fullmatch(r"/api/research-sessions/(session-[a-f0-9]{32})/exports/(export-[a-f0-9]{32})/(html|excel)", path):
                ident, export_id, kind = match.groups()
                file = service.sessions.export_file(ident, export_id, kind)
                return self._file(file, "text/html; charset=utf-8" if kind == "html" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", report=kind == "html")
            if match := re.fullmatch(r"/api/papers/(paper-[a-f0-9]{32})(?:/(analysis|review|history|pdf|pages/(\d+)))?", path):
                ident, suffix, page = match.groups()
                if suffix == "pdf":
                    acquired, pdf_path = service._pdf(ident)
                    return self._file(pdf_path, "application/pdf", pdf=True, expected_hash=acquired["content_hash"])
                if page:
                    return self._json(200, service.page(ident, int(page), params.get("quote", [""])[0]))
                callback = service.history if suffix == "history" else service.review if suffix in {"analysis", "review"} else service.paper
                return self._json(200, callback(ident))
            if match := re.fullmatch(r"/api/reports/(report-[a-f0-9]{32})/current-excel", path):
                raw = service.report_current_workbook(match.group(1))
                self._headers(200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", len(raw),
                              extra={"Content-Disposition": 'attachment; filename="research-workbook-current.xlsx"'})
                if self.command != "HEAD":
                    self.wfile.write(raw)
                return
            if match := re.fullmatch(r"/api/reports/(report-[a-f0-9]{32})/(html|excel)", path):
                ident, format = match.groups()
                if format == "html":
                    raw = service.report_html(ident)
                    disposition = 'attachment; filename="research-evidence-report.html"' if self.headers.get("Sec-Fetch-Dest") != "document" else 'inline; filename="research-evidence-report.html"'
                    self._headers(200, "text/html; charset=utf-8", len(raw), extra={"Content-Disposition": disposition}, report=True)
                    if self.command != "HEAD":
                        self.wfile.write(raw)
                    return
                return self._file(service.report_file(ident, format), "text/html; charset=utf-8" if format == "html" else
                                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", report=format == "html")
            if match := re.fullmatch(r"/api/reports/(report-[a-f0-9]{32})", path):
                return self._json(200, service.report_view(match.group(1)))
            if path.startswith("/api/"):
                raise APIError("That API operation is not available.", 404)
            if path == "/":
                asset = self.server.frontend_dist / "index.html"
            elif re.fullmatch(r"/assets/[A-Za-z0-9._-]+\.(?:js|css|svg|png|webp|woff2?)", path):
                asset = self.server.frontend_dist / path.lstrip("/")
            elif path == "/favicon.svg":
                asset = self.server.frontend_dist / "favicon.svg"
            else:
                raise APIError("That page is not available.", 404)
            if not asset.resolve().is_relative_to(self.server.frontend_dist) or not asset.is_file():
                raise APIError("The frontend is not built. Run npm.cmd --prefix frontend run build, then restart the dashboard.", 404)
            raw = asset.read_bytes()
            self._headers(200, (mimetypes.guess_type(asset)[0] or "application/octet-stream") + ("; charset=utf-8" if asset.suffix in {".html", ".js", ".css", ".svg"} else ""), len(raw))
            if self.command != "HEAD":
                self.wfile.write(raw)
            return
        if self.command == "POST":
            body = self._body()
            if path == "/api/research-sessions":
                return self._json(201, service.sessions.create(body))
            if match := re.fullmatch(r"/api/research-sessions/(session-[a-f0-9]{32})(?:/(start|export|execute))?", path):
                ident, action = match.groups()
                if action == "execute":
                    return self._json(200, service.sessions.execution.execute(service.sessions._get(ident), body))
                return self._json(200, service.sessions.start(ident, body) if action == "start" else
                    service.sessions.export(ident, body) if action == "export" else service.sessions.update(ident, body))
            if path == "/api/reports":
                return self._json(201, service.generate_report(body))
            if match := re.fullmatch(r"/api/papers/(paper-[a-f0-9]{32})/(review/draft|review/finalize|evidence/validate)", path):
                ident, operation = match.groups()
                result = service.evidence(ident, body) if operation == "evidence/validate" else service.save_review(ident, body, approve=operation == "review/finalize")
                return self._json(200, result)
        raise APIError("That operation is not available.", 404)

    def _handle(self):
        try:
            self._route()
        except APIError as exc:
            self._json(exc.status, {"error": str(exc)})
        except ProcessingError as exc:
            self._json(422, {"error": str(exc)})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except (OSError, sqlite3.Error):
            self._json(503, {"error": "A local file or database is unavailable. Close other writers, check OneDrive synchronization, and try again. Existing saved reviews were preserved."})
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            self._json(422, {"error": "The saved data or review request has an invalid structure. Reload the paper and check the edited fields."})

    do_GET = _handle
    do_HEAD = _handle
    do_POST = _handle

    def do_OPTIONS(self):
        self._json(403, {"error": "Cross-origin requests are not supported."})
