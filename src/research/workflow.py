"""Compose persisted stages into a reproducible research run and local exports."""

import json
import time
from copy import deepcopy

from analysis.synthesis import SYNTHESIS_VERSION, synthesize
from analysis.status import REVIEWED_STATUSES, latest_analysis, usable_analysis
from discovery.models import DiscoveryError
from processing.records import ProcessingError, now, paper_from_dict, paper_id
from reporting.excel import export_workbook
from reporting.html import render_report
from verification.engine import VERIFICATION_VERSION, verify
from verification.reuse import current_result
from verification.support import VERSION as SUPPORT_VERSION, summarize_by_owner
from .ranking import RUBRIC_VERSION, rank_candidates


def exploratory_synthesis(result, catalog):
    """Adapt validated V4 to the existing verification/ranking contract, never approve it."""
    from analysis import exploratory_crosspaper as v4
    from analysis import citation_synthesis as v5
    from reporting.exploratory import validate_result
    contract = validate_result(result) if result is not None else v4
    if result is not None and (contract not in {v4,v5} or result["source_catalog"] != catalog):
        raise ProcessingError("Exploratory workflow requires V4 and the exact current validated source catalog.")
    source = deepcopy(catalog)
    for claim in source["claims"].values():
        original = claim["interpretation"]
        claim.update(type="gap" if claim["role"] == "gaps" else claim["role"],
            text=original.get("question", original.get("text")), gap_kind=original.get("kind"),
            source_validation_status="source_quote_located_interpretation_pending", researcher_approved=claim.get("researcher_approved",False) if contract is v5 else False,
            source_analysis_status="external_draft_not_pipeline_analysis" if contract is v4 else claim.get("source_analysis_status", "provisional_external_draft"))
    candidates = []
    for opportunity in result["synthesis"]["opportunities"] if result else []:
        statements = [opportunity[k] for k in ("relationship", "established", "unanswered")]
        counter = opportunity["potential_counterevidence"]
        cids = list(dict.fromkeys(c for s in statements for c in s["claim_ids"]))
        eids = list(dict.fromkeys(e for s in [*statements, *counter] for e in s["evidence_ids"]))
        candidates.append({"candidate_id": opportunity["opportunity_id"], "question": opportunity["question"],
            "relationship": "connection", "comparability": "unknown", "claim_ids": cids,
            "counter_claim_ids": list(dict.fromkeys(c for s in counter for c in s["claim_ids"])),
            "evidence_ids": eids, "source_paper_ids": opportunity["supporting_paper_ids"],
            "supporting_evidence": [deepcopy(source["evidence"][e]) for e in eids],
            "rationale": opportunity["relationship"]["text"], "uncertainty": opportunity["uncertainty"],
            "origin": "exploratory_V4_inference_from_external_ChatGPT_drafts" if contract is v4 else "V5_locally_checked_interpretation_not_reviewed", "adequately_supported": True,
            "source_gap_kinds": sorted({source["claims"][c]["gap_kind"] for c in cids if source["claims"][c]["gap_kind"]}),
            "methodology_suggestions": opportunity["methodology"], "importance_basis": "exploratory",
            "importance_reason": "Exploratory rubric baseline; academic importance has not been independently assessed. " + opportunity["relationship"]["text"],
            "feasibility_basis": "unknown", "feasibility_reason": "Data access/resources remain unverified. AI proposal: " + opportunity["feasibility_reason"],
            "exploratory_context": deepcopy(opportunity), "verification_queries": opportunity["verification_searches"],
            "human_review_status": "pending", "verification_status": "uncertain",
            "warnings": ["External source drafts and cross-paper inference are unapproved. Quote location does not establish meaning.",
                "Importance and feasibility use conservative existing-rubric baselines until independently assessed."]})
    # A saved result keeps the version it was produced under; it is not relabelled as the current contract.
    version = result["version"] if result is not None else contract.VERSION
    return {"methodology_version": version, "prompt_version": version, "validation_rules_version": v5.rules_label(version) if contract is v5 else None,
        "model": result["requested_model"] if result else None, "catalog": source, "candidates": candidates,
        "status": "partial_review_not_validated_synthesis" if result and result.get("execution_mode") == "partial_review" else "validated_exploratory_pending_review" if result else "not_run",
        "warnings": ["Exploratory source drafts are not completed Gemini paper analyses or researcher-approved conclusions." if contract is v4 else "V5 citation identity/role checks do not establish academic support; researcher review is pending."]}


