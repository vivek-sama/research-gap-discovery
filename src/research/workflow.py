"""Compose persisted stages into a reproducible research run and local exports."""

import time

from analysis.synthesis import SYNTHESIS_VERSION, synthesize
from analysis.status import REVIEWED_STATUSES, latest_analysis, usable_analysis
from discovery.models import DiscoveryError
from processing.records import ProcessingError, now, paper_from_dict, paper_id
from reporting.excel import export_workbook
from reporting.html import render_report
from verification.engine import VERIFICATION_VERSION, verify
from .ranking import RUBRIC_VERSION, rank_candidates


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
              max_verify=5, synthetic=False, refresh=False):
    started = time.perf_counter()
    if not isinstance(topic, str) or not topic.strip() or not 0 <= max_verify <= 15:
        raise ProcessingError("Provide a topic and a verification limit between zero and fifteen.")
    discovery = discovery or {}
    warnings = ["Database coverage is bounded and provider availability may vary.",
                "Inaccessible/scanned PDFs and ambiguous reading order limit coverage.",
                "AI interpretation, causal inference and source attribution require human review.",
                "Apparent novelty is provisional; the entire literature has not been searched."]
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
        # Rejected candidates remain visible but never trigger new verification calls.
        rejected = preliminary[order[candidate["candidate_id"]]]["human_review_status"] == "rejected"
        existing = store.get("verification", candidate["candidate_id"])
        if existing and not verification_approved:
            verification[candidate["candidate_id"]] = {**existing, "cache_hit": True}
        elif index < max_verify and not rejected and candidate["adequately_supported"]:
            verification[candidate["candidate_id"]] = verify(candidate, store, sources, model=model,
                approved=verification_approved, refresh=refresh)
        else:
            verification[candidate["candidate_id"]] = verify(candidate, store)
    rankings = rank_candidates(synthesis["candidates"], verification, store)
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
        "already_addressed_candidates": sum(v["status"] == "already_addressed" for v in verification.values()),
        "human_rejections": sum(r["human_review_status"] == "rejected" for r in rankings),
        "priority_opportunities": min(5, sum(r["priority_eligible"] for r in rankings)),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "human_gap_precision": None, "human_gap_recall": None,
        "evidence_location_matches": len(synthesis["catalog"]["evidence"]),
    }
    if not analyses:
        warnings.append("No individual paper analyses are available; no research questions were invented.")
    if discovery.get("status") in {"partial", "failed"}:
        warnings.append("Original discovery had provider failures; consult its retained search log.")
    result = {"topic": topic, "synthetic": synthetic, "discovery_date": discovery.get("created_at"),
              "discovery": discovery, "papers": papers, "analyses": all_analyses, "synthesis": synthesis,
              "verification": verification, "rankings": rankings, "metrics": metrics,
              "warnings": warnings + synthesis["warnings"],
              "method_versions": {"synthesis": SYNTHESIS_VERSION, "verification": VERIFICATION_VERSION, "ranking": RUBRIC_VERSION}}
    return store.save(result)


def export_run(run, directory, *, excel=False):
    from pathlib import Path
    directory = Path(directory)
    html = render_report(run, directory / "research-report.html")
    workbook = export_workbook(run, directory / "research-workbook.xlsx") if excel else None
    return {"html": str(html), "excel": str(workbook) if workbook else None}
