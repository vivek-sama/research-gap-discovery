"""Find and assess potentially answering studies with explicit coverage limits."""

from datetime import datetime, timezone
import re

from analysis.evidence import FIELD_CLAIM, compact
from analysis.synthesis import source_catalog
from analysis.status import latest_analysis, usable_analysis
from discovery.models import DiscoveryError, deduplicate
from processing.records import ProcessingError, now, paper_id, stable_id
from research.contracts import STRING, STRINGS, array, items, keys, obj, text
from verification.scope import SCOPE_PROPERTIES, scope_gate


# v2: each judgment also declares outcome and scope, held to the verification.scope rules.
VERIFICATION_VERSION = "counterevidence-v2"
LEGACY_VERSIONS = ("counterevidence-v1", VERIFICATION_VERSION)
RELATIONS = ["direct_answer", "partial_answer", "conflicting", "related", "irrelevant"]
ASSESSMENT = obj({"paper_id": STRING, "relationship": {"type": "STRING", "enum": RELATIONS}, "rationale": STRING,
                  "evidence": array(obj({"quote": STRING, "page_number": {"type": "INTEGER"}}))})
STUDY_ASSESSMENT = obj({**ASSESSMENT["properties"], **SCOPE_PROPERTIES})
ASSESSMENTS = obj({"assessments": array(STUDY_ASSESSMENT)})


def source_binding(source):
    """The exact source a judgment was made against. A saved judgment is reusable only while this still holds."""
    identity = source.get("document_identity") or {}
    return {"content_hash": identity.get("content_hash"), "identity_state": identity.get("state", "not_recorded"),
            "identity_verified": bool(source.get("identity_verified")), "scope": source["scope"], "extraction_version": source.get("extraction_version")}


def answering_source(paper, store, *, confirmed=None):
    """Load a study's evidence. Analyzed text counts as full text only with a confirmed identity."""
    from verification.identity import document_identity
    ident = paper_id(paper)
    analysis = latest_analysis(store, ident)
    extraction = store.get("extraction", ident, version=analysis.get("extraction_version"), content_hash=analysis["content_hash"]) if analysis else None
    source = {"paper_id": ident, "paper": paper.to_dict(), "scope": "abstract_only" if paper.abstract else "metadata_only",
              "abstract": paper.abstract, "claims": [], "evidence": [], "pages": [], "identity_verified": False}
    if analysis and extraction and usable_analysis(analysis):
        catalog = source_catalog([analysis], store)
        identity = document_identity(store, paper, analysis["content_hash"], confirmed=confirmed)
        # Other analysis scopes are already not full text and keep their own conservative label.
        scope = "unconfirmed_pdf_text" if not identity["verified"] and analysis["analysis_scope"] in {"full_pdf_text", "partial_pdf_text"} else analysis["analysis_scope"]
        source.update(scope=scope, analysis_status=analysis["status"], claims=list(catalog["claims"].values()),
                      evidence=list(catalog["evidence"].values()), pages=extraction.get("pages", []), document_identity=identity,
                      identity_verified=identity["verified"], text_extraction=extraction.get("status", "unknown"),
                      extraction_version=extraction.get("extraction_version", analysis.get("extraction_version")))
    return source


def assess(value, source):
    keys(value, ASSESSMENT["required"])
    text(value["rationale"])
    if value["relationship"] not in RELATIONS:
        raise ProcessingError("Unknown verification relationship.")
    passages = []
    page_text = {p["page_number"]: p["text"] for p in source["pages"]}
    for passage in items(value["evidence"], 3):
        keys(passage, ("quote", "page_number"))
        quote, page = text(passage["quote"], 300), passage["page_number"]
        if type(page) is not int or page < 0:
            raise ProcessingError("Verification evidence has an invalid page number.")
        is_abstract = page == 0
        original = source.get("abstract") or "" if is_abstract else page_text.get(page, "")
        located = bool(original and compact(quote) in compact(original))
        passages.append({"quote": quote, "page_number": None if is_abstract else page,
                         "scope": "abstract" if is_abstract else "pdf_page", "paper_id": source["paper_id"],
                         "validation_status": "verified_quote" if located else "unverified"})
    reliable = bool(passages) and all(p["validation_status"] == "verified_quote" for p in passages)
    full = source["scope"] == "full_pdf_text" and all(p["scope"] == "pdf_page" for p in passages)
    if FIELD_CLAIM.search(value["rationale"]):
        reliable = False
    return {**value, "evidence": passages, "scope": source["scope"], "evidence_located": reliable,
            "provisional": not (full and reliable), "semantic_review_required": True}