def separate_statuses(exploratory_result, synthesis, verification, support_by_owner, rankings):
    """Five different checks, recorded apart so that passing one never implies another."""
    partial = bool(exploratory_result and exploratory_result.get("execution_mode") == "partial_review")
    rank = {r["candidate_id"]: r for r in rankings}
    output = {}
    for candidate in synthesis["candidates"]:
        ident, context = candidate["candidate_id"], candidate.get("exploratory_context") or {}
        support = (support_by_owner or {}).get(ident)
        output[ident] = {"structural_validation": "portion_passed_local_checks_in_partial_review" if partial else "passed",
            "citation_validation": context.get("local_citation_status", "not_recorded"),
            "statement_support_verification": ("checked_by_model_provisional" if support and not support["verifier_unavailable"] else "incomplete_verifier_unavailable" if support else "not_run"),
            "statement_support_counts": {k: support[k] for k in ("SUPPORTED", "PARTIALLY_SUPPORTED", "UNSUPPORTED", "UNCERTAIN")} if support else None,
            "novelty_verification": verification.get(ident, {}).get("status", "not_run"),
            "human_academic_approval": rank[ident]["human_review_status"]}
    return output


def literature_records(discovery, analyses, verification):
    records = {}
    raw = [*discovery.get("papers", []), *discovery.get("background_papers", []), *discovery.get("excluded_candidates", [])]
    raw.extend(a["paper"] for a in analyses)
    raw.extend(p for v in verification.values() for p in v["papers"])
    for value in raw:
        paper = paper_from_dict(value)
        ident = paper_id(paper)
        normalized = {"paper_id": ident, **paper.to_dict(), "analysis_scope": "abstract_only" if paper.abstract else "metadata_only"}
        if ident not in records or len(str(normalized)) > len(str(records[ident])):
            records[ident] = normalized
    for analysis in analyses:
        if usable_analysis(analysis):
            records[analysis["paper_id"]].update(analysis_scope=analysis["analysis_scope"],
                analysis_status=analysis["status"], researcher_review=analysis.get("researcher_review"), provenance=analysis.get("provenance"),
                original_ai_analysis_status=analysis.get("original_ai_analysis_status", "completed"),
                extraction_status=analysis["extraction_status"], extraction_quality=analysis.get("extraction_quality", {}))
    return list(records.values())


