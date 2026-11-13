"""Read-only diagnostics and a separately authorized, consolidation-only continuation."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from analysis.consolidation import SELECTION_SCHEMA
from analysis.diagnostics import diagnose, readable
from analysis.paper import PaperAnalyzer
from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError
from discovery.transport import Transport
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, ProcessingStore, paper_from_dict, stable_id
from .config import load_environment


ROOT = Path(__file__).resolve().parents[2]
# Existing technical-evaluation authorization. There is deliberately no limit or ledger CLI override.
LIMITS = {"gemini_attempts": 18, "pdf_attempts": 8, "metadata_attempts": 8}


class ConsolidationOnlyTransport(Transport):
    def __init__(self, store, ledger, model, catalog_digest, **kwargs):
        super().__init__(store, live=True, max_requests=1, max_attempts=1, timeout=60,
                         stop_on_unavailable=True, before_attempt=lambda: ledger.consume("gemini_attempts"), **kwargs)
        self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        self.catalog_digest = catalog_digest

    def request(self, url, *, params=None, headers=None, body=None, validator=None):
        try:
            payload = json.loads(body["contents"][0]["parts"][0]["text"])
            if (url != self.url or params or body["generationConfig"]["responseSchema"] != SELECTION_SCHEMA
                    or set(payload) != {"paper_title", "catalog"} or stable_id(payload["catalog"]) != self.catalog_digest):
                raise ValueError()
        except (TypeError, KeyError, IndexError, ValueError):
            raise ProcessingError("Only the diagnosed consolidation request is authorized; no segment, model probe, metadata or download request was sent.") from None
        return super().request(url, headers=headers, body=body, validator=validator)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline consolidation readiness; live continuation requires separate explicit authorization.")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("diagnose", "resume-once"):
        cmd = sub.add_parser(command)
        cmd.add_argument("--data-dir", default=str(ROOT / "data/technical-evaluation"))
        cmd.add_argument("--paper-id", required=True)
        cmd.add_argument("--segment-chars", type=int, default=48000)
        cmd.add_argument("--source-version", required=command == "resume-once")
        if command == "diagnose":
            cmd.add_argument("--json", action="store_true", help="Sanitized readiness only; no source text or raw responses")
        else:
            cmd.add_argument("--input-key", required=True, help="Copy the reconstructed input key from the read-only JSON diagnostic")
            cmd.add_argument("--env-file")
            cmd.add_argument("--approve-one-consolidation-attempt", action="store_true")
            cmd.add_argument("--authorize-provider-submission", action="store_true")
            cmd.add_argument("--confirm-paper-match", action="store_true")
            cmd.add_argument("--confirm-free-tier-and-billing-disabled", action="store_true",
                             help="Independent provider-account confirmation; an environment flag alone is insufficient")
    args = parser.parse_args(argv)
    try:
        data = Path(args.data_dir).resolve()
        if args.command == "diagnose":
            report = diagnose(ReadOnlyStore(data), args.paper_id, segment_chars=args.segment_chars, source_version=args.source_version)
            print(json.dumps(report, indent=2) if args.json else readable(report))
            return 0 if report["status"] != "blocked" else 2
        if not all((args.approve_one_consolidation_attempt, args.authorize_provider_submission,
                    args.confirm_paper_match, args.confirm_free_tier_and_billing_disabled)):
            raise ProcessingError("Continuation is disabled. Separate approval of one consolidation HTTP attempt, source identity, provider sharing and independently verified free-tier access with billing disabled are all required.")
        if data != (ROOT / "data/technical-evaluation").resolve():
            raise ProcessingError("Live continuation must use the original technical-evaluation store and its existing ledger.")
        if args.env_file:
            load_environment(args.env_file)
        model = os.getenv("GEMINI_ANALYSIS_MODEL") or os.getenv("GEMINI_MODEL", "")
        key = os.getenv("GEMINI_API_KEY", "")
        if (not key or not model or os.getenv("FREE_TIER_CONFIRMED", "false").lower() != "true"
                or os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}):
            raise ProcessingError("Private Gemini configuration, free-tier confirmation and disabled paid usage are required. No availability probe was sent.")
        source = ReadOnlyStore(data)
        report = diagnose(source, args.paper_id, source_version=args.source_version, segment_chars=args.segment_chars, model=model)
        if report.get("input_key") != args.input_key:
            raise ProcessingError("The diagnosed input key changed or was not confirmed. Re-run offline diagnostics; no request was sent.")
        if report["status"] != "completed" and not report["ready_for_consolidation"]:
            raise ProcessingError("Consolidation prerequisites failed: " + "; ".join(report["blockers"]))
        ledger = AttemptLedger(data / "live-budget.json", LIMITS)
        acquired = source.get("acquisition", args.paper_id)
        extraction = source.get("extraction", args.paper_id, report["extraction_version"], acquired["content_hash"])
        store = ProcessingStore(source.path, data)
        transport = ConsolidationOnlyTransport(store, ledger, model, report.get("catalog_digest"))
        result = PaperAnalyzer(store, transport, key, model, segment_chars=args.segment_chars,
            contract_version=report.get("source_version", "individual-paper-v2").split(":",1)[0] if report.get("source_version") else "individual-paper-v2").analyze(
            paper_from_dict(acquired["paper"]), extraction, approved=True, free_tier_confirmed=True, submission_authorized=True)
        remaining = LIMITS["gemini_attempts"] - ledger.snapshot()["gemini_attempts"]
        print(json.dumps({"status": result["status"], "analysis_id": result.get("analysis_id"),
                          "failure_stage": result.get("failure_stage"), "error_category": result.get("error_category"),
                          "http_status": result.get("http_status"), "errors": result.get("errors", []),
                          "gemini_http_attempts": transport.requests, "remaining_gemini_attempts": remaining,
                          "cache_hit": result["cache_hit"], "researcher_approved": False}, indent=2))
        return 0 if result["status"] == "analyzed" else 2
    except (ProcessingError, DiscoveryError) as exc:
        print("Consolidation stopped: " + str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError, RecursionError, sqlite3.Error):
        print("Consolidation stopped: invalid local records or unavailable storage. Existing data was preserved.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
