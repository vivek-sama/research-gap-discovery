"""Four disposable synthetic PDFs and corrected V4 data for UI/API tests."""

from copy import deepcopy
import json
from pathlib import Path

from analysis import exploratory_crosspaper as v4
from analysis.exploratory import build_catalog
from analysis.external import persist_import
from api.service import ResearchService
from processing.records import ProcessingStore, digest
from research.exploratory import request_body
from research.model_test import FLASH_LITE_PROFILE, wire_body
from research.synthesis_quarantine import QuarantineStore
from research.synthesis_recovery import LEAD_STATUS, make_result
from research.end_to_end import run_benchmark
from external_fixtures import external_fixture
from test_synthesis_reliability import compact_response
from test_synthesis_v3 import claim_response


def minimal_fixture(root):
    root = Path(root)
    store = ProcessingStore(root / "data/discovery.sqlite3", root / "data")
    document, manifest = external_fixture(store)
    persist_import(store, document, manifest)
    (root / "data/benchmark-papers.json").write_text(json.dumps(manifest))
    catalog = build_catalog(store, manifest)
    value = claim_response(compact_response(catalog))
    del value["paper_comparison"]
    base = value["opportunities"][0]
    value["opportunities"] = [{**deepcopy(base), "question": f"SYNTHETIC research question {letter}: independent screening evaluation?"} for letter in "ABC"]
    original = deepcopy(value)
    original["opportunities"][0]["established"]["claim_ids"] = ["C999"]
    key = digest(json.dumps(wire_body(request_body(catalog, contract=v4), FLASH_LITE_PROFILE)).encode())
    quarantine = QuarantineStore(root / "data/synthesis-v4/quarantine", catalog, v4, key)
    quarantine.capture(original, {})
    record = quarantine.load(key)
    plan = {"request_version": v4.VERSION, "source_catalog_sha256": record["source_catalog_sha256"],
        "original_response_sha256": record["response_sha256"], "changes": [{"path": "$.opportunities[0].established",
            "original": original["opportunities"][0]["established"], "replacement": value["opportunities"][0]["established"],
            "rationale": "SYNTHETIC restore the known source claim; software testing only."}],
        "external_verification_leads": [{"title": "SYNTHETIC outside lead A", "year": 2025, "publication": "Fixture journal",
            "url": "https://example.org/lead-a", "doi": "", "relevance": "SYNTHETIC unreviewed lead", "opportunity_indexes": [0], "status": LEAD_STATUS},
            {"title": "SYNTHETIC outside lead C", "year": 2026, "publication": "Fixture journal",
            "url": "https://example.org/lead-c", "doi": "", "relevance": "SYNTHETIC unreviewed lead", "opportunity_indexes": [2], "status": LEAD_STATUS}]}
    result = make_result(record, plan)
    summary = run_benchmark(root, exploratory_result=result)
    path = Path(summary["files"]["json"])
    run = json.loads(path.read_text(encoding="utf-8")); run["synthetic"] = True
    path.write_text(json.dumps(run), encoding="utf-8")
    folder = root / "data/synthesis-review-recovery"; folder.mkdir(exist_ok=True)
    (folder / "recovery-summary.json").write_text(json.dumps(summary))
    ledger = root / "data/technical-evaluation/live-budget.json"; ledger.parent.mkdir(exist_ok=True)
    ledger.write_text('{"gemini_attempts":18}')
    allowance = root / "data/v4-evaluation-1/allowance.json"; allowance.parent.mkdir(exist_ok=True)
    allowance.write_text('{"gemini_attempts":1}')
    service = ResearchService(store.data_dir, root / "reports", synthetic=True, label="Synthetic browser fixture", project_root=root)
    service.synthesis_contract = v4.VERSION  # Historical V4 integration fixtures stay V4.
    return service
