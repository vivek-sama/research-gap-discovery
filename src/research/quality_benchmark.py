"""Reusable offline quality benchmarks. Makes no network, model or database use outside a temp folder.

A scripted responder stands in for a model, so results describe how the software
treats a given response. They are never a measurement of a real model's accuracy.
A live model can be passed to the same functions once a live run is authorized.
"""
import argparse
import json
from pathlib import Path

from discovery.models import Paper
from discovery.ranking import AI, LEGACY_FROZEN_PILOT, STOP, VC, contains, rank
from discovery.relevance import POSITIVE, RelevanceAssessor, partition
from processing.records import ProcessingStore, paper_id
from verification import challenge as chal
from verification import support as sup
from verification.engine import assess as legacy_assess
import re
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BENCHMARKS = ROOT / "benchmarks"
SCRIPTED_MODEL = "scripted-benchmark-responder-not-a-real-model"


def load(name):
    return json.loads((BENCHMARKS / name).read_text(encoding="utf-8"))


def paper_of(row):
    return Paper(row["title"], row.get("year"), abstract=row.get("abstract"))


class ScriptedRelevance:
    """Replays hand-written entries by title. A missing title is an authoring error."""
    model = SCRIPTED_MODEL

    def __init__(self, topic_block):
        self.rows = {row["title"]: row for row in topic_block["papers"]}
        self.requests = 0

    def generate(self, prompt_version, instruction, payload, schema, **kw):
        self.requests += 1
        entries = []
        for item in payload["papers"]:
            row = self.rows[item["title"]]
            cls, score, domain, intent, method, lexical = row["scripted"]
            entries.append({"ref": item["ref"], "classification": cls, "score": score, "domain_match": domain, "intent_match": intent,
                            "method_relevance": method, "lexical_overlap_only": lexical, "explanation": "Scripted benchmark entry: " + row["rationale"]})
        return {"assessments": entries}


def baseline_score(paper, topic, keywords=()):
    """Frozen copy of the a745f88 generic scoring, kept so the comparison stays reproducible."""
    lower = topic.casefold()
    need_ai = contains(lower, "artificial intelligence") or contains(lower, "ai")
    need_vc = contains(lower, "venture capital") or contains(lower, "vc")
    if need_ai and need_vc:
        return rank([paper], topic, keywords, legacy_policy=LEGACY_FROZEN_PILOT)[0].relevance_score
    terms = sorted(set(re.findall(r"\w+", " ".join([topic, *keywords]).casefold())) - STOP)
    title = " ".join(re.findall(r"\w+", paper.title.casefold()))
    text = title + " " + " ".join(re.findall(r"\w+", (paper.abstract or "").casefold()))
    coverage = sum(1 for t in terms if contains(text, t)) / max(1, len(terms))
    title_coverage = sum(1 for t in terms if contains(title, t)) / max(1, len(terms))
    group = AI if need_ai else VC if need_vc else None
    if group is None:
        return round(0.75 * coverage + 0.25 * title_coverage, 4)
    if any(contains(text, p) for p in group):
        return round(min(1.0, 0.70 + (0.10 if any(contains(title, p) for p in group) else 0.0) + 0.15 * coverage + 0.05 * title_coverage), 4)
    return round(0.35 * coverage + 0.15 * title_coverage, 4)


def _ratio(numerator, denominator):
    return None if not denominator else round(numerator / denominator, 4)


def retrieval_metrics(ordered, selected, labels, top_k):
    """Ambiguous items are excluded from these denominators and reported separately."""
    ordered = [i for i in ordered if labels[i] != "ambiguous"]
    selected = [i for i in selected if labels[i] != "ambiguous"]
    relevant = {i for i in ordered if labels[i] == "relevant"}
    hit = sum(i in relevant for i in selected)
    result = {"selected": len(selected), "true_positives": hit, "relevant_total": len(relevant),
              "precision": _ratio(hit, len(selected)), "recall": _ratio(hit, len(relevant)), "top_k": {}}
    for k in top_k:
        found = sum(i in relevant for i in ordered[:k])
        result["top_k"][str(k)] = {"precision": _ratio(found, min(k, len(ordered))), "recall": _ratio(found, len(relevant))}
    return result


