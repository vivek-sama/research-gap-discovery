"""Phase 1 orchestration, with a fixed snapshot for one-hop expansion."""

from dataclasses import dataclass
from datetime import datetime, timezone

from .models import DiscoveryError, deduplicate
from .queries import PROMPT_VERSION
from .ranking import CLASSIFICATION_VERSION, rank
from .relevance import VERSION as RELEVANCE_VERSION, is_unassessed, partition, retrieval_order

RETRIEVAL_LIMIT = 120


def passes_relevance(paper, min_relevance):
    """An unassessed paper makes no relevance claim, so no threshold can remove it."""
    return is_unassessed(paper) or paper.relevance_score >= min_relevance


def expansion_eligible(paper, min_relevance):
    """Expansion seeds need some topical signal, but a not-assessed score is not a verdict."""
    return paper.relevance_score > 0 if is_unassessed(paper) else paper.relevance_score >= min_relevance


@dataclass(frozen=True)
class Options:
    start_year: int = 2020
    end_year: int = datetime.now(timezone.utc).year
    max_papers: int = 20
    expansion_seeds: int = 3
    min_relevance: float = 0.6
    retrieval_only: bool = False
    legacy_policy: str | None = None

    def __post_init__(self):
        if not 2020 <= self.start_year <= self.end_year <= datetime.now(timezone.utc).year:
            raise ValueError("Year range must start in 2020 or later and end no later than the current year.")
        if not 1 <= self.max_papers <= 50 or not 0 <= self.expansion_seeds <= 5:
            raise ValueError("Use 1-50 papers and 0-5 expansion seeds.")
        if not 0 < self.min_relevance <= 1:
            raise ValueError("Minimum relevance must be greater than zero and at most one.")


