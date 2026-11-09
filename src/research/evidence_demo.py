"""Synthetic, fully mocked walk through the evidence stages. Touches no real store or provider."""
import argparse
import json
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from processing.records import ProcessingError, ProcessingStore, paper_from_dict, paper_id
from research.demo import synthetic_pdf
from research.independent_pilot import Pilot
from research.pilot_demo import SENTENCES, TOPIC, FakeProviders, Response, mark_synthetic_candidates, provider, synthetic_approval
from verification.challenge import FACETS

OLDER_TITLE = "SYNTHETIC early field study of soil moisture sensor generalization"
OLDER_ABSTRACT = "SYNTHETIC soil moisture sensors generalized to independent field plots in an early controlled study."
OLDER_QUOTE = "soil moisture sensors generalized to independent field plots"
OLDER_PAGE_SENTENCE = "The controlled trial showed soil sensor readings generalized across independent plots."
OLDER_DOI = "10.9999/synthetic-older-soil"
OLDER_AUTHOR = "Synthetic Older Author"
ALL_STAGES = {"relevance": True, "verification": True, "support": True, "date_constraint": None, "max_candidates": 3}


def older_row():
    words = {}
    for index, word in enumerate(OLDER_ABSTRACT.split()):
        words.setdefault(word, []).append(index)
    return {"id": "https://openalex.org/W900", "display_name": OLDER_TITLE, "publication_year": 2014, "doi": "https://doi.org/" + OLDER_DOI, "type": "article",
            "authorships": [{"author": {"display_name": OLDER_AUTHOR}}], "abstract_inverted_index": words,
            "primary_location": {"source": {"display_name": "SYNTHETIC journal", "type": "journal"}, "pdf_url": "https://example.org/synthetic-older.pdf", "is_oa": True}, "referenced_works": []}


def older_pdf():
    return synthetic_pdf(f"{OLDER_TITLE} {OLDER_AUTHOR} {OLDER_DOI} {OLDER_PAGE_SENTENCE}")


