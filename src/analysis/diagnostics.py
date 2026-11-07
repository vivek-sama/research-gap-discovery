"""Consolidation readiness from saved records only; no credentials or writes."""

import json
import re

from .consolidation import (CONSOLIDATION_OUTPUT_TOKENS, CONSOLIDATION_VERSION, INSTRUCTION,
                            SELECTION_SCHEMA, make_catalog, payload_bytes)
from .evidence import validate_evidence
from .paper import (PaperAnalyzer, analysis_keys, cached_consolidation,
                    request_body, segments, analysis_segments, validate_checkpoint, validate_completion, checkpoint_version_parts)
from .status import usable_analysis
from .schema import CONTRACTS, LEGACY_CONTRACT, BOUNDED_CONTRACT, STRICT_CONTRACTS
from discovery.transport import request_cache_key
from processing.records import ProcessingError, digest, paper_from_dict, stable_id


def diagnose(store, ident, *, segment_chars=48000, source_version=None, model=None):
    """Returns sanitized readiness only. The supplied store must be read-only."""
    report = {"paper_id": ident, "read_only": True, "network_requests": 0,
              "pdf_available": False, "pdf_unchanged": False, "extraction_compatible": False,
              "expected_segments": 0, "successful_checkpoints": 0, "checkpoint_keys_match": False,
              "responses_schema_valid": False, "catalog_valid": False, "candidate_claims": 0,
              "distinct_supporting_passages": 0, "invalid_citations": 0,
              "reusable_consolidation_cache": False, "reusable_raw_response": False,
              "completed_analysis": False, "researcher_approved_analysis": False,
              "ready_for_consolidation": False, "blockers": [], "warnings": []}
    blockers, warnings = report["blockers"], report["warnings"]
    try:
        if type(segment_chars) is not int or not 1000 <= segment_chars <= 96000:
            raise ProcessingError("Segment size must match the original analysis, between 1,000 and 96,000 characters.")
        acquired = store.get("acquisition", ident)
        if not acquired:
            raise ProcessingError("No acquired PDF record exists for this paper.")
        path = store.local_path(acquired["pdf_path"])
        report["pdf_available"] = path.is_file()
        report["pdf_unchanged"] = path.is_file() and path.stat().st_size <= 30 * 1024 * 1024 and digest(path.read_bytes()) == acquired["content_hash"]
        if not report["pdf_unchanged"]:
            blockers.append("Original PDF is missing or changed; restore the correct source before continuing.")
        rows = store.artifacts("analysis_segment", ident)
        versions = sorted({r["version"] for r in rows})
        report["available_checkpoint_versions"] = versions
        if source_version is None:
            if len(versions) > 1:
                raise ProcessingError("Several checkpoint versions exist. Specify --source-version; no version was chosen automatically.")
            source_version = versions[0] if versions else None
        request_profile=None;prompt=LEGACY_CONTRACT
        if source_version:
            prompt, requested, extraction_version, request_profile = checkpoint_version_parts(source_version)
            if prompt not in CONTRACTS:
                raise ProcessingError("Checkpoint prompt/version is incompatible with the current analyzer.")
            if model and model != requested:
                raise ProcessingError("Configured model differs from the saved checkpoint model. Automatic model switching is disabled.")
            model = requested
            extraction = store.get("extraction", ident, extraction_version, acquired["content_hash"])
        else:
            extraction = store.get("extraction", ident, content_hash=acquired["content_hash"])
        if not extraction or extraction.get("status") != "extracted" or extraction.get("content_hash") != acquired["content_hash"]:
            raise ProcessingError("No compatible complete extraction exists for this PDF and checkpoint version.")
        report.update(extraction_version=extraction["extraction_version"], physical_pages=len(extraction["pages"]),
                      extraction_compatible=True, requested_model=model, source_version=source_version,
                      source_pdf_hash=acquired["content_hash"], segment_chars=segment_chars)
        if source_version and extraction["extraction_version"] != extraction_version:
            raise ProcessingError("Saved extraction version does not match the checkpoint version.")
        paper = paper_from_dict(acquired["paper"])
        chunks = analysis_segments(paper,extraction,segment_chars,prompt)
        report["expected_segments"] = len(chunks)
        version, analysis_version, content_key = analysis_keys(paper, extraction, chunks, segment_chars, model or "unconfigured",request_profile,contract_version=prompt)
        report["input_key"] = content_key
        saved = {r["key"]: r["record"] for r in rows if r["version"] == version}
        responses, invalid, missing = [], [], []
        expected_keys = [stable_id(content_key, index, chunk) for index, chunk in enumerate(chunks)]
        report["checkpoint_ids"] = expected_keys
        for index, key in enumerate(expected_keys):
            if key not in saved:
                missing.append(index + 1)
                continue
            try:
                responses.append(validate_checkpoint(saved[key], ident, extraction, chunks, index, segment_chars,contract_version=prompt))
            except (ProcessingError, ValueError, TypeError, KeyError):
                invalid.append(index + 1)
        report.update(successful_checkpoints=len(responses), missing_segments=missing, invalid_segments=invalid,
                      checkpoint_keys_match=not missing and not invalid, responses_schema_valid=not invalid and bool(responses),
                      unmatched_checkpoints=len(set(saved) - set(expected_keys)))
        if missing:
            blockers.append("Missing matching checkpoints for segments: " + ", ".join(map(str, missing)) + ". A consolidation-only continuation cannot submit segments.")
        if invalid:
            blockers.append("Checkpoint schema or lineage is invalid for segments: " + ", ".join(map(str, invalid)) + ". Original records were preserved.")
        if report["unmatched_checkpoints"]:
            warnings.append("Other checkpoints do not match the reconstructed input keys; no source data was mixed.")
        reviewed = store.get("analysis_reviewed", ident)
        report["researcher_approved_analysis"] = (usable_analysis(reviewed) and reviewed.get("content_hash") == acquired["content_hash"]
                                                  and reviewed.get("extraction_version") == extraction["extraction_version"])
        complete = store.get("analysis", ident, analysis_version, content_key) or store.get("analysis", ident, version, content_key)
        if complete and usable_analysis(complete):
            validate_completion(complete, ident, extraction, model, len(chunks) > 1 or prompt in STRICT_CONTRACTS,expected_contract=prompt)
            report["completed_analysis"] = True
        if responses:
            catalog = make_catalog(responses,contract_version=prompt)
            checked = validate_evidence(list(catalog["evidence"].values()), extraction["pages"], ident, acquired["content_hash"],contract_version=prompt)
            report.update(catalog_valid=True, candidate_claims=len(catalog["claims"]),
                          catalog_digest=stable_id(catalog),
                          distinct_supporting_passages=len(checked), invalid_citations=sum(e["validation_status"] != "verified_quote" for e in checked))
            report["claims_exceeding_evidence_bound"] = sum(len(c["evidence_ids"]) > 3 for c in catalog["claims"].values())
            if report["invalid_citations"]:
                blockers.append("Saved source citations contain unlocated quotes or incorrect pages. Review evidence before a live continuation.")
            if report["claims_exceeding_evidence_bound"]:
                warnings.append("Some exact merged claims exceed three passages. They cannot be selected without explicit evidence review; nothing was truncated.")
            if not missing and not invalid:
                payload = {"paper_title": paper.title, "catalog": catalog}
                report.update(input_payload_bytes=payload_bytes(payload), output_schema_bytes=payload_bytes(SELECTION_SCHEMA), output_token_limit=CONSOLIDATION_OUTPUT_TOKENS)
                if report["input_payload_bytes"] > 180000:
                    blockers.append("Consolidation input exceeds its bound. Source text and evidence were not truncated.")
                cache_version = version + ":" + CONSOLIDATION_VERSION + ":requested=" + model
                cached = store.get("analysis_consolidation", ident, cache_version, stable_id(content_key, catalog))
                if cached:
                    cached_consolidation(cached, catalog)
                    report["reusable_consolidation_cache"] = True
                body = PaperAnalyzer(None,None,"",model,request_profile=request_profile,contract_version=prompt).body(payload, SELECTION_SCHEMA, INSTRUCTION + "\nConsolidation version: " + CONSOLIDATION_VERSION, CONSOLIDATION_OUTPUT_TOKENS)
                report["http_body_bytes"] = len(json.dumps(body).encode())
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                raw_key = request_cache_key(url, body=body)
                raw = store.cached(raw_key)
                if raw is not None:
                    from .consolidation import materialize_selection
                    PaperAnalyzer(None, None, "", model)._parse_json(raw, lambda v: materialize_selection(v, catalog))
                    report["reusable_raw_response"] = True
        events = store.events("analysis", ident)
        if events:
            event = events[-1]
            status = event.get("http_status")
            if status is None:
                found = re.search(r"HTTP (\d{3})", " ".join(e for e in event.get("errors", []) if isinstance(e, str)))
                status = int(found[1]) if found else None
            report["last_failure"] = {"stage": event.get("failure_stage", "not_recorded_in_legacy_event"), "http_status": status,
                                      "category": event.get("error_category", "provider_unavailable" if status == 503 else "not_recorded")}
            if event.get("validation_diagnostics"):
                report["last_failure"].update(diagnostics=event["validation_diagnostics"],context=event.get("validation_context",{}))
        report["ready_for_consolidation"] = not blockers and report["checkpoint_keys_match"] and len(chunks) > 1 and not report["completed_analysis"]
    except ProcessingError as exc:
        blockers.append(str(exc))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        blockers.append("Saved source data or cache has an invalid structure or is unavailable; no data was changed.")
    report["status"] = "completed" if report["completed_analysis"] and not blockers else "ready_for_consolidation" if report["ready_for_consolidation"] else "blocked"
    pending = "No completed Gemini paper analysis exists for these inputs."
    if report["reusable_consolidation_cache"] or report["reusable_raw_response"]:
        pending += " A saved consolidation is available for offline completion; no new provider call is needed."
    elif report["checkpoint_keys_match"]:
        pending += " Semantic consolidation remains incomplete; another provider request requires separate authorization."
    report["completion_blockers"] = [] if report["status"] == "completed" else [*blockers, pending]
    return report