def build_run(topic, store, analyses, *, discovery=None, model=None, sources=(), verification_approved=False,
              max_verify=5, synthetic=False, refresh=False, exploratory_result=None, exploratory_catalog=None,
              external_reviews=(), execution_provenance=None, verification_cache_store=None, precomputed_verification=None, statement_support=None, confirmed_identities=None):
    started = time.perf_counter()
    if not isinstance(topic, str) or not topic.strip() or not 0 <= max_verify <= 15:
        raise ProcessingError("Provide a topic and a verification limit between zero and fifteen.")
    discovery = discovery or {}
    warnings = ["Database coverage is bounded and provider availability may vary.",
                "Inaccessible/scanned PDFs and ambiguous reading order limit coverage.",
                "AI interpretation, causal inference and source attribution require human review.",
                "Apparent novelty is provisional; the entire literature has not been searched."]
    if exploratory_catalog is not None:
        synthesis = exploratory_synthesis(exploratory_result, exploratory_catalog)
    else:
        try:
            synthesis = synthesize(analyses, store, model=model, topic=topic)
        except (ProcessingError, DiscoveryError) as exc:
            warnings.append("Semantic synthesis did not complete: " + str(exc) + " Exact local grouping was retained instead.")
            store.event("research_failure", topic, {"stage": "synthesis", "error": str(exc), "timestamp": now()})
            synthesis = synthesize(analyses, store, topic=topic)
    verification = {}
    preliminary = rank_candidates(synthesis["candidates"], {}, store)
    order = {r["candidate_id"]: index for index, r in enumerate(preliminary)}
    selected = sorted(synthesis["candidates"], key=lambda c: order[c["candidate_id"]])
    for index, candidate in enumerate(selected):
        if precomputed_verification and candidate["candidate_id"] in precomputed_verification:
            # Produced earlier by a separately approved challenge stage; nothing is requested here,
            # but its standing is re-derived against the current sources before it is used.
            verification[candidate["candidate_id"]] = current_result(precomputed_verification[candidate["candidate_id"]], store,
                                                                     candidate=candidate, confirmed=confirmed_identities)
            continue
        # Rejected candidates remain visible but never trigger new verification calls.
        rejected = preliminary[order[candidate["candidate_id"]]]["human_review_status"] == "rejected"
        existing = store.get("verification", candidate["candidate_id"])
        if exploratory_catalog is not None:
            verification[candidate["candidate_id"]] = verify(candidate, store, sources, model=model,
                queries=candidate["verification_queries"] or None,
                approved=verification_approved and index < max_verify and not rejected,
                refresh=refresh, cache_store=verification_cache_store, confirmed_identities=confirmed_identities)
        elif existing and not verification_approved:
            # The latest saved verification is shown only with the standing it has under current requirements.
            verification[candidate["candidate_id"]] = current_result({**existing, "cache_hit": True}, store, candidate=candidate, confirmed=confirmed_identities)
        elif index < max_verify and not rejected and candidate["adequately_supported"]:
            verification[candidate["candidate_id"]] = verify(candidate, store, sources, model=model,
                approved=verification_approved, refresh=refresh, confirmed_identities=confirmed_identities)
        else:
            verification[candidate["candidate_id"]] = verify(candidate, store)
    support_by_owner = summarize_by_owner(statement_support) if statement_support else None
    rankings = rank_candidates(synthesis["candidates"], verification, store, support_by_owner)
    all_analyses = list(analyses)
    known = {a["paper_id"] for a in all_analyses}
    for value in verification.values():
        for study in value["papers"]:
            if study["paper_id"] not in known:
                analysis = latest_analysis(store, study["paper_id"])
                if usable_analysis(analysis):
                    all_analyses.append(analysis)
                    known.add(study["paper_id"])
    papers = literature_records(discovery, all_analyses, verification)
    if exploratory_catalog is not None:
        source_papers = [{**p, "paper_id": pid, "analysis_scope": p.get("analysis_scope", "external_draft_full_pdf" if p["extraction_status"] == "extracted" else "external_draft_partial_pdf"),
            "analysis_status": p.get("analysis_status", "external_draft_not_pipeline_analysis")} for pid, p in exploratory_catalog["papers"].items()]
        ids = {p["paper_id"] for p in source_papers}
        papers = [*source_papers, *(p for p in papers if p["paper_id"] not in ids)]
    metrics = {
        "papers_discovered": discovery.get("counts", {}).get("raw_hits", len(discovery.get("papers", []))),
        "unique_papers": len(papers),
        "discovery_unique_reported": discovery.get("counts", {}).get("unique_in_year_range"),
        "full_text_analyzed": sum(a.get("status") == "analyzed" and a.get("analysis_scope") == "full_pdf_text" for a in all_analyses),
        "partial_text_analyzed": sum(a.get("status") == "analyzed" and a.get("analysis_scope") == "partial_pdf_text" for a in all_analyses),
        "researcher_reviewed_papers": sum(a.get("status") in REVIEWED_STATUSES and usable_analysis(a) for a in all_analyses),
        "abstract_only": sum(p["analysis_scope"] == "abstract_only" for p in papers),
        "metadata_only": sum(p["analysis_scope"] == "metadata_only" for p in papers),
        "candidate_gaps": len(synthesis["candidates"]),
        "gaps_supported_by_multiple_papers": sum(c["adequately_supported"] for c in synthesis["candidates"]),
        "verification_searches_completed": sum(v["coverage"]["completed"] for v in verification.values()),
        "verification_searches_failed": sum(v["coverage"]["failed"] for v in verification.values()),
        "already_addressed_candidates": sum(v["status"] in {"already_addressed", "substantially_addressed"} for v in verification.values()),
        "human_rejections": sum(r["human_review_status"] == "rejected" for r in rankings),
        "priority_opportunities": min(5, sum(r["priority_eligible"] for r in rankings)),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "human_gap_precision": None, "human_gap_recall": None,
        "evidence_location_matches": len(synthesis["catalog"]["evidence"]),
    }
    if not analyses and not external_reviews:
        warnings.append("No individual paper analyses are available; no research questions were invented.")
    if discovery.get("status") in {"partial", "failed"}:
        warnings.append("Original discovery had provider failures; consult its retained search log.")
    result = {"topic": topic, "synthetic": synthetic, "discovery_date": discovery.get("created_at"),
              "discovery": discovery, "papers": papers, "analyses": all_analyses, "synthesis": synthesis,
              "verification": verification, "rankings": rankings, "metrics": metrics,
              "warnings": warnings + synthesis["warnings"], "confirmed_identities": dict(confirmed_identities or {}),
              "method_versions": {"synthesis": SYNTHESIS_VERSION, "verification": VERIFICATION_VERSION, "ranking": RUBRIC_VERSION}}
    if statement_support or precomputed_verification:
        result["review_statuses"] = separate_statuses(exploratory_result, synthesis, verification, support_by_owner, rankings)
    if statement_support:
        result["statement_support"] = deepcopy(statement_support)
        result["method_versions"]["statement_support"] = SUPPORT_VERSION
    if exploratory_catalog is not None:
        provenance = execution_provenance or {"source_material": "stored_external_drafts", "synthesis": "saved_V4" if exploratory_result else "not_run", "verification": "compatible_cache_or_not_run"}
        simulated = bool(exploratory_result and exploratory_result["execution_mode"] == "mocked") or provenance.get("verification") == "mocked"
        result.update(external_reviews=list(external_reviews), exploratory_result=deepcopy(exploratory_result),
            execution_provenance=provenance, contains_simulated_results=simulated,
            execution_notice=("OFFLINE INTEGRATION DEMONSTRATION — real source records where available; synthesis and searches are simulated. Not completed academic research."
                if simulated else "Provisional research working report — " + ("saved V4 synthesis; literature verification may remain unexecuted." if exploratory_result else "cross-paper synthesis and literature verification have not been executed.")),
            api_usage={"real_http_requests": 0 if not verification_approved or provenance["verification"] == "mocked" else None,
                "note": "Saved-data/offline orchestration is separate from the originating synthesis request. Verification execution is recorded explicitly."})
        result["method_versions"]["synthesis"] = synthesis["methodology_version"]
        if synthesis.get("validation_rules_version"):
            result["method_versions"]["synthesis_validation_rules"] = synthesis["validation_rules_version"]
        for verification_record in verification.values():
            verification_record["execution_mode"] = provenance["verification"]
            if provenance["verification"] == "mocked":
                verification_record["warnings"].append("SIMULATED search and assessment responses; no real literature verification.")
                for operation in verification_record["coverage"]["operations"]:
                    operation["simulated"] = True
    return store.save(result)


