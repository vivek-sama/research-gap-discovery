"""Conservative public HTTPS PDF acquisition, with no API credentials or cookies."""

import http.client
import ipaddress
from pathlib import Path
import re
import socket
import ssl
import time
from urllib.parse import parse_qsl, urljoin, urlsplit, urlunsplit

from .records import ProcessingError, digest, now, paper_id


MAX_BYTES = 30 * 1024 * 1024
ACQUISITION_VERSION = "pdf-acquisition-v1"


class DownloadError(ProcessingError):
    def __init__(self, status, message, *, http_status=None):
        super().__init__(message)
        self.status = status
        self.http_status = http_status


def safe_destination(url, resolver=socket.getaddrinfo):
    """Resolve once, reject every nonpublic answer, and return a pinned IP."""
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.port not in {None, 443} or "\\" in url or any(ord(c) < 33 for c in url)):
            raise ValueError()
        host = parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        if host == "ssrn.com" or host.endswith(".ssrn.com"):
            raise DownloadError("access_restricted", "SSRN requires the manual-import workflow; no automated SSRN downloads.")
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise ValueError()
        if any(re.search(r"token|key|secret|signature|credential|auth|password", key, re.I) for key, _ in parse_qsl(parsed.query)):
            raise DownloadError("access_restricted", "Credential-bearing PDF links are not used automatically.")
        addresses = resolver(host, 443, type=socket.SOCK_STREAM)
        ips = list(dict.fromkeys(item[4][0] for item in addresses))
        if not ips:
            raise ValueError()
        for value in ips:
            ip = ipaddress.ip_address(value)
            if not ip.is_global or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
                raise ValueError()
            # Refuse transition addresses which may embed a local IPv4 destination.
            if isinstance(ip, ipaddress.IPv6Address) and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96")):
                raise ValueError()
        clean = urlunsplit(("https", host if ":" not in host else f"[{host}]", parsed.path or "/", parsed.query, ""))
        return clean, host, ips[0]
    except DownloadError:
        raise
    except (ValueError, UnicodeError, OSError):
        raise DownloadError("download_failed", "Unsafe or unresolved PDF destination; only public HTTPS on port 443 is allowed.") from None