def run_relevance(*, model_factory=None, data=None):
    data = data or load("relevance_v1.json")
    threshold, top_k = data["evaluation"]["thresholds"][0], data["evaluation"]["top_k"]
    output = {"benchmark": data["name"], "items": 0, "label_provenance": data["label_provenance"], "topics": []}
    totals = {"baseline": {"tp": 0, "sel": 0, "rel": 0, "traps": 0}, "pipeline": {"tp": 0, "sel": 0, "rel": 0, "traps": 0}}
    for block in data["topics"]:
        topic, keywords, labels = block["topic"], block["keywords"], {r["id"]: r["label"] for r in block["papers"]}
        kinds = {r["id"]: r["kind"] for r in block["papers"]}
        output["items"] += len(block["papers"])
        scores = {r["id"]: baseline_score(paper_of(r), topic, keywords) for r in block["papers"]}
        baseline_order = sorted(scores, key=lambda i: -scores[i])
        baseline_selected = [i for i in baseline_order if scores[i] >= threshold]
        papers = {r["id"]: paper_of(r) for r in block["papers"]}
        by_object = {id(p): i for i, p in papers.items()}
        model = (model_factory or ScriptedRelevance)(block)
        report = RelevanceAssessor(model).assess(list(papers.values()), topic, keywords)
        selected, review, excluded = partition(list(papers.values()), threshold, len(papers))
        pipeline_order = [by_object[id(p)] for p in [*selected, *review, *excluded]]
        pipeline_selected = [by_object[id(p)] for p in selected]
        systems = {"baseline": (baseline_order, baseline_selected), "pipeline": (pipeline_order, pipeline_selected)}
        row = {"topic": topic, "model_requests": report["batches_sent"]}
        for name, (order, chosen) in systems.items():
            metrics = retrieval_metrics(order, chosen, labels, top_k)
            traps = [i for i in chosen if kinds[i] == "deceptive"]
            metrics["deceptive_papers_selected"] = traps
            row[name] = metrics
            totals[name]["tp"] += metrics["true_positives"]; totals[name]["sel"] += metrics["selected"]
            totals[name]["rel"] += metrics["relevant_total"]; totals[name]["traps"] += len(traps)
        ambiguous = [i for i, l in labels.items() if l == "ambiguous"]
        row["ambiguous_routed_to_review"] = {"count": sum(papers[i].relevance_category == "uncertain" for i in ambiguous), "total": len(ambiguous)}
        row["guard_interventions"] = sorted(i for i, p in papers.items() if p.relevance_assessment["consistency_flags"])
        row["errors"] = sorted(i for i, p in papers.items() if (labels[i] == "relevant") != (p.relevance_category in POSITIVE and p.relevance_score >= threshold) and labels[i] != "ambiguous")
        output["topics"].append(row)
    for name, total in totals.items():
        output[name + "_overall"] = {"precision": _ratio(total["tp"], total["sel"]), "recall": _ratio(total["tp"], total["rel"]),
            "true_positives": total["tp"], "selected": total["sel"], "relevant_total": total["rel"], "deceptive_papers_selected": total["traps"]}
    output["caution"] = data["scripted_response_notice"]
    return output


class _CaseSource:
    name = "benchmark-fixture"

    def __init__(self, papers, fail):
        self.papers, self.fail, self.log = papers, fail, []

    def search(self, query):
        if self.fail:
            from discovery.models import DiscoveryError
            raise DiscoveryError("Benchmark search failure.")
        return list(self.papers)


class _ScriptedChallenge:
    model = SCRIPTED_MODEL

    def __init__(self, rows):
        self.rows = rows

    def generate(self, prompt_version, instruction, payload, schema, **kw):
        entries = []
        for item in payload["studies"]:
            s = self.rows[item["title"]]["scripted"]
            entries.append({"ref": item["ref"], "relationship": s["relationship"], "same_outcome": s["same_outcome"],
                            "same_population_or_setting": s["same_population_or_setting"], "rationale": s["rationale"],
                            "scope_checks": s.get("scope_checks", [{"dimension": "outcome", "question_constraint": "the outcome the question names", "study_scope": "the outcome the study measures", "alignment": "same"}]),
                            "evidence": [{"quote": s["quote"], "page_number": s["page"]}]})
        return {"assessments": entries}


def _case_paper(row):
    abstract = row["text"] if row["scope"] == "abstract_only" else None
    return Paper(row["title"], row["year"], authors=row.get("authors", []), abstract=abstract, doi=row.get("doi"))


def _case_source(row, paper):
    pages = [{"page_number": row["page_number"], "text": row["text"]}] if row["scope"] == "full_pdf_text" else []
    return {"paper_id": paper_id(paper), "paper": paper.to_dict(), "scope": row["scope"], "abstract": paper.abstract, "claims": [], "evidence": [],
            "pages": pages, "identity_verified": row.get("identity_verified", False)}


