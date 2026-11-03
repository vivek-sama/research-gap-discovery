"""Two explicitly synthetic PDFs with five saved, provisional formulations."""

import json
from unittest.mock import Mock

from analysis.paper import PaperAnalyzer
from discovery.models import DiscoveryError, Paper
from extraction.reader import Extractor
from processing.acquisition import Acquirer
from processing.records import paper_id
from pdf_fixtures import make_pdf


QUOTE = "Future research should test AI investment decision accuracy using independent datasets."


def populate_dashboard(store):
    papers = [Paper("SYNTHETIC AI investment decisions — software fixture", 2025, ["Fixture Researcher"],
                    publication_status=["synthetic_fixture"], relevance_category="core"),
              Paper("SYNTHETIC conceptual framework — no saved analysis", 2024, ["Fixture Researcher"],
                    publication_status=["synthetic_fixture"], relevance_category="background")]
    text = "SYNTHETIC SOFTWARE TEST DOCUMENT. " + "Investment evaluation with controlled data. " * 12 + QUOTE
    extractions = []
    for index, p in enumerate(papers):
        path = store.local_path(f"fixture-inputs/dashboard-{index}.pdf")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(make_pdf([text] * (4 if index == 0 else 1)))
        acquired = Acquirer(store).import_pdf(p, path)
        extractions.append(Extractor(store, engine="pypdf").extract(p, acquired))
    replies = []
    for index in range(4):
        evidence = [{"quote": QUOTE, "page_number": index + 1}]
        gaps = [{"question": "Synthetic unanswered investment question about independent accuracy evaluation?" if index == 0 else f"Synthetic unanswered investment question {index + 1}?", "kind": "explicit",
                 "reason_unanswered": "Independent datasets need further evaluation in this synthetic fixture.", "evidence": evidence}]
        if index == 0:
            gaps.append({"question": "Synthetic unanswered investment question about independent accuracy evaluation across datasets?", "kind": "inferred",
                         "reason_unanswered": "A deliberately synthetic interpretation for review testing.", "evidence": evidence})
        value = {"research_objective": {"text": "Evaluate investment decision accuracy", "evidence": evidence},
                 "main_findings": [{"text": "The fixture proposes testing; no empirical result is asserted.", "evidence": evidence}],
                 "limitations": [], "future_research": [], "gaps": gaps}
        replies.append({"modelVersion": "gemini-synthetic-observed", "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(value)}]}}]})
    transport = Mock()
    transport.request.side_effect = [*replies, DiscoveryError("HTTP 503 synthetic consolidation outage")]
    failed = PaperAnalyzer(store, transport, "synthetic-test-key", "gemini-synthetic-alias", segment_chars=1000).analyze(
        papers[0], extractions[0], approved=True, free_tier_confirmed=True, submission_authorized=True)
    if failed["status"] != "analysis_failed" or transport.request.call_count != 5:
        raise AssertionError("Synthetic outage fixture did not preserve four saved segments.")
    return [paper_id(p) for p in papers]
