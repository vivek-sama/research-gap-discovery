"""Small, gated JSON transport with persistent cache and bounded retries."""

from email.utils import parsedate_to_datetime
import hashlib
import json
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .models import DiscoveryError


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward credentials or follow metadata links.


def request_cache_key(url, *, params=None, body=None):
    signature = json.dumps(["POST" if body is not None else "GET", url, params or {}, body], sort_keys=True)
    return hashlib.sha256(signature.encode()).hexdigest()


class Transport:
    HOSTS = {"api.openalex.org", "api.semanticscholar.org", "generativelanguage.googleapis.com"}

    def __init__(self, store, *, live=False, max_requests=60, opener=None, sleep=time.sleep, timeout=30,
                 max_attempts=3, before_attempt=None, stop_on_unavailable=False):
        self.store, self.live = store, live
        self.max_requests, self.requests = max_requests, 0
        self.opener = opener or build_opener(NoRedirects()).open
        self.sleep = sleep
        self.last_request = {}
        self.cache_hits = 0
        self.blocked_hosts = set()
        self.timeout = timeout
        if type(max_attempts) is not int or not 1 <= max_attempts <= 3:
            raise ValueError("Allow one to three attempts per request.")
        self.max_attempts = max_attempts
        self.before_attempt = before_attempt
        self.stop_on_unavailable = stop_on_unavailable

    def request(self, url, *, params=None, headers=None, body=None, validator=None, rejected_response=None):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in self.HOSTS or parsed.query or parsed.username:
            raise DiscoveryError("Only documented provider HTTPS endpoints are allowed.")
        method = "POST" if body is not None else "GET"
        # Credentials go in headers, never cache keys, logs or exports.
        key = request_cache_key(url, params=params, body=body)
        cached = self.store.cached(key)
        if cached is not None:
            if validator:
                validator(cached)  # An invalid legacy cache must not trigger a hidden replacement call.
            self.cache_hits += 1
            return cached
        if not self.live:
            raise DiscoveryError("Live API calls are disabled. Explicit approval is required.")
        if parsed.hostname in self.blocked_hosts:
            raise DiscoveryError(f"{parsed.hostname}: further requests stopped after a provider, access or quota failure in this run.", code="provider_stopped")
        request_url = url + ("?" + urlencode(params) if params else "")
        data = json.dumps(body).encode() if body is not None else None
        request = Request(request_url, data=data, headers={
            "User-Agent": "research-gap-discovery/0.1", "Accept": "application/json",
            "Content-Type": "application/json", **(headers or {})}, method=method)
        for attempt in range(self.max_attempts):
            if self.requests >= self.max_requests:
                raise DiscoveryError("Per-run request limit reached; partial results will be retained.", code="request_budget")
            elapsed = time.monotonic() - self.last_request.get(parsed.hostname, 0)
            self.sleep(max(0, 1.1 - elapsed))
            if self.before_attempt:
                self.before_attempt()
            self.requests += 1
            self.last_request[parsed.hostname] = time.monotonic()
            try:
                with self.opener(request, timeout=self.timeout) as response:
                    raw = response.read(10_000_001)
                try:
                    if len(raw) > 10_000_000:
                        raise DiscoveryError("Provider response exceeded the metadata size limit.")
                    payload = json.loads(raw)
                    if not isinstance(payload, dict) or "error" in payload:
                        raise DiscoveryError("Provider returned an invalid or error JSON object.")
                    if validator:
                        validator(payload)  # Never cache malformed/truncated or invalid model selections.
                except Exception as exc:
                    if rejected_response is not None:
                        try:
                            rejected_response(raw, exc)  # Exact body bytes, never headers or a reconstructed object.
                        except Exception:
                            pass  # Diagnostic failure must not replace validation or trigger a retry.
                    raise
                self.store.cache(key, payload)
                return payload
            except HTTPError as exc:
                status = exc.code
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                exc.close()
                if status == 503 and self.stop_on_unavailable:
                    self.blocked_hosts.add(parsed.hostname)
                    raise DiscoveryError(f"{parsed.hostname}: HTTP 503; provider unavailable. Live work stopped to preserve the approved allowance.", code="provider_unavailable", http_status=status) from None
                if status not in {429, 500, 502, 503, 504} or attempt == self.max_attempts - 1:
                    if status in {401, 403, 429}:
                        self.blocked_hosts.add(parsed.hostname)
                    code = "quota" if status == 429 else "provider_unavailable" if status in {500, 502, 503, 504} else "access" if status in {401, 403} else "http_error"
                    raise DiscoveryError(f"{parsed.hostname}: HTTP {status}; check access/quota or retry later.", code=code, http_status=status) from None
                delay = 2 ** (attempt + 1)
                if retry_after:
                    try:
                        delay = max(delay, float(retry_after))
                    except ValueError:
                        try:
                            delay = max(delay, parsedate_to_datetime(retry_after).timestamp() - time.time())
                        except (ValueError, TypeError, OverflowError):
                            pass
                if delay > 60:
                    self.blocked_hosts.add(parsed.hostname)
                    raise DiscoveryError(f"{parsed.hostname}: rate limited; retry after the provider cooldown.", code="quota", http_status=status) from None
                self.sleep(delay)
            except (URLError, TimeoutError, socket.timeout, OSError) as exc:
                if attempt == self.max_attempts - 1:
                    code = "timeout" if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError) else "network"
                    raise DiscoveryError(f"{parsed.hostname}: network request failed after {self.max_attempts} attempts.", code=code) from None
                self.sleep(2 ** (attempt + 1))
            except (ValueError, UnicodeError, RecursionError):
                raise DiscoveryError(f"{parsed.hostname}: malformed JSON response.", code="invalid_json") from None
        raise DiscoveryError("Request failed.")
