"""Re-apply current trust requirements every time a saved verification is used.

A saved result records a model's judgment and the source it judged. Neither stays
valid by itself: a PDF can be replaced, an identity record withdrawn, the question
reworded, or the acceptance rules tightened. So a saved result is never used as
stored. Each assessment is rebuilt from the model's original fields against the
source as it exists now, through the same functions that first produced it, and
the status is recomputed.

A judgment counts at full strength only against the exact source it was made on:
same bytes, same identity standing, same text scope and extraction. If that
cannot be shown, the judgment is treated as evidence about an unauthenticated
document. Nothing is requested from a model, and the stored record is never
modified; what it originally said is kept beside the current result as history.
The output is deterministic, so unchanged inputs give an identical result.
"""
from copy import deepcopy

from processing.records import ProcessingError, paper_from_dict
from verification import challenge as chal
from verification import engine
from verification.scope import SCOPE_FIELDS, scope_gate, unreviewed_gate

REUSE_CONTRACT = "verification-reuse-v1"
BOUND_FIELDS = ("content_hash", "identity_verified", "scope", "extraction_version")
PDF_SCOPES = {"full_pdf_text", "partial_pdf_text"}
_ERRORS = (KeyError, TypeError, ValueError, AttributeError, ProcessingError)


def _raw_evidence(item):
    return [{"quote": p["quote"], "page_number": 0 if p.get("scope") == "abstract" else p["page_number"]} for p in item["evidence"]]


def _binding_issue(item, source):
    recorded = item.get("source_binding")
    current = engine.source_binding(source)
    if not isinstance(recorded, dict):
        # Abstract and metadata evidence is re-located against the saved record itself; a document needs a binding.
        return "no_recorded_source_binding" if current["content_hash"] or source.get("pages") or current["scope"] in PDF_SCOPES else None
    changed = [k for k in BOUND_FIELDS if recorded.get(k) != current[k]]
    return "source_changed_since_assessment:" + ",".join(changed) if changed else None


def _unbound(source):
    """The current source, minus any authority the saved judgment cannot be shown to have been made on."""
    identity = source.get("document_identity") or {}
    return {**source, "identity_verified": False, "scope": "unconfirmed_pdf_text" if source["scope"] in PDF_SCOPES else source["scope"],
            "document_identity": {**identity, "state": "saved_judgment_not_bound_to_current_document", "verified": False,
                                  "current_document_state": identity.get("state", "not_recorded")}}


def _legacy(item, source):
    value = {"paper_id": item["paper_id"], "relationship": item.get("model_relationship", item["relationship"]),
             "rationale": item["rationale"], "evidence": _raw_evidence(item)}
    row = engine.assess(value, source)
    reviewed = all(k in item for k in SCOPE_FIELDS)
    effective, needs_scope, flags, checks = scope_gate({**value, **{k: item[k] for k in SCOPE_FIELDS}}) if reviewed else unreviewed_gate(value["relationship"])
    row.update(model_relationship=value["relationship"], relationship=effective, scope_checks=checks, scope_confirmation_required=needs_scope, flags=flags)
    if reviewed:
        row.update(same_outcome=item["same_outcome"], same_population_or_setting=item["same_population_or_setting"])
    return row


def _challenge(item, source):
    raw = {"ref": "S1", "relationship": item["model_relationship"], "same_outcome": item["same_outcome"],
           "same_population_or_setting": item["same_population_or_setting"], "rationale": item["rationale"],
           "scope_checks": item["scope_checks"], "evidence": _raw_evidence(item)}
    return chal.assess_study(raw, source)


def _stale(value, history, contract, issue):
    """A result that cannot be checked at all keeps its history and asserts nothing."""
    history = {**history, "assessments": history.get("assessments", value.get("assessments"))}
    coverage = value.get("coverage") if isinstance(value.get("coverage"), dict) else {}
    value.update(coverage={"completed": 0, "failed": 0, "operations": [], "queries_executed": [], **coverage},
                 papers=value.get("papers") if isinstance(value.get("papers"), list) else [], assessments=[],
                 errors=value.get("errors") if isinstance(value.get("errors"), list) else [],
                 status="insufficient_evidence" if contract == chal.VERSION else "uncertain",
                 reason=f"A saved verification could not be revalidated ({issue}). Its earlier status '{history.get('status')}' is kept as history only and is not a current conclusion.")
    if contract == chal.VERSION:
        value["evidence_tier_counts"] = {tier: 0 for tier in chal.TIERS}
    value["warnings"] = _warned(value)
    value["reuse_validation"] = {"contract": REUSE_CONTRACT, "current": False, "issues": [issue], "historical": history, "unrevalidated_assessments": []}
    return value