def _a745f88_classify(candidate, assessments, coverage):
    """Frozen copy of the a745f88 classifier, kept so this baseline keeps measuring that historical behavior."""
    usable = [a for a in assessments if a["evidence_located"] and not a["provisional"]]
    relations = {a["relationship"] for a in usable}
    if "conflicting" in relations:
        return "uncertain", ""
    if "direct_answer" in relations:
        return "already_addressed", ""
    if "partial_answer" in relations:
        return "partially_addressed", ""
    if (candidate["adequately_supported"] and len(usable) >= 2 and coverage["completed"] >= 4
            and not coverage["failed"] and len(coverage["queries_executed"]) >= 2):
        return "supported_within_searched_literature", ""
    return "uncertain", ""


def legacy_status(case):
    """The a745f88 behavior on the same inputs: a 2020 floor, and only full text counts."""
    assessments = []
    for row in case["studies"]:
        if row["year"] < 2020:
            continue
        paper = _case_paper(row)
        s = row["scripted"]
        assessments.append(legacy_assess({"paper_id": paper_id(paper), "relationship": s["relationship"], "rationale": s["rationale"],
                                          "evidence": [{"quote": s["quote"], "page_number": s["page"]}]}, _case_source(row, paper)))
    coverage = {"completed": 0 if case.get("search_failure") else 6, "failed": 6 if case.get("search_failure") else 0, "queries_executed": ["a", "b"]}
    return _a745f88_classify({"adequately_supported": True}, assessments, coverage)[0]


