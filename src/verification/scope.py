"""Question-to-study scope rules shared by every verification route.

A model's relationship label is only a proposal. These rules decide, from the
model's own declared outcome and scope judgments, whether a direct answer may
stand. The challenge stage and the older verify() workflow both call scope_gate,
so the two routes cannot drift apart.
"""
from processing.records import ProcessingError
from research.contracts import STRING, array, obj

DIMENSIONS = ("population", "geography", "sector", "setting", "outcome", "intervention_or_method", "comparison", "time_horizon", "unit_of_analysis", "other_constraint")
ALIGNMENTS = ("same", "study_narrower", "study_broader", "different", "unclear")
POPULATION_DIMENSIONS = {"population", "setting"}
JUDGMENTS = ("yes", "no", "unclear")
_ENUM = {"type": "STRING", "enum": list(JUDGMENTS)}
SCOPE_PROPERTIES = {"same_outcome": _ENUM, "same_population_or_setting": _ENUM,
                    "scope_checks": array(obj({"dimension": {"type": "STRING", "enum": list(DIMENSIONS)}, "question_constraint": STRING,
                                               "study_scope": STRING, "alignment": {"type": "STRING", "enum": list(ALIGNMENTS)}}))}
SCOPE_FIELDS = tuple(SCOPE_PROPERTIES)
NOT_REVIEWED = "direct_answer_without_scope_review"


def validated_scope_checks(raw):
    checks = raw["scope_checks"]
    if not isinstance(checks, list) or len(checks) > len(DIMENSIONS) * 2:
        raise ProcessingError("Study assessment has invalid scope checks.")
    for check in checks:
        if (not isinstance(check, dict) or set(check) != {"dimension", "question_constraint", "study_scope", "alignment"} or check["dimension"] not in DIMENSIONS or check["alignment"] not in ALIGNMENTS
                or not isinstance(check["question_constraint"], str) or not isinstance(check["study_scope"], str) or len(check["question_constraint"]) > 500 or len(check["study_scope"]) > 500):
            raise ProcessingError("Study assessment has invalid scope checks.")
    return checks


def review_scope(raw, checks):
    """Decide whether a direct answer covers the question's stated scope.

    Returns (effective_relationship, scope_confirmation_required, flags). A dimension
    is material only when the question itself constrains it. A model's reasoning
    cannot relax these rules; only a recorded researcher reading can.
    """
    material = [c for c in checks if c["question_constraint"].strip()]
    population = [c for c in material if c["dimension"] in POPULATION_DIMENSIONS]
    flags = []
    if any(c["alignment"] == "study_narrower" and not c["question_constraint"].strip() for c in checks):
        flags.append("narrower_study_answers_an_unrestricted_question")
    outcome_differs = any(c["dimension"] == "outcome" and c["alignment"] == "different" for c in checks)
    if (outcome_differs or (raw["same_population_or_setting"] == "yes" and any(c["alignment"] == "different" for c in population))
            or (raw["same_population_or_setting"] == "no" and population and all(c["alignment"] == "same" for c in population))):
        return "direct_answer", True, [*flags, "contradictory_scope_judgment"]
    mismatched = sorted({c["dimension"] for c in material if c["alignment"] in {"different", "study_narrower", "study_broader"}})
    if raw["same_population_or_setting"] == "no" or mismatched:
        return "partial_answer", False, [*flags, "direct_answer_downgraded_scope_mismatch:" + (",".join(mismatched) or "population_or_setting")]
    if not checks or raw["same_population_or_setting"] == "unclear" or any(c["alignment"] == "unclear" for c in material):
        return "direct_answer", True, [*flags, "direct_answer_needs_scope_confirmation"]
    return "direct_answer", False, flags


def scope_gate(raw):
    """Return (effective_relationship, scope_confirmation_required, flags, checks).

    Needs the model's relationship plus its declared same_outcome,
    same_population_or_setting and scope_checks. Invalid values are refused.
    """
    if raw.get("same_outcome") not in JUDGMENTS or raw.get("same_population_or_setting") not in JUDGMENTS:
        raise ProcessingError("Study assessment has missing or invalid scope judgments.")
    checks = validated_scope_checks(raw)
    effective, needs_scope, flags = raw["relationship"], False, []
    if effective == "direct_answer" and raw["same_outcome"] != "yes":
        effective = "partial_answer" if raw["same_outcome"] == "unclear" else "related"
        flags.append("direct_answer_downgraded_outcome_not_established")
    elif effective == "direct_answer":
        effective, needs_scope, scope_flags = review_scope(raw, checks)
        flags.extend(scope_flags)
    return effective, needs_scope, flags, checks


def unreviewed_gate(relationship):
    """For a saved judgment made before scope was assessed: a direct answer cannot stand unconfirmed."""
    if relationship == "direct_answer":
        return "direct_answer", True, [NOT_REVIEWED], []
    return relationship, False, [], []