def readable(report):
    lines = [f"Paper: {report['paper_id']}", f"Status: {report['status']} (read-only; zero network requests)",
             f"PDF: {'available and unchanged' if report['pdf_unchanged'] else 'missing or changed'}",
             f"Extraction compatible: {report['extraction_compatible']}",
             f"Successful matching checkpoints: {report['successful_checkpoints']}/{report['expected_segments']}",
             f"Checkpoint keys/lineage match: {report['checkpoint_keys_match']}; responses schema-valid: {report['responses_schema_valid']}",
             f"Catalog valid: {report['catalog_valid']}; claims: {report['candidate_claims']}; distinct passages: {report['distinct_supporting_passages']}; invalid citations: {report['invalid_citations']}",
             f"Reusable consolidation cache: {report['reusable_consolidation_cache']}; raw response cache: {report['reusable_raw_response']}",
             f"Completed Gemini analysis: {report['completed_analysis']}; researcher-approved analysis: {report['researcher_approved_analysis']}"]
    lines.extend("Blocker: " + b for b in report["completion_blockers"])
    if failure := report.get("last_failure"):
        lines.append(f"Last recorded failure: stage={failure['stage']}; category={failure['category']}; HTTP={failure['http_status']}")
    lines.extend("Note: " + w for w in report["warnings"])
    return "\n".join(lines)
