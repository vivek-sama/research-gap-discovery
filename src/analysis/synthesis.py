"""Compare structured paper claims while retaining original evidence identities."""

from collections import defaultdict
import json

from analysis.evidence import FIELD_CLAIM, compact
from analysis import source_eligibility
from analysis.schema import LONG_QUOTE_CONTRACTS, quote_limit, source_contract
from analysis.status import EXTERNAL_REVIEWED_STATUS, usable_analysis
from processing.records import ProcessingError, now, stable_id
from research.contracts import STRING, STRINGS, array, items, keys, obj, refs, text


SYNTHESIS_VERSION = "cross-paper-v1"
CANDIDATE_SCHEMA = obj({
    "question": STRING, "relationship": {"type": "STRING", "enum": ["recurring", "methodological", "connection", "contradiction"]},
    "claim_ids": STRINGS, "counter_claim_ids": STRINGS, "evidence_ids": STRINGS,
    "rationale": STRING, "uncertainty": STRING,
    "comparability": {"type": "STRING", "enum": ["aligned", "different_context", "unknown"]},
    "methodology_suggestions": STRING,
    "importance_basis": {"type": "STRING", "enum": ["central_investment_decision", "adjacent", "exploratory"]},
    "importance_reason": STRING,
    "feasibility_basis": {"type": "STRING", "enum": ["public_data", "student_experiment", "restricted_data", "unknown"]},
    "feasibility_reason": STRING})
SCHEMA = obj({"candidates": array(CANDIDATE_SCHEMA)})


def source_catalog(analyses, store):
    """Recheck quotes on persisted pages; do not trust a supplied verified label."""
    claims, evidence, papers, warnings = {}, {}, {}, []
    for analysis in analyses:
        if not usable_analysis(analysis):
            continue
        ident = analysis["paper_id"]
        if (analysis.get('provenance') or {}).get('kind')=='audited_gemini_recovery':
            from .recovered import load_source,raw_analysis,VERSION as RECOVERY_VERSION
            source=load_source(store,ident,analysis.get('source_review_id'))
            if not source or source['content_hash']!=analysis['content_hash']:
                raise ProcessingError('Recovered analysis no longer matches its audited source.')
            if analysis.get('status')=='analyzed':
                stored=store.get('analysis',ident,RECOVERY_VERSION,source['recovery_import_id'])
                if raw_analysis(stored)!=raw_analysis(analysis) or stored['provenance']!=analysis['provenance']:
                    raise ProcessingError('Recovered source claims differ from their immutable import.')
        if analysis.get("status") == EXTERNAL_REVIEWED_STATUS:
            from analysis.external import external_source
            source = external_source(store, ident, analysis.get("source_review_id"))
            if not source or source["content_hash"] != analysis["content_hash"]:
                raise ProcessingError("Approved external analysis no longer matches its immutable source.")
        if ident in papers:
            raise ProcessingError("Choose one analysis version per paper before synthesis.")
        papers[ident] = {"paper_id": ident, **analysis["paper"], "analysis_scope": analysis["analysis_scope"],
                         "content_hash": analysis["content_hash"], "analysis_id": analysis.get("analysis_id"),
                         "model": analysis.get("model"), "prompt_version": analysis.get("prompt_version")}
        papers[ident].update(analysis_status=analysis["status"], researcher_review=analysis.get("researcher_review"), provenance=analysis.get("provenance"),
                            original_ai_analysis_status=analysis.get("original_ai_analysis_status", "completed"))
        extraction = store.get("extraction", ident, version=analysis.get("extraction_version"), content_hash=analysis["content_hash"]) or {}
        pages = {p["page_number"]: p["text"] for p in extraction.get("pages", [])}
        eligible_source=True
        try:
            source_eligibility.validate_pages(extraction.get('pages',[]),
                                             required=source_eligibility.required(extraction))
        except ProcessingError:
            eligible_source=False
        groups = [("gap", gap) for gap in analysis.get("gaps", [])]
        groups += [(name, claim) for name in ("main_findings", "limitations", "future_research") for claim in analysis.get(name, [])]
        for index, (kind, claim) in enumerate(groups):
            claim_id = "claim-" + stable_id(ident, analysis["content_hash"], kind, claim.get("question", claim.get("text")), index)
            located = [];ineligible=False
            for passage in claim.get("evidence", []):
                page, quote = passage.get("page_number"), passage.get("quote", "")
                if not eligible_source or not source_eligibility.quote_allowed(extraction.get('pages',[]),page,quote):
                    ineligible=True
                    warnings.append(f'{ident}: a source claim cites an ineligible or unclassified region.')
                    continue
                if (type(page) is int and page in pages and isinstance(quote, str) and quote.strip()
                        and compact(quote) in compact(pages[page]) and len(quote) <= quote_limit(source_contract(analysis))
                        and (source_contract(analysis) not in LONG_QUOTE_CONTRACTS or len(quote.split()) <= 50)):
                    eid = "evidence-" + stable_id(ident, analysis["content_hash"], page, compact(quote))
                    evidence[eid] = {"evidence_id": eid, "paper_id": ident, "quote": quote, "page_number": page,
                                     "source_content_hash": analysis["content_hash"], "validation_status": "verified_quote"}
                    located.append(eid)
                else:
                    warnings.append(f"{ident}: a source claim has missing or unlocated evidence.")
            claims[claim_id] = {"claim_id": claim_id, "paper_id": ident, "type": kind,
                                "text": claim.get("question", claim.get("text", "")),
                                "gap_kind": claim.get("kind"), "evidence_ids": located,
                                "source_validation_status": 'unverified' if ineligible else claim.get("validation_status", "unverified"),
                                "source_analysis_status": analysis["status"],
                                "researcher_approved": claim.get("researcher_approved", False),
                                "warnings": claim.get("warnings", [])}
    return {"papers": papers, "claims": claims, "evidence": evidence, "warnings": list(dict.fromkeys(warnings))}