def discover(topic, keywords, generator, sources, store, options=Options(), *, assessor=None, constraints=()):
    """Retrieve, deduplicate and rank papers. Researcher selection stays separate.

    With an assessor, every retrieved paper receives a semantic relevance judgment.
    With retrieval_only, papers are returned in search order for a later assessment.
    """
    topic = topic.strip()
    if not 3 <= len(topic) <= 1000 or len(keywords) > 20 or any(not k.strip() or len(k) > 200 for k in keywords):
        raise ValueError("Provide a 3-1000 character topic and at most 20 nonempty keywords of up to 200 characters.")
    if not sources:
        raise ValueError("At least one metadata source is required.")
    queries = generator.generate(topic, keywords)
    candidates, errors = [], []
    attempted, successful = 0, 0

    def collect(source, operation, context):
        nonlocal attempted, successful
        attempted += 1
        try:
            papers = operation()
            candidates.extend(papers)
            successful += 1
        except DiscoveryError as exc:
            errors.append({"source": source.name, **context, "message": str(exc)})

    for query in queries:
        for source in sources:
            collect(source, lambda s=source, q=query: s.search(q), {"kind": "search", "query": query})
            if source.name == "openalex":
                collect(source, lambda s=source, q=query: s.search_ssrn(q),
                        {"kind": "ssrn_search", "query": query})

    def select():
        eligible = [p for p in candidates if type(p.year) is int and options.start_year <= p.year <= options.end_year]
        return rank(deduplicate(eligible), topic, keywords, legacy_policy=options.legacy_policy)

    initial = select()
    # Snapshot only original, relevant search hits. Expansion hits never become seeds.
    seeds = [p for p in initial if expansion_eligible(p, options.min_relevance)][:options.expansion_seeds]
    for seed in seeds:
        for source in sources:
            for direction in ("references", "citations"):
                collect(source, lambda s=source, p=seed, d=direction: s.related(p, d),
                        {"kind": direction, "seed_ids": dict(seed.source_ids), "round": 1})
    ranked = select()
    review, assessment_report = [], None
    if assessor is not None:
        ordered = retrieval_order(ranked)
        assessment_report = assessor.assess(ordered[:RETRIEVAL_LIMIT], topic, keywords, constraints)
        ranked = ordered[:RETRIEVAL_LIMIT]
        selected, review, excluded = partition(ranked, options.min_relevance, options.max_papers)
        ranked = [*selected, *review, *excluded]
        relevance_status = "model_assessed" if assessment_report["status"] == "complete" else "model_assessment_incomplete"
    elif options.retrieval_only:
        ranked = retrieval_order(ranked)[:RETRIEVAL_LIMIT]
        selected = list(ranked)
        relevance_status = "retrieval_only_not_assessed"
    else:
        selected = [p for p in ranked if passes_relevance(p, options.min_relevance)][:options.max_papers]
        relevance_status = "retrieval_only_not_assessed" if any(is_unassessed(p) for p in ranked) else None
    selected_ids = {id(p) for p in selected}
    review_ids = {id(p) for p in review}
    search_log = [event for s in sources for event in s.log]

    raw_provider = getattr(generator, "provider", None)
    provider = raw_provider if isinstance(raw_provider, str) else "gemini"
    raw_model = getattr(generator, "model", None)
    model = raw_model if isinstance(raw_model, str) else "mock" if provider == "gemini" else None
    raw_pv = getattr(generator, "prompt_version", None)
    prompt_version = raw_pv if isinstance(raw_pv, str) else PROMPT_VERSION if provider == "gemini" else None

    raw_hits = sum(event.get("received", 0) for event in search_log)
    invalid_records = sum(event.get("invalid_records", 0) for event in search_log)
    in_range_candidates = sum(type(p.year) is int and options.start_year <= p.year <= options.end_year for p in candidates)
    excluded_by_year = sum(type(p.year) is not int or not options.start_year <= p.year <= options.end_year for p in candidates)
    duplicates = in_range_candidates - len(ranked)

    result = {
        "topic": topic, "keywords": list(keywords), "queries": queries,
        "query_generation": {"provider": provider, "model": model, "prompt_version": prompt_version},
        "year_range": [options.start_year, options.end_year],
        "status": "failed" if not successful else "partial" if errors else "complete_within_bounds",
        "errors": errors, "search_log": search_log,
        "counts": {
            "total_discovered": raw_hits,
            "raw_hits": raw_hits,
            "parsed_hits": len(candidates),
            "invalid_records": invalid_records,
            "excluded_by_year": excluded_by_year,
            "excluded_year_or_missing_year": excluded_by_year,
            "duplicates": duplicates,
            "unique_in_year_range": len(ranked),
            "relevant_selected": len(selected),
            "selected": len(selected),
            "source_operations": attempted,
            "successful_operations": successful,
            "failed_operations": len(errors),
        },
        "bounds": {"expansion_rounds": 1 if options.expansion_seeds else 0, "expanded_seeds": len(seeds),
                   "max_papers": options.max_papers, "min_relevance": options.min_relevance},
        "papers": [p.to_dict() for p in selected],
        "classification_version": CLASSIFICATION_VERSION,
        "background_papers": [p.to_dict() for p in ranked if p.relevance_category == "related" and id(p) not in selected_ids],
        "excluded_candidates": [{"title": p.title, "doi": p.doi, "source_ids": p.source_ids,
                                 "score": p.relevance_score,
                                 "relevance_category": p.relevance_category, "relevance_reasons": p.relevance_reasons,
                                 "reason": "below_relevance_threshold" if p.relevance_score < options.min_relevance else "result_limit"}
                                for p in ranked if id(p) not in selected_ids and id(p) not in review_ids],
        "limitations": ["Bounded first-page searches and one-hop expansion are not exhaustive.",
                        "Lexical relevance requires human validation; scores are not probabilities.",
                        "PDF links and publication status are provider-reported; no full text was retrieved."]}
    if relevance_status:
        # Added only for general-topic and assessed runs; legacy records keep their shape.
        result.update(relevance_status=relevance_status, classification_version=RELEVANCE_VERSION,
                      needs_relevance_review=[p.to_dict() for p in review])
        result["limitations"][1] = ("Relevance judgments are provisional and require researcher review; scores are not probabilities."
                                    if relevance_status == "model_assessed" else
                                    "Some papers received no semantic judgment and remain in researcher review; keyword overlap was not substituted."
                                    if relevance_status == "model_assessment_incomplete" else
                                    "Relevance has not been assessed; papers are in retrieval order and keyword overlap is not a relevance judgment.")
        if assessment_report is not None:
            result["relevance_assessment"] = assessment_report
    return store.save(result)