def assess_with_scope(value, source):
    """The older workflow's judgment, held to the same outcome and scope rules as the challenge stage."""
    keys(value, STUDY_ASSESSMENT["required"])
    item = assess({k: value[k] for k in ASSESSMENT["required"]}, source)
    effective, needs_scope, flags, checks = scope_gate(value)
    return {**item, "model_relationship": value["relationship"], "relationship": effective, "same_outcome": value["same_outcome"],
            "same_population_or_setting": value["same_population_or_setting"], "scope_checks": checks,
            "scope_confirmation_required": needs_scope, "flags": flags, "source_binding": source_binding(source)}


def classify_verification(candidate, assessments, coverage):
    usable = [a for a in assessments if a["evidence_located"] and not a["provisional"]]
    relations = {a["relationship"] for a in usable}
    if "conflicting" in relations:
        return "uncertain", "Reviewed full-text evidence conflicts; assess comparability and contrary findings manually."
    direct = [a for a in usable if a["relationship"] == "direct_answer"]
    # Only an explicit scope review can make a direct answer full; an absent one never does.
    if any(a.get("scope_confirmation_required", True) is False for a in direct):
        return "already_addressed", "Located full-text passages appear to substantially answer the question within its stated scope; semantic confirmation remains required."
    if direct:
        return "likely_addressed_scope_confirmation_required", "A located full-text passage appears to answer the question, but it is not established that the study covers the question's stated scope. A researcher must check the scope."
    if "partial_answer" in relations:
        return "partially_addressed", "Located full-text evidence addresses an aspect, while important parts remain unresolved."
    if (candidate["adequately_supported"] and len(usable) >= 2 and coverage["completed"] >= 4
            and not coverage["failed"] and len(coverage["queries_executed"]) >= 2):
        return "supported_within_searched_literature", "Supporting unresolved-question evidence and the bounded reviewed countersearch support further investigation within this searched set only."
    return "uncertain", "Insufficient reviewed full-text evidence or incomplete search coverage. Metadata/abstract assessments remain provisional; unsuccessful searches do not establish novelty."