def _warned(value):
    warnings = value.get("warnings") if isinstance(value.get("warnings"), list) else []
    notice = "A saved verification no longer meets current source-identity or scope requirements; its earlier status is kept as history only."
    return warnings if notice in warnings else [*warnings, notice]


def current_result(result, store, *, candidate=None, confirmed=None, question=None):
    """The standing a saved verification has now. Never calls a model; never alters the stored record."""
    value = deepcopy(result) if isinstance(result, dict) else {}
    previous = value.get("reuse_validation") if isinstance(value.get("reuse_validation"), dict) else {}
    history = previous.get("historical") or {k: value.get(k) for k in ("status", "reason", "created_at", "methodology_version")}
    contract = value.get("methodology_version")
    try:
        if contract != chal.VERSION and contract not in engine.LEGACY_VERSIONS:
            raise ProcessingError("unknown_verification_contract")
        if not isinstance(value["assessments"], list) or not isinstance(value["coverage"], dict) or not isinstance(value["papers"], list):
            raise ProcessingError("incomplete_saved_result")
        expected = question if question is not None else (candidate or {}).get("question")
        if expected is not None and value.get("question") != expected:
            raise ProcessingError("research_question_changed")
    except _ERRORS as exc:
        return _stale(value, history, contract, str(exc) if isinstance(exc, ProcessingError) else "incomplete_saved_result")
    papers = {p["paper_id"]: p for p in value["papers"] if isinstance(p, dict) and "paper_id" in p}
    rebuilt, issues, unrevalidated = [], list(previous.get("issues", [])), list(previous.get("unrevalidated_assessments", []))
    for item in value["assessments"]:
        try:
            paper = paper_from_dict(papers[item["paper_id"]])
            if contract == chal.VERSION:
                source, rebuild = chal.challenge_source(paper, store, confirmed=confirmed), _challenge
            else:
                source, rebuild = engine.answering_source(paper, store, confirmed=confirmed), _legacy
            issue = _binding_issue(item, source)
            row = rebuild(item, _unbound(source) if issue else source)
            # Keep the binding of the source actually judged, so a later check compares against it.
            row["source_binding"] = item.get("source_binding")
            if issue:
                row["flags"] = [*row.get("flags", []), "saved_judgment_" + issue.split(":")[0]]
                issues.append(f"{item['paper_id']}:{issue}")
            rebuilt.append(row)
        except _ERRORS:
            issues.append(f"{item.get('paper_id') if isinstance(item, dict) else 'unknown'}:saved_assessment_could_not_be_revalidated")
            unrevalidated.append(item)
    value["assessments"] = rebuilt
    if contract == chal.VERSION:
        dropped = len(unrevalidated) - len(previous.get("unrevalidated_assessments", []))
        value["coverage"] = {**value["coverage"], "malformed_assessments": value["coverage"].get("malformed_assessments", 0) + dropped}
        status, reason = chal.recompute(value, store)["status"], value["reason"]
    else:
        status, reason = engine.classify_verification(candidate or {"adequately_supported": False}, rebuilt, value["coverage"])
        if value.get("errors"):
            status, reason = "uncertain", value.get("reason")
    if status == history.get("status"):
        reason = value.get("reason") if contract != chal.VERSION and value.get("reason") else reason
    else:
        reason += f" The saved status '{history.get('status')}' is kept as history only: it does not meet current source-identity or scope requirements."
        value["warnings"] = _warned(value)
    value["status"], value["reason"] = status, reason
    issues = sorted(set(issues))
    value["reuse_validation"] = {"contract": REUSE_CONTRACT, "current": not issues and status == history.get("status"), "issues": issues,
                                 "historical": history, "unrevalidated_assessments": unrevalidated}
    return value
