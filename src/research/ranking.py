"""Separate ordinal criteria and append-only researcher decisions; no auto approval."""

from processing.records import ProcessingError, now, stable_id


RUBRIC_VERSION = "opportunity-rubric-v1"


def review_candidate(store, candidate, decision, comment):
    if decision not in {"approved", "rejected", "pending"} or not isinstance(comment, str) or len(comment) > 3000:
        raise ProcessingError("Choose approved/rejected/pending and a comment of up to 3,000 characters.")
    if decision == "rejected" and not comment.strip():
        raise ProcessingError("Rejections require a reason; rejected candidates remain stored.")
    record = {"candidate_id": candidate["candidate_id"], "question": candidate["question"], "decision": decision,
              "comment": comment, "created_at": now(), "candidate_fingerprint": stable_id(candidate)}
    return store.event("human_review", candidate["candidate_id"], record)


NOVELTY = {"already_addressed": 1, "partially_addressed": 2, "supported_within_searched_literature": 3, "uncertain": 1,
           "substantially_addressed": 1, "likely_addressed_scope_confirmation_required": 1, "likely_addressed_fulltext_required": 1, "conflicting_evidence_human_review": 2,
           "potentially_underexplored": 3, "insufficient_evidence": 1}
ADDRESSED = {"already_addressed", "substantially_addressed", "likely_addressed_scope_confirmation_required", "likely_addressed_fulltext_required"}


def score(candidate, verification, store, support=None):
    history = store.events("human_review", candidate["candidate_id"])
    review_current = bool(history) and history[-1]["candidate_fingerprint"] == stable_id(candidate)
    decision = history[-1]["decision"] if history and (review_current or history[-1]["decision"] == "rejected") else "pending"
    status = verification.get("status", "uncertain")
    coverage = verification.get("coverage", {})
    evidence = candidate["supporting_evidence"]
    sources = {e["paper_id"] for e in evidence if e["validation_status"] == "verified_quote"}
    importance = {"central_investment_decision": 5, "adjacent": 3, "exploratory": 2}[candidate["importance_basis"]]
    strength = 1 if not sources else 2 if len(sources) < 2 else 3 if len(sources) < 3 else 4
    if not candidate["adequately_supported"]:
        strength = min(strength, 2)
    if len(sources) >= 3 and decision == "approved" and status in {"supported_within_searched_literature", "potentially_underexplored"}:
        strength = 5
    novelty = NOVELTY[status]
    if status in {"supported_within_searched_literature", "potentially_underexplored"} and decision == "approved" and len(coverage.get("databases", [])) >= 2 and not coverage.get("failed"):
        novelty = 4
    feasibility = {"public_data": 3, "student_experiment": 4, "restricted_data": 1, "unknown": 2}[candidate["feasibility_basis"]]
    return {"candidate_id": candidate["candidate_id"], "rubric_version": RUBRIC_VERSION,
            "scores": {
                "academic_importance": {"value": importance, "reason": candidate["importance_reason"]},
                "evidence_strength": {"value": strength, "reason": f"Located quotations from {len(sources)} distinct papers; semantic interpretation still requires review."},
                "apparent_novelty": {"value": novelty, "reason": f"Provisional, within searched literature only. Status: {status}. Incomplete coverage/metadata cannot establish novelty."},
                "research_feasibility": {"value": feasibility, "reason": candidate["feasibility_reason"] + " Availability, recruitment and resource assumptions require confirmation."}},
            "uncertainty": candidate["uncertainty"], "human_review_status": decision, "review_history": history,
            "previous_review_requires_refresh": bool(history) and not review_current,
            "priority_eligible": candidate["adequately_supported"] and decision != "rejected" and status not in ADDRESSED and not (support and support.get("blocked") and decision != "approved"),
            "scores_are_probabilities": False, **({"statement_support": support} if support else {})}


def rank_candidates(candidates, verification, store, support=None):
    result = [score(c, verification.get(c["candidate_id"], {}), store, (support or {}).get(c["candidate_id"])) for c in candidates]
    # No weighted aggregate: keep the four dimensions independently visible.
    return sorted(result, key=lambda r: (-int(r["priority_eligible"]), -r["scores"]["academic_importance"]["value"],
                                       -r["scores"]["evidence_strength"]["value"], -r["scores"]["apparent_novelty"]["value"],
                                       -r["scores"]["research_feasibility"]["value"], r["candidate_id"]))
