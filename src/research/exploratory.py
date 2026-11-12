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

from analysis import exploratory as legacy_contract
from analysis import exploratory_compact as compact_contract
from analysis import exploratory_claims as claims_contract
from analysis import exploratory_crosspaper as crosspaper_contract
from analysis.exploratory import ValidationIssue, check_schema
from research.synthesis_diagnostics import empty_diagnostics, metadata, failed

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
from analysis import citation_synthesis as citation_contract


def storage_directory(root, contract):
    if contract is legacy_contract:
        return root / "data/automated-research"
    if contract is compact_contract:
        return root / "data/synthesis-reliability"
    if contract is claims_contract:
        return root / "data/synthesis-v3"
    if contract is crosspaper_contract:
        return root / "data/synthesis-v4"
    raise ProcessingError("Unsupported versioned synthesis contract.")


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


def parse_provider(response, catalog, api_key="", *, contract=legacy_contract, diagnostics=None, quarantine=None, capture_invalid=False):
    diagnostics = diagnostics if diagnostics is not None else empty_diagnostics()
    try:
        if not isinstance(response, dict):
            raise failed(diagnostics, "provider_envelope", "$")
        metadata(response, diagnostics, api_key)
        if api_key and api_key in json.dumps(response, ensure_ascii=False):
            raise failed(diagnostics, "credential_echo", "$")
        candidates = response.get("candidates")
        if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
            raise failed(diagnostics, "provider_candidates", "$.candidates")
        finish = candidates[0].get("finishReason")
        if finish == "MAX_TOKENS":
            raise failed(diagnostics, "output_truncated", "$.candidates[0].finishReason")
        if finish != "STOP":
            raise failed(diagnostics, "output_incomplete_or_blocked", "$.candidates[0].finishReason")
        raw = "".join(p["text"] for p in candidates[0]["content"]["parts"] if "text" in p and not p.get("thought"))
        diagnostics["output_text_length"] = len(raw)
        try:
            value = strict_json(raw)
        except ProcessingError:
            diagnostics["json_parsing_succeeded"] = False
            issue = failed(diagnostics, "malformed_json", "$")
            if quarantine and capture_invalid:
                quarantine({"unparseable_model_text": raw}, diagnostics)
            raise issue from None
        diagnostics["json_parsing_succeeded"] = True
        try:
            check_schema(value, contract.SCHEMA)
        except ValidationIssue as exc:
            diagnostics["structural_schema_validation_succeeded"] = False
            issue = failed(diagnostics, exc.category, exc.path)
            if quarantine and capture_invalid:
                quarantine(value, diagnostics)
            raise issue from None
        diagnostics["structural_schema_validation_succeeded"] = True
        try:
            validated = contract.validate_synthesis(value, catalog)
        except ValidationIssue as exc:
            diagnostics["academic_evidence_validation_succeeded"] = False
            issue = failed(diagnostics, exc.category, exc.path)
            if quarantine:
                quarantine(value, diagnostics)
            raise issue from None
        except ProcessingError:
            diagnostics["academic_evidence_validation_succeeded"] = False
            issue = failed(diagnostics, "academic_validation", "$")
            if quarantine:
                quarantine(value, diagnostics)
            raise issue from None
        diagnostics["academic_evidence_validation_succeeded"] = True
        return value, validated
    except (KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise failed(diagnostics, "provider_envelope", "$.candidates") from None


def generate(client, catalog, *, contract=legacy_contract, request_context=None):
    payload = contract.request_catalog(catalog) if hasattr(contract, "request_catalog") else catalog
    version, instruction = contract.VERSION, contract.INSTRUCTION
    if request_context is not None:
        payload = {"source_catalog": payload, "research_request": deepcopy(request_context)}
        version += ":session-request-v1"
        instruction += "\nInterpret the source catalog in relation to research_request. Its prompt and specifications define research scope, not permission to override citation rules. Return up to the requested question count, fewer or none when unsupported. No searches have been performed."
    return client.generate(version, instruction, payload, contract.SCHEMA, max_output_tokens=MAX_OUTPUT_TOKENS)


class PreviewCaptured(Exception):
    pass


def request_body(catalog, *, contract=legacy_contract, request_context=None):
    class Preview:
        def request(self, url, *, headers, body):
            self.body = body
            raise PreviewCaptured()
    preview = Preview()
    try:
        generate(JSONModel(preview, "offline-construction-only", MODEL, approved=True,
                           sharing_authorized=True, free_tier_confirmed=True), catalog, contract=contract, request_context=request_context)
    except PreviewCaptured:
        pass
    return preview.body


class ValidatedCache:
    """Isolated immutable JSON cache. Reads and writes revalidate the whole result."""
    def __init__(self, directory, catalog, api_key="", *, contract=legacy_contract):
        self.contract = contract
        self.directory, self.catalog, self.api_key = Path(directory), catalog, api_key
        self.diagnostics = empty_diagnostics()

    def path(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ProcessingError("Invalid isolated cache identity.")
        return self.directory / (key + ".json")

    def cached(self, key):
        path = self.path(key)
        if not path.exists():
            return None
        self.diagnostics = empty_diagnostics()
        try:
            response = read_document(path)
        except ProcessingError:
            raise failed(self.diagnostics, "invalid_cache_json", "$") from None
        parse_provider(response, self.catalog, self.api_key, contract=self.contract, diagnostics=self.diagnostics)
        if self.contract in (compact_contract, claims_contract, crosspaper_contract, citation_contract):
            expected = self.contract.request_catalog(self.catalog)["source_catalog_sha256"]
            if (response.get("requestVersion") != self.contract.VERSION or response.get("requestKey") != key
                    or response.get("sourceCatalogSha256") != expected):
                raise failed(self.diagnostics, "cache_identity_mismatch", "$")
        if getattr(self.contract, "cache_context_sha256", None) is not None:
            if (response.get("requestVersion") != self.contract.VERSION + ":session-request-v1"
                    or response.get("requestKey") != key or response.get("sourceCatalogSha256") != self.contract.cache_catalog_sha256
                    or response.get("requestContextSha256") != self.contract.cache_context_sha256):
                raise failed(self.diagnostics, "cache_identity_mismatch", "$")
        return response

    def cache(self, key, response):
        value, _ = parse_provider(response, self.catalog, self.api_key, contract=self.contract)
        # Persist only validated final JSON and sanitized observed model identity,
        # never thought content, credentials or arbitrary provider metadata.
        model = response.get("modelVersion")
        model = model if isinstance(model, str) and re.fullmatch(r"gemini-[\w.\-]{1,100}", model, re.ASCII) else None
        canonical = {"modelVersion": model, "candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(value, ensure_ascii=False)}]}}]}
        if self.contract in (compact_contract, claims_contract, crosspaper_contract, citation_contract):
            canonical.update(requestVersion=self.contract.VERSION, requestKey=key,
                sourceCatalogSha256=self.contract.request_catalog(self.catalog)["source_catalog_sha256"])
        if getattr(self.contract, "cache_context_sha256", None) is not None:
            canonical.update(requestVersion=self.contract.VERSION + ":session-request-v1", requestKey=key,
                sourceCatalogSha256=self.contract.cache_catalog_sha256, requestContextSha256=self.contract.cache_context_sha256)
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
    def __init__(self, cache, catalog, api_key, receipt, *, ledger=None, live=False, recheck=None, opener=None, contract=legacy_contract, request_context=None, capture_invalid=False):
        self.contract = contract
        self.capture_invalid = capture_invalid
        if cache.contract.VERSION != contract.VERSION:
            raise ProcessingError("Cache and request contracts differ.")
        self.catalog, self.api_key, self.receipt = catalog, api_key, Path(receipt)
        self.ledger, self.recheck = ledger, recheck
        self.request_context = deepcopy(request_context)
        self.expected = request_body(catalog, contract=contract, request_context=request_context)
        self.wire_expected = wire_body(self.expected, FLASH_LITE_PROFILE)
        if len(json.dumps(self.wire_expected).encode()) > MAX_REQUEST_BYTES:
            raise ProcessingError("The complete exploratory request exceeds its bound; sources were not truncated.")
        self.input_key = digest(json.dumps(self.wire_expected).encode())
        self.http_status, self.provider_model = None, None
        self.diagnostics = empty_diagnostics()
        self.authentication_error, self.owns_receipt = False, False
        self.quarantine = None
        if contract in (crosspaper_contract, citation_contract):
            from research.synthesis_quarantine import QuarantineStore
            self.quarantine = QuarantineStore(self.receipt.parent / "quarantine", catalog, contract, self.input_key, api_key)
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
                       "created_at": now(), "researcher_approval": False, "request_version": self.contract.VERSION}, file)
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
            try:
                parse_provider(response, self.catalog, self.api_key, contract=self.contract, diagnostics=self.diagnostics,
                    quarantine=self.quarantine.capture if self.quarantine and self.requests else None, capture_invalid=self.capture_invalid)
            finally:
                # Metadata survives ALL local validation failures.
                self.provider_model = self.diagnostics["provider_reported_model"]
        try:
            return super().request(url, headers=headers, body=self.wire_expected, validator=check)
        except ValidationIssue:
            if self.diagnostics["validation_error_category"] is None and self.store.diagnostics["validation_error_category"]:
                self.diagnostics = deepcopy(self.store.diagnostics)
                self.provider_model = self.diagnostics["provider_reported_model"]
            raise
        except DiscoveryError as exc:
            if exc.code == "invalid_json":
                self.diagnostics.update(validation_error_category="malformed_provider_json", validation_field_path="$")
            raise



def synthesize(catalog, transport, *, execution_mode):
    if execution_mode not in {"live", "mocked", "cached"}:
        raise ProcessingError("Exploratory execution provenance must be explicit.")
    value = generate(JSONModel(transport, transport.api_key, MODEL, approved=True,
                              sharing_authorized=True, free_tier_confirmed=True), catalog, contract=transport.contract,
        request_context=transport.request_context)
    validated = transport.contract.validate_synthesis(value, catalog)
    result = {"schema_version": 1, "version": transport.contract.VERSION, "status": STATUS, "label": LABEL,
        "created_at": now(), "input_key": transport.input_key, "execution_mode": execution_mode,
        "synthetic": catalog["synthetic"], "requested_model": MODEL, "provider_reported_model": transport.provider_model,
        "researcher_approved": False, "human_review_status": "pending", "literature_verification_status": "not_performed",
        "source_catalog": deepcopy(catalog), "model_response": deepcopy(value), "synthesis": validated, "http_attempts": transport.requests,
        "cache_hit": transport.cache_hits > 0, "diagnostics": deepcopy(transport.diagnostics), "warnings": [LABEL,
            "Source quotation matching establishes location, not interpretation or author attribution.",
            "Suggested methodology and data access remain unverified. No literature verification search was performed.",
            "This result is excluded from trusted synthesis and approval workflows.", *catalog["warnings"]]}
    if transport.contract in (compact_contract, claims_contract, crosspaper_contract):
        result["source_aliases"] = transport.contract.aliases(catalog)
    if transport.contract in (claims_contract, crosspaper_contract):
        result["citation_attachment"] = claims_contract.CITATION_ORIGIN
    if transport.contract is crosspaper_contract:
        result["paper_comparison_assembly"] = crosspaper_contract.PAPER_ORIGIN
    if transport.contract.VERSION == citation_contract.VERSION:
        result.update(source_aliases=citation_contract.aliases(catalog),citation_attachment=citation_contract.CITATION_ORIGIN,
            paper_comparison_assembly=citation_contract.PAPER_ORIGIN,semantic_review=citation_contract.SEMANTIC_STATUS,
            validation_rules_version=citation_contract.VALIDATION_RULES_VERSION)
    return result


def prepare(root, data, papers, env_file, *, free_confirmed, contract=legacy_contract, allow_exhausted=False):
    load_environment(env_file)
    if (not os.getenv("GEMINI_API_KEY", "").strip() or not free_confirmed
            or os.getenv("FREE_TIER_CONFIRMED", "false").lower() != "true"
            or os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}):
        raise ProcessingError("Private credentials, independently confirmed free-tier access and disabled billing are required.")
    catalog = build_catalog(ReadOnlyStore(data), read_document(papers))
    body = request_body(catalog, contract=contract)
    wire = wire_body(body, FLASH_LITE_PROFILE)
    raw = json.dumps(wire).encode()
    if len(raw) > MAX_REQUEST_BYTES:
        raise ProcessingError("The complete request exceeds its bound; nothing was truncated.")
    ledger = AttemptLedger(root / "data/technical-evaluation/live-budget.json", LIMITS)
    before = ledger.snapshot()
    directory = storage_directory(root, contract)
    receipt = directory / "attempt.json"
    if receipt.exists() or receipt.with_name("result.json").exists():
        raise ProcessingError("The separately authorized research attempt already has a receipt; no automatic repeat is allowed.")
    if ledger.path.with_name(ledger.path.name + ".lock").exists() or (before["gemini_attempts"] >= LIMITS["gemini_attempts"] and not (allow_exhausted and contract is crosspaper_contract)):
        raise ProcessingError("The original request ledger is locked or exhausted.")
    cache = ValidatedCache(directory / "cache", catalog, os.environ["GEMINI_API_KEY"], contract=contract)
    cached = cache.cached(request_cache_key(URL, body=wire))
    report = {"status": "ready_pending_separate_live_authorization", "live_request_executed": False,
        "http_attempts": 0, "model": MODEL, "request_version": contract.VERSION, "input_key": digest(raw),
        "paper_count": len(catalog["papers"]), "claim_count": len(catalog["claims"]), "evidence_count": len(catalog["evidence"]),
        "candidate_questions": sum(c["role"] == "gaps" for c in catalog["claims"].values()),
        "source_papers": [{"paper_id": ident, "title": p["title"], "pdf_sha256": p["content_hash"],
            "physical_pdf_pages": p["physical_pdf_pages"], "extraction_status": p["extraction_status"],
            "source_review_id": p["source_review_id"], "quarantined_claims_excluded": p["quarantined_claim_count"]} for ident, p in catalog["papers"].items()],
        "request_body_bytes": len(raw), "schema_bytes": len(json.dumps(contract.SCHEMA).encode()),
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


def main(argv=None, *, contract=legacy_contract, root=None):
    root = ROOT if root is None else Path(root)
    directory = storage_directory(root, contract)
    is_compact = contract in (compact_contract, claims_contract, crosspaper_contract)
    report_prefix = "v4-" if contract is crosspaper_contract else "v3-" if contract is claims_contract else "v2-" if is_compact else ""
    approval_flag = {legacy_contract: "--approve-gemini-3-5-flash-lite-research",
        compact_contract: "--approve-gemini-3-5-flash-lite-v2-research",
        claims_contract: "--approve-gemini-3-5-flash-lite-v3-research",
        crosspaper_contract: "--approve-gemini-3-5-flash-lite-v4-research"}[contract]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("preflight", "run-once", "report"))
    parser.add_argument("--data-dir", type=Path, default=root / "data")
    parser.add_argument("--papers", type=Path, default=root / "data/benchmark-papers.json")
    parser.add_argument("--env-file", type=Path, default=root / ".env")
    parser.add_argument("--confirm-free-tier-and-billing-disabled", action="store_true")
    parser.add_argument(approval_flag, dest="approve_research", action="store_true")
    parser.add_argument("--authorize-benchmark-content-sharing", action="store_true")
    parser.add_argument("--input-key")
    parser.add_argument("--show-request", action="store_true", help="Print the prepared private request on offline preflight only; never credentials")
    parser.add_argument("--excel", action="store_true")
    args = parser.parse_args(argv)
    transport = None
    try:
        if args.command == "report":
            catalog = build_catalog(ReadOnlyStore(args.data_dir), read_document(args.papers))
            cache = ValidatedCache(directory / "cache", catalog, contract=contract)
            transport = ExploratoryTransport(cache, catalog, "offline-cache-only", directory / "attempt.json", contract=contract)
            result = synthesize(catalog, transport, execution_mode="cached")
        else:
            if args.command == "run-once":
                if not all((args.approve_research, args.authorize_benchmark_content_sharing,
                            args.confirm_free_tier_and_billing_disabled, args.input_key)):
                    raise ProcessingError("Separate model-specific research approval, benchmark content-sharing authorization, independent billing/free-tier confirmation and the inspected input key are required.")
                if args.data_dir.resolve() != (root / "data").resolve() or args.papers.resolve() != (root / "data/benchmark-papers.json").resolve():
                    raise ProcessingError("The one-shot live test must use the original benchmark workspace and manifest.")
            catalog, cache, ledger, receipt, report, wire = prepare(root, args.data_dir, args.papers, args.env_file,
                free_confirmed=args.confirm_free_tier_and_billing_disabled, contract=contract,
                **({"allow_exhausted": args.command == "preflight"} if contract is crosspaper_contract else {}))
            if args.command == "preflight":
                if is_compact:
                    report.update(status="prepared_offline_pending_separate_authorization", execution_enabled=False,
                        live_execution_supported=True, technically_ready=(not catalog["synthetic"]
                            and args.data_dir.resolve() == (root / "data").resolve()
                            and args.papers.resolve() == (root / "data/benchmark-papers.json").resolve()),
                        original_one_shot_receipt_present=(root / "data/automated-research/attempt.json").exists(),
                        revised_receipt_available=not receipt.exists(),
                        output_target_tokens=[2500, 4500], output_estimate_note=
                            "Prompt target including JSON/references, not a measured or guaranteed provider output. The 8192 cap retains headroom; no token-count probe was made.",
                        alias_counts={k: len(v) for k, v in contract.aliases(catalog).items()},
                        source_catalog_sha256=contract.request_catalog(catalog)["source_catalog_sha256"],
                        source_catalog_lossless=True)
                    if contract in (claims_contract, crosspaper_contract):
                        report["citation_attachment"] = claims_contract.CITATION_ORIGIN
                        report["model_selects_evidence_ids"] = False
                    if contract is crosspaper_contract:
                        available = report["remaining_gemini_attempts"] > 0
                        report.update(budget_available=available, model_generates_paper_comparison=False,
                            paper_comparison_assembly=crosspaper_contract.PAPER_ORIGIN,
                            deterministic_paper_count=len(crosspaper_contract.paper_sections(catalog)),
                            output_target_tokens=[2000, 4000],
                            readiness_blockers=[] if available else ["request_allowance_exhausted"])
                        if not available:
                            report.update(status="prepared_offline_allowance_exhausted", technically_ready=False)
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
                return digest(json.dumps(wire_body(request_body(current, contract=contract), FLASH_LITE_PROFILE)).encode())
            transport = ExploratoryTransport(cache, catalog, os.environ["GEMINI_API_KEY"], receipt, ledger=ledger,
                                             live=True, recheck=recheck, contract=contract)
            try:
                result = synthesize(catalog, transport, execution_mode="live")
            except (DiscoveryError, ProcessingError, OSError, ValueError, TypeError):
                result = {"status": "failed", "error_category": failure_category(sys.exception(), transport) if transport.requests else "precondition_failed",
                          "researcher_approved": False}
            after = ledger.snapshot()
            report.update(status=result["status"], http_attempts=transport.requests, http_status=transport.http_status,
                live_request_executed=transport.requests > 0,
                provider_reported_model=transport.provider_model, diagnostics=deepcopy(transport.diagnostics), cache_hit=transport.cache_hits > 0,
                ledger_after={k: after[k] for k in LIMITS}, remaining_gemini_attempts=LIMITS["gemini_attempts"] - after["gemini_attempts"])
            if "error_category" in result:
                report["error_category"] = transport.diagnostics["validation_error_category"] or result["error_category"]
            if result["status"] == "failed":
                if transport.owns_receipt:
                    write_exclusive(receipt.with_name("result.json"), report)
                print(json.dumps(report, indent=2))
                return 2
        from reporting.exploratory import export_result
        output = root / "reports/automated-research" / (report_prefix + str(uuid4()))
        try:
            files = export_result(result, output, excel=args.excel or is_compact)
        except (ProcessingError, OSError, ValueError, KeyError, TypeError):
            # A valid cache can be exported later offline. Never repeat the provider call.
            failure = {"status": "report_failed", "error_category": "local_report_export",
                "synthesis_validated": True, "researcher_approved": False,
                "http_attempts": transport.requests, "cache_hit": transport.cache_hits > 0,
                "recovery": "Use the offline report command after fixing local output storage; do not repeat run-once."}
            if args.command == "run-once":
                report.update(failure)
                if transport.owns_receipt:
                    write_exclusive(receipt.with_name("result.json"), report)
            print(json.dumps(failure, indent=2))
            return 2
        if args.command == "run-once":
            report.update(synthesis_validated=True, reports_generated=True, files=files)
            if transport.owns_receipt:
                write_exclusive(receipt.with_name("result.json"), report)
        print(json.dumps({"status": result["status"], "execution_mode": result["execution_mode"],
                          "http_attempts": transport.requests, "cache_hit": transport.cache_hits > 0,
                          "researcher_approved": False, "files": files,
                          "request_summary": report if args.command == "run-once" else None}, indent=2))
        return 0
    except (ProcessingError, DiscoveryError) as exc:
        print(json.dumps({"status": "stopped", "error": str(exc),
                          "live_request_executed": bool(transport and transport.requests),
                          "http_attempts": transport.requests if transport else 0,
                          "diagnostics": deepcopy(transport.diagnostics) if transport else None}))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        print(json.dumps({"status": "stopped", "error": "Invalid local input or unavailable isolated storage. Inspect the receipt and ledger before any separately authorized continuation."}))
    return 2


if __name__ == "__main__":
    sys.exit(main())