class _SnapshotReviews:
    """Researcher decisions exactly as a saved run recorded them, for ranking that snapshot again."""

    def __init__(self, rankings):
        self.history = {r["candidate_id"]: r.get("review_history", []) for r in rankings or [] if isinstance(r, dict)}

    def events(self, kind, ident):
        return list(self.history.get(ident, [])) if kind == "human_review" else []


def current_conclusions(run, store, *, snapshot_reviews=False):
    """Re-derive a saved run's verification standing, rankings and counts under current requirements.

    Used whenever a saved run is shown again. Needs no model call. The run's saved
    verification records stay inside each result as history. With snapshot_reviews,
    rankings keep the researcher decisions the snapshot recorded, so that only the
    verification-dependent parts of a saved report change.
    """
    listed = (run.get("synthesis") or {}).get("candidates") or []
    candidates = {c["candidate_id"]: c for c in listed}
    confirmed = run.get("confirmed_identities") or {}
    run["verification"] = {cid: current_result(value, store, candidate=candidates.get(cid), confirmed=confirmed) for cid, value in (run.get("verification") or {}).items()}
    support = summarize_by_owner(run["statement_support"]) if run.get("statement_support") else None
    run["rankings"] = rank_candidates(listed, run["verification"], _SnapshotReviews(run.get("rankings")) if snapshot_reviews else store, support)
    metrics = run.setdefault("metrics", {})
    metrics["already_addressed_candidates"] = sum(v["status"] in {"already_addressed", "substantially_addressed"} for v in run["verification"].values())
    metrics["priority_opportunities"] = min(5, sum(r["priority_eligible"] for r in run["rankings"]))
    metrics["human_rejections"] = sum(r["human_review_status"] == "rejected" for r in run["rankings"])
    if "review_statuses" in run:
        run["review_statuses"] = separate_statuses(run.get("exploratory_result"), run["synthesis"], run["verification"], support, run["rankings"])
    return run


STANDING_CONTRACT = "report-verification-standing-v1"
HISTORICAL_STATES = {"superseded", "unvalidated"}


