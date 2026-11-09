"""Presentation-only report projection shared by the app and standalone export.

Reads a saved run, never invokes analysis, modifies a run or opens a database.
"""

from datetime import datetime
import json

from analysis.status import REVIEWED_STATUSES, usable_analysis
from processing.records import stable_id
from .html import h, link


ROLES = ("research_objective", "main_findings", "limitations", "future_research", "gaps")
ROLE_LABELS = {"research_objective": "Research objective", "main_findings": "Finding",
               "limitations": "Study limitation", "future_research": "Future research", "gaps": "Research question"}
SCORE_LABELS = {"academic_importance": "Academic importance", "evidence_strength": "Evidence strength",
                "apparent_novelty": "Apparent novelty", "research_feasibility": "Feasibility"}
VERIFICATION = {"supported_within_searched_literature": "Supported within the searched literature",
                "already_addressed": "An answering study was found", "partially_addressed": "Partially addressed",
                "uncertain": "Verification pending or inconclusive",
                "substantially_addressed": "Substantially addressed: located full-text passage, researcher confirmation pending",
                "likely_addressed_scope_confirmation_required": "Likely addressed: scope confirmation required",
                "likely_addressed_fulltext_required": "Likely addressed: full-text confirmation required",
                "conflicting_evidence_human_review": "Conflicting evidence: researcher review required",
                "potentially_underexplored": "Potentially underexplored within the searched literature",
                "insufficient_evidence": "Insufficient evidence for a conclusion"}
SUPPORT_LABELS = {"SUPPORTED": "Model found support", "PARTIALLY_SUPPORTED": "Partly supported", "UNSUPPORTED": "Not supported by cited evidence", "UNCERTAIN": "Could not be established"}
CHECK_LABELS = (("structural_validation", "Structural validation"), ("citation_validation", "Citation validation"), ("statement_support_verification", "Statement support (model check)"),
                ("novelty_verification", "Literature challenge"), ("human_academic_approval", "Human academic approval"))
TIER_LABELS = {"metadata_only": "Metadata only", "abstract_level": "Abstract-level evidence", "unconfirmed_document": "Full text with unconfirmed identity",
               "verified_full_text": "Full text read; no passage located",
               "verified_source_passage": "Located passage in identity-verified full text", "researcher_interpretation": "Researcher interpretation"}


def _support_row(row):
    return {"text": row["statement_text"], "classification": SUPPORT_LABELS[row["support_classification"]], "verifier_reported": row["verifier_reported_classification"],
            "disposition": row["review_disposition"], "explanation": row["explanation"], "unsupported_elements": row["unsupported_elements"],
            "disagreements": [d["kind"] for d in row["disagreements"]], "checks": [f["check"] for f in row["deterministic_flags"]], "model": row["reviewer_model"]}


def _evidence(values):
    return [{"quote": e["quote"], "page_number": e.get("page_number"),
             "location_status": "Quotation located on the recorded page" if e.get("validation_status") == "verified_quote" else "Quotation location needs checking"}
            for e in values if isinstance(e, dict) and isinstance(e.get("quote"), str)]


def _interpretation(role, value, paper, *, approved=False, decision="pending", source_ids=(), notes="", checked=None):
    value = value or {}
    validation = checked or value
    return {"entry_id": stable_id(paper["paper_id"], role, list(source_ids), value), "role": role,
            "role_label": ROLE_LABELS[role], "text": value.get("question", value.get("text", "")),
            "attribution": "Author-stated candidate" if value.get("kind") == "explicit" else "Inferred interpretation" if value.get("kind") == "inferred" else None,
            "reason": value.get("reason_unanswered", ""), "paper_id": paper["paper_id"], "paper_title": paper["title"],
            "paper_year": paper.get("year"), "doi": paper.get("doi"), "approved": approved, "decision": decision,
            "review_label": "Researcher approved" if approved else "Rejected in this review" if decision == "reject" else "Provisional interpretation",
            "evidence": _evidence(validation.get("evidence", value.get("evidence", []))), "notes": notes,
            "needs_review": bool(validation.get("warnings")) or not validation.get("evidence", value.get("evidence"))}


def _fields(value, prefix=""):
    """Readable audit fields, including nested diagnostics, without Python repr."""
    result = []
    for key, item in value.items():
        label = (prefix + " / " if prefix else "") + str(key).replace("_", " ").capitalize()
        if isinstance(item, dict):
            result.extend(_fields(item, label))
        elif isinstance(item, list):
            if all(not isinstance(v, (dict, list)) for v in item):
                result.append({"label": label, "value": ", ".join(str(v) for v in item) or "None recorded"})
            else:
                for n, part in enumerate(item, 1):
                    if isinstance(part, dict):
                        result.extend(_fields(part, f"{label} {n}"))
        else:
            result.append({"label": label, "value": "Not recorded" if item is None else "Yes" if item is True else "No" if item is False else str(item)})
    return result


