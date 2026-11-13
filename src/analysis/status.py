"""Keep automated completion and explicit researcher review distinguishable."""

REVIEWED_STATUS = "researcher_reviewed_from_segment_results"
EXTERNAL_REVIEWED_STATUS = "researcher_reviewed_from_external_draft"
REVIEWED_STATUSES = {REVIEWED_STATUS, EXTERNAL_REVIEWED_STATUS}


def usable_analysis(record):
    if not isinstance(record, dict):
        return False
    if record.get("status") == "analyzed":
        return True
    review = record.get("researcher_review", {})
    if not isinstance(review, dict) or any(not isinstance(record.get(role, []), list) for role in ("main_findings", "limitations", "future_research", "gaps")):
        return False
    claims = [record.get("research_objective", {})]
    claims += [claim for role in ("main_findings", "limitations", "future_research", "gaps") for claim in record.get(role, [])]
    provenance = record.get("provenance")
    external_valid = record.get("status") != EXTERNAL_REVIEWED_STATUS or (
        isinstance(provenance, dict) and provenance.get("kind") == "external_chatgpt_draft"
        and record.get("original_ai_analysis_status") == "external_draft_not_pipeline_analysis")
    return (external_valid and record.get("status") in REVIEWED_STATUSES and review.get("approved") is True
            and bool(review.get("reviewer")) and bool(review.get("approved_at"))
            and bool(review.get("revision_id")) and bool(record.get("source_review_id"))
            and all(isinstance(c, dict) and c.get("researcher_approved") is True and c.get("review_revision_id") == review["revision_id"] for c in claims))


def latest_analysis(store, ident):
    automatic = store.get("analysis", ident)
    reviewed = store.get("analysis_reviewed", ident)
    valid = [a for a in (automatic, reviewed) if usable_analysis(a)]
    return max(valid, key=lambda a: a.get("analysis_timestamp", "")) if valid else None
