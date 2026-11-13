"""One separately approved V4 evaluation, independent of the preserved exhausted ledger."""

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import sys

from analysis import exploratory_crosspaper as v4
from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError
from processing.records import ProcessingError, digest, now
from research.end_to_end import run_benchmark
from research.exploratory import ROOT, MODEL, ExploratoryTransport, prepare, synthesize
from research.model_test import failure_category
from research.synthesis_quarantine import QuarantineStore, write_private

LIMITS = {"gemini_attempts": 1}
IDENTITY = "one-additional-v4-research-evaluation-1"


def configuration(root, env_file, *, confirmed):
    catalog, cache, original, _, report, wire = prepare(root, root / "data", root / "data/benchmark-papers.json",
        env_file, free_confirmed=confirmed, contract=v4, allow_exhausted=True)
    expected = {"identity": IDENTITY, "requested_model": MODEL, "request_version": v4.VERSION,
        "input_key": report["input_key"], "source_catalog_sha256": v4.request_catalog(catalog)["source_catalog_sha256"],
        "original_ledger_sha256": digest(original.path.read_bytes()), "limits": LIMITS,
        "max_http_attempts": 1, "retries": 0, "paid_usage_enabled": False,
        "live_authorization_granted": False, "sharing_scope": "Four benchmark structured research claims and source excerpts only"}
    return catalog, cache, original, report, expected


def prepare_allowance(root, env_file, *, confirmed):
    catalog, cache, original, report, expected = configuration(root, env_file, confirmed=confirmed)
    directory = root / "data/v4-evaluation-1"
    if any((directory / name).exists() for name in ("approval.json", "attempt.json", "result.json")):
        raise ProcessingError("This evaluation already has an immutable execution record.")
    manifest = directory / "authorization.json"
    if manifest.exists():
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        if {k: saved.get(k) for k in expected} != expected:
            raise ProcessingError("Prepared evaluation scope differs from the exact current request.")
    else:
        write_private(manifest, {**expected, "prepared_at": now()})
    allowance = directory / "allowance.json"
    scope = {"identity": IDENTITY, "input_key": expected["input_key"]}
    if not allowance.exists():
        write_private(allowance, {**scope, "gemini_attempts": 0, "attempt_history": []})
    ledger = AttemptLedger(allowance, LIMITS)
    saved = ledger.snapshot()
    if any(saved.get(k) != v for k, v in scope.items()) or saved["gemini_attempts"]:
        raise ProcessingError("The dedicated allowance is incompatible or already consumed; it was not reset.")
    return expected