def report_document(run, *, topic=None):
    """Project precisely this saved snapshot, including its saved review version."""
    papers = {p["paper_id"]: p for p in run.get("papers", [])}
    bundles = {b["paper_id"]: b for b in [*run.get("segment_reviews", []), *run.get("external_reviews", [])]}
    analyses = {a["paper_id"]: a for a in run.get("analyses", []) if usable_analysis(a)}
    revisions = {r["paper_id"]: r for r in run.get("segment_review_revisions", [])}
    entries, coverage, appendix = [], [], []
    original_questions = saved_segments = acquired = completed_ai = reviewed_papers = segment_papers = 0
    for ident, paper in papers.items():
        bundle, analysis, revision = bundles.get(ident, {}), analyses.get(ident), revisions.get(ident)
        claims = bundle.get("claims", [])
        reviewed = bool(analysis and analysis["status"] in REVIEWED_STATUSES)
        current_approval = bool(reviewed and revision and revision.get("approved") is True
                                and revision.get("revision_id") == analysis["researcher_review"]["revision_id"])
        segments = bundle.get("original_segments", [])
        saved_segments += len(segments)
        segment_papers += bool(segments)
        completed_ai += bool(analysis and analysis["status"] == "analyzed")
        reviewed_papers += reviewed
        pdf_recorded = bool(bundle.get("pdf_path") and bundle.get("content_hash")) or bool(analysis and analysis.get("full_text_available"))
        acquired += pdf_recorded
        status = "Researcher-reviewed segment interpretations" if reviewed else "Completed AI analysis · researcher review pending" if analysis else "Saved AI segments · review in progress" if claims else "Analysis not available"
        external = bundle.get("provenance") or (analysis or {}).get("provenance")
        if external:
            status = "External ChatGPT-assisted draft · " + ("researcher reviewed" if reviewed else "human review pending")
        coverage.append({"paper_id": ident, "title": paper["title"], "authors": paper.get("authors", []), "year": paper.get("year"),
                         "doi": paper.get("doi"), "source_urls": paper.get("source_urls", []), "status": status,
                         "pdf_status": "Acquired PDF recorded" if pdf_recorded else "Acquired full text not recorded",
                         "saved_segments": len(segments), "approved": reviewed,
                         "note": "External AI assistance; not completed Gemini analysis. Literature verification pending. " + " ".join(bundle.get("warnings", [])) if external else
                                 "The PDF is available, but this snapshot contains no saved findings or questions." if pdf_recorded and not claims and not analysis else
                                 "Saved segments do not constitute completed AI full-paper consolidation." if segments and not analysis else
                                 "Researcher review and literature verification are separate from automatic analysis."})
        original_questions += sum(c["role"] == "gaps" for c in claims) if claims else len(analysis.get("gaps", [])) if analysis else 0
        # Published interpretations are canonical; merged originals do not inflate
        # the number of approved questions or findings.
        if analysis:
            for role in ROLES:
                values = [analysis[role]] if role == "research_objective" and analysis.get(role) else analysis.get(role, [])
                for value in values:
                    entries.append(_interpretation(role, value, paper, approved=reviewed, decision="select" if reviewed else "pending",
                                                   source_ids=value.get("source_claim_ids", []), notes=value.get("review_notes", "")))
        if claims:
            if revision and revision.get("review_source_id") == bundle.get("review_source_id"):
                items = revision.get("items", [])
            else:
                items = [{"role": c["role"], "source_claim_ids": [c["claim_id"]], "proposed": c["original"],
                          "validated": c["validated"], "decision": "pending", "comment": ""} for c in claims]
            covered = set()
            if reviewed:
                covered = {cid for role in ROLES for v in ([analysis[role]] if role == "research_objective" else analysis.get(role, [])) for cid in v.get("source_claim_ids", [])}
            for item in items:
                if analysis and not reviewed:
                    continue  # The completed automatic analysis already represents this paper.
                if current_approval and item["decision"] == "select" and item.get("approved"):
                    continue
                if reviewed and set(item["source_claim_ids"]) <= covered and (not revision or current_approval):
                    continue
                entries.append(_interpretation(item["role"], item["proposed"], paper, decision=item["decision"],
                                               source_ids=item["source_claim_ids"], notes=item.get("comment", ""), checked=item.get("validated")))
        audit = {"paper_id": ident, "pdf_hash": bundle.get("content_hash", (analysis or {}).get("content_hash")),
                 "extraction_version": bundle.get("extraction_version", (analysis or {}).get("extraction_version")),
                 "source_content_digest": bundle.get("extraction_text_digest"), "internal_pdf_path": bundle.get("pdf_path"),
                 "original_ai_completion_status": bundle.get("original_ai_analysis_status", "completed" if analysis and not reviewed else "not recorded"),
                 "source_review_id": bundle.get("review_source_id"), "extraction_diagnostics": bundle.get("extraction_quality", {}),
                 "researcher_review": (analysis or {}).get("researcher_review", {}),
                 "model": (analysis or {}).get("model"), "prompt_version": (analysis or {}).get("prompt_version"),
                 "external_ai_assistance": external, "quarantined_claims": bundle.get("quarantined_claims", [])}
        for s in segments:
            n = s["segment_number"]
            audit[f"segment_{n}"] = {k: s.get(k) for k in ("checkpoint_key", "checkpoint_version", "response_digest", "requested_model", "provider_reported_models", "extraction_version")}
        warnings = [*bundle.get("warnings", []), *bundle.get("extraction_warnings", []), *(analysis or {}).get("warnings", [])]
        warnings += [w for c in claims for w in c.get("validated", {}).get("warnings", [])]
        appendix.append({"paper_title": paper["title"], "fields": _fields(audit), "warnings": list(dict.fromkeys(warnings))})
    questions = [e for e in entries if e["role"] == "gaps"]
    findings = [e for e in entries if e["role"] == "main_findings"]
    approved_q = sum(q["approved"] for q in questions)
    ranking = {r["candidate_id"]: r for r in run.get("rankings", [])}
    support_rows = {}
    for row in (run.get("statement_support") or {}).get("results", []):
        support_rows.setdefault(row["owner_id"], []).append(row)
    opportunities = []
    all_candidates = run.get("synthesis", {}).get("candidates", [])
    if run.get("execution_provenance"):
        by_id = {c["candidate_id"]: c for c in all_candidates}
        # A question challenged by a literature check stays visible, labelled, rather than vanishing.
        challenged = {i for i, v in run.get("verification", {}).items() if v.get("query_plan")}
        displayed = [by_id[r["candidate_id"]] for r in run.get("rankings", []) if (r["priority_eligible"] or r["candidate_id"] in challenged) and r["candidate_id"] in by_id][:5]
    else:
        displayed = all_candidates
    for c in displayed:
        if len(set(c.get("source_paper_ids", []))) < 2:
            continue
        rank, verification = ranking.get(c["candidate_id"], {}), run.get("verification", {}).get(c["candidate_id"], {})
        opportunities.append({"question": c["question"], "rationale": c.get("rationale", ""), "uncertainty": c.get("uncertainty", ""),
            "review_status": "Researcher approved" if rank.get("human_review_status") == "approved" else "Researcher review pending",
            "verification": VERIFICATION.get(verification.get("status"), "Verification not recorded"),
            "scores": [{"label": label, "value": rank.get("scores", {}).get(key, {}).get("value"),
                        "reason": rank.get("scores", {}).get(key, {}).get("reason", "Not assessed")} for key, label in SCORE_LABELS.items()],
            "papers": [papers[p]["title"] for p in c["source_paper_ids"] if p in papers], "evidence": _evidence(c.get("supporting_evidence", [])),
            "research_context": c.get("exploratory_context", {}), "methodology": c.get("methodology_suggestions", "Not specified"),
            "verification_assessments": [{"paper": papers.get(a["paper_id"], {}).get("title", a["paper_id"]),
                "relationship": a["relationship"], "rationale": a["rationale"], "scope": a["scope"],
                "provisional": a["provisional"], "evidence": _evidence(a["evidence"]), **({"evidence_tier": TIER_LABELS[a["evidence_tier"]], "year": a.get("paper_year"), "evidence_states": a.get("evidence_states", {}), "scope_flags": a.get("flags", []), "scope_checks": a.get("scope_checks", [])} if a.get("evidence_tier") else {})} for a in verification.get("assessments", [])],
            "verification_queries": verification.get("coverage", {}).get("planned_queries", []),
            "search_operations": verification.get("coverage", {}).get("operations", []),
            "verification_execution": verification.get("execution_mode", "saved_record"),
            "verification_reason": verification.get("reason", "Not executed"),
            **({"listed_as_priority": rank.get("priority_eligible", False)} if verification.get("query_plan") else {}),
            **({"separate_checks": run["review_statuses"][c["candidate_id"]]} if c["candidate_id"] in run.get("review_statuses", {}) else {}),
            **({"statement_support": [_support_row(r) for r in support_rows.get(c["candidate_id"], [])]} if run.get("statement_support") else {}),
            **({"challenge": {"facets": verification["query_plan"].get("facets_covered", []), "independence": verification["query_plan"].get("independence", {}),
                "tiers": verification.get("evidence_tier_counts", {}), "novelty_statement": verification.get("novelty_statement"), "date_constraint": verification.get("coverage", {}).get("date_constraint")}} if verification.get("query_plan") else {})})
    external_count = sum(bool(b.get("provenance")) for b in bundles.values())
    kind = "synthetic" if run.get("synthetic") else "research" if analyses or opportunities or external_count else "technical"
    title = {"synthetic": "Synthetic research demonstration", "technical": "Research evidence · technical evaluation", "research": "Research evidence and opportunities"}[kind]
    state = "Researcher-reviewed interpretations available" if approved_q or any(f["approved"] for f in findings) else "Research review in progress"
    summary = [f"This saved snapshot covers {len(papers)} papers, with {acquired} acquired PDFs recorded.",
               f"{completed_ai} papers have a completed AI analysis; {segment_papers} have saved segment interpretations ({saved_segments} segments).",
               f"The source material records {original_questions} question formulations. {approved_q} questions have explicit researcher approval in this snapshot."]
    if external_count:
        summary.append(f"{external_count} papers include external ChatGPT-assisted drafts. These are not completed Gemini analyses; approval and literature verification are separate checks.")
    if not approved_q and not any(f["approved"] for f in findings):
        summary.append("No final researcher-approved conclusions are available. The interpretations below are material for review.")
    if run.get("execution_notice"):
        summary.insert(0, run["execution_notice"])
    relationships = []
    for relation in (run.get("exploratory_result") or {}).get("synthesis", {}).get("semantic_relationships", []):
        relationships.append({"kind": relation["kind"], "explanation": relation["explanation"]["text"],
            "comparability": relation["comparability"], "uncertainty": relation["uncertainty"],
            "evidence": _evidence(relation["explanation"]["supporting_evidence"])})
    try:
        date_label = datetime.fromisoformat(run.get("created_at", "")).strftime("%b %d, %Y · %H:%M %Z")
    except (ValueError, TypeError):
        date_label = "Generation date not recorded"
    document = {"title": title, "topic": topic or run.get("topic", "Saved research"), "created_at": run.get("created_at"), "date_label": date_label,
        "kind": kind, "state": state, "notice": run.get("execution_notice", "Provisional interpretations require source review. Quotation matching checks location, not meaning. Literature-wide novelty is not established."),
        "summary": summary, "counts": {"papers": len(papers), "acquired_pdfs": acquired, "completed_ai_papers": completed_ai,
        "segment_papers": segment_papers, "saved_segments": saved_segments, "original_question_formulations": original_questions,
        "approved_questions": approved_q, "approved_findings": sum(f["approved"] for f in findings), "reviewed_papers": reviewed_papers},
        "papers": coverage, "findings": findings, "questions": questions,
        "context": [e for e in entries if e["role"] in {"research_objective", "limitations", "future_research"}],
        "opportunities": opportunities, "crosspaper_relationships": relationships, "methodology": ["This report presents a saved research snapshot. Opening or exporting it does not run analysis or contact research services.",
        "Source interpretations retain their saved quotations, physical PDF pages and explicit or inferred attribution. Researcher-approved interpretations are shown separately.",
        "Cross-paper opportunities and verification assessments appear only when present in saved results. Their scores are separate judgments, not probabilities."],
        "limitations": ["Coverage is limited to the papers and saved material in this snapshot; it is not an exhaustive literature review.",
        "Missing analyses remain missing. Partial or segment-derived interpretations do not establish completed full-paper analysis.",
        "Independent interpretation checks, benchmark evaluation and searches for answering studies remain necessary where not recorded."],
        "technical_appendix": {"fields": _fields({"saved_run_id": run.get("run_id"), "original_run_topic": run.get("topic"), "method_versions": run.get("method_versions", {}), "execution_provenance": run.get("execution_provenance", {}), "api_usage": run.get("api_usage", {}), "all_candidate_classifications": [{"question": c["question"], "verification": run.get("verification", {}).get(c["candidate_id"], {}).get("status", "uncertain"), "review": ranking.get(c["candidate_id"], {}).get("human_review_status", "pending")} for c in all_candidates]}),
                               "papers": appendix, "warnings": list(dict.fromkeys(run.get("warnings", [])))}}
    if run.get("correction_review"):
        document["correction_review"] = run["correction_review"]
        document["external_verification_leads"] = run.get("external_verification_leads", [])
        document["correction_opportunities"] = (run.get("exploratory_result") or {}).get("synthesis", {}).get("opportunities", [])
        document["limitations"].extend(run["exploratory_result"]["synthesis"]["limitations"])
    if run.get("partial_review"):
        document["partial_review"] = run["partial_review"]
        document["limitations"].append("Partial review artifact only: the original synthesis failed; displayed questions passed local citation checks, not academic interpretation review.")
    if run.get("pilot"):
        discovery=run.get("discovery",{})
        document["pilot_methodology"]={"pilot_id":run["pilot"]["pilot_id"],"queries":discovery.get("queries",[]),
            "query_generation":discovery.get("query_generation",{}),"year_range":discovery.get("year_range"),
            "discovery_status":discovery.get("status"),"discovery_bounds":discovery.get("bounds"),
            "discovery_counts":discovery.get("counts"),"selected_paper_ids":run["pilot"]["selected"],
            "selection_reason":run["pilot"]["selection_reason"],"request_profile":run["pilot"]["request_profile"],
            "citation_status":run["synthesis"]["status"],"review":"Academic interpretation and literature verification pending"}
    if run.get("statement_support"):
        document["statement_support_summary"] = {"counts": run["statement_support"]["counts"], "status": run["statement_support"]["status"], "notice": run["statement_support"]["notice"]}
        document["unowned_statement_support"] = [_support_row(r) for r in support_rows.get(None, [])]
    if run.get("statement_support") or run.get("review_statuses"):
        document["report_reading_guide"] = ["Source findings are interpretations tied to located quotations and physical pages.", "Cross-paper relationships are model interpretations of those sources.",
            "Research questions are proposals, not established gaps.", "Literature challenges are bounded searches and never show that a question is new.",
            "Statement support is a provisional model check and is not scholarly verification.", "Uncertain and partly supported items need a researcher's reading.", "Human academic approval is recorded separately and is pending unless shown."]
    document["history_group"] = stable_id(kind, sorted(papers))
    document["content_signature"] = stable_id(document["counts"], coverage, entries, opportunities)
    return document


