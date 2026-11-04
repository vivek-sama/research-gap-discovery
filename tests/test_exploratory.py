"""Offline semantic-synthesis contract tests with synthetic PDFs and mocked Gemini."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from zipfile import ZipFile

from analysis.exploratory import MODEL, STATUS, build_catalog, validate_synthesis
from analysis.external import EXTERNAL_VERSION, persist_import
from analysis.status import usable_analysis
from analysis.synthesis import source_catalog
from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError
from discovery.models import Paper
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, ProcessingStore, digest
from reporting.exploratory import export_result
from research.exploratory import (LIMITS, URL, ExploratoryTransport, ValidatedCache, main,
    parse_provider, prepare, synthesize)
from external_fixtures import external_fixture
from test_model_test import HTTPResponse


def mock_synthesis(catalog):
    pids = list(catalog["papers"])
    def cid(pid, role):
        return next(c for c, value in catalog["claims"].items() if value["paper_id"] == pid and value["role"] == role)
    def cited(cids, text="Synthetic source-grounded statement; scientific meaning is not being evaluated."):
        return {"text": text, "claim_ids": cids,
                "evidence_ids": list(dict.fromkeys(catalog["claims"][c]["evidence_ids"][0] for c in cids))}
    gaps = [cid(p, "gaps") for p in pids[:2]]
    findings = [cid(p, "main_findings") for p in pids[:2]]
    return {"paper_comparison": [{"paper_id": p, **{field: cited([cid(p, "research_objective")])
        for field in ("summary", "methods_and_data", "ai_approach", "limitations")}} for p in pids],
        "main_themes": [cited(findings)], "semantic_relationships": [{"kind": "dataset_or_method_difference",
            "explanation": cited(findings), "comparability": "unknown", "uncertainty": "Synthetic fixtures cannot establish substantive comparability."}],
        "overlapping_questions": [cited(gaps)], "opportunities": [{
            "question": "SYNTHETIC: How could independent evaluations compare investment screening accuracy?",
            "relationship": cited(gaps), "established": cited(findings), "unanswered": cited(gaps),
            "potential_counterevidence": [], "counterevidence_limitations": "No answering-study search has been performed.",
            "methodology": "Propose a controlled comparison; this is a synthetic software fixture.",
            "data_requirements": "Independent test data; availability has not been established.",
            "feasibility": "unknown", "feasibility_reason": "Data access is unverified.",
            "uncertainty": "All interpretations need researcher review.",
            "verification_searches": ["AI venture capital screening independent accuracy evaluation"]}],
        "unverified_claims": ["Interpretation and author attribution need review."],
        "limitations": ["Synthetic fixtures do not establish academic findings."],
        "recommended_verification_searches": ["venture capital AI screening replication counterevidence"]}


def provider(value, *, finish="STOP", text=None):
    return {"modelVersion": MODEL, "candidates": [{"finishReason": finish, "content": {
        "parts": [{"text": json.dumps(value) if text is None else text}]}}]}


class ExploratoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        for context in (patch.dict(os.environ, {"ENABLE_PAID_API": "false"}, clear=True),
                        patch("research.exploratory.ROOT", self.root),
                        patch("socket.socket.connect", side_effect=AssertionError("Exploratory tests are offline"))):
            context.start(); self.addCleanup(context.stop)
        self.document, self.manifest = external_fixture(self.store)
        # An explicit quarantine mirrors the real boundary without real research data.
        self.document["papers"]["3"]["analysis"]["limitations"][0]["evidence"][0]["quote"] = "SYNTHETIC quotation absent from the source."
        ident = self.document["papers"]["0"]["paper_id"]
        extracted = self.store.get("extraction", ident)
        extracted["status"] = "partial"
        extracted["warnings"].append("SYNTHETIC partial extraction warning.")
        self.store.put("extraction", ident, extracted["extraction_version"], extracted["content_hash"], extracted)
        self.bundles = persist_import(self.store, self.document, self.manifest, quarantine_invalid=True)
        self.papers_file = self.root / "data/benchmark-papers.json"
        self.papers_file.write_text(json.dumps(self.manifest), encoding="utf-8")
        self.env = self.root / ".env"
        self.env.write_text("GEMINI_API_KEY=synthetic-research-key\nGEMINI_MODEL=gemini-existing\nGEMINI_ANALYSIS_MODEL=gemini-unchanged\nFREE_TIER_CONFIRMED=true\nENABLE_PAID_API=false\n")
        self.ledger_path = self.root / "data/technical-evaluation/live-budget.json"
        self.ledger_path.parent.mkdir(parents=True)
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 15, "pdf_attempts": 5, "metadata_attempts": 0}))
        self.ledger = AttemptLedger(self.ledger_path, LIMITS)
        self.receipt = self.root / "data/automated-research/attempt.json"
        self.catalog = build_catalog(ReadOnlyStore(self.store.data_dir), self.manifest)
        self.value = mock_synthesis(self.catalog)
        self.cache = ValidatedCache(self.root / "data/automated-research/cache", self.catalog, "synthetic-research-key")

    def transport(self, opener=None, *, live=True, recheck=None):
        opener = opener if opener is not None else Mock(return_value=HTTPResponse(json.dumps(provider(self.value)).encode()))
        transport = ExploratoryTransport(self.cache, self.catalog, "synthetic-research-key", self.receipt,
            ledger=self.ledger, live=live, opener=opener, recheck=recheck or (lambda: transport.input_key))
        return transport, opener

    def preflight_args(self):
        return ["preflight", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"]

    def cli(self, args):
        output = StringIO()
        with redirect_stdout(output):
            code = main(args)
        self.assertNotIn("synthetic-research-key", output.getvalue())
        return code, json.loads(output.getvalue())

    def test_catalog_preserves_source_ids_and_quotes_and_excludes_quarantine(self):
        self.assertEqual(len(self.catalog["papers"]), 4)
        selected = {c["claim_id"] for b in self.bundles for c in b["claims"]}
        self.assertEqual(selected, set(self.catalog["claims"]))
        quarantined = self.bundles[-1]["quarantined_claims"][0]
        self.assertNotIn(quarantined["claim_id"], self.catalog["claims"])
        for passage in quarantined["validated"]["evidence"]:
            self.assertNotIn(passage["evidence_id"], self.catalog["evidence"])
        self.assertIn("SYNTHETIC partial extraction warning.", json.dumps(self.catalog))
        self.assertNotIn("UNVALIDATED DIRECTION", json.dumps(self.catalog))
        for b in self.bundles:
            for c in b["claims"]:
                for passage in c["validated"]["evidence"]:
                    actual = self.catalog["evidence"][passage["evidence_id"]]
                    self.assertEqual(actual["quote"], passage["quote"])
                    self.assertEqual(actual["page_number"], passage["page_number"])
        self.assertFalse(usable_analysis(self.catalog))
        self.assertFalse(source_catalog(self.bundles, self.store)["claims"])

    def test_successful_mock_end_to_end_preserves_database_and_never_approves(self):
        before = self.store.path.read_bytes(), self.env.read_bytes()
        intent = []
        def opening(request, **kwargs):
            self.assertEqual(json.loads(self.ledger_path.read_text())["gemini_attempts"], 16)
            intent.append(self.receipt.read_bytes())
            self.assertEqual(request.full_url, URL)
            config = json.loads(request.data)["generationConfig"]
            self.assertEqual(set(config), {"responseSchema", "responseMimeType", "maxOutputTokens"})
            self.assertEqual(config["maxOutputTokens"], 8192)
            return HTTPResponse(json.dumps(provider(self.value)).encode())
        transport, opener = self.transport(Mock(side_effect=opening))
        result = synthesize(self.catalog, transport, execution_mode="mocked")
        self.assertEqual(result["status"], STATUS)
        self.assertFalse(result["researcher_approved"])
        self.assertEqual(result["literature_verification_status"], "not_performed")
        self.assertFalse(usable_analysis(result))
        self.assertEqual(len(result["synthesis"]["opportunities"][0]["supporting_paper_ids"]), 2)
        self.assertEqual(result["http_attempts"], 1)
        opener.assert_called_once()
        self.assertEqual(before, (self.store.path.read_bytes(), self.env.read_bytes()))
        self.assertEqual(self.receipt.read_bytes(), intent[0])
        self.assertFalse(self.store.list_artifacts("analysis"))
        self.assertFalse(self.store.list_artifacts("analysis_reviewed"))
        self.assertFalse(self.store.list_artifacts("synthesis"))
        files = export_result(result, self.root / "reports/new", excel=True)
        html = Path(files["html"]).read_text(encoding="utf-8")
        self.assertIn("SYNTHETIC MOCKED", html)
        self.assertIn("pending researcher review and literature verification", html)
        self.assertIn("External ChatGPT-assisted draft", html)
        self.assertIn("Physical PDF page 1", html)
        with ZipFile(files["excel"]) as workbook:
            self.assertIsNone(workbook.testzip())
            content = "".join(workbook.read(n).decode() for n in workbook.namelist() if n.endswith(".xml"))
            self.assertIn("Not performed", content)
            self.assertIn("Source evidence", content)
        with self.assertRaises(FileExistsError):
            export_result(result, self.root / "reports/new", excel=True)

    def test_cache_reuses_only_validated_semantic_response_without_http(self):
        transport, _ = self.transport()
        first = synthesize(self.catalog, transport, execution_mode="mocked")
        before = self.ledger_path.read_bytes(), self.receipt.read_bytes()
        offline, opener = self.transport(Mock(side_effect=AssertionError("No second provider call")), live=False)
        second = synthesize(self.catalog, offline, execution_mode="cached")
        self.assertEqual(first["synthesis"], second["synthesis"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(second["http_attempts"], 0)
        opener.assert_not_called()
        self.assertEqual(before, (self.ledger_path.read_bytes(), self.receipt.read_bytes()))
        code, output = self.cli(["report", "--excel"])
        self.assertEqual(code, 0, output)
        self.assertEqual(output["execution_mode"], "cached")
        self.assertEqual(output["http_attempts"], 0)

    def test_preflight_constructs_exact_request_without_writes_or_calls(self):
        before = self.store.path.read_bytes(), self.ledger_path.read_bytes(), self.env.read_bytes()
        with patch("discovery.transport.Transport.request", side_effect=AssertionError("No provider transport on preflight")):
            code, report = self.cli([*self.preflight_args(), "--show-request"])
        self.assertEqual(code, 0)
        self.assertEqual(report["paper_count"], 4)
        self.assertEqual(report["remaining_gemini_attempts"], 3)
        self.assertEqual(report["max_http_attempts"], 1)
        self.assertEqual(report["http_attempts"], 0)
        self.assertEqual(digest(json.dumps(report["proposed_request"]).encode()), report["input_key"])
        self.assertEqual(len(json.dumps(report["proposed_request"]).encode()), report["request_body_bytes"])
        self.assertEqual(before, (self.store.path.read_bytes(), self.ledger_path.read_bytes(), self.env.read_bytes()))
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.cache.directory.exists())

    def test_contract_rejects_missing_fields_types_approval_and_excess_counts(self):
        changes = [lambda v: v.pop("main_themes"), lambda v: v.update(researcher_approved=True),
                   lambda v: v.update(opportunities="not an array"), lambda v: v.update(opportunities=v["opportunities"] * 6),
                   lambda v: v["semantic_relationships"][0].update(comparability="established"),
                   lambda v: v["paper_comparison"].pop()]
        for change in changes:
            bad = deepcopy(self.value); change(bad)
            with self.assertRaises(ProcessingError):
                validate_synthesis(bad, self.catalog)

    def test_unknown_and_quarantined_claim_and_evidence_references_rejected(self):
        excluded = self.bundles[-1]["quarantined_claims"][0]
        changes = [lambda v: v["opportunities"][0]["relationship"]["claim_ids"].append("external-claim-unknown"),
            lambda v: v["opportunities"][0]["relationship"]["claim_ids"].append(excluded["claim_id"]),
            lambda v: v["opportunities"][0]["relationship"]["evidence_ids"].append("evidence-unknown")]
        for change in changes:
            bad = deepcopy(self.value); change(bad)
            with self.assertRaises(ProcessingError):
                validate_synthesis(bad, self.catalog)

    def test_cross_paper_and_evidence_mapping_are_enforced(self):
        bad = deepcopy(self.value)
        group = bad["opportunities"][0]["relationship"]
        group["claim_ids"] = group["claim_ids"][:1]
        group["evidence_ids"] = group["evidence_ids"][:1]
        with self.assertRaisesRegex(ProcessingError, "two distinct"):
            validate_synthesis(bad, self.catalog)
        bad = deepcopy(self.value)
        third = list(self.catalog["papers"])[2]
        wrong = next(e for e, p in self.catalog["evidence"].items() if p["paper_id"] == third)
        bad["opportunities"][0]["relationship"]["evidence_ids"].append(wrong)
        with self.assertRaisesRegex(ProcessingError, "does not belong"):
            validate_synthesis(bad, self.catalog)
        bad = deepcopy(self.value)
        bad["paper_comparison"][0]["summary"] = deepcopy(bad["paper_comparison"][1]["summary"])
        with self.assertRaisesRegex(ProcessingError, "different paper"):
            validate_synthesis(bad, self.catalog)

    def test_question_overlap_role_and_duplicate_refs_are_validated(self):
        bad = deepcopy(self.value)
        bad["overlapping_questions"] = deepcopy(bad["main_themes"])
        with self.assertRaisesRegex(ProcessingError, "candidate questions"):
            validate_synthesis(bad, self.catalog)
        bad = deepcopy(self.value)
        statement = bad["main_themes"][0]
        statement["claim_ids"].append(statement["claim_ids"][0])
        with self.assertRaisesRegex(ProcessingError, "unique"):
            validate_synthesis(bad, self.catalog)

    def test_duplicate_opportunities_and_field_wide_claims_and_invented_doi_rejected(self):
        bad = deepcopy(self.value)
        bad["opportunities"].append(deepcopy(bad["opportunities"][0]))
        with self.assertRaisesRegex(ProcessingError, "Duplicate opportunity"):
            validate_synthesis(bad, self.catalog)
        for wording in ("This is globally novel", "No prior research has addressed this", "See DOI 10.9999/invented"):
            bad = deepcopy(self.value); bad["opportunities"][0]["question"] = wording
            with self.assertRaises(ProcessingError):
                validate_synthesis(bad, self.catalog)

    def test_entire_response_validated_before_raw_cache_acceptance(self):
        bad = deepcopy(self.value)
        bad["opportunities"][0]["relationship"]["evidence_ids"] = ["evidence-invented"]
        transport, opener = self.transport(Mock(return_value=HTTPResponse(json.dumps(provider(bad)).encode())))
        with self.assertRaises(ProcessingError):
            synthesize(self.catalog, transport, execution_mode="mocked")
        self.assertFalse(self.cache.directory.exists())
        self.assertEqual(transport.requests, 1)
        opener.assert_called_once()
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 16)

    def test_malformed_duplicate_nonfinite_truncated_and_key_echo_outputs_fail(self):
        responses = [b"not JSON", json.dumps(provider(self.value, finish="MAX_TOKENS")).encode(),
            json.dumps(provider(self.value, text='{"paper_comparison":[],"paper_comparison":[]}')).encode(),
            json.dumps(provider(self.value, text='{"value":NaN}')).encode(),
            json.dumps(provider(self.value, text='{"private":"synthetic-research-key"}')).encode()]
        for raw in responses:
            with self.subTest(raw=raw):
                self.receipt.unlink(missing_ok=True)
                self.ledger_path.write_text(json.dumps({"gemini_attempts": 15, "pdf_attempts": 5, "metadata_attempts": 0}))
                transport, opener = self.transport(Mock(return_value=HTTPResponse(raw)))
                with self.assertRaises((ProcessingError, DiscoveryError)):
                    synthesize(self.catalog, transport, execution_mode="mocked")
                opener.assert_called_once()
                self.assertFalse(self.cache.directory.exists())

    def test_corrupt_cache_does_not_trigger_replacement_request(self):
        transport, _ = self.transport()
        synthesize(self.catalog, transport, execution_mode="mocked")
        path = next(self.cache.directory.glob("*.json"))
        path.write_text(json.dumps(provider({"invalid": True})), encoding="utf-8")
        offline, opener = self.transport(Mock(), live=False)
        with self.assertRaises(ProcessingError):
            synthesize(self.catalog, offline, execution_mode="cached")
        opener.assert_not_called()

    def test_changed_pdf_extraction_manifest_or_saved_claims_block_inputs(self):
        first = self.bundles[0]
        bad = deepcopy(self.manifest); bad["papers"][0]["title"] = "Changed identity"
        with self.assertRaises(ProcessingError):
            build_catalog(ReadOnlyStore(self.store.data_dir), bad)
        path = self.store.local_path(first["pdf_path"]); original = path.read_bytes(); path.write_bytes(original + b"changed")
        with self.assertRaises(ProcessingError):
            build_catalog(ReadOnlyStore(self.store.data_dir), self.manifest)
        path.write_bytes(original)
        altered = deepcopy(first); altered["claims"][0]["validated"]["evidence"][0]["page_number"] = 2
        self.store.put("external_review_source", first["paper_id"], EXTERNAL_VERSION, first["review_source_id"], altered)
        with self.assertRaises(ProcessingError):
            build_catalog(ReadOnlyStore(self.store.data_dir), self.manifest)

    def test_source_recheck_failure_reserves_and_sends_nothing(self):
        transport, opener = self.transport(recheck=lambda: "changed")
        with self.assertRaisesRegex(ProcessingError, "changed after preflight"):
            synthesize(self.catalog, transport, execution_mode="mocked")
        self.assertEqual(transport.requests, 0)
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 15)
        self.assertFalse(self.receipt.exists())
        opener.assert_not_called()

    def test_provider_failures_never_retry_or_cache_or_approve(self):
        for error in (HTTPError(URL, 503, "private", {}, BytesIO(b"private")), HTTPError(URL, 429, "private", {}, BytesIO(b"private")),
                      TimeoutError(), URLError("private DNS failure")):
            self.receipt.unlink(missing_ok=True)
            self.ledger_path.write_text(json.dumps({"gemini_attempts": 15, "pdf_attempts": 5, "metadata_attempts": 0}))
            transport, opener = self.transport(Mock(side_effect=error))
            with self.assertRaises(DiscoveryError):
                synthesize(self.catalog, transport, execution_mode="mocked")
            self.assertEqual(transport.requests, 1)
            self.assertFalse(self.cache.directory.exists())
            self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 16)
            opener.assert_called_once()
            second, opening = self.transport()
            with self.assertRaises(FileExistsError):
                synthesize(self.catalog, second, execution_mode="mocked")
            opening.assert_not_called()

    def test_cli_live_requires_each_authorization_and_exact_inspected_input(self):
        _, report = self.cli(self.preflight_args())
        args = ["run-once", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled",
                "--approve-gemini-3-5-flash-lite-research", "--authorize-benchmark-content-sharing", "--input-key", report["input_key"]]
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No live command in authorization tests")):
            for flag in ("--approve-gemini-3-5-flash-lite-research", "--authorize-benchmark-content-sharing", "--confirm-free-tier-and-billing-disabled"):
                missing = args.copy(); missing.remove(flag)
                code, output = self.cli(missing)
                self.assertEqual(code, 2)
                self.assertEqual(output["http_attempts"], 0)
            wrong = args.copy(); wrong[-1] = "wrong"
            code, output = self.cli(wrong)
            self.assertEqual(code, 2)
            self.assertEqual(output["http_attempts"], 0)
        self.assertFalse(self.receipt.exists())

    def test_guarded_cli_end_to_end_with_real_shaped_synthetic_records_and_mock_http(self):
        # Exercise the guarded command without genuine research or a real API.
        # Titles/PDF contents remain explicitly SYNTHETIC; only the publication
        # flag has a real-shaped contract so the real-workspace gate is tested.
        root = self.root / "cli-fixture"
        store = ProcessingStore(root / "data/discovery.sqlite3", root / "data")
        def fixture_paper(*args, **kwargs):
            kwargs["publication_status"] = ["synthetic_software_contract_test_only"]
            return Paper(*args, **kwargs)
        with patch("external_fixtures.Paper", side_effect=fixture_paper):
            document, manifest = external_fixture(store)
        persist_import(store, document, manifest)
        (root / "data/benchmark-papers.json").write_text(json.dumps(manifest), encoding="utf-8")
        env = root / ".env"; env.write_bytes(self.env.read_bytes())
        ledger = root / "data/technical-evaluation/live-budget.json"
        ledger.parent.mkdir(parents=True); ledger.write_bytes(self.ledger_path.read_bytes())
        catalog = build_catalog(ReadOnlyStore(store.data_dir), manifest)
        payload = provider(mock_synthesis(catalog))
        opener = Mock(return_value=HTTPResponse(json.dumps(payload).encode()))
        before = store.path.read_bytes()
        with patch("research.exploratory.ROOT", root), patch("research.exploratory.build_opener", return_value=Mock(open=opener)):
            code, report = self.cli(["preflight", "--env-file", str(env), "--confirm-free-tier-and-billing-disabled"])
            self.assertEqual(code, 0)
            code, result = self.cli(["run-once", "--env-file", str(env), "--confirm-free-tier-and-billing-disabled",
                "--approve-gemini-3-5-flash-lite-research", "--authorize-benchmark-content-sharing", "--input-key", report["input_key"], "--excel"])
            self.assertEqual(code, 0, result)
            self.assertEqual(result["status"], STATUS)
            self.assertEqual(result["http_attempts"], 1)
            self.assertEqual(result["request_summary"]["remaining_gemini_attempts"], 2)
            self.assertFalse(result["researcher_approved"])
            self.assertTrue(Path(result["files"]["excel"]).is_file())
            # The receipt blocks a repeated command before HTTP initialization.
            code, blocked = self.cli(["run-once", "--env-file", str(env), "--confirm-free-tier-and-billing-disabled",
                "--approve-gemini-3-5-flash-lite-research", "--authorize-benchmark-content-sharing", "--input-key", report["input_key"]])
            self.assertEqual(code, 2)
            self.assertEqual(blocked["http_attempts"], 0)
        opener.assert_called_once()
        self.assertEqual(before, store.path.read_bytes())
        self.assertEqual(json.loads(ledger.read_text())["gemini_attempts"], 16)

    def test_ledger_exhaustion_used_receipt_and_paid_configuration_block_preflight(self):
        for counter in (18, True):
            self.ledger_path.write_text(json.dumps({"gemini_attempts": counter, "pdf_attempts": 5, "metadata_attempts": 0}))
            code, _ = self.cli(self.preflight_args()); self.assertEqual(code, 2)
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 15, "pdf_attempts": 5, "metadata_attempts": 0}))
        with patch.dict(os.environ, {"ENABLE_PAID_API": "true"}):
            code, _ = self.cli(self.preflight_args()); self.assertEqual(code, 2)
        self.receipt.parent.mkdir(parents=True); self.receipt.write_text("already used")
        code, _ = self.cli(self.preflight_args()); self.assertEqual(code, 2)

    def test_report_cannot_upgrade_approval_or_accept_altered_materialization(self):
        transport, _ = self.transport()
        result = synthesize(self.catalog, transport, execution_mode="mocked")
        result["researcher_approved"] = True
        with self.assertRaises(ProcessingError):
            export_result(result, self.root / "reports/forged")
        result["researcher_approved"] = False
        result["synthesis"]["opportunities"][0]["supporting_paper_ids"] = ["paper-invented"]
        with self.assertRaises(ProcessingError):
            export_result(result, self.root / "reports/forged")

    def test_valid_fewer_opportunities_and_report_escapes_model_prose(self):
        self.value["opportunities"] = []
        self.value["limitations"] = ['<script>alert("synthetic")</script>']
        transport, _ = self.transport()
        result = synthesize(self.catalog, transport, execution_mode="mocked")
        files = export_result(result, self.root / "reports/empty", excel=True)
        html = Path(files["html"]).read_text(encoding="utf-8")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("did not identify sufficiently supported", html)


if __name__ == "__main__":
    unittest.main()
