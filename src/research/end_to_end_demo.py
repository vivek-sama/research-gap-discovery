"""Explicit offline fixtures for integration, never invoked by a real research run."""

import json

from analysis import exploratory_crosspaper as v4
from discovery.clients import OpenAlex, SemanticScholar
from discovery.pipeline import Options, discover
from discovery.queries import GeminiQueries
from discovery.transport import request_cache_key
from research.exploratory import (ExploratoryTransport, ValidatedCache, URL, request_body, synthesize)
from research.model_test import FLASH_LITE_PROFILE, wire_body


class SimulatedMetadata:
    """In-memory provider responses, with no HTTP implementation or fallback."""
    def __init__(self, *, verification=False):
        self.verification, self.requests = verification, []

    def request(self, url, *, params=None, headers=None, body=None):
        self.requests.append({"url": url, "params": params, "simulated": True})
        if "generativelanguage.googleapis.com" in url:
            queries = ["AI venture capital investment decisions", "machine learning startup screening",
                "investor confidence algorithmic investment", "SSRN venture capital predictive models"]
            return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(queries)}]}}]}
        if url.endswith("/sources"):
            return {"results": [{"id": "https://openalex.org/S9000", "display_name": "SSRN synthetic source fixture"}]}
        expansion = any(x in str(params) for x in ("cites:", "openalex:")) or url.endswith(("/references", "/citations"))
        indices = [1] if self.verification else [5] if expansion else [1, 2, 3, 4, 0]
        rows = []
        for i in indices:
            title = f"SYNTHETIC {'answering-study' if self.verification else 'topic-discovery'} {i}: AI venture capital startup screening decisions"
            abstract = "SIMULATED answering-study abstract for integration testing." if self.verification else "AI venture capital screening investment decisions startup prediction."
            doi = f"10.9999/simulated-{'answer' if self.verification else 'discovery'}-{i}"
            year = 2018 if i == 0 else 2024
            pdf = f"https://example.org/synthetic-{i}.pdf" if i % 2 else None
            if "openalex.org" in url:
                rows.append({"id": f"https://openalex.org/W900{i}", "display_name": title, "publication_year": year,
                    "doi": doi, "type": "preprint", "authorships": [{"author": {"display_name": "Synthetic fixture author"}}],
                    "abstract_inverted_index": {w: [n] for n, w in enumerate(abstract.split())},
                    "primary_location": {"source": {"display_name": "SSRN synthetic fixture"},
                        "landing_page_url": f"https://example.org/synthetic-study-{i}", "pdf_url": pdf},
                    "referenced_works": ["https://openalex.org/W9005"]})
            else:
                row = {"paperId": f"synthetic{i}", "title": title, "year": year, "abstract": abstract,
                    "authors": [{"name": "Synthetic fixture author"}], "externalIds": {"DOI": doi},
                    "url": f"https://example.org/synthetic-study-{i}", "venue": "SSRN synthetic fixture",
                    "publicationTypes": ["Preprint"], "openAccessPdf": {"url": pdf}}
                rows.append({"citingPaper" if url.endswith("/citations") else "citedPaper": row} if expansion else row)
        return {"results" if "openalex.org" in url else "data": rows}


class SimulatedAssessment:
    model = "offline-simulated-verification-no-provider"

    def generate(self, version, instruction, payload, schema):
        return {"assessments": [{"paper_id": study["paper_id"], "relationship": "direct_answer",
            "rationale": "SIMULATED model assessment only; abstract evidence cannot establish an answering study.",
            "evidence": [{"quote": study["abstract"], "page_number": 0}],
            # A simulated judgment declares no scope review, so it can never stand as a full answer.
            "same_outcome": "yes", "same_population_or_setting": "unclear", "scope_checks": []} for study in payload["studies"]]}


def synthesis_fixture(catalog, directory):
    reverse = {ident: alias for alias, ident in v4.aliases(catalog)["claims"].items()}
    pids = list(catalog["papers"])
    chosen = [next(c for c, claim in catalog["claims"].items() if claim["paper_id"] == p and claim["role"] == "gaps") for p in pids]
    def cited(ids):
        return {"text": "SIMULATED cross-paper interpretation for software integration; no scientific conclusion is established.",
            "claim_ids": [reverse[c] for c in ids]}
    opportunities = []
    for i, ids in enumerate((chosen[:2], chosen[2:]), 1):
        opportunities.append({"question": f"SIMULATED integration question {i}: how could an independent evaluation be designed?",
            "relationship": cited(ids), "established": cited(ids), "unanswered": cited(ids),
            "potential_counterevidence": [], "counterevidence_limitations": "Simulated example; no real answering-study search.",
            "methodology": "SIMULATED proposed design; researcher must specify a real study.",
            "data_requirements": "SIMULATED data need; access is unverified.", "feasibility": "unknown",
            "feasibility_reason": "Resources and access have not been checked.", "uncertainty": "Not an actual AI research finding.",
            "verification_searches": ["AI venture capital independent screening evaluation", "startup investment decision confidence counterevidence"]})
    value = {"semantic_relationships": [{"kind": "connection", "explanation": cited(chosen[:2]),
        "comparability": "unknown", "uncertainty": "SIMULATED connection; comparability not established."}],
        "opportunities": opportunities, "limitations": ["All cross-paper interpretations here are simulated test fixtures."]}
    cache = ValidatedCache(directory / "simulated-v4-cache", catalog, contract=v4)
    body = wire_body(request_body(catalog, contract=v4), FLASH_LITE_PROFILE)
    cache.cache(request_cache_key(URL, body=body), {"modelVersion": "gemini-offline-simulation", "candidates": [
        {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(value)}]}}]})
    transport = ExploratoryTransport(cache, catalog, "offline-simulated-key", directory / "unused-receipt.json", contract=v4)
    return synthesize(catalog, transport, execution_mode="mocked")


def independent_discovery_fixture(store):
    transport = SimulatedMetadata()
    generator = GeminiQueries(transport, "offline-simulated-key", "gemini-3.5-flash-lite", free_tier_confirmed=True)
    topic = "Artificial Intelligence in Venture Capital Investment Decision-Making"
    result = discover(topic, [], generator, [OpenAlex(transport, limit=10), SemanticScholar(transport, limit=10)], store,
        Options(max_papers=5, expansion_seeds=1))
    result.update(execution_mode="simulated_independent_topic_only_discovery", real_http_requests=0,
        manual_pdf_fallback="Use the existing processing import command for authorized local PDFs; no PDFs were downloaded.")
    result["query_generation"]["execution_mode"] = "mocked"
    store.update_run(result)
    return result