def verify(candidate, store, sources=(), *, model=None, queries=None, approved=False, max_queries=2, max_studies=8, refresh=False, cache_store=None, date_constraint=None, confirmed_identities=None):
    if not 1 <= max_queries <= 4 or not 1 <= max_studies <= 12:
        raise ProcessingError("Verification permits 1-4 queries and 1-12 assessed studies per candidate.")
    ident = candidate["candidate_id"]
    model_name = model.model if model else "no-model"
    from verification.challenge import normalize_dates, within
    constraint = normalize_dates(date_constraint)
    # No hidden year floor: an older study can still answer a proposed question.
    cache_key = stable_id(candidate, queries, max_queries, max_studies, [s.name for s in sources], model_name, "no-year-floor", constraint, sorted((confirmed_identities or {}).items()))
    cached = (cache_store or store).get("verification", ident, VERIFICATION_VERSION, cache_key)
    if cached and not refresh and (datetime.now(timezone.utc) - datetime.fromisoformat(cached["created_at"])).total_seconds() < 7 * 86400:
        # A saved verdict is reused only after the current source and scope requirements are re-applied.
        from verification.reuse import current_result
        return current_result({**cached, "cache_hit": True}, store, candidate=candidate, confirmed=confirmed_identities)
    coverage = {"planned_queries": [], "queries_executed": [], "operations": [], "completed": 0, "failed": 0,
                "first_page_only": True, "year_range": [constraint and constraint["from"], constraint and constraint["to"]], "date_constraint": constraint,
                "databases": [s.name for s in sources], "started_at": now()}
    result = {"candidate_id": ident, "question": candidate["question"], "created_at": now(),
              "methodology_version": VERIFICATION_VERSION, "prompt_version": VERIFICATION_VERSION,
              "model": model.model if model else None, "coverage": coverage, "papers": [], "assessments": [],
              "status": "uncertain", "reason": "No approved verification searches were run.", "cache_hit": False,
              "warnings": ["Bounded searches are not exhaustive; no result or provider failure proves global absence."], "errors": []}
    if not approved:
        return result  # Do not cache a not-run result over a completed search.
    try:
        if queries is None:
            if model is None:
                raise ProcessingError("Provide manual verification queries or authorize Gemini counterevidence query planning.")
            plan = model.generate(VERIFICATION_VERSION + ":queries",
                "Generate 2-4 plain academic search phrases to find studies that ALREADY ANSWER or contradict the proposed question. "
                "Search interventions/outcomes, alternative terminology, experiments, causal evidence and negative findings; avoid searches merely affirming a gap. "
                "Do not use Boolean/site/year operators. At most 240 characters per query.",
                {"candidate_question": candidate["question"], "source_context": candidate["rationale"]}, obj({"queries": STRINGS}))
            keys(plan, ("queries",))
            queries = items(plan["queries"], 4)
        clean = list(dict.fromkeys(text(q, 240).strip() for q in queries))
        if not 1 <= len(clean) <= 4:
            raise ProcessingError("Verification requires one to four unique search queries.")
        coverage["planned_queries"] = clean
        coverage["queries_executed"] = clean[:max_queries]
        papers = []
        for query in clean[:max_queries]:
            for source in sources:
                operations = [("search", lambda s=source, q=query: s.search(q))]
                if source.name == "openalex":
                    operations.append(("ssrn_search", lambda s=source, q=query: s.search_ssrn(q)))
                for kind, operation in operations:
                    event = {"query": query, "provider": source.name, "kind": kind, "timestamp": now()}
                    try:
                        found = operation()
                        papers.extend(found)
                        event.update(status="completed", results=len(found))
                        coverage["completed"] += 1
                    except DiscoveryError as exc:
                        event.update(status="failed", error=str(exc))
                        coverage["failed"] += 1
                    coverage["operations"].append(event)
        unique = deduplicate([p for p in papers if within(p.year, constraint)])
        result["papers"] = [{"paper_id": paper_id(p), **p.to_dict()} for p in unique]
        coverage.update(raw_records=len(papers), unique_papers=len(unique),
                        source_logs=[event for source in sources for event in source.log],
                        completed_at=now(), assessed_limit=max_studies)
        terms = set(re.findall(r"\w+", candidate["question"].casefold()))
        ordered = sorted(unique, key=lambda p: -len(terms & set(re.findall(r"\w+", (p.title + " " + (p.abstract or "")).casefold()))))
        selected = [answering_source(p, store, confirmed=confirmed_identities) for p in ordered[:max_studies]]
        if model and selected:
            # Send structured analyses and exact known snippets, not full PDFs again.
            payload = [{k: v for k, v in source.items() if k != "pages"} for source in selected]
            response = model.generate(VERIFICATION_VERSION + ":assessment",
                "Assess whether each supplied study directly answers, partially answers, conflicts with, is related to, or is irrelevant to the question. "
                "Use only supplied paper IDs. Include 1-3 exact brief quotes (<=300 characters) with original physical PDF page numbers. "
                "For abstract evidence use page_number=0 and stay provisional; metadata with no abstract cannot substantiate an answer. "
                "Do not treat related terminology as an answer. Consider task, population, outcomes and methodology. Preserve counterevidence. "
                "same_outcome: yes, no or unclear; does the study measure the outcome the question asks about? A proxy outcome is not the same outcome. "
                "same_population_or_setting: yes, no or unclear, for the population or setting the question states; yes when the question states no restriction. "
                "scope_checks: one entry for each dimension the question explicitly constrains and always one for outcome, each with dimension, "
                "question_constraint (the question's own words, or empty if it leaves the dimension open), study_scope and alignment "
                "(same, study_narrower, study_broader, different or unclear). Different wording for the same thing is same.",
                {"question": candidate["question"], "studies": payload}, ASSESSMENTS)
            keys(response, ("assessments",))
            by_id = {s["paper_id"]: s for s in selected}
            seen = set()
            for value in items(response["assessments"], max_studies):
                if value.get("paper_id") not in by_id or value["paper_id"] in seen:
                    raise ProcessingError("Verification assessment cites an unknown or duplicate paper.")
                seen.add(value["paper_id"])
                result["assessments"].append(assess_with_scope(value, by_id[value["paper_id"]]))
            coverage["assessed_studies"] = len(seen)
            coverage["unassessed_paper_ids"] = [s["paper_id"] for s in selected if s["paper_id"] not in seen]
        result["status"], result["reason"] = classify_verification(candidate, result["assessments"], coverage)
    except (ProcessingError, DiscoveryError, TypeError, ValueError, KeyError) as exc:
        result["errors"].append(str(exc) if isinstance(exc, (ProcessingError, DiscoveryError)) else "Invalid verification structure.")
        result["status"], result["reason"] = "uncertain", "Verification was incomplete; retained search results are available for review."
    store.event("verification", ident, result)
    if not result["errors"] and coverage["completed"]:
        return store.put("verification", ident, VERIFICATION_VERSION, cache_key, result)
    return result
