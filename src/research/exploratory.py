"""Read-only preparation and separately authorized one-shot exploratory research."""

import argparse
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.request import build_opener
from uuid import uuid4

from analysis.exploratory import (INSTRUCTION, LABEL, MODEL, SCHEMA, STATUS, VERSION, build_catalog, validate_synthesis)
from analysis.external import read_document
from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError
from discovery.transport import NoRedirects, Transport, request_cache_key
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, digest, now
from research.config import load_environment
from research.consolidation import LIMITS
from research.model import JSONModel
from research.model_test import FLASH_LITE_PROFILE, failure_category, wire_body

ROOT = Path(__file__).resolve().parents[2]
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
MAX_OUTPUT_TOKENS = 8192
MAX_REQUEST_BYTES = 180_000


def strict_json(text):
    def pairs(entries):
        value = {}
        for key, item in entries:
            if key in value:
                raise ProcessingError("Model JSON contains duplicate keys.")
            value[key] = item
        return value
    def invalid(_):
        raise ProcessingError("Model JSON contains non-finite numbers.")
    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid)
    except (ValueError, TypeError, RecursionError):
        raise ProcessingError("Model output is malformed or excessively nested JSON.") from None


def parse_provider(response, catalog, api_key=""):
    try:
        if api_key and api_key in json.dumps(response, ensure_ascii=False):
            raise ProcessingError("Provider output failed the private-credential exclusion check.")
        candidates = response["candidates"]
        if len(candidates) != 1 or candidates[0].get("finishReason") != "STOP":
            raise ProcessingError("Exploratory model output was blocked, truncated or incomplete.")
        raw = "".join(p["text"] for p in candidates[0]["content"]["parts"] if "text" in p and not p.get("thought"))
        value = strict_json(raw)
        return value, validate_synthesis(value, catalog)
    except (KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise ProcessingError("Provider response has invalid structured-output metadata.") from None


def generate(client, catalog):
    return client.generate(VERSION, INSTRUCTION, catalog, SCHEMA, max_output_tokens=MAX_OUTPUT_TOKENS)


class PreviewCaptured(Exception):
    pass


def request_body(catalog):
    class Preview:
        def request(self, url, *, headers, body):
            self.body = body
            raise PreviewCaptured()
    preview = Preview()
    try:
        generate(JSONModel(preview, "offline-construction-only", MODEL, approved=True,
                           sharing_authorized=True, free_tier_confirmed=True), catalog)
    except PreviewCaptured:
        pass
    return preview.body


class ValidatedCache:
    """Isolated immutable JSON cache. Reads and writes revalidate the whole result."""
    def __init__(self, directory, catalog, api_key=""):
        self.directory, self.catalog, self.api_key = Path(directory), catalog, api_key

    def path(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ProcessingError("Invalid isolated cache identity.")
        return self.directory / (key + ".json")

    def cached(self, key):
        path = self.path(key)
        if not path.exists():
            return None
        response = read_document(path)
        parse_provider(response, self.catalog, self.api_key)
        return response

    def cache(self, key, response):
        value, _ = parse_provider(response, self.catalog, self.api_key)
        # Persist only validated final JSON and sanitized observed model identity,
        # never thought content, credentials or arbitrary provider metadata.
        model = response.get("modelVersion")
        model = model if isinstance(model, str) and re.fullmatch(r"gemini-[\w.\-]{1,100}", model, re.ASCII) else None
        canonical = {"modelVersion": model, "candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(value, ensure_ascii=False)}]}}]}
        path = self.path(key)
        self.directory.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if self.cached(key) != canonical:
                raise ProcessingError("A different immutable response already exists for this request.")
            return
        with path.open("x", encoding="utf-8") as file:
            json.dump(canonical, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())


class ExploratoryTransport(Transport):
    """One exact prepared request, full validation before cache insertion, no retries."""
    def __init__(self, cache, catalog, api_key, receipt, *, ledger=None, live=False, recheck=None, opener=None):
        self.catalog, self.api_key, self.receipt = catalog, api_key, Path(receipt)
        self.ledger, self.recheck = ledger, recheck
        self.expected = request_body(catalog)
        self.wire_expected = wire_body(self.expected, FLASH_LITE_PROFILE)
        if len(json.dumps(self.wire_expected).encode()) > MAX_REQUEST_BYTES:
            raise ProcessingError("The complete exploratory request exceeds its bound; sources were not truncated.")
        self.input_key = digest(json.dumps(self.wire_expected).encode())
        self.http_status, self.provider_model = None, None
        self.authentication_error, self.owns_receipt = False, False
        def offline_only(*args, **kwargs):
            raise ProcessingError("Cache-only reporting cannot open an HTTP connection.")
        self.http_opener = opener or (build_opener(NoRedirects()).open if live else offline_only)
        super().__init__(cache, live=live, max_requests=1, max_attempts=1, timeout=60,
                         stop_on_unavailable=True, before_attempt=self.reserve, opener=self.open_once)

    def reserve(self):
        if not self.ledger or not self.recheck:
            raise ProcessingError("Research transmission requires the original ledger and source recheck.")
        if self.recheck() != self.input_key:
            raise ProcessingError("Source input changed after preflight; no request was reserved or sent.")
        self.receipt.parent.mkdir(parents=True, exist_ok=True)
        with self.receipt.open("x", encoding="utf-8") as file:
            self.owns_receipt = True
            json.dump({"status": "attempt_intent", "requested_model": MODEL, "input_key": self.input_key,
                       "created_at": now(), "researcher_approval": False}, file)
            file.flush(); os.fsync(file.fileno())
        self.ledger.consume("gemini_attempts")

    def open_once(self, request, **kwargs):
        try:
            response = self.http_opener(request, **kwargs)
            self.http_status = response.getcode()
            return response
        except HTTPError as exc:
            self.http_status = exc.code
            raise

    def request(self, url, *, params=None, headers=None, body=None, validator=None):
        if url != URL or params or body != self.expected or headers != {"x-goog-api-key": self.api_key}:
            raise ProcessingError("Only the prepared four-paper request to gemini-3.5-flash-lite is authorized.")
        if self.requests:
            raise ProcessingError("This exploratory attempt is already spent; automatic retries are forbidden.")
        def check(response):
            parse_provider(response, self.catalog, self.api_key)
            model = response.get("modelVersion")
            self.provider_model = model if isinstance(model, str) and re.fullmatch(r"gemini-[\w.\-]{1,100}", model, re.ASCII) else None
        return super().request(url, headers=headers, body=self.wire_expected, validator=check)


def synthesize(catalog, transport, *, execution_mode):
    if execution_mode not in {"live", "mocked", "cached"}:
        raise ProcessingError("Exploratory execution provenance must be explicit.")
    value = generate(JSONModel(transport, transport.api_key, MODEL, approved=True,
                              sharing_authorized=True, free_tier_confirmed=True), catalog)
    validated = validate_synthesis(value, catalog)
    return {"schema_version": 1, "version": VERSION, "status": STATUS, "label": LABEL,
        "created_at": now(), "input_key": transport.input_key, "execution_mode": execution_mode,
        "synthetic": catalog["synthetic"], "requested_model": MODEL, "provider_reported_model": transport.provider_model,
        "researcher_approved": False, "human_review_status": "pending", "literature_verification_status": "not_performed",
        "source_catalog": deepcopy(catalog), "model_response": deepcopy(value), "synthesis": validated, "http_attempts": transport.requests,
        "cache_hit": transport.cache_hits > 0, "warnings": [LABEL,
            "Source quotation matching establishes location, not interpretation or author attribution.",
            "Suggested methodology and data access remain unverified. No literature verification search was performed.",
            "This result is excluded from trusted synthesis and approval workflows.", *catalog["warnings"]]}


def prepare(root, data, papers, env_file, *, free_confirmed):
    load_environment(env_file)
    if (not os.getenv("GEMINI_API_KEY", "").strip() or not free_confirmed
            or os.getenv("FREE_TIER_CONFIRMED", "false").lower() != "true"
            or os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}):
        raise ProcessingError("Private credentials, independently confirmed free-tier access and disabled billing are required.")
    catalog = build_catalog(ReadOnlyStore(data), read_document(papers))
    body = request_body(catalog)
    wire = wire_body(body, FLASH_LITE_PROFILE)
    raw = json.dumps(wire).encode()
    if len(raw) > MAX_REQUEST_BYTES:
        raise ProcessingError("The complete request exceeds its bound; nothing was truncated.")
    ledger = AttemptLedger(root / "data/technical-evaluation/live-budget.json", LIMITS)
    before = ledger.snapshot()
    receipt = root / "data/automated-research/attempt.json"
    if receipt.exists() or receipt.with_name("result.json").exists():
        raise ProcessingError("The separately authorized research attempt already has a receipt; no automatic repeat is allowed.")
    if ledger.path.with_name(ledger.path.name + ".lock").exists() or before["gemini_attempts"] >= LIMITS["gemini_attempts"]:
        raise ProcessingError("The original request ledger is locked or exhausted.")
    cache = ValidatedCache(root / "data/automated-research/cache", catalog, os.environ["GEMINI_API_KEY"])
    cached = cache.cached(request_cache_key(URL, body=wire))
    report = {"status": "ready_pending_separate_live_authorization", "live_request_executed": False,
        "http_attempts": 0, "model": MODEL, "request_version": VERSION, "input_key": digest(raw),
        "paper_count": len(catalog["papers"]), "claim_count": len(catalog["claims"]), "evidence_count": len(catalog["evidence"]),
        "candidate_questions": sum(c["role"] == "gaps" for c in catalog["claims"].values()),
        "source_papers": [{"paper_id": ident, "title": p["title"], "pdf_sha256": p["content_hash"],
            "physical_pdf_pages": p["physical_pdf_pages"], "extraction_status": p["extraction_status"],
            "source_review_id": p["source_review_id"], "quarantined_claims_excluded": p["quarantined_claim_count"]} for ident, p in catalog["papers"].items()],
        "request_body_bytes": len(raw), "schema_bytes": len(json.dumps(SCHEMA).encode()),
        "estimated_input_tokens": math.ceil(len(raw) / 4), "estimate_note": "UTF-8 bytes/4 heuristic including schema; not provider token counting. No token-count probe was made.",
        "max_output_tokens": MAX_OUTPUT_TOKENS, "thinking_configuration": "provider_default_minimal",
        "sampling_parameters_omitted": True, "max_http_attempts": 1, "retries": 0, "researcher_approved": False,
        "literature_verification_status": "not_performed", "validated_cache_available": cached is not None,
        "ledger_before": {k: before[k] for k in LIMITS}, "remaining_gemini_attempts": LIMITS["gemini_attempts"] - before["gemini_attempts"]}
    return catalog, cache, ledger, receipt, report, wire


def write_exclusive(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("preflight", "run-once", "report"))
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--papers", type=Path, default=ROOT / "data/benchmark-papers.json")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--confirm-free-tier-and-billing-disabled", action="store_true")
    parser.add_argument("--approve-gemini-3-5-flash-lite-research", action="store_true")
    parser.add_argument("--authorize-benchmark-content-sharing", action="store_true")
    parser.add_argument("--input-key")
    parser.add_argument("--show-request", action="store_true", help="Print the prepared private request on offline preflight only; never credentials")
    parser.add_argument("--excel", action="store_true")
    args = parser.parse_args(argv)
    transport = None
    try:
        if args.command == "report":
            catalog = build_catalog(ReadOnlyStore(args.data_dir), read_document(args.papers))
            cache = ValidatedCache(ROOT / "data/automated-research/cache", catalog)
            transport = ExploratoryTransport(cache, catalog, "offline-cache-only", ROOT / "data/automated-research/attempt.json")
            result = synthesize(catalog, transport, execution_mode="cached")
        else:
            if args.command == "run-once":
                if not all((args.approve_gemini_3_5_flash_lite_research, args.authorize_benchmark_content_sharing,
                            args.confirm_free_tier_and_billing_disabled, args.input_key)):
                    raise ProcessingError("Separate model-specific research approval, benchmark content-sharing authorization, independent billing/free-tier confirmation and the inspected input key are required.")
                if args.data_dir.resolve() != (ROOT / "data").resolve() or args.papers.resolve() != (ROOT / "data/benchmark-papers.json").resolve():
                    raise ProcessingError("The one-shot live test must use the original benchmark workspace and manifest.")
            catalog, cache, ledger, receipt, report, wire = prepare(ROOT, args.data_dir, args.papers, args.env_file,
                free_confirmed=args.confirm_free_tier_and_billing_disabled)
            if args.command == "preflight":
                if args.show_request:
                    report["proposed_request"] = wire
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 0
            if args.input_key != report["input_key"]:
                raise ProcessingError("The inspected input key differs from the exact current request. Rerun offline preflight.")
            if catalog["synthetic"]:
                raise ProcessingError("The real research command does not accept a synthetic workspace.")
            def recheck():
                current = build_catalog(ReadOnlyStore(args.data_dir), read_document(args.papers))
                return digest(json.dumps(wire_body(request_body(current), FLASH_LITE_PROFILE)).encode())
            transport = ExploratoryTransport(cache, catalog, os.environ["GEMINI_API_KEY"], receipt, ledger=ledger,
                                             live=True, recheck=recheck)
            try:
                result = synthesize(catalog, transport, execution_mode="live")
            except (DiscoveryError, ProcessingError, OSError, ValueError, TypeError):
                result = {"status": "failed", "error_category": failure_category(sys.exception(), transport) if transport.requests else "precondition_failed",
                          "researcher_approved": False}
            after = ledger.snapshot()
            report.update(status=result["status"], http_attempts=transport.requests, http_status=transport.http_status,
                live_request_executed=transport.requests > 0,
                provider_reported_model=transport.provider_model, cache_hit=transport.cache_hits > 0,
                ledger_after={k: after[k] for k in LIMITS}, remaining_gemini_attempts=LIMITS["gemini_attempts"] - after["gemini_attempts"])
            if "error_category" in result:
                report["error_category"] = result["error_category"]
            if transport.owns_receipt:
                write_exclusive(receipt.with_name("result.json"), report)
            if result["status"] == "failed":
                print(json.dumps(report, indent=2))
                return 2
        from reporting.exploratory import export_result
        output = ROOT / "reports/automated-research" / str(uuid4())
        files = export_result(result, output, excel=args.excel)
        print(json.dumps({"status": result["status"], "execution_mode": result["execution_mode"],
                          "http_attempts": transport.requests, "cache_hit": transport.cache_hits > 0,
                          "researcher_approved": False, "files": files,
                          "request_summary": report if args.command == "run-once" else None}, indent=2))
        return 0
    except (ProcessingError, DiscoveryError) as exc:
        print(json.dumps({"status": "stopped", "error": str(exc),
                          "live_request_executed": bool(transport and transport.requests),
                          "http_attempts": transport.requests if transport else 0}))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        print(json.dumps({"status": "stopped", "error": "Invalid local input or unavailable isolated storage. Inspect the receipt and ledger before any separately authorized continuation."}))
    return 2


if __name__ == "__main__":
    sys.exit(main())