def _citation(entry):
    label = entry["paper_title"] + (f" ({entry['paper_year']})" if entry.get("paper_year") else "")
    return link("https://doi.org/" + entry["doi"], label) if entry.get("doi") else h(label)


def _passages(values):
    return "".join(f'<blockquote>{h(e["quote"])}<footer>{"Physical PDF page " + h(e["page_number"]) if e["page_number"] is not None else "Abstract or metadata; no PDF page"} - {h(e["location_status"])}</footer></blockquote>' for e in values)


def _study_states(assessment):
    states, output = assessment.get("evidence_states") or {}, ""
    if states.get("pdf_acquisition") == "acquired":
        output += f'<p class="muted">PDF identity: {h(states.get("pdf_identity", "not recorded").replace("_", " "))}</p>'
    notes = [f.replace("_", " ") for f in assessment.get("scope_flags", [])]
    return output + (f'<p class="muted">Review notes: {h("; ".join(notes))}</p>' if notes else "")


def _support_html(rows):
    return ''.join(f'<div class="report-card"><p><span class="badge provisional">{h(r["classification"])}</span> {h(r["disposition"].replace("_", " "))}</p><p>{h(r["text"])}</p><p class="muted">{h(r["explanation"])}</p>'
                   + (f'<p class="muted">Not established: {h(", ".join(r["unsupported_elements"]))}</p>' if r["unsupported_elements"] else '')
                   + (f'<p class="muted">Automatic checks raised: {h(", ".join(r["checks"]))}</p>' if r["checks"] else '')
                   + (f'<p class="muted">The verifier reported {h(r["verifier_reported"])}; recorded disagreement: {h(", ".join(r["disagreements"]))}</p>' if r["disagreements"] else '') + '</div>' for r in rows)


