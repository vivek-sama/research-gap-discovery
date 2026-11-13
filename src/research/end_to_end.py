"""Connect saved benchmark drafts/V4 to existing verification, ranking and reporting."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

from analysis import exploratory_crosspaper as v4
from analysis.exploratory import TOPIC, build_catalog
from analysis.external import external_source, read_document
from discovery.clients import OpenAlex, SemanticScholar
from discovery.models import DiscoveryError
from discovery.transport import Transport, request_cache_key
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, ProcessingStore
from research.exploratory import ROOT, URL, MODEL, ExploratoryTransport, ValidatedCache, request_body, synthesize
from research.model import JSONModel
from research.model_test import FLASH_LITE_PROFILE, wire_body
from research.workflow import build_run, export_run


def run_benchmark(root=ROOT, *, simulated=False, exploratory_result=None, excel=True):
    root = Path(root)
    original = ReadOnlyStore(root / "data")
    catalog = build_catalog(original, read_document(root / "data/benchmark-papers.json"))
    bundles = [external_source(original, p) for p in catalog["papers"]]
    ident = str(uuid4())
    data = root / "data/end-to-end-research/runs" / ident
    store = ProcessingStore(data / "discovery.sqlite3", data)
    sources, model, discovery = (), None, None
    if simulated:
        from research.end_to_end_demo import synthesis_fixture, independent_discovery_fixture, SimulatedMetadata, SimulatedAssessment
        exploratory_result = synthesis_fixture(catalog, data)
        mock_transport = SimulatedMetadata(verification=True)
        sources = [OpenAlex(mock_transport), SemanticScholar(mock_transport)]
        model = SimulatedAssessment()
        discovery = independent_discovery_fixture(store)
        store.export(discovery, data / "simulated-independent-discovery.json")
    elif exploratory_result is None:
        cache = ValidatedCache(root / "data/synthesis-v4/cache", catalog, contract=v4)
        body = wire_body(request_body(catalog, contract=v4), FLASH_LITE_PROFILE)
        if cache.cached(request_cache_key(URL, body=body)) is not None:
            transport = ExploratoryTransport(cache, catalog, "offline-cache-only", root / "data/synthesis-v4/attempt.json", contract=v4)
            exploratory_result = synthesize(catalog, transport, execution_mode="cached")
    if not simulated:
        def offline_only(*args, **kwargs):
            raise ProcessingError("Report generation cannot open provider connections.")
        transport = Transport(original, live=False, opener=offline_only)
        # Match the normal verifier's fixed provider/model cache identity, while
        # keeping both metadata HTTP and model generation explicitly disabled.
        sources = [OpenAlex(transport), SemanticScholar(transport)]
        model = JSONModel(transport, "offline-cache-only", MODEL)
    run = build_run(TOPIC, store, [], model=model, sources=sources, verification_approved=simulated,
        max_verify=5, exploratory_catalog=catalog, exploratory_result=exploratory_result, external_reviews=bundles,
        verification_cache_store=original if not simulated else None,
        execution_provenance={"source_material": "synthetic_fixture" if catalog["synthetic"] else "real_benchmark_external_ChatGPT_drafts",
            "synthesis": "mocked" if simulated else "saved_validated_V4" if exploratory_result else "not_run",
            "verification": "mocked" if simulated else "compatible_cache_or_not_run",
            "independent_discovery": "mocked_topic_only" if simulated else "not_run"})
    if discovery:
        run["simulated_independent_discovery"] = discovery
    if exploratory_result and "correction_record" in exploratory_result:
        from research.synthesis_recovery import LABEL
        run["execution_notice"] = LABEL
        run["execution_provenance"]["synthesis"] = "offline_corrected_quarantined_V4_not_valid_original_Gemini"
        run["correction_review"] = exploratory_result["correction_record"]
        run["external_verification_leads"] = exploratory_result["correction_record"]["external_verification_leads"]
        for candidate in run["synthesis"]["candidates"]:
            candidate["origin"] = "offline_assistant_proposed_correction_of_quarantined_V4_pending_researcher_review"
    store.update_run(run)
    output = root / "reports/end-to-end-research" / (("simulated-" if simulated else "working-") + ident)
    output.mkdir(parents=True, exist_ok=False)
    files = export_run(run, output, excel=excel, academic=True)
    files["json"] = str(output / "research-result.json")
    store.export(run, files["json"])
    return {"status": "offline_integration_demonstration" if simulated else "working_research_snapshot",
        "real_http_requests": 0, "source_papers": len(catalog["papers"]), "eligible_claims": len(catalog["claims"]),
        "source_evidence": len(catalog["evidence"]), "source_questions": sum(c["role"] == "gaps" for c in catalog["claims"].values()),
        "crosspaper_synthesis": run["synthesis"]["status"], "contains_simulated_results": run["contains_simulated_results"],
        "execution_provenance": run["execution_provenance"], "metrics": run["metrics"], "files": files,
        "discovery_example": str(data / "simulated-independent-discovery.json") if discovery else None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("report", "demo"))
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run_benchmark(simulated=args.command == "demo"), indent=2))
        return 0
    except (ProcessingError, DiscoveryError, OSError, ValueError, KeyError, TypeError):
        print(json.dumps({"status": "stopped", "real_http_requests": 0,
            "reason": "Source, saved V4 or local export validation failed. No provider calls were attempted."}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