class EvidenceProviders(FakeProviders):
    """Canned provider replies for every evidence stage. These are not model behavior."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.evidence_requests, self.challenge_searches = [], []
        self.fail_assessment = False
        self.fail_support = False

    def relevance(self, payload):
        rows = []
        for index, row in enumerate(payload["papers"]):
            trap = index == len(payload["papers"]) - 1 and len(payload["papers"]) > 2
            rows.append({"ref": row["ref"], "domain_match": "different_domain" if trap else "same_domain", "intent_match": "none" if trap else "direct",
                         "method_relevance": "none" if trap else "direct", "lexical_overlap_only": trap, "classification": "irrelevant" if trap else "relevant",
                         "score": 8 if trap else 76, "explanation": "SYNTHETIC mocked relevance judgment."})
        return {"assessments": rows}

    def challenge_queries(self, payload):
        return {"queries": [{"facet": facet, "query": f"synthetic independent challenge {facet.replace('_', ' ')} {abs(hash(payload['research_question'])) % 9973}"} for facet in FACETS[:6]]}

    def challenge_assessment(self, payload):
        rows = []
        for study in payload["studies"]:
            base = {"ref": study["ref"], "same_population_or_setting": "yes", "rationale": "SYNTHETIC mocked assessment.",
                    "scope_checks": [{"dimension": "outcome", "question_constraint": "sensor generalization", "study_scope": "sensor generalization", "alignment": "same"}]}
            if study["title"] == OLDER_TITLE:
                if study.get("pages"):
                    rows.append({**base, "relationship": "direct_answer", "same_outcome": "yes", "evidence": [{"quote": "soil sensor readings generalized", "page_number": study["pages"][0]["page_number"]}]})
                else:
                    rows.append({**base, "relationship": "direct_answer", "same_outcome": "yes", "evidence": [{"quote": OLDER_QUOTE, "page_number": 0}]})
            else:
                words = (study.get("abstract") or "").split()
                rows.append({**base, "relationship": "related", "same_outcome": "no", "evidence": [{"quote": " ".join(words[:5]) or "none", "page_number": 0}]})
        return {"assessments": rows}

    def challenge_rows(self):
        return [older_row(), *self.metadata()[:3]]

    def statement_judgments(self, payload):
        rows = []
        for entry in payload["statements"]:
            refs = [e["evidence_ref"] for e in entry["evidence"]]
            classification = self.support_answer(entry)
            rows.append({"statement_ref": entry["statement_ref"], "classification": classification, "explanation": "SYNTHETIC mocked verifier judgment.", "unsupported_elements": [],
                         "overgeneralizes": False, "contradicts_evidence": False, "needs_additional_context": False, "evidence_examined": refs})
        return {"judgments": rows}

    def support_answer(self, entry):
        return "UNSUPPORTED" if "proposed cross-study comparison" in entry["statement"] else "SUPPORTED"

    def __call__(self, request, **kw):
        url = urlsplit(request.full_url)
        if url.hostname == "generativelanguage.googleapis.com":
            body = json.loads(request.data)
            payload = json.loads(body["contents"][0]["parts"][0]["text"])
            value = None
            if "statements" in payload:
                if self.fail_support:
                    from urllib.error import HTTPError
                    raise HTTPError(request.full_url, 503, "synthetic failure", {}, None)
                value = self.statement_judgments(payload)
            elif "papers" in payload and "topic" in payload:
                value = self.relevance(payload)
            elif "maximum_queries" in payload:
                value = self.challenge_queries(payload)
            elif "research_question" in payload and "studies" in payload:
                if self.fail_assessment:
                    from urllib.error import HTTPError
                    raise HTTPError(request.full_url, 503, "synthetic failure", {}, None)
                value = self.challenge_assessment(payload)
            if value is not None:
                self.calls.append({"host": url.hostname, "body": body})
                self.evidence_requests.append(payload)
                return Response(json.dumps(provider(value)).encode())
        elif url.hostname == "api.openalex.org" and url.path == "/works":
            filters = parse_qs(url.query).get("filter", [""])[0]
            if "search" in parse_qs(url.query) and self.challenge_searches is not None and "from_publication_date" not in filters:
                self.calls.append({"host": url.hostname, "body": None})
                self.challenge_searches.append(request.full_url)
                return Response(json.dumps({"results": self.challenge_rows()}).encode())
        return super().__call__(request, **kw)


def analyzed_pilot(store, root, fake, *, options=None, count=2):
    """Build a mocked pilot up to a saved synthesis using the real production stages."""
    pilot = Pilot.create(store, TOPIC, queries=["soil moisture sensor reliability field plots"], synthetic=True, opener=fake, mocked=True,
                         extraction_engine="pypdf", reports_dir=root / "reports", evidence_options=options or dict(ALL_STAGES))
    approval = lambda stage: synthetic_approval(pilot, stage, root)
    pilot.discover(*approval("discovery"))
    mark_synthetic_candidates(pilot)
    if pilot.evidence_options().get("relevance"):
        pilot.assess_relevance(*approval("relevance"))
    ids = [paper_id(paper_from_dict(p)) for p in pilot.candidates()][:count]
    pilot.select(ids, "SYNTHETIC mocked researcher selection; software demonstration only.")
    for pid in ids:
        path = root / (pid + ".pdf")
        path.write_bytes(synthetic_pdf("SYNTHETIC DOCUMENT. " + " ".join(SENTENCES)))
        pilot.import_pdf(pid, path, confirm_identity=True, confirm_permitted=True)
    pilot.extract()
    pilot.analyze(*approval("analysis"))
    pilot.synthesize(*approval("synthesis"))
    return pilot


def _connection(content):
    class Connection:
        def __init__(self, *a):
            pass

        def request(self, *a, **kw):
            pass

        def getresponse(self):
            response = BytesIO(content)
            response.status = 200
            response.getheader = lambda name: {"Content-Type": "application/pdf", "Content-Length": str(len(content))}.get(name)
            return response

        def close(self):
            pass
    return Connection


INTEGRITY_SCOPE = "arid smallholder plots"
FILLER = " SYNTHETIC filler text so that extraction reports a complete page of readable material for this fixture document." * 3
WRONG_PDF_TITLE = "SYNTHETIC sensor calibration trial recorded against a mismatched PDF"
POPULATION_TITLE = "SYNTHETIC temperate research-station sensor generalization study"
EXACT_TITLE = "SYNTHETIC arid smallholder sensor generalization study"
TRAP_TITLE = "SYNTHETIC soil moisture sensor reliability in collectible hobby gardening kit resale field plots"
PASSAGE = "Sensor readings generalized across the independent plots examined."


def _row(index, title, abstract):
    words = {}
    for position, word in enumerate(abstract.split()):
        words.setdefault(word, []).append(position)
    return {"id": f"https://openalex.org/W{950 + index}", "display_name": title, "publication_year": 2016 + index, "doi": f"https://doi.org/10.9999/synthetic-integrity-{index}", "type": "article",
            "authorships": [{"author": {"display_name": "Synthetic Integrity Author"}}], "abstract_inverted_index": words,
            "primary_location": {"source": {"display_name": "SYNTHETIC journal", "type": "journal"}}, "referenced_works": []}


class IntegrityProviders(EvidenceProviders):
    """Canned replies containing deliberate traps. A reply is never evidence of model quality."""

    def metadata(self):
        return [*super().metadata(), {**_row(9, TRAP_TITLE, "SYNTHETIC soil moisture sensor reliability words describe resale prices of collectible hobby gardening kits."), "publication_year": 2024}]

    def challenge_rows(self):
        return [_row(0, WRONG_PDF_TITLE, "SYNTHETIC metadata for a sensor calibration trial."), _row(1, POPULATION_TITLE, "SYNTHETIC temperate station study of sensor generalization."),
                _row(2, EXACT_TITLE, "SYNTHETIC arid smallholder study of sensor generalization."), _row(3, "SYNTHETIC adjacent soil chemistry survey", "SYNTHETIC survey of soil chemistry without sensors.")]

    def relevance(self, payload):
        rows = []
        for row in payload["papers"]:
            trap = "collectible" in row["title"]
            rows.append({"ref": row["ref"], "domain_match": "different_domain" if trap else "same_domain", "intent_match": "none" if trap else "direct", "method_relevance": "none" if trap else "direct",
                         "lexical_overlap_only": trap, "classification": "irrelevant" if trap else "relevant", "score": 6 if trap else 77, "explanation": "SYNTHETIC mocked relevance judgment."})
        return {"assessments": rows}

    def challenge_assessment(self, payload):
        question, rows = payload["research_question"], []
        for study in payload["studies"]:
            base = {"ref": study["ref"], "rationale": "SYNTHETIC mocked assessment asserting that this study answers the question.", "same_outcome": "yes", "same_population_or_setting": "yes"}
            outcome = {"dimension": "outcome", "question_constraint": "sensor generalization", "study_scope": "sensor generalization", "alignment": "same"}
            same = {"dimension": "population", "question_constraint": INTEGRITY_SCOPE, "study_scope": INTEGRITY_SCOPE, "alignment": "same"}
            quote = [{"quote": "Sensor readings generalized", "page_number": study["pages"][0]["page_number"]}] if study.get("pages") else [{"quote": " ".join((study.get("abstract") or "none").split()[:5]), "page_number": 0}]
            relationship, checks = "related", [outcome]
            if "direction 0" in question and study["title"] == WRONG_PDF_TITLE:
                relationship, checks = "direct_answer", [outcome, same]
            elif "direction 1" in question and study["title"] == POPULATION_TITLE:
                relationship, base["same_population_or_setting"] = "direct_answer", "no"
                checks = [outcome, {"dimension": "population", "question_constraint": INTEGRITY_SCOPE, "study_scope": "temperate research stations", "alignment": "different"}]
            elif "direction 2" in question and study["title"] == EXACT_TITLE:
                relationship, checks = "direct_answer", [outcome, same]
            if relationship == "related":
                base["same_outcome"] = "no"
            rows.append({**base, "relationship": relationship, "scope_checks": checks, "evidence": quote})
        return {"assessments": rows}

    def __call__(self, request, **kw):
        response = super().__call__(request, **kw)
        if urlsplit(request.full_url).hostname == "generativelanguage.googleapis.com":
            outer = json.loads(response.getvalue())
            value = json.loads(outer["candidates"][0]["content"]["parts"][0]["text"])
            if isinstance(value, dict) and "opportunities" in value:
                for index, row in enumerate(value["opportunities"]):
                    row["question"] = f"SYNTHETIC do soil moisture sensors generalize to {INTEGRITY_SCOPE} (direction {index})?"
                return Response(json.dumps(provider(value)).encode())
            response.seek(0)
        return response


def _seed_integrity_sources(store, folder, providers):
    """Place prior local documents: one wrong and analyzed, two authenticated. No download occurs."""
    from analysis.paper import PaperAnalyzer
    from discovery.clients import openalex_paper
    from extraction.reader import Extractor
    from processing.acquisition import Acquirer
    from research.demo import FixturePaperTransport
    from research.fulltext import inspect_identity
    from research.fulltext_acquisition import save_identity
    rows = providers.challenge_rows()
    def ingest(row, text):
        paper = openalex_paper(row)
        path = folder / (paper_id(paper) + "-source.pdf")
        content = synthetic_pdf(text + FILLER)
        path.write_bytes(content)
        acquired = Acquirer(store).import_pdf(paper, path)
        return paper, content, acquired, Extractor(store, engine="pypdf").extract(paper, acquired)
    wrong, _, _, extraction = ingest(rows[0], "SYNTHETIC unrelated agricultural invoice archive. " + PASSAGE)
    evidence = [{"quote": PASSAGE, "page_number": 1}]
    analysis = {"research_objective": {"text": "SYNTHETIC", "evidence": evidence}, "main_findings": [{"text": PASSAGE, "evidence": evidence}], "limitations": [], "future_research": [], "gaps": []}
    PaperAnalyzer(store, FixturePaperTransport([analysis]), "k", "gemini-synthetic-fixture").analyze(wrong, extraction, approved=True, free_tier_confirmed=True, submission_authorized=True)
    for row, title in ((rows[1], POPULATION_TITLE), (rows[2], EXACT_TITLE)):
        paper, content, _, _ = None, None, None, None
        paper, content, _, _ = ingest(row, f"{title} Synthetic Integrity Author {row['doi'].removeprefix('https://doi.org/')} {PASSAGE}")
        save_identity(store, paper, inspect_identity(content, paper))
    return {"wrong_pdf_paper_id": paper_id(wrong)}


def run_integrity_demo(output_root):
    """Topic to report through production stages, with four deliberate integrity traps."""
    from research.synthesis_quarantine import signature
    folder = Path(output_root) / ("integrity-demo-" + uuid4().hex[:10])
    folder.mkdir(parents=True, exist_ok=False)
    store = ProcessingStore(folder / "data/discovery.sqlite3", folder / "data")
    fake = IntegrityProviders()
    options = {"relevance": True, "verification": True, "support": True, "constraints": [], "max_candidates": 3}
    pilot = Pilot.create(store, TOPIC, queries=["soil moisture sensor reliability field plots"], synthetic=True, opener=fake, mocked=True, extraction_engine="pypdf", reports_dir=folder / "reports", evidence_options=options)
    approval = lambda stage: synthetic_approval(pilot, stage, folder)
    pilot.discover(*approval("discovery")); mark_synthetic_candidates(pilot)
    first = pilot.assess_relevance(*approval("relevance"))
    requests_before = len(fake.evidence_requests)
    pilot.configure_evidence(constraints=["SYNTHETIC field-deployed sensors only"])
    stale = {"state_after_input_change": pilot.relevance_state(), "candidates_offered": len(pilot.candidates()), "model_requests_triggered": len(fake.evidence_requests) - requests_before}
    try:
        pilot.select(["paper-a", "paper-b"], "SYNTHETIC attempted selection from a stale assessment.")
        stale["selection_refused"] = False
    except ProcessingError:
        stale["selection_refused"] = True
    second = pilot.assess_relevance(*approval("relevance"))
    stale.update(reassessed_with_new_approval=second["report"]["constraints"], original_assessment_preserved=pilot.relevance_history()[0]["output"] == first)
    trap = next(p for p in second["excluded"] if p["title"] == TRAP_TITLE)
    ids = [paper_id(paper_from_dict(p)) for p in pilot.candidates()][:2]
    pilot.select(ids, "SYNTHETIC mocked researcher selection; software demonstration only.")
    for pid in ids:
        path = folder / (pid + ".pdf")
        path.write_bytes(synthetic_pdf("SYNTHETIC DOCUMENT. " + " ".join(SENTENCES)))
        pilot.import_pdf(pid, path, confirm_identity=True, confirm_permitted=True)
    pilot.extract()
    pilot.analyze(*approval("analysis"))
    pilot.synthesize(*approval("synthesis"))
    seeded = _seed_integrity_sources(store, folder, fake)
    synthesis_before = signature(pilot._synthesis_packet())
    support = pilot.check_statements(*approval("support_check"))
    pilot.plan_challenges(*approval("verification_queries")); pilot.search_challenges(*approval("verification_search"))
    results = pilot.assess_challenges(*approval("verification_assessment"))
    files = pilot.report()
    by_question = {r["question"].rsplit("(", 1)[1].rstrip(")?"): r for r in results.values()}
    def study(direction, title):
        return next(a for a in by_question[direction]["assessments"] if a["paper_title"] == title)
    wrong, population, exact = study("direction 0", WRONG_PDF_TITLE), study("direction 1", POPULATION_TITLE), study("direction 2", EXACT_TITLE)
    html = Path(files["html"]).read_text(encoding="utf-8")
    summary = {"notice": "SYNTHETIC SOFTWARE DEMONSTRATION with deliberate traps. Every provider reply is canned. Nothing here is an academic finding.", "topic": pilot.record()["topic"], "external_requests": 0,
        "misleading_keyword_overlap": {"title": trap["title"], "classification": trap["relevance_category"], "selectable": trap["title"] in {p["title"] for p in pilot.candidates()}},
        "changed_relevance_inputs": stale,
        "researcher_selection": pilot.record()["selection_reason"],
        "incorrect_pdf_identity": {"question": by_question["direction 0"]["question"], "model_relationship": wrong["model_relationship"], "evidence_tier": wrong["evidence_tier"], "pdf_identity": wrong["evidence_states"]["pdf_identity"], "quotation_retained": wrong["evidence"][0]["quote"], "status": by_question["direction 0"]["status"]},
        "material_population_mismatch": {"question": by_question["direction 1"]["question"], "model_relationship": population["model_relationship"], "effective_relationship": population["relationship"], "evidence_tier": population["evidence_tier"], "flags": population["flags"], "status": by_question["direction 1"]["status"]},
        "positive_control_exact_scope": {"model_relationship": exact["model_relationship"], "evidence_tier": exact["evidence_tier"], "pdf_identity": exact["evidence_states"]["pdf_identity"], "status": by_question["direction 2"]["status"]},
        "statement_support_counts": support["counts"], "synthesis_unchanged_by_later_stages": signature(pilot._synthesis_packet()) == synthesis_before,
        "report_shows_unconfirmed_identity": "Full text with unconfirmed identity" in html, "human_academic_approval": "pending", "researcher_approved": pilot.summary()["researcher_approved"], "report_files": files, "seeded": seeded}
    (folder / "integrity-demo-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def run_demo(output_root):
    """Topic to report using production stages. Every provider reply here is canned."""
    folder = Path(output_root) / ("evidence-demo-" + uuid4().hex[:12])
    folder.mkdir(parents=True, exist_ok=False)
    store = ProcessingStore(folder / "data/discovery.sqlite3", folder / "data")
    fake = EvidenceProviders()
    pilot = analyzed_pilot(store, folder, fake, options={**ALL_STAGES, "fulltext_followup": False})
    approval = lambda stage: synthetic_approval(pilot, stage, folder)
    relevance = pilot.record()["stages"]["relevance"]["output"]
    pilot.check_statements(*approval("support_check"))
    pilot.plan_challenges(*approval("verification_queries"))
    pilot.search_challenges(*approval("verification_search"))
    results = pilot.assess_challenges(*approval("verification_assessment"))
    files = pilot.report()
    support = pilot.record()["stages"]["support_check"]["output"]
    summary = {"notice": "SYNTHETIC SOFTWARE DEMONSTRATION. Every provider response is canned. Nothing here is an academic finding.",
               "topic": pilot.record()["topic"], "external_requests": 0,
               "candidate_papers": {"relevant": len(relevance["papers"]), "needs_researcher_review": len(relevance["needs_relevance_review"]), "excluded": len(relevance["excluded"])},
               "researcher_selection_required_and_recorded": pilot.record()["selection_reason"],
               "literature_challenges": {cid: {"question": r["question"], "status": r["status"], "evidence_tiers": {k: v for k, v in r["evidence_tier_counts"].items() if v}, "oldest_study_found": r["coverage"]["earliest_year"]} for cid, r in results.items()},
               "statement_support_counts": support["counts"], "human_academic_approval": "pending", "report_files": files}
    (folder / "demo-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline, fully mocked demonstration of relevance, literature challenge and statement support.")
    parser.add_argument("--output-root", required=True, help="A new folder is created inside this directory. Never point it at real pilot data.")
    parser.add_argument("--integrity", action="store_true", help="Run the demonstration containing deliberate identity, relevance, keyword and scope traps.")
    args = parser.parse_args(argv)
    print(json.dumps((run_integrity_demo if args.integrity else run_demo)(Path(args.output_root)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