def preflight(root, env_file, *, confirmed):
    catalog, cache, original, report, expected = configuration(root, env_file, confirmed=confirmed)
    directory = root / "data/v4-evaluation-1"
    saved = json.loads((directory / "authorization.json").read_text(encoding="utf-8"))
    if {k: saved.get(k) for k in expected} != expected:
        raise ProcessingError("Model, input or original ledger differs from the prepared evaluation.")
    ledger = AttemptLedger(directory / "allowance.json", LIMITS)
    allowance = ledger.snapshot()
    if (allowance.get("identity") != IDENTITY or allowance.get("input_key") != expected["input_key"]
            or allowance["gemini_attempts"] != 0 or ledger.path.with_name(ledger.path.name + ".lock").exists()
            or any((directory / n).exists() for n in ("approval.json", "attempt.json", "result.json"))):
        raise ProcessingError("Dedicated authorization is spent, locked or invalid. No request is permitted.")
    summary = {**report, "status": "one_request_prepared_pending_explicit_authorization", "evaluation_identity": IDENTITY,
        "dedicated_allowance_used": 0, "dedicated_allowance_limit": 1, "original_ledger_unchanged": True,
        "live_authorization_granted": False, "receipt_unused": True}
    return catalog, cache, original, ledger, directory, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "preflight", "run-once"))
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--confirm-free-tier-and-billing-disabled", action="store_true")
    parser.add_argument("--approve-one-gemini-3-5-flash-lite-v4-evaluation", action="store_true")
    parser.add_argument("--authorize-benchmark-content-sharing", action="store_true")
    parser.add_argument("--input-key")
    args = parser.parse_args(argv)
    transport = None
    try:
        if args.command == "prepare":
            expected = prepare_allowance(ROOT, args.env_file, confirmed=args.confirm_free_tier_and_billing_disabled)
            print(json.dumps({"status": "prepared_not_live_authorized", **expected, "real_http_requests": 0}, indent=2))
            return 0
        if args.command == "run-once" and not all((args.approve_one_gemini_3_5_flash_lite_v4_evaluation,
                args.authorize_benchmark_content_sharing, args.confirm_free_tier_and_billing_disabled, args.input_key)):
            raise ProcessingError("Specific one-request approval, content sharing, independent free-tier/billing confirmation and exact input key are required.")
        catalog, cache, original, ledger, directory, summary = preflight(ROOT, args.env_file, confirmed=args.confirm_free_tier_and_billing_disabled)
        if args.command == "preflight":
            print(json.dumps(summary, indent=2))
            return 0
        if catalog["synthetic"] or args.input_key != summary["input_key"]:
            raise ProcessingError("Only the original benchmark and the exact inspected request are eligible.")
        if summary["validated_cache_available"]:
            raise ProcessingError("A validated V4 cache already exists; generate the offline report instead of spending allowance.")
        write_private(directory / "approval.json", {"identity": IDENTITY, "requested_model": MODEL,
            "input_key": args.input_key, "approved_at": now(), "one_provider_request_explicitly_approved": True,
            "benchmark_sharing_authorized": True, "independent_free_tier_confirmation": True,
            "research_findings_approved": False})
        summary["live_authorization_granted"] = True
        def recheck():
            _, _, _, current, expected = configuration(ROOT, args.env_file, confirmed=True)
            saved = json.loads((directory / "authorization.json").read_text(encoding="utf-8"))
            if {k: saved.get(k) for k in expected} != expected:
                raise ProcessingError("Original ledger or exact evaluation scope changed before transmission.")
            return current["input_key"]
        try:
            transport = ExploratoryTransport(cache, catalog, os.environ["GEMINI_API_KEY"], directory / "attempt.json",
                ledger=ledger, live=True, recheck=recheck, contract=v4)
            # Use the existing V4 quarantine/inspection location and contract.
            transport.quarantine = QuarantineStore(ROOT / "data/synthesis-v4/quarantine", catalog, v4, summary["input_key"], os.environ["GEMINI_API_KEY"])
            result = synthesize(catalog, transport, execution_mode="live")
            summary.update(status="validated_exploratory_pending_review", synthesis_validated=True)
            try:
                summary["research_report"] = run_benchmark(ROOT, exploratory_result=result)
            except (ProcessingError, DiscoveryError, OSError, ValueError, KeyError, TypeError):
                summary.update(status="report_failed", recovery="Validated cache retained. Use research.end_to_end report offline; never repeat run-once.")
        except (ProcessingError, DiscoveryError, OSError, ValueError, TypeError):
            category = (transport.diagnostics.get("validation_error_category") or failure_category(sys.exception(), transport)) if transport else "precondition_or_local_initialization"
            summary.update(status="failed", error_category=category)
        summary.update(http_attempts=transport.requests if transport else 0,
            http_status=transport.http_status if transport else None,
            provider_reported_model=transport.provider_model if transport else None,
            diagnostics=deepcopy(transport.diagnostics) if transport else None,
            dedicated_allowance_used=ledger.snapshot()["gemini_attempts"],
            original_ledger_unchanged=digest(original.path.read_bytes()) == json.loads((directory / "authorization.json").read_text())["original_ledger_sha256"],
            research_findings_approved=False)
        write_private(directory / "result.json", summary)
        print(json.dumps(summary, indent=2))
        return 0 if summary["status"] == "validated_exploratory_pending_review" else 2
    except (ProcessingError, DiscoveryError, OSError, ValueError, KeyError, TypeError):
        print(json.dumps({"status": "stopped", "http_attempts": transport.requests if transport else 0,
            "reason": "Evaluation configuration, authorization, immutable receipt or request allowance did not pass validation. No retry or fallback was attempted."}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
