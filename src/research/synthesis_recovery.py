"""Offline, replayable corrections of a V4 quarantine; never a Gemini cache entry."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re

from analysis import exploratory_crosspaper as v4
from analysis.exploratory import STATUS, build_catalog
from analysis.external import read_document
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, digest, now
from research.exploratory import ROOT, request_body
from research.model_test import FLASH_LITE_PROFILE, wire_body
from research.synthesis_quarantine import QuarantineStore, signature, write_private, excludes_credentials

LABEL = "AI-assisted exploratory research — corrected draft, pending researcher review and independent literature verification."
ORIGIN = "offline_assistant_proposed_corrections_not_researcher_review"
LEAD_STATUS = "externally_supplied_metadata_not_independently_reviewed"


def load_original(root, ident):
    catalog = build_catalog(ReadOnlyStore(Path(root) / "data"), read_document(Path(root) / "data/benchmark-papers.json"))
    key = digest(json.dumps(wire_body(request_body(catalog, contract=v4), FLASH_LITE_PROFILE)).encode())
    if key != ident:
        raise ProcessingError("Quarantine differs from current sources or the original V4 request.")
    store = QuarantineStore(Path(root) / "data/synthesis-v4/quarantine", catalog, v4, key)
    record = store.load(ident)
    store.inspect(ident)  # Same trusted inspection checks; no raw content on stdout.
    return catalog, record


def replay(original, changes):
    """Exact field replacements with explicit before-values. No fuzzy paths or repair."""
    result, paths = deepcopy(original), []
    if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
        raise ProcessingError("Provide one to one hundred auditable corrections.")
    for change in changes:
        if (not isinstance(change, dict) or set(change) != {"path", "original", "replacement", "rationale"}
                or not isinstance(change["rationale"], str) or not change["rationale"].strip()):
            raise ProcessingError("Each correction requires path, exact original, replacement and rationale.")
        path = change["path"]
        if not isinstance(path, str) or not re.fullmatch(r"\$\.[a-z_]+(?:\[\d{1,2}\]|\.[a-z_]+)*", path):
            raise ProcessingError("Unsupported correction path.")
        if any(path == p or path.startswith(p + ".") or path.startswith(p + "[")
               or p.startswith(path + ".") or p.startswith(path + "[") for p in paths):
            raise ProcessingError("Corrections must use distinct non-overlapping original fields.")
        paths.append(path)
        tokens = [int(i) if i else name for name, i in re.findall(r"\.([a-z_]+)|\[(\d+)\]", path[1:])]
        try:
            parent = result
            for token in tokens[:-1]:
                parent = parent[token]
            if parent[tokens[-1]] != change["original"] or change["original"] == change["replacement"]:
                raise ProcessingError("Correction does not match the unchanged original, or is a no-op.")
            parent[tokens[-1]] = deepcopy(change["replacement"])
        except (KeyError, IndexError, TypeError) as exc:
            raise ProcessingError("Correction path does not exist in the original response.") from exc
    return result


def validate_leads(leads, opportunity_count):
    if not isinstance(leads, list) or len(leads) > 20:
        raise ProcessingError("Bounded external verification leads are required.")
    for lead in leads:
        if (not isinstance(lead, dict) or set(lead) != {"title", "year", "publication", "url", "doi", "relevance", "opportunity_indexes", "status"}
                or lead["status"] != LEAD_STATUS or type(lead["year"]) is not int
                or not 2020 <= lead["year"] <= 2100
                or any(not isinstance(lead[f], str) for f in ("title", "publication", "url", "doi", "relevance"))
                or not lead["title"].strip() or not lead["url"].startswith("https://")
                or not isinstance(lead["opportunity_indexes"], list) or not lead["opportunity_indexes"]
                or any(type(i) is not int or not 0 <= i < opportunity_count for i in lead["opportunity_indexes"])):
            raise ProcessingError("Leads must remain externally supplied metadata with valid opportunity indexes.")


def make_result(record, plan):
    """Preserve the original and patch log, then run the unchanged V4 validator."""
    catalog = record["source_catalog"]
    if (plan.get("original_response_sha256") != signature(record["structured_response"])
            or plan.get("source_catalog_sha256") != signature(catalog)
            or plan.get("request_version") != v4.VERSION
            or record["request_version"] != v4.VERSION
            or record["response_sha256"] != plan["original_response_sha256"]
            or record["source_catalog_sha256"] != plan["source_catalog_sha256"]):
        raise ProcessingError("Correction scope must match the exact original response, catalog and V4 version.")
    corrected = replay(record["structured_response"], plan["changes"])
    synthesis = v4.validate_synthesis(corrected, catalog)
    leads = deepcopy(plan.get("external_verification_leads", []))
    validate_leads(leads, len(synthesis["opportunities"]))
    audit = {"origin": ORIGIN, "original_input_key": record["input_key"],
        "original_response_sha256": record["response_sha256"], "source_catalog_sha256": record["source_catalog_sha256"],
        "request_version": v4.VERSION, "original_response": deepcopy(record["structured_response"]),
        "original_diagnostics": deepcopy(record["diagnostics"]), "original_diagnosis": v4.diagnose(record["structured_response"], catalog),
        "changes": deepcopy(plan["changes"]), "external_verification_leads": leads,
        "corrected_response_sha256": signature(corrected), "correction_acceptance": "pending",
        "researcher_review": "pending", "literature_verification": "not_performed", "final_approval": False}
    ident = "corrected-v4-" + signature(audit)
    result = {"schema_version": 1, "version": v4.VERSION, "status": STATUS, "label": LABEL,
        "created_at": now(), "input_key": ident, "derived_id": ident, "execution_mode": "offline_correction",
        "synthetic": catalog["synthetic"], "requested_model": None,
        "provider_reported_model": None, "original_provider_reported_model": record["diagnostics"].get("provider_reported_model"),
        "researcher_approved": False, "human_review_status": "pending", "literature_verification_status": "not_performed",
        "source_catalog": deepcopy(catalog), "source_aliases": v4.aliases(catalog),
        "corrected_response": corrected, "correction_record": audit, "synthesis": synthesis,
        "citation_attachment": v4.CITATION_ORIGIN, "paper_comparison_assembly": v4.PAPER_ORIGIN,
        "http_attempts": 0, "cache_hit": False, "cache_promoted": False,
        "warnings": [LABEL, "Local citation checks do not establish semantic correctness; proposed corrections have not been accepted by a researcher.",
            "External study leads are user-supplied metadata, not pipeline search results or verified answering evidence.", *catalog["warnings"]]}
    if not excludes_credentials(json.dumps(result)):
        raise ProcessingError("Credential-like content cannot be stored in a corrected draft.")
    return result


def validate_result(result):
    """Replay the audit and revalidate every attachment before downstream use."""
    audit = result["correction_record"]
    record = {"source_catalog": result["source_catalog"], "structured_response": audit["original_response"],
        "request_version": audit["request_version"], "input_key": audit["original_input_key"],
        "response_sha256": audit["original_response_sha256"], "source_catalog_sha256": audit["source_catalog_sha256"],
        "diagnostics": audit["original_diagnostics"]}
    plan = {**audit, "external_verification_leads": audit["external_verification_leads"]}
    expected = make_result(record, plan)
    expected["created_at"] = result["created_at"]
    if expected != result or result["input_key"] == audit["original_input_key"] or "model_response" in result:
        raise ProcessingError("Corrected research identity, status, history or source attachments changed.")
    return v4


def recover(root, ident, plan):
    catalog, original = load_original(root, ident)
    result = make_result(original, plan)
    validate_result(result)
    directory = Path(root) / "data/synthesis-review-recovery/drafts"
    write_private(directory / (result["derived_id"] + ".json"), result)
    from research.end_to_end import run_benchmark
    summary = run_benchmark(root, exploratory_result=result)
    verification_plan = {"status": "prepared_only_not_authorized_or_executed", "derived_id": result["derived_id"],
        "original_response_sha256": original["response_sha256"], "providers_proposed": ["OpenAlex", "Semantic Scholar"],
        "scope": "Answering and contrary studies, including externally supplied leads; metadata is not full-text evidence.",
        "requirements": ["Separate search authorization and budget before any provider request.",
            "Review original full texts and exact versions before classifying a study as answering a question.",
            "Search absence does not establish novelty; retain failures and inconclusive findings.",
            "Researcher interpretation approval and final question approval remain separate."],
        "opportunities": [{"opportunity_id": o["opportunity_id"], "question": o["question"],
            "suggested_queries": o["verification_searches"], "search_operations": [], "status": "not_performed",
            "external_leads": [lead for lead in plan.get("external_verification_leads", []) if i in lead["opportunity_indexes"]]}
            for i, o in enumerate(result["synthesis"]["opportunities"])]}
    verification_file = directory / (result["derived_id"] + "-verification-plan.json")
    write_private(verification_file, verification_plan)
    return {**summary, "derived_id": result["derived_id"], "verification_plan": str(verification_file),
        "corrected_draft": str(directory / (result["derived_id"] + ".json")),
        "local_validation": "passed_citation_checks_only", "researcher_approved": False,
        "correction_acceptance": "pending", "original_quarantine_unchanged": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("recover", "report", "inspect"))
    parser.add_argument("--quarantine-id")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--derived-id")
    args = parser.parse_args(argv)
    try:
        if args.command == "recover":
            if not args.quarantine_id or args.plan is None:
                raise ProcessingError("Recovery needs an original quarantine ID and private correction plan.")
            summary = recover(ROOT, args.quarantine_id, read_document(args.plan))
        else:
            if not args.derived_id or not re.fullmatch(r"corrected-v4-[a-f0-9]{64}", args.derived_id):
                raise ProcessingError("Supply a corrected draft identity, never an arbitrary path.")
            path = ROOT / "data/synthesis-review-recovery/drafts" / (args.derived_id + ".json")
            result = read_document(path)
            validate_result(result)
            _, original = load_original(ROOT, result["correction_record"]["original_input_key"])
            if original["response_sha256"] != result["correction_record"]["original_response_sha256"]:
                raise ProcessingError("Original quarantine no longer matches the corrected draft.")
            if args.command == "report":
                from research.end_to_end import run_benchmark
                summary = run_benchmark(ROOT, exploratory_result=result)
            else:
                summary = {"status": "passes_local_citation_checks_only", "http_attempts": 0,
                    "derived_id": args.derived_id, "private_draft": str(path), "researcher_approved": False,
                    "correction_acceptance": "pending", "correction_count": len(result["correction_record"]["changes"])}
        print(json.dumps(summary, indent=2))
        return 0
    except (ProcessingError, OSError, ValueError, KeyError, TypeError, RecursionError):
        print(json.dumps({"status": "recovery_stopped", "http_attempts": 0,
            "reason": "Original integrity, correction audit, citation validation or local export failed; no API calls attempted."}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