def materialize(value, catalog, *, semantic):
    keys(value, CANDIDATE_SCHEMA["required"])
    for name in ("question", "rationale", "uncertainty", "methodology_suggestions", "importance_reason", "feasibility_reason"):
        text(value[name])
    for name in ("relationship", "comparability", "importance_basis", "feasibility_basis"):
        if value[name] not in CANDIDATE_SCHEMA["properties"][name]["enum"]:
            raise ProcessingError("Unknown synthesis classification.")
    claim_ids = refs(value["claim_ids"], catalog["claims"])
    counter = refs(value["counter_claim_ids"], catalog["claims"])
    eids = refs(value["evidence_ids"], catalog["evidence"])
    associated = {eid for cid in claim_ids + counter for eid in catalog["claims"][cid]["evidence_ids"]}
    if not set(eids) <= associated or not claim_ids:
        raise ProcessingError("Synthesis evidence must belong to its referenced source claims.")
    source_ids = sorted({catalog["claims"][cid]["paper_id"] for cid in claim_ids})
    if semantic and len(source_ids) < 2:
        raise ProcessingError("Cross-paper candidates require at least two distinct source papers.")
    relationship = value["relationship"]
    warnings = ["Relationships and author attribution require human review; quote matching is not semantic verification."]
    if relationship == "contradiction":
        relationship = "potential_contradiction" if value["comparability"] == "aligned" else "context_difference"
        warnings.append("Differences in sample, task, metric or method are not automatically contradictions.")
    if FIELD_CLAIM.search(value["question"] + " " + value["rationale"]):
        warnings.append("Field-wide absence/novelty language is unsupported and requires revision.")
    supported_papers = {catalog["evidence"][eid]["paper_id"] for eid in eids}
    adequate = len(source_ids) >= 2 and set(source_ids) <= supported_papers
    if any(catalog["claims"][cid]["source_validation_status"] == "unverified" for cid in claim_ids):
        adequate = False
        warnings.append("An underlying claim was marked unverified by individual-paper validation.")
    if FIELD_CLAIM.search(value["question"] + " " + value["rationale"]):
        adequate = False
    return {**value, "relationship": relationship,
            "candidate_id": "candidate-" + stable_id(compact(value["question"]).casefold(), sorted(claim_ids)),
            "claim_ids": claim_ids, "counter_claim_ids": counter, "source_paper_ids": source_ids,
            "supporting_evidence": [catalog["evidence"][eid] for eid in eids],
            "origin": "cross_paper_AI_inference" if semantic else "exact_question_grouping_no_AI_inference",
            "source_gap_kinds": sorted({catalog["claims"][cid]["gap_kind"] for cid in claim_ids if catalog["claims"][cid]["gap_kind"]}),
            "adequately_supported": adequate, "warnings": warnings,
            "verification_status": "uncertain", "human_review_status": "pending"}