def _opportunity_details(opportunity):
    context = opportunity.get("research_context", {})
    output = ''
    for field, label in (("established", "What the source papers appear to establish"), ("unanswered", "What remains unanswered")):
        if context.get(field):
            output += f'<h4>{label}</h4>' + (f'<p>Basis: {h(context[field]["basis"])}; academic interpretation not reviewed.</p>' if context[field].get("basis") else '') + f'<p>{h(context[field]["text"])}</p>'
    output += f'<h4>Proposed methodology</h4><p>{h(opportunity.get("methodology", "Not specified"))}</p>'
    for field, label in (("data_requirements", "Required data (access unverified)"), ("feasibility_reason", "Feasibility considerations"),
                         ("counterevidence_limitations", "Limits of the source-corpus counterevidence")):
        if context.get(field):
            output += f'<h4>{label}</h4><p>{h(context[field])}</p>'
    for counter in context.get("potential_counterevidence", []):
        output += f'<h4>Potential counterevidence from source papers</h4>' + (f'<p>Basis: {h(counter["basis"])}; a hypothesis is not an observed finding.</p>' if counter.get("basis") else '') + f'<p>{h(counter["text"])}</p>' + _passages(_evidence(counter.get("supporting_evidence", [])))
    output += '<h4>Independent literature verification</h4><p>' + h(opportunity.get("verification_reason", "Not executed")) + '</p>'
    if opportunity.get("verification_execution") == "mocked":
        output += '<p class="badge provisional">SIMULATED search results and model assessments; not real verification.</p>'
    checks = opportunity.get("separate_checks")
    if checks:
        output += '<h4>Separate checks</h4><p class="muted">Each is a different check. Passing one does not imply another.</p><dl class="audit-fields">' + ''.join('<dt>' + h(label) + '</dt><dd>' + h(str(checks.get(key)).replace("_", " ")) + '</dd>' for key, label in CHECK_LABELS) + '</dl>'
    if opportunity.get("statement_support") is not None:
        output += '<h4>Statement support (provisional model check)</h4>' + (_support_html(opportunity["statement_support"]) or '<p>No statements were checked.</p>')
    challenge = opportunity.get("challenge")
    if challenge:
        if not opportunity.get("listed_as_priority"):
            output += '<p class="badge provisional">Not listed as a priority opportunity while this literature challenge stands</p>'
        output += '<p>Challenge queries were written separately from the question alone, covering: ' + h(", ".join(challenge["facets"]) or "no facets recorded") + '. ' + h(challenge["novelty_statement"]) + '</p>'
    for assessment in opportunity.get("verification_assessments", []):
        output += f'<p><strong>{h(assessment["paper"])}</strong> - {h(assessment["relationship"])} - {h(assessment.get("evidence_tier") or assessment["scope"])} - {"Provisional assessment" if assessment["provisional"] else "Full-text quote located; interpretation needs review"}</p>{_study_states(assessment)}<p>{h(assessment["rationale"])}</p>' + _passages(assessment["evidence"])
    queries = opportunity.get("verification_queries", []) or context.get("verification_searches", [])
    output += '<details><summary>Verification queries and search coverage</summary><ul>' + ''.join('<li>' + h(q) + '</li>' for q in queries) + '</ul>'
    operations = opportunity.get("search_operations", [])
    output += ''.join(f'<p>{h(o["timestamp"])} - {h(o["provider"])} - {h(o["kind"])} - {h(o["status"])} {"SIMULATED" if o.get("simulated") else ""}</p>' for o in operations) or '<p>No search operations recorded; suggested queries have not been executed.</p>'
    return output + '</details>'


