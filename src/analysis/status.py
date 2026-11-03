"""Keep automated completion and explicit researcher review distinguishable."""

REVIEWED_STATUS = "researcher_reviewed_from_segment_results"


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
    return (record.get("status") == REVIEWED_STATUS and review.get("approved") is True
            and bool(review.get("reviewer")) and bool(review.get("approved_at"))
            and bool(review.get("revision_id")) and bool(record.get("source_review_id"))
            and all(isinstance(c, dict) and c.get("researcher_approved") is True and c.get("review_revision_id") == review["revision_id"] for c in claims))


def latest_analysis(store, ident):
    automatic = store.get("analysis", ident)
    reviewed = store.get("analysis_reviewed", ident)
    valid = [a for a in (automatic, reviewed) if usable_analysis(a)]
    return max(valid, key=lambda a: a.get("analysis_timestamp", "")) if valid else None
