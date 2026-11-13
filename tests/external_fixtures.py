"""Synthetic external analysis documents; never loads private benchmark content."""

from copy import deepcopy

from analysis.external import EXTERNAL_SCHEMA
from discovery.models import Paper
from extraction.reader import Extractor
from processing.acquisition import Acquirer
from processing.records import paper_id
from pdf_fixtures import make_pdf

QUOTE = "Future research should test investment decisions with independent datasets."


def external_fixture(store, count=4):
    document = {"schema": EXTERNAL_SCHEMA, "analysis_origin": "ChatGPT synthetic test fixture",
                "state": "DRAFT; unapproved", "papers": {},
                "cross_paper_directions": [{"question": "UNVALIDATED DIRECTION MUST NOT ENTER SYNTHESIS"}]}
    manifest = {"papers": []}
    for index in range(count):
        paper = Paper(f"SYNTHETIC external benchmark {index + 1}", 2025, ["Fixture Author"], publication_status=["synthetic_fixture"])
        path = store.local_path(f"inputs/synthetic-{index}.pdf")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(make_pdf([f"SYNTHETIC SOFTWARE TEST ONLY {index}. " + QUOTE + " " + "Controlled fixture data. " * 10]))
        acquired = Acquirer(store).import_pdf(paper, path)
        Extractor(store, engine="pypdf").extract(paper, acquired)
        evidence = [{"quote": QUOTE, "page_number": 1}]
        claim = {"text": "Synthetic test interpretation", "evidence": evidence}
        gap = {"question": "How do investment decisions vary across independent datasets?", "kind": "explicit",
               "reason_unanswered": "Independent data were not evaluated in this fixture.", "evidence": evidence}
        document["papers"][str(index)] = {"paper_id": paper_id(paper), "pdf_sha256": acquired["content_hash"], "pdf_pages": 1,
            "analysis": {"research_objective": deepcopy(claim), "main_findings": [deepcopy(claim)],
                         "limitations": [deepcopy(claim)], "future_research": [], "gaps": [deepcopy(gap)]}}
        manifest["papers"].append(paper.to_dict())
    return document, manifest