def _card(entry):
    return f'''<article class="report-card"><div class="labels"><span class="badge {'approved' if entry['approved'] else 'provisional'}">{h(entry['review_label'])}</span>{f'<span class="badge">{h(entry["attribution"])}</span>' if entry['attribution'] else ''}</div>
<h3>{h(entry['text'])}</h3><p class="citation">Source: {_citation(entry)}</p>
{f'<p><strong>Why unanswered in this paper</strong><br>{h(entry["reason"])}</p>' if entry['reason'] else ''}
{_passages(entry['evidence']) or '<p class="muted">No supporting passage recorded.</p>'}
{f'<p class="muted">Researcher note: {h(entry["notes"])}</p>' if entry['notes'] else ''}</article>'''


def _audit(value):
    fields = "".join(f'<dt>{h(f["label"])}</dt><dd>{h(f["value"])}</dd>' for f in value.get("fields", []))
    warnings = "".join(f'<li>{h(w)}</li>' for w in value.get("warnings", []))
    return f'<dl class="audit-fields">{fields}</dl>' + (f'<ul>{warnings}</ul>' if warnings else '')


def _recovery_sections(document):
    audit = document.get("correction_review")
    if not audit:
        return ''
    output = '<section><h2>Original questions and proposed revisions</h2><p>Corrections were proposed offline by a coding assistant. Correction acceptance, researcher interpretation review, literature verification and final approval remain separate and pending. Passing citation checks establishes neither scientific correctness nor a valid original Gemini response.</p>'
    for i, (original, corrected) in enumerate(zip(audit["original_response"]["opportunities"], document["correction_opportunities"]), 1):
        output += f'<article class="report-card"><h3>Opportunity {i}</h3><p><strong>Original Gemini wording:</strong> {h(original["question"])}</p><p><strong>Current proposed wording:</strong> {h(corrected["question"])}</p></article>'
    output += '</section><section><h2>Evidence and interpretation corrections</h2><p>Every replacement below preserves the original value and rationale. Removed citations and superseded assertions remain available for review; removal is not a judgment that their source evidence is invalid.</p>'
    for change in audit["changes"]:
        def readable(value):
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        output += f'<details class="report-card"><summary>{h(change["path"])}</summary><p><strong>Rationale:</strong> {h(change["rationale"])}</p><p><strong>Original:</strong> {h(readable(change["original"]))}</p><p><strong>Replacement:</strong> {h(readable(change["replacement"]))}</p></details>'
    output += '</section><section><h2>Externally identified literature-verification leads</h2><p>Supplied by the researcher. Publication metadata and relevance descriptions have not been independently checked here. No pipeline search, abstract retrieval or full-text verification was performed; these studies may overlap but are not confirmed answers.</p>'
    for lead in document.get("external_verification_leads", []):
        output += f'<article class="report-card"><h3>{link(lead["url"], lead["title"])}</h3><p>{h(lead["year"])} — {h(lead["publication"])} {h(lead["doi"])}</p><p>Opportunity: {h(", ".join(str(i + 1) for i in lead["opportunity_indexes"]))}</p><p>{h(lead["relevance"])}</p><p class="badge provisional">External metadata; not independently reviewed</p></article>'
    return output + '</section>'


