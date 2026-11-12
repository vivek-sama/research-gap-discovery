"""Labeled synthetic integration fixture; never represents real research findings."""

from io import BytesIO
import json
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from analysis.paper import PaperAnalyzer
from discovery.models import Paper
from extraction.reader import Extractor
from processing.acquisition import Acquirer
from processing.records import ProcessingStore, paper_id
from .workflow import build_run, export_run


QUESTION = "Does AI improve decision accuracy independently of investor confidence?"
SECOND = "Do AI startup screening results generalize across regions?"


def synthetic_pdf(text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    import textwrap
    commands = ["BT /F1 10 Tf 14 TL 40 740 Td"]
    for line in textwrap.wrap(text, 85):
        line = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"({line}) Tj T*")
    stream.set_data(("\n".join(commands) + "\nET").encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    writer.close()
    return output.getvalue()


class FixturePaperTransport:
    def __init__(self, values):
        self.values = iter(values)

    def request(self, *args, **kwargs):
        value = next(self.values)
        return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(value)}]}}]}


class FixtureResearchModel:
    model = "synthetic-fixture-no-network"

    def generate(self, version, instruction, payload, schema):
        if version.startswith("cross-paper"):
            candidates = []
            for question in (QUESTION, SECOND):
                claims = [c for c in payload["claims"].values() if c["type"] == "gap" and c["text"] == question]
                candidates.append({"question": question, "relationship": "recurring", "claim_ids": [c["claim_id"] for c in claims],
                    "counter_claim_ids": [], "evidence_ids": [e for c in claims for e in c["evidence_ids"]],
                    "rationale": "Two synthetic fixture studies acknowledge the same unresolved question; no real research conclusion is implied.",
                    "uncertainty": "Entirely synthetic fixture, with no measured research accuracy.", "comparability": "unknown",
                    "methodology_suggestions": "Synthetic example: compare confidence and accuracy in a controlled experiment.",
                    "importance_basis": "central_investment_decision", "importance_reason": "Fixture question concerns investor judgment and accuracy.",
                    "feasibility_basis": "student_experiment", "feasibility_reason": "Hypothetical experiment; resources and recruitment are unverified."})
            return {"candidates": candidates}
        if version.endswith(":queries"):
            return {"queries": ["AI investor confidence decision accuracy experiment", "startup screening external validation region"]}
        assessments = []
        for study in payload["studies"]:
            available = study["evidence"]
            passage = next((p for p in available if "directly compares" in p["quote"]), available[0] if available else None)
            assessments.append({"paper_id": study["paper_id"],
                "relationship": "direct_answer" if "confidence" in payload["question"] else "partial_answer",
                "rationale": "The synthetic answering fixture directly compares the requested outcomes; this is not an academic finding.",
                "evidence": [{"quote": passage["quote"], "page_number": passage["page_number"]}] if passage else [],
                # The fixture questions set no population or setting; the study measures the outcome asked about.
                "same_outcome": "yes", "same_population_or_setting": "yes",
                "scope_checks": [{"dimension": "outcome", "question_constraint": "decision accuracy", "study_scope": "decision accuracy", "alignment": "same"}]})
        return {"assessments": assessments}


class FixtureSource:
    def __init__(self, name, counter):
        self.name, self.counter, self.log = name, counter, []

    def search(self, query):
        self.log.append({"source": self.name, "query": query, "received": 1, "synthetic": True})
        return [self.counter]

    def search_ssrn(self, query):
        return self.search(query)


def prepare_demo(store):
    papers, analyses = [], []
    descriptions = [
        "Future research should test whether AI improves decision accuracy independently of investor confidence.",
        "Future research should test whether AI improves decision accuracy independently of investor confidence. Future research should test generalization across regions.",
        "Future research should test generalization across regions.",
        "This synthetic study directly compares AI decision accuracy and investor confidence in one region. Future research should test other regions.",
    ]
    for index, description in enumerate(descriptions):
        paper = Paper(f"SYNTHETIC fixture study {index + 1} (not a real paper)", 2025, ["Synthetic fixture author"],
                      abstract=description, source_urls=[f"https://example.org/synthetic-study-{index+1}"], publication_status=["synthetic_fixture"])
        text = "SYNTHETIC DOCUMENT FOR SOFTWARE TESTING ONLY. We evaluate AI-assisted venture capital decisions. " + description
        path = store.local_path(f"fixture-inputs/{index+1}.pdf")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(synthetic_pdf(text))
        acquired = Acquirer(store).import_pdf(paper, path)
        extracted = Extractor(store, engine="pypdf").extract(paper, acquired)
        evidence = [{"quote": description.split(". ")[0].rstrip(".") + ".", "page_number": 1}]
        gaps = []
        if index in {0, 1}:
            gaps.append({"question": QUESTION, "kind": "explicit", "reason_unanswered": "Synthetic sample leaves confidence and accuracy disentanglement unresolved.", "evidence": evidence})
        if index in {1, 2}:
            gap_quote = "Future research should test generalization across regions."
            gaps.append({"question": SECOND, "kind": "explicit", "reason_unanswered": "Synthetic sample covers a single region.", "evidence": [{"quote": gap_quote, "page_number": 1}]})
        value = {"research_objective": {"text": "Synthetic AI decision comparison", "evidence": evidence},
                 "main_findings": [{"text": description, "evidence": evidence}], "limitations": [], "future_research": [], "gaps": gaps}
        analyzed = PaperAnalyzer(store, FixturePaperTransport([value]), "synthetic-key", "gemini-synthetic-fixture").analyze(
            paper, extracted, approved=True, free_tier_confirmed=True, submission_authorized=True)
        if analyzed["status"] != "analyzed":
            raise RuntimeError("Synthetic fixture analysis did not complete.")
        papers.append(paper)
        analyses.append(analyzed)
    return papers, analyses


def run_demo(data, output, *, excel=False):
    data = Path(data)
    store = ProcessingStore(data / "discovery.sqlite3", data)
    papers, analyses = prepare_demo(store)
    model = FixtureResearchModel()
    sources = [FixtureSource("openalex", papers[3]), FixtureSource("semantic_scholar", papers[3])]
    run = build_run("SYNTHETIC DEMONSTRATION: AI-assisted venture capital decisions", store, analyses[:3],
                    discovery={"created_at": "synthetic fixture; not a real search", "papers": [p.to_dict() for p in papers[:3]], "counts": {"raw_hits": 3, "unique_in_year_range": 3}},
                    model=model, sources=sources, verification_approved=True, max_verify=2, synthetic=True,
                    confirmed_identities={paper_id(p): a["content_hash"] for p, a in zip(papers, analyses)})
    run["api_usage"] = {"real_http_requests": 0, "provider_spend_usd": 0, "note": "All model and search responses are synthetic fixtures."}
    store.update_run(run)
    location = store.local_path("research-runs/" + run["run_id"] + ".json")
    store.export(run, location)
    outputs = export_run(run, output, excel=excel)
    return {"synthetic": True, "run": str(location), "outputs": outputs, "metrics": run["metrics"], "api_usage": run["api_usage"]}