def synthesize(analyses, store, *, model=None, topic="Artificial Intelligence in Venture Capital Investment Decision-Making"):
    catalog = source_catalog(analyses, store)
    corpus_id = "corpus-" + stable_id(topic, catalog["papers"], catalog["claims"], catalog["evidence"])
    version = SYNTHESIS_VERSION + ":" + (model.model if model else "exact-local")
    key = stable_id(topic, catalog)
    if cached := store.get("synthesis", corpus_id, version, key):
        return {**cached, "cache_hit": True}
    candidates = []
    if model and len(catalog["papers"]) >= 2 and catalog["evidence"]:
        if len(json.dumps(catalog, ensure_ascii=False)) > 220000 or len(catalog["papers"]) > 50:
            raise ProcessingError("Synthesis corpus exceeds its bounded input size; choose up to 50 papers without truncating evidence.")
        response = model.generate(SYNTHESIS_VERSION,
            "Compare these structured analyses from distinct papers in relation to the supplied research topic. Propose up to 15 important candidate questions, typically 5-15 only if evidence warrants. "
            "For AI in VC decision-making, prioritize investors USING AI for evaluation, accuracy, confidence, behavior and uncertainty; financing AI companies is background context. "
            "Identify recurring limitations, methodological restrictions, supported connections and potential contradictions. Preserve minority/counter claims. "
            "Use only supplied claim/evidence IDs. Every candidate must link at least two distinct papers. Do not merge questions based only on vocabulary. "
            "For contradictions, compare population, task, metric, sample and method; different_context or unknown means no established contradiction. "
            "Distinguish source author statements from your inferred cross-paper relationship. Rationale must explain the connection. "
            "Method suggestions and data availability are provisional, not confirmed. Do not manufacture candidates or quote text anew.", {**catalog, "research_topic": topic}, SCHEMA)
        keys(response, ("candidates",))
        for value in items(response["candidates"], 15):
            candidate = materialize(value, catalog, semantic=True)
            if not any(compact(c["question"]).casefold() == compact(candidate["question"]).casefold() for c in candidates):
                candidates.append(candidate)
    else:
        groups = defaultdict(list)
        for claim in catalog["claims"].values():
            if claim["type"] == "gap":
                groups[compact(claim["text"]).casefold()].append(claim)
        for group in sorted(groups.values(), key=lambda g: -len({c["paper_id"] for c in g}))[:15]:
            eids = list(dict.fromkeys(e for c in group for e in c["evidence_ids"]))
            value = {"question": group[0]["text"], "relationship": "recurring", "claim_ids": [c["claim_id"] for c in group],
                     "counter_claim_ids": [], "evidence_ids": eids, "comparability": "unknown",
                     "rationale": "Exactly matching question text retained with original source attribution; no semantic equivalence inferred.",
                     "uncertainty": "Local grouping cannot discover new semantic relationships or establish contradictions.",
                     "methodology_suggestions": "Researcher to specify methods and data availability.",
                     "importance_basis": "exploratory", "importance_reason": "Importance has not been assessed semantically.",
                     "feasibility_basis": "unknown", "feasibility_reason": "Data and resources have not been checked."}
            candidates.append(materialize(value, catalog, semantic=False))
    result = {"corpus_id": corpus_id, "research_topic": topic, "created_at": now(), "methodology_version": SYNTHESIS_VERSION,
              "model": model.model if model else None, "prompt_version": SYNTHESIS_VERSION,
              "catalog": catalog, "candidates": candidates, "cache_hit": False,
              "warnings": catalog["warnings"] + ["Candidates concern reviewed papers; literature-wide absence has not been established."]}
    return store.put("synthesis", corpus_id, version, key, result)