def standalone_html(document):
    """Self-contained, escaped and printable. No localhost assets or scripts."""
    d = document
    recovery = _recovery_sections(d)
    if d.get("partial_review"):
        recovery += '<section><h2>Partial citation review — not validated synthesis</h2><p>The original response remains quarantined. Only independently checked portions are displayed as provisional questions; academic interpretation remains unreviewed.</p><details><summary>Partial citation diagnostics</summary><pre>' + h(json.dumps(d["partial_review"],ensure_ascii=False,indent=2)) + '</pre></details></section>'
    if d.get("statement_support_summary"):
        s = d["statement_support_summary"]
        recovery += '<section><h2>Statement support overview</h2><p>' + h(s["notice"]) + '</p><p>' + h(", ".join(f"{k.replace(chr(95), chr(32)).title()}: {v}" for k, v in s["counts"].items())) + '</p>' + (('<h3>Cross-paper relationship statements</h3>' + _support_html(d["unowned_statement_support"])) if d.get("unowned_statement_support") else '') + '</section>'
    if d.get("report_reading_guide"):
        recovery += '<section><h2>How to read these results</h2><ul>' + ''.join('<li>' + h(t) + '</li>' for t in d["report_reading_guide"]) + '</ul></section>'
    if d.get("pilot_methodology"):
        recovery += '<section><h2>Independent discovery and selection methodology</h2><p>Metadata is not full-text evidence. Only explicitly selected, acquired and analyzed papers support the cross-paper interpretations.</p><dl>' + ''.join('<dt>'+h(row["label"])+'</dt><dd>'+h(row["value"])+'</dd>' for row in _fields(d["pilot_methodology"])) + '</dl></section>'
    count = d["counts"]
    metrics = [(count["papers"], "Source papers"), (count["completed_ai_papers"], "Completed AI analyses"),
               (count["original_question_formulations"], "Source question formulations"), (count["approved_questions"], "Approved questions")]
    coverage = "".join(f'''<article class="report-card"><span class="badge">{h(p['status'])}</span><h3>{h(p['title'])}</h3><p>{h(', '.join(p['authors']) or 'Authors not recorded')} · {h(p['year'])}</p>
<p>{link('https://doi.org/' + p['doi'], 'DOI ' + p['doi']) if p.get('doi') else 'DOI not recorded'} {' '.join(link(url, 'Source') for url in p['source_urls'])}</p><p>{h(p['pdf_status'])} · {p['saved_segments']} saved segments</p><p class="muted">{h(p['note'])}</p></article>''' for p in d["papers"])
    opportunities = "".join(f'<article class="report-card"><div class="labels"><span class="badge">{h(o["review_status"])}</span><span class="badge">{h(o["verification"])}</span></div><h3>{h(o["question"])}</h3><p>{h(o["rationale"])}</p><ul>{"".join("<li>" + h(p) + "</li>" for p in o["papers"])}</ul><div class="scores">{"".join("<div><strong>" + h(s["label"]) + "</strong><p>" + h(str(s["value"]) + " / 5" if s["value"] is not None else "Not assessed") + "</p><small>" + h(s["reason"]) + "</small></div>" for s in o["scores"])}</div>{_passages(o["evidence"])}{_opportunity_details(o)}<p class="muted">{h(o["uncertainty"])}</p></article>' for o in d["opportunities"])
    relationships = ''.join(f'<article class="report-card"><span class="badge provisional">Proposed semantic relationship - review pending</span><h3>{h(r["kind"].replace("_", " "))}</h3><p>{h(r["explanation"])}</p><p>{h(r["comparability"])} - {h(r["uncertainty"])}</p>{_passages(r["evidence"])}</article>' for r in d.get("crosspaper_relationships", []))
    content = f'''<header><div class="eyebrow">Research Gap Discovery · {'SYNTHETIC DEMONSTRATION' if d['kind'] == 'synthetic' else 'Academic research working report'}</div><h1>{h(d['title'])}</h1><p class="topic">{h(d['topic'])}</p><p class="muted">Generated: {h(d['date_label'])}</p><span class="badge provisional">{h(d['state'])}</span></header>
<div class="notice">{h(d['notice'])}</div><nav aria-label="Report sections"><a href="#summary">Summary</a><a href="#coverage">Paper coverage</a><a href="#findings">Findings</a><a href="#questions">Questions</a><a href="#opportunities">Opportunities</a></nav>
<section id="summary"><h2>Executive summary</h2><div class="metrics">{''.join(f'<div><strong>{v}</strong><span>{h(l)}</span></div>' for v,l in metrics)}</div>{''.join('<p>'+h(t)+'</p>' for t in d['summary'])}</section>
<section id="coverage"><h2>Paper coverage</h2><div class="coverage-grid">{coverage}</div></section>
<section id="findings"><h2>Key findings and interpretations</h2><p class="muted">Approval status is shown on each interpretation.</p>{''.join(_card(e) for e in d['findings']) or '<div class="empty">No findings are recorded in this snapshot.</div>'}</section>
<section id="questions"><h2>Candidate research questions</h2><p class="muted">These formulations do not establish distinct or literature-wide research gaps. Academic importance has not been independently established.</p>{''.join(_card(e) for e in d['questions']) or '<div class="empty">No candidate questions are recorded in this snapshot.</div>'}</section>
<section><h2>Research objectives and study limitations</h2><details><summary>Read saved objectives, limitations and future directions</summary>{''.join(_card(e) for e in d['context']) or '<p>No additional interpretations recorded.</p>'}</details></section>
<section><h2>Cross-paper relationships</h2>{relationships or '<p>No completed semantic cross-paper synthesis is recorded.</p>'}</section>
<section id="opportunities"><h2>Research opportunities</h2>{opportunities or '<div class="empty"><strong>No approved research opportunities are available in this snapshot.</strong><p>Review source interpretations and complete cross-paper assessment and literature verification before drawing broader conclusions.</p></div>'}</section>
{recovery}<section><h2>Methodology</h2>{''.join('<p>'+h(t)+'</p>' for t in d['methodology'])}</section><section><h2>Limitations</h2><ul>{''.join('<li>'+h(t)+'</li>' for t in d['limitations'])}</ul></section>
<details class="technical-appendix"><summary>Technical Appendix · source and processing audit</summary>{_audit(d['technical_appendix'])}{''.join('<h3>'+h(p['paper_title'])+'</h3>'+_audit(p) for p in d['technical_appendix']['papers'])}</details>
<footer class="report-footer">Research Gap Discovery · Saved evidence for researcher review</footer>'''
    return '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' + h(d['title']) + '</title><style>' + REPORT_CSS + '</style></head><body><main>' + content + '</main></body></html>'