def verification_evidence(run):
    """What a run's verification asserts about each source, per question, in a comparable form.

    A question's status alone is not enough: two runs can agree that a question is answered
    while differing in which sources are verified evidence. This records, for every assessed
    source, its relationship, evidence tier and identity standing, whether it is provisional
    or counted, its scope review, and each quotation's location and validation.
    """
    result = {}
    for cid, value in sorted((run.get("verification") or {}).items()):
        value = value if isinstance(value, dict) else {}
        sources = []
        for item in value.get("assessments") or []:
            if not isinstance(item, dict):
                sources.append({"unreadable_assessment": True})
                continue
            states = item.get("evidence_states") or {}
            sources.append({"paper_id": item.get("paper_id"), "model_relationship": item.get("model_relationship"), "relationship": item.get("relationship"),
                            "evidence_tier": item.get("evidence_tier"), "scope": item.get("scope"), "provisional": item.get("provisional"),
                            "evidence_located": item.get("evidence_located"), "scope_confirmation_required": item.get("scope_confirmation_required"),
                            "pdf_identity": states.get("pdf_identity"), "novelty_assessment": states.get("novelty_assessment"),
                            "quotations": [[p.get("quote"), p.get("page_number"), p.get("scope"), p.get("validation_status")] for p in item.get("evidence") or [] if isinstance(p, dict)],
                            "flags": sorted(item.get("flags") or [])})
        result[cid] = {"status": value.get("status"), "sources": sorted(sources, key=lambda s: json.dumps(s, sort_keys=True, default=str))}
    return result


def verification_standing(saved, current):
    """Whether a saved run's verification conclusions still hold, given its re-checked copy from current_conclusions.

    superseded: at least one saved status no longer holds. unvalidated: statuses are
    unchanged, but a saved source-level assertion no longer holds (verification_evidence
    differs), or a result could not be checked against its source (for example, missing
    provenance or an older contract) and the saved record did not already say so.
    current: every saved status was re-checked and still holds; a saved record that was
    itself produced by the current re-check, with the same known limitations, counts as
    current. no_verification_recorded: the run asserts no verification result.
    """
    questions = {c["candidate_id"]: c["question"] for c in ((current.get("synthesis") or {}).get("candidates") or [])}
    before = saved.get("verification") or {}
    saved_evidence, current_evidence = verification_evidence(saved), verification_evidence(current)
    changed, unvalidated = [], []
    for cid, value in sorted((current.get("verification") or {}).items()):
        check = value.get("reuse_validation") or {}
        recorded = (before.get(cid) or {}).get("reuse_validation") or {}
        already_known = recorded.get("contract") == check.get("contract") and set(check.get("issues", [])) <= set(recorded.get("issues", []))
        row = {"candidate_id": cid, "question": questions.get(cid, cid), "saved_status": (before.get(cid) or {}).get("status"),
               "current_status": value.get("status"), "issues": check.get("issues", [])}
        if row["saved_status"] != row["current_status"]:
            changed.append(row)
        elif saved_evidence.get(cid) != current_evidence.get(cid) or (not check.get("current") and not already_known):
            unvalidated.append(row)
    state = "superseded" if changed else "unvalidated" if unvalidated else "current" if current.get("verification") else "no_verification_recorded"
    return {"contract": STANDING_CONTRACT, "state": state, "historical": state in HISTORICAL_STATES, "changed": changed, "unvalidated": unvalidated,
            "saved_already_addressed": sum((v or {}).get("status") in {"already_addressed", "substantially_addressed"} for v in before.values()),
            "current_already_addressed": (current.get("metrics") or {}).get("already_addressed_candidates", 0)}


def standing_notice(standing, created_at=None):
    """Plain statement of a historical report's verification standing; None when its conclusions still hold."""
    if not standing["historical"]:
        return None
    saved = f"saved on {created_at}" if created_at else "saved earlier"
    if standing["state"] == "superseded":
        return (f"HISTORICAL REPORT: SAVED VERIFICATION CONCLUSIONS NO LONGER HOLD. This report was {saved}. Its literature-verification "
                f"conclusions were re-checked against the current sources and requirements when it was opened, and {len(standing['changed'])} no longer hold. "
                "Verification statuses shown here are the current ones; the saved ones are listed as history. The original files are preserved "
                "unchanged and are not served as current exports.")
    return (f"HISTORICAL REPORT: SAVED VERIFICATION CONCLUSIONS COULD NOT BE VALIDATED. This report was {saved}. {len(standing['unvalidated'])} of its "
            "literature-verification conclusions could not be checked against their sources under the current requirements (missing provenance or "
            "an older verification contract). They are not current verified evidence. The original files are preserved unchanged and are not served as current exports.")


def export_run(run, directory, *, excel=False, academic=False):
    from pathlib import Path
    directory = Path(directory)
    if academic:
        from reporting.research_report import report_document, standalone_html
        directory.mkdir(parents=True, exist_ok=True)
        html = directory / "research-report.html"
        html.write_text(standalone_html(report_document(run)), encoding="utf-8")
    else:
        html = render_report(run, directory / "research-report.html")
    workbook = export_workbook(run, directory / "research-workbook.xlsx") if excel else None
    return {"html": str(html), "excel": str(workbook) if workbook else None}