class PinnedHTTPS(http.client.HTTPSConnection):
    """Connect to the validated address, retaining hostname TLS verification/SNI."""
    def __init__(self, host, ip, timeout):
        super().__init__(host, timeout=timeout, context=ssl.create_default_context())
        self.pinned_ip = ip

    def connect(self):
        sock = socket.create_connection((self.pinned_ip, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class PublicPDFDownloader:
    def __init__(self, *, resolver=socket.getaddrinfo, connection=PinnedHTTPS,
                 max_bytes=MAX_BYTES, timeout=10, deadline=90, max_redirects=3, max_requests=60, before_request=None,
                 headers=None, max_retries=0):
        self.resolver, self.connection = resolver, connection
        self.max_bytes, self.timeout, self.deadline = max_bytes, timeout, deadline
        self.max_redirects = max_redirects
        self.requests = 0
        self.max_requests = max_requests
        self.before_request = before_request
        self.headers = headers or {}
        self.max_retries = max_retries

    def download(self, url):
        started = time.monotonic()
        transient_retries = 0
        for hop in range(self.max_redirects + 1):
            if self.requests >= self.max_requests:
                raise DownloadError("download_failed", "PDF request budget exhausted; no further network calls were made.")
            if self.before_request:
                self.before_request(url)  # Durable authorization before DNS, TLS or HTTP, including redirects.
            url, host, ip = safe_destination(url, self.resolver)
            connection = self.connection(host, ip, self.timeout)
            try:
                if time.monotonic() - started > self.deadline:
                    raise DownloadError("download_failed", "PDF download exceeded its time limit.")
                target = urlsplit(url)
                self.requests += 1
                req_headers = {
                    "Accept": "application/pdf",
                    "User-Agent": "research-gap-discovery/0.2",
                    "Accept-Encoding": "identity",
                    **self.headers,
                }
                if host == "content.openalex.org" or host.endswith(".openalex.org"):
                    import os
                    openalex_key = os.environ.get("OPENALEX_API_KEY", "").strip()
                    if openalex_key and "Authorization" not in req_headers:
                        req_headers["Authorization"] = f"Bearer {openalex_key}"
                connection.request("GET", target.path + ("?" + target.query if target.query else ""), headers=req_headers)
                response = connection.getresponse()
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.getheader("Location")
                    if not location or hop == self.max_redirects:
                        raise DownloadError("download_failed", "PDF redirect limit reached or redirect was missing a destination.")
                    url = urljoin(url, location)
                    continue  # Validate and pin the next destination independently.
                if response.status in {401, 403, 429, 451}:
                    raise DownloadError("access_restricted", f"PDF host denied access (HTTP {response.status}); use authorized manual import.", http_status=response.status)
                if response.status in {404, 410}:
                    raise DownloadError("pdf_unavailable", f"PDF link unavailable (HTTP {response.status}).", http_status=response.status)
                if response.status in {500, 502, 503, 504}:
                    if transient_retries < self.max_retries and (time.monotonic() - started) < self.deadline:
                        transient_retries += 1
                        time.sleep(0.5)
                        continue
                    raise DownloadError("download_failed", f"PDF host returned HTTP {response.status}.", http_status=response.status)
                if response.status != 200:
                    raise DownloadError("download_failed", f"PDF host returned HTTP {response.status}.", http_status=response.status)
                mime = (response.getheader("Content-Type") or "").split(";", 1)[0].lower().strip()
                if mime not in {"application/pdf", "application/octet-stream"}:
                    raise DownloadError("invalid_pdf", "PDF response had an unexpected content type; HTML is never accepted.")
                if (response.getheader("Content-Encoding") or "identity").lower() != "identity":
                    raise DownloadError("invalid_pdf", "Compressed HTTP responses are not accepted for PDF downloads.")
                length = response.getheader("Content-Length")
                if length and (not length.isdecimal() or int(length) > self.max_bytes):
                    raise DownloadError("download_failed", "PDF declared size is invalid or exceeds the file-size limit.")
                chunks, size = [], 0
                while True:
                    if time.monotonic() - started > self.deadline:
                        raise DownloadError("download_failed", "PDF download exceeded its time limit.")
                    block = response.read(min(65536, self.max_bytes - size + 1))
                    if not block:
                        break
                    chunks.append(block)
                    size += len(block)
                    if size > self.max_bytes:
                        raise DownloadError("download_failed", "PDF exceeded the file-size limit.")
                if length and size != int(length):
                    raise DownloadError("invalid_pdf", "PDF response was incomplete.")
                return b"".join(chunks), url
            except DownloadError:
                raise
            except TimeoutError:
                if transient_retries < self.max_retries and (time.monotonic() - started) < self.deadline:
                    transient_retries += 1
                    time.sleep(0.5)
                    continue
                raise DownloadError("timeout", "PDF request timed out; no retry was made.") from None
            except (OSError, http.client.HTTPException):
                raise DownloadError("download_failed", "PDF network/TLS request failed; no credentials were sent.") from None
            finally:
                connection.close()
        raise DownloadError("download_failed", "PDF redirect limit exceeded.")


def validate_pdf(content):
    if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-2048:]:
        raise DownloadError("invalid_pdf", "Missing PDF signature or end marker; file may be HTML or incomplete.")
    try:
        from extraction.reader import inspect_pdf
        pages, encrypted = inspect_pdf(content)
        if encrypted:
            raise DownloadError("access_restricted", "Password-protected PDFs require an authorized, unlocked manual copy.")
        if not pages:
            raise DownloadError("invalid_pdf", "PDF contains no pages.")
    except ProcessingError:
        raise
    except Exception:
        raise DownloadError("invalid_pdf", "PDF structure could not be parsed.") from None


class Acquirer:
    def __init__(self, store, downloader=None):
        self.store = store
        self.downloader = downloader or PublicPDFDownloader()

    def _existing(self, paper):
        record = self.store.get("acquisition", paper_id(paper))
        if record and record.get("pdf_path"):
            path = self.store.local_path(record["pdf_path"])
            if path.is_file() and path.stat().st_size <= MAX_BYTES and digest(path.read_bytes()) == record["content_hash"]:
                return {**record, "cache_hit": True}
        return None

    def _save(self, paper, content, status, **source):
        validate_pdf(content)
        checksum = digest(content)
        relative = "pdfs/" + checksum + ".pdf"
        path = self.store.local_path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or digest(path.read_bytes()) != checksum:
            temporary = path.with_suffix(".pdf.tmp")
            temporary.write_bytes(content)
            temporary.replace(path)
        record = {"status": status, "paper": paper.to_dict(), "content_hash": checksum,
                  "pdf_path": relative, "bytes": len(content), "acquired_at": now(), "cache_hit": False,
                  "identity_status": "metadata_link_only_requires_human_check", **source}
        self.store.event("acquisition", paper_id(paper), {"status": status, "content_hash": checksum})
        return self.store.put("acquisition", paper_id(paper), ACQUISITION_VERSION, checksum, record)

    def import_pdf(self, paper, source_path):
        """Explicit local import may intentionally replace an older paper version."""
        try:
            path = Path(source_path)
            if not path.is_file():
                raise DownloadError("pdf_unavailable", "Manual PDF does not exist.")
            if path.stat().st_size > MAX_BYTES:
                raise DownloadError("download_failed", "Manual PDF exceeds the file-size limit.")
            content = path.read_bytes()
            if len(content) > MAX_BYTES:
                raise DownloadError("download_failed", "Manual PDF exceeds the file-size limit.")
            existing = self._existing(paper)
            if existing and existing["content_hash"] == digest(content):
                return existing
            return self._save(paper, content, "manually_imported", import_name=path.name)
        except DownloadError as exc:
            return self._failure(paper, exc.status, str(exc))
        except OSError:
            return self._failure(paper, "download_failed", "Manual PDF could not be read.")

    def _failure(self, paper, status, message, attempts=None):
        record = {"paper_id": paper_id(paper), "paper": paper.to_dict(), "status": status,
                  "error": message, "attempts": attempts or [], "created_at": now()}
        self.store.event("acquisition", paper_id(paper), record)
        return record  # Failures never replace a previously successful artifact.

    def acquire(self, paper, *, approved=False):
        if existing := self._existing(paper):
            return existing
        if not paper.pdf_urls:
            return self._failure(paper, "pdf_unavailable", "No provider-reported PDF links; use manual import.")
        if not approved:
            return self._failure(paper, "download_failed", "PDF network access requires explicit approval.")
        attempts = []
        for url in list(dict.fromkeys(paper.pdf_urls))[:3]:
            try:
                content, final_url = self.downloader.download(url)
                return self._save(paper, content, "downloaded", source_url=final_url)
            except DownloadError as exc:
                attempts.append({"status": exc.status, "error": str(exc)})
        priority = ("access_restricted", "invalid_pdf", "download_failed", "pdf_unavailable", "timeout")
        # An unlisted status must still produce a failure record, never an uncaught StopIteration.
        status = next((s for s in priority if any(a["status"] == s for a in attempts)), "download_failed")
        return self._failure(paper, status, "Automatic acquisition did not obtain a valid PDF; use authorized manual import.", attempts)