REPORT_CSS = """
:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;background:#f5f7fb;color:#52647e;font:15px/1.8 'Segoe UI',Arial,sans-serif}main{max-width:1080px;margin:36px auto;padding:40px;background:#fff;border:1px solid #e3e8f1;border-radius:14px}h1,h2,h3{color:#253b59;line-height:1.4}h1{font-size:30px;margin:12px 0}h2{font-size:22px;margin:38px 0 18px}h3{font-size:17px;margin:14px 0}p{margin:10px 0}a{color:#3569bd}header{border-bottom:2px solid #dce6f6;padding-bottom:25px}.eyebrow{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:1.2px;color:#627b9b}.topic{font-size:19px}.muted,.citation,small{color:#667b97;font-size:13px}.badge{display:inline-block;border-radius:5px;background:#edf3ff;color:#365eaa;font-size:12px;padding:4px 10px;margin-right:6px}.approved{background:#eaf7f2;color:#23765d}.provisional{background:#fff5e4;color:#946522}.notice{padding:17px 20px;border:1px solid #eadfca;background:#fff8eb;border-radius:8px;margin:24px 0;font-size:13px}nav{display:flex;flex-wrap:wrap;gap:20px;font-size:13px}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:13px;margin-bottom:22px}.metrics>div{background:#f6f8fc;border:1px solid #e3e8f1;padding:17px;border-radius:8px}.metrics strong{display:block;color:#253b59;font-size:30px}.metrics span{font-size:12px}.coverage-grid{display:grid;grid-template-columns:1fr 1fr;gap:17px}.report-card{border:1px solid #e0e7f1;border-radius:10px;padding:23px;margin-bottom:19px;background:#fff;overflow-wrap:anywhere}blockquote{background:#f7f9fd;border-left:3px solid #aac2e3;border-radius:0 6px 6px 0;padding:14px 18px;margin:16px 0;color:#4a6383;font-size:14px}blockquote footer{font-size:12px;margin-top:10px;color:#667b97}.empty{padding:24px;border:1px dashed #d7e2f1;border-radius:9px;background:#f8fafd}summary{cursor:pointer;font-weight:600;color:#496b9c;padding:10px 0}.technical-appendix{border-top:1px solid #dfe6f1;margin-top:35px;padding-top:16px;font-size:12px}.audit-fields{display:grid;grid-template-columns:minmax(150px,1fr) 3fr;gap:8px 18px}.audit-fields dt{color:#7589a4}.audit-fields dd{margin:0;overflow-wrap:anywhere}.scores{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.scores>div{background:#f5f8fc;padding:12px;border-radius:6px}.report-footer{margin-top:38px;border-top:1px solid #e3e8f1;padding-top:18px;color:#7c8fa9;font-size:12px}@media(max-width:700px){main{margin:0;padding:22px;border:0;border-radius:0}.metrics,.coverage-grid,.scores{grid-template-columns:1fr 1fr}h1{font-size:25px}.audit-fields{display:block}.audit-fields dd{margin-bottom:12px}}@page{margin:18mm}@media print{body{background:white;color:#253b59}main{max-width:none;margin:0;padding:0;border:0}nav{display:none}h1{font-size:25px}h2{break-after:avoid}article,blockquote,.metrics{break-inside:avoid}.report-card{box-shadow:none}.coverage-grid{display:block}a{color:inherit;text-decoration:none}.technical-appendix[open]{break-before:page}.notice,.badge,blockquote{print-color-adjust:exact}footer{font-size:10px}}
"""
