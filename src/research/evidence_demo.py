"""Synthetic, fully mocked walk through the evidence stages. Touches no real store or provider."""
import argparse
import json
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from processing.records import ProcessingStore, paper_from_dict, paper_id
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
            base = {"ref": study["ref"], "same_population_or_setting": "yes", "rationale": "SYNTHETIC mocked assessment."}
            if study["title"] == OLDER_TITLE:
                if study.get("pages"):
                    rows.append({**base, "relationship": "direct_answer", "same_outcome": "yes", "evidence": [{"quote": "soil sensor readings generalized", "page_number": study["pages"][0]["page_number"]}]})
                else:
                    rows.append({**base, "relationship": "direct_answer", "same_outcome": "yes", "evidence": [{"quote": OLDER_QUOTE, "page_number": 0}]})
            else:
                words = (study.get("abstract") or "").split()
                rows.append({**base, "relationship": "related", "same_outcome": "no", "evidence": [{"quote": " ".join(words[:5]) or "none", "page_number": 0}]})
        return {"assessments": rows}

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
                return Response(json.dumps({"results": [older_row(), *self.metadata()[:3]]}).encode())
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
    args = parser.parse_args(argv)
    print(json.dumps(run_demo(Path(args.output_root)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