def run_novelty(data=None):
    data = data or load("novelty_v1.json")
    output = {"benchmark": data["name"], "label_provenance": data["label_provenance"], "caution": data["scripted_response_notice"], "fixture_notice": data["fixture_notice"], "cases": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        store = ProcessingStore(Path(folder) / "benchmark.sqlite3", Path(folder))
        for case in data["cases"]:
            papers = [_case_paper(r) for r in case["studies"]]
            rows = {r["title"]: r for r in case["studies"]}
            candidate = {"candidate_id": "benchmark-" + case["id"], "question": case["question"], "verification_queries": []}
            plan = chal.build_query_plan(candidate, {"queries": data["default_scripted_queries"]}, model=SCRIPTED_MODEL)
            search = chal.search_challenge(plan, [_CaseSource(papers, case.get("search_failure", False))])
            loader = lambda paper, _store: _case_source(rows[paper.title], paper)
            result = chal.assess_candidate(candidate, plan, search, store, _ScriptedChallenge(rows), source_loader=loader)
            window = case.get("discovery_window")
            older = [p["year"] for p in result["papers"] if window and p["year"] < window[0]]
            row = {"id": case["id"], "origin": case["origin"], "domain": case["domain"], "scenario": case["scenario"], "expected": case["expected_status"],
                   "status": result["status"], "matched": result["status"] == case["expected_status"], "baseline_a745f88_status": legacy_status(case),
                   "tiers": {k: v for k, v in result["evidence_tier_counts"].items() if v}, "older_studies_kept": older,
                   "forbidden_status": result["status"] in case.get("must_not_be", [])}
            if case.get("older_study_required") and not older:
                row["matched"] = False
            output["cases"].append(row)
    cases = output["cases"]
    addressed = {"substantially_addressed", "likely_addressed_scope_confirmation_required", "likely_addressed_fulltext_required", "partially_addressed"}
    output["summary"] = {"cases": len(cases), "matched_expected": sum(c["matched"] for c in cases),
        "real_derived_cases": sum(c["origin"] == "real_derived" for c in cases), "synthetic_cases": sum(c["origin"] == "synthetic" for c in cases),
        "baseline_status_counts": {s: sum(c["baseline_a745f88_status"] == s for c in cases) for s in sorted({c["baseline_a745f88_status"] for c in cases})},
        "cases_where_prior_work_exists": sum(c["expected"] in addressed for c in cases),
        "baseline_surfaced_prior_work": sum(c["expected"] in addressed and c["baseline_a745f88_status"] in {"already_addressed", "partially_addressed"} for c in cases),
        "pipeline_surfaced_prior_work": sum(c["expected"] in addressed and c["status"] in addressed for c in cases),
        "false_favorable_outcomes": sum(c["expected"] != "potentially_underexplored" and c["status"] == "potentially_underexplored" for c in cases)}
    return output


def _support_statement(case):
    evidence = [{"evidence_id": f"evidence-{i}", "claim_id": f"claim-{i}", "claim_role": e["role"], "paper_id": e["paper"], "paper_title": "SYNTHETIC paper " + e["paper"], "paper_year": 2024,
                 "page_number": e["page"], "quote": e["quote"], "local_context": None} for i, e in enumerate(case["evidence"])]
    return sup.make_statement("$.benchmark." + case["id"], case.get("field_name", "established"), case["statement"], case["basis"], None, [e["claim_id"] for e in evidence], evidence)


class _ScriptedVerifier:
    model = SCRIPTED_MODEL

    def __init__(self, case):
        self.case = case

    def generate(self, prompt_version, instruction, payload, schema, **kw):
        scripted, item = self.case["scripted"], payload["statements"][0]
        if scripted.get("unavailable"):
            from processing.records import ProcessingError
            raise ProcessingError("Benchmark verifier outage.")
        if scripted.get("malformed"):
            return {"judgments": [{"statement_ref": item["statement_ref"], "classification": "SUPPORTED"}]}
        return {"judgments": [{"statement_ref": item["statement_ref"], "classification": scripted["classification"], "explanation": "Scripted benchmark entry: " + self.case["why"],
                               "unsupported_elements": scripted.get("unsupported_elements", []), "overgeneralizes": scripted.get("overgeneralizes", False),
                               "contradicts_evidence": scripted.get("contradicts_evidence", False), "needs_additional_context": scripted.get("needs_additional_context", False),
                               "evidence_examined": [e["evidence_ref"] for e in item["evidence"]]}]}


class _AlwaysSupports:
    """A worst-case verifier: every statement is approved. It tests the deterministic backstop alone."""
    model = "stress-always-supported"

    def generate(self, prompt_version, instruction, payload, schema, **kw):
        return {"judgments": [{"statement_ref": s["statement_ref"], "classification": "SUPPORTED", "explanation": "Stress test.", "unsupported_elements": [], "overgeneralizes": False,
                               "contradicts_evidence": False, "needs_additional_context": False, "evidence_examined": [e["evidence_ref"] for e in s["evidence"]]} for s in payload["statements"]]}


def run_support(data=None):
    data = data or load("support_v1.json")
    rows = []
    for case in data["cases"]:
        statement = _support_statement(case)
        flags = [f["check"] for f in sup.deterministic_checks(statement) if f["severity"] == "high"]
        scripted = sup.check_statements([statement], _ScriptedVerifier(case))["results"][0]
        stressed = sup.check_statements([statement], _AlwaysSupports())["results"][0]
        rows.append({"id": case["id"], "field": case["field"], "expected": case["expected"], "scripted_result": scripted["support_classification"], "matched": scripted["support_classification"] == case["expected"],
                     "disposition": scripted["review_disposition"], "deterministic_high_flags": flags, "always_support_verifier_result": stressed["support_classification"]})
    # Cases 14 and 15 test a failing verifier; their statements are not themselves faulty.
    verifier_failures = {c["id"] for c in data["cases"] if c["scripted"].get("malformed") or c["scripted"].get("unavailable")}
    problems = [r for r in rows if r["expected"] != "SUPPORTED" and r["id"] not in verifier_failures]
    controls = [r for r in rows if r["expected"] == "SUPPORTED"]
    def labels(name):
        return {c: {o: sum(r["expected"] == c and r[name] == o for r in rows) for o in sup.CLASSIFICATIONS} for c in sup.CLASSIFICATIONS}
    return {"benchmark": data["name"], "label_provenance": data["label_provenance"], "caution": data["scripted_response_notice"], "cases": rows,
            "summary": {"cases": len(rows), "scripted_verifier_matched_expected": sum(r["matched"] for r in rows), "problem_cases": len(problems), "supported_controls": len(controls),
                "problem_cases_with_a_deterministic_flag": sum(bool(r["deterministic_high_flags"]) for r in problems),
                "supported_controls_with_a_deterministic_flag": sum(bool(r["deterministic_high_flags"]) for r in controls),
                "problem_cases_marked_supported_by_an_always_support_verifier": sum(r["always_support_verifier_result"] == "SUPPORTED" for r in problems),
                "problem_cases_not_caught_by_deterministic_checks": [r["id"] for r in problems if not r["deterministic_high_flags"]],
                "verifier_failure_cases_recorded_uncertain": sum(r["scripted_result"] == "UNCERTAIN" for r in rows if r["id"] in verifier_failures),
                "confusion_with_scripted_verifier": labels("scripted_result")}}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline quality benchmarks. No model, search or download calls are made.")
    parser.add_argument("--output", help="Write the JSON result to a new file.")
    args = parser.parse_args(argv)
    result = {"relevance": run_relevance(), "novelty": run_novelty(), "statement_support": run_support()}
    text = json.dumps(result, indent=2)
    if args.output:
        with Path(args.output).open("x", encoding="utf-8") as handle:
            handle.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
