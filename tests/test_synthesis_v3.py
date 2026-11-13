"""Claim-only citation contracts and end-to-end commands; synthetic data/mock HTTP only."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zipfile import ZipFile

from analysis import exploratory as v1, exploratory_compact as v2, exploratory_claims as v3
from analysis.status import usable_analysis
from processing.records import ProcessingError, stable_id
from reporting.exploratory import export_result, validate_result
from research import synthesis_v3 as cli
from research.exploratory import URL, parse_provider, request_body
from research.synthesis_diagnostics import empty_diagnostics
import test_synthesis_v2_execution as fixtures
from test_exploratory import provider
from test_model_test import HTTPResponse


def claim_response(value):
    if isinstance(value, dict):
        return {k: claim_response(v) for k, v in value.items() if k != "evidence_ids"}
    if isinstance(value, list):
        return [claim_response(v) for v in value]
    return value


def cited_statements(value):
    if isinstance(value, dict):
        if "claim_ids" in value:
            yield value
        else:
            for child in value.values():
                yield from cited_statements(child)
    elif isinstance(value, list):
        for child in value:
            yield from cited_statements(child)


class V3Tests(unittest.TestCase):
    def setUp(self):
        # Reuse explicitly SYNTHETIC source fixtures, including partial extraction
        # and quarantine. All directories, receipts and ledger here are temporary.
        fixtures.V2ExecutionTests.setUp(self)
        context = patch.object(cli, "ROOT", self.root)
        context.start(); self.addCleanup(context.stop)
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 17, "pdf_attempts": 5, "metadata_attempts": 0}))
        for name in ("attempt.json", "result.json"):
            path = self.v2_receipt.with_name(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"historical_v2_synthetic_fixture": name}))
            import hashlib
            self.protected[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.receipt_v3 = self.root / "data/synthesis-v3/attempt.json"
        self.value = claim_response(self.value)

    assert_preserved = fixtures.V2ExecutionTests.assert_preserved

    def invoke(self, args):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                code = cli.main(args)
            except SystemExit as exc:
                return exc.code, {"argument_error": True}
        self.assertNotIn("synthetic-research-key", output.getvalue())
        return code, json.loads(output.getvalue())

    def preflight(self):
        with patch("discovery.transport.Transport.request", side_effect=AssertionError("Offline preflight")), \
                patch("research.exploratory.build_opener", side_effect=AssertionError("No HTTP initialization")):
            code, report = self.invoke(["preflight", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"])
        self.assertEqual(code, 0, report)
        self.assertEqual(report["remaining_gemini_attempts"], 1)
        self.assertEqual(report["request_version"], v3.VERSION)
        self.assertFalse(report["model_selects_evidence_ids"])
        self.assertTrue(report["revised_receipt_available"])
        return report

    def approved(self, key):
        return ["run-once", "--env-file", str(self.env), "--approve-gemini-3-5-flash-lite-v3-research",
            "--authorize-benchmark-content-sharing", "--confirm-free-tier-and-billing-disabled", "--input-key", key]

    def run_mock(self, value=None, *, error=None):
        report = self.preflight()
        def opening(request, **kwargs):
            self.assertEqual(request.full_url, URL)
            self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 18)
            intent = json.loads(self.receipt_v3.read_text())
            self.assertEqual(intent["request_version"], v3.VERSION)
            self.assertEqual(intent["input_key"], report["input_key"])
            body = json.loads(request.data)
            self.assertEqual(body["generationConfig"]["responseSchema"], v3.SCHEMA)
            if error:
                raise error
            return HTTPResponse(json.dumps(provider(self.value if value is None else value)).encode())
        opener = Mock(side_effect=opening)
        with patch("research.exploratory.build_opener", return_value=Mock(open=opener)):
            code, result = self.invoke(self.approved(report["input_key"]))
        opener.assert_called_once()
        self.assert_preserved()
        return code, result, report

    def diagnostic(self, value, expected):
        diagnostics = empty_diagnostics()
        with self.assertRaises(v1.ValidationIssue):
            parse_provider(provider(value), self.catalog, contract=v3, diagnostics=diagnostics)
        self.assertEqual(diagnostics["validation_error_category"], expected)
        self.assertFalse(diagnostics["academic_evidence_validation_succeeded"])
        return diagnostics

    def assert_citations(self, value):
        for statement in cited_statements(value):
            expected = {}
            for cid in statement["claim_ids"]:
                self.assertEqual(statement["claim_evidence_ids"][cid], self.catalog["claims"][cid]["evidence_ids"])
                for eid in self.catalog["claims"][cid]["evidence_ids"]:
                    expected[eid] = self.catalog["evidence"][eid]
            self.assertEqual(statement["evidence_ids"], list(expected))
            self.assertEqual(statement["supporting_evidence"], list(expected.values()))
            self.assertEqual(statement["citation_origin"], v3.CITATION_ORIGIN)

    def test_claim_only_schema_preserves_old_schemas_and_distinct_request_identity(self):
        before = deepcopy(v1.SCHEMA), deepcopy(v2.SCHEMA)
        self.assertNotIn('"evidence_ids"', json.dumps(v3.SCHEMA))
        self.assertIn('"evidence_ids"', json.dumps(v2.SCHEMA))
        bodies = [request_body(self.catalog, contract=c) for c in (v1, v2, v3)]
        self.assertEqual(len({json.dumps(b) for b in bodies}), 3)
        self.assertEqual(before, (v1.SCHEMA, v2.SCHEMA))
        self.assertEqual(v3.request_catalog(self.catalog), v2.request_catalog(self.catalog))

    def test_valid_claims_expand_to_original_ids_and_all_exact_evidence(self):
        raw = deepcopy(self.value)
        result = v3.validate_synthesis(raw, self.catalog)
        self.assertEqual(raw, self.value)
        self.assert_citations(result)
        for opportunity in result["opportunities"]:
            self.assertGreaterEqual(len(opportunity["supporting_paper_ids"]), 2)
            self.assertEqual(opportunity["human_review_status"], "pending")
            self.assertEqual(opportunity["literature_verification_status"], "not_performed")

    def test_unknown_wrong_kind_unaliased_and_quarantined_claims_rejected(self):
        quarantine = self.bundles[-1]["quarantined_claims"][0]["claim_id"]
        for reference in ("C999", "E1", "P1", quarantine, next(iter(self.catalog["claims"]))):
            value = deepcopy(self.value)
            value["paper_comparison"][0]["assessment"]["claim_ids"] = [reference]
            diagnostic = self.diagnostic(value, "unknown_source_alias")
            self.assertEqual(diagnostic["validation_field_path"], "$.paper_comparison[0].assessment.claim_ids")

    def test_duplicate_or_empty_claim_references_rejected_without_deduplicating(self):
        for refs in ([], ["C1", "C1"]):
            value = deepcopy(self.value); value["paper_comparison"][0]["assessment"]["claim_ids"] = refs
            self.diagnostic(value, "invalid_claim_references")

    def test_model_supplied_evidence_mapping_is_structural_error(self):
        value = deepcopy(self.value)
        value["paper_comparison"][0]["assessment"]["evidence_ids"] = ["E1"]
        with self.assertRaises(v1.ValidationIssue) as exc:
            v3.validate_synthesis(value, self.catalog)
        self.assertEqual(exc.exception.category, "schema_extra_field")

    def test_every_claim_evidence_link_is_preserved_including_shared_passages(self):
        pid = list(self.catalog["papers"])[0]
        cids = [c for c, v in self.catalog["claims"].items() if v["paper_id"] == pid][:2]
        reverse = {ident: alias for alias, ident in v3.aliases(self.catalog)["claims"].items()}
        comparison = next(p for p in self.value["paper_comparison"] if v3.aliases(self.catalog)["papers"][p["paper_id"]] == pid)
        comparison["assessment"]["claim_ids"] = [reverse[c] for c in cids]
        result = v3.validate_synthesis(self.value, self.catalog)
        statement = next(p for p in result["paper_comparison"] if p["paper_id"] == pid)["assessment"]
        self.assertEqual(len(statement["claim_evidence_ids"]), 2)
        self.assert_citations(result)

    def test_all_evidence_attached_even_beyond_old_ai_reference_limit(self):
        # Resolver unit fixture: source-location validation is covered by the real
        # catalog builder. No database, PDF or persisted claim is changed here.
        alias = self.value["paper_comparison"][0]["assessment"]["claim_ids"][0]
        cid = v3.aliases(self.catalog)["claims"][alias]
        original = self.catalog["evidence"][self.catalog["claims"][cid]["evidence_ids"][0]]
        self.catalog["claims"][cid]["evidence_ids"] = []
        for i in range(20):
            eid = "evidence-" + stable_id("synthetic-resolver", i)
            self.catalog["evidence"][eid] = {**deepcopy(original), "evidence_id": eid, "quote": f"SYNTHETIC resolver passage {i}."}
            self.catalog["claims"][cid]["evidence_ids"].append(eid)
        result = v3.validate_synthesis(self.value, self.catalog)
        self.assertEqual(len(result["paper_comparison"][0]["assessment"]["evidence_ids"]), 20)
        self.assert_citations(result)

    def test_invalid_original_claim_status_or_evidence_links_fail(self):
        alias = self.value["paper_comparison"][0]["assessment"]["claim_ids"][0]
        cid = v3.aliases(self.catalog)["claims"][alias]
        claim = deepcopy(self.catalog["claims"][cid])
        for change in (lambda c: c.update(status="quarantined"), lambda c: c.update(evidence_ids=[]),
                       lambda c: c.update(evidence_ids=c["evidence_ids"] * 2), lambda c: c.update(claim_id="changed")):
            bad = deepcopy(claim); change(bad); self.catalog["claims"][cid] = bad
            self.diagnostic(self.value, "invalid_source_claim")
        self.catalog["claims"][cid] = claim
        self.catalog["claims"][cid]["evidence_ids"] = ["evidence-missing"]
        self.diagnostic(self.value, "invalid_source_evidence")

    def test_invalid_source_evidence_page_hash_paper_status_or_quote_fails(self):
        alias = self.value["paper_comparison"][0]["assessment"]["claim_ids"][0]
        cid = v3.aliases(self.catalog)["claims"][alias]
        eid = self.catalog["claims"][cid]["evidence_ids"][0]
        original = deepcopy(self.catalog["evidence"][eid])
        for change in (lambda e: e.update(page_number=0), lambda e: e.update(page_number=True),
                       lambda e: e.update(page_number=999), lambda e: e.update(source_content_hash="changed"),
                       lambda e: e.update(paper_id="unknown"), lambda e: e.update(validation_status="unlocated"),
                       lambda e: e.update(quote=""), lambda e: e.update(evidence_id="different")):
            altered = deepcopy(original); change(altered); self.catalog["evidence"][eid] = altered
            self.diagnostic(self.value, "invalid_source_evidence")

    def test_single_paper_opportunity_rejected_after_deterministic_attachment(self):
        self.value["opportunities"][0]["relationship"]["claim_ids"] = self.value["opportunities"][0]["relationship"]["claim_ids"][:1]
        self.diagnostic(self.value, "cross_paper_support")

    def test_comparison_wrong_paper_and_opportunity_outside_declared_sources_fail(self):
        value = deepcopy(self.value)
        value["paper_comparison"][0]["assessment"] = deepcopy(value["paper_comparison"][1]["assessment"])
        self.diagnostic(value, "wrong_paper")
        value = deepcopy(self.value)
        value["opportunities"][0]["unanswered"] = deepcopy(value["paper_comparison"][2]["assessment"])
        self.diagnostic(value, "opportunity_paper_scope")

    def test_duplicate_questions_and_global_novelty_still_rejected(self):
        value = deepcopy(self.value); value["opportunities"].append(deepcopy(value["opportunities"][0]))
        self.diagnostic(value, "duplicate_question")
        value = deepcopy(self.value); value["opportunities"][0]["question"] = "This is globally novel"
        self.diagnostic(value, "unverified_novelty")

    def test_located_source_quote_is_not_misclassified_as_model_novelty_assertion(self):
        # An authoritative synthetic catalog quote remains verbatim; only the
        # generated interpretation is subject to the model-prose novelty guard.
        for passage in self.catalog["evidence"].values():
            passage["quote"] = "No prior research has addressed this synthetic fixture question."
        result = v3.validate_synthesis(self.value, self.catalog)
        self.assert_citations(result)

    def test_three_five_and_zero_opportunities_resolve_without_filler(self):
        for count in (0, 3, 5):
            value = deepcopy(self.value)
            seed = value["opportunities"][0]
            value["opportunities"] = [deepcopy(seed) for _ in range(count)]
            for i, opportunity in enumerate(value["opportunities"]):
                opportunity["question"] = f"SYNTHETIC scenario {i}: what could be evaluated?"
            result = v3.validate_synthesis(value, self.catalog)
            self.assertEqual(len(result["opportunities"]), count)
            self.assert_citations(result)

    def test_complete_mocked_request_cache_json_html_excel_and_offline_regeneration(self):
        code, outcome, report = self.run_mock()
        self.assertEqual(code, 0, outcome)
        self.assertEqual(outcome["http_attempts"], 1)
        self.assertEqual(outcome["request_summary"]["remaining_gemini_attempts"], 0)
        saved = json.loads(Path(outcome["files"]["json"]).read_text(encoding="utf-8"))
        self.assertIs(validate_result(saved), v3)
        self.assertEqual(saved["source_catalog"], self.catalog)
        self.assertFalse(usable_analysis(saved)); self.assertFalse(saved["researcher_approved"])
        self.assert_citations(saved["synthesis"])
        self.assertTrue(all("evidence_ids" not in s for s in cited_statements(saved["model_response"])))
        html = Path(outcome["files"]["html"]).read_text(encoding="utf-8")
        self.assertIn(v1.LABEL, html)
        self.assertIn("Citations attached deterministically from validated source claims", html)
        links = fixtures.Links(); links.feed(html)
        self.assertLessEqual(links.fragments, links.targets)
        self.assertEqual(links.targets, set(self.catalog["evidence"]))
        for passage in self.catalog["evidence"].values():
            self.assertIn(passage["quote"], html)
            self.assertIn(f'Physical PDF page {passage["page_number"]}', html)
        with ZipFile(outcome["files"]["excel"]) as archive:
            self.assertIsNone(archive.testzip())
            xml = "".join(archive.read(n).decode() for n in archive.namelist() if n.endswith(".xml"))
            self.assertIn("Citation links", xml)
            self.assertIn(v3.CITATION_ORIGIN, xml)
            for eid in self.catalog["evidence"]:
                self.assertIn(eid, xml)
        before = {p: p.read_bytes() for p in [self.receipt_v3, self.receipt_v3.with_name("result.json"), self.ledger_path,
            *self.receipt_v3.parent.glob("cache/*.json"), *(Path(f) for f in outcome["files"].values())]}
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No HTTP for regeneration")), \
                patch("research.exploratory.AttemptLedger", side_effect=AssertionError("No ledger for regeneration")), \
                patch("research.exploratory.load_environment", side_effect=AssertionError("No key for regeneration")), \
                patch.dict(os.environ, {}, clear=True):
            code, regenerated = self.invoke(["report"])
        self.assertEqual(code, 0, regenerated)
        self.assertEqual(regenerated["http_attempts"], 0)
        self.assertTrue(regenerated["cache_hit"])
        recovered = json.loads(Path(regenerated["files"]["json"]).read_text(encoding="utf-8"))
        self.assertEqual(recovered["synthesis"], saved["synthesis"])
        self.assertNotEqual(regenerated["files"], outcome["files"])
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)
        self.assert_preserved()

    def test_corrupt_and_old_version_cache_fail_without_http_or_reservation(self):
        code, outcome, _ = self.run_mock()
        self.assertEqual(code, 0)
        path = next(self.receipt_v3.parent.glob("cache/*.json"))
        valid = json.loads(path.read_text(encoding="utf-8"))
        before = self.ledger_path.read_bytes(), self.receipt_v3.read_bytes()
        wrong_version = deepcopy(valid); wrong_version["requestVersion"] = v2.VERSION
        wrong_digest = deepcopy(valid); wrong_digest["sourceCatalogSha256"] = "different"
        invalid_claim = deepcopy(valid)
        value = deepcopy(self.value); value["paper_comparison"][0]["assessment"]["claim_ids"] = ["C999"]
        invalid_claim["candidates"] = provider(value)["candidates"]
        for invalid in ("invalid JSON", json.dumps(wrong_version), json.dumps(wrong_digest), json.dumps(invalid_claim)):
            path.write_text(invalid, encoding="utf-8")
            with patch("research.exploratory.build_opener", side_effect=AssertionError("No replacement call")):
                code, result = self.invoke(["report"])
            self.assertEqual(code, 2)
            self.assertEqual(result["http_attempts"], 0)
        self.assertEqual(before, (self.ledger_path.read_bytes(), self.receipt_v3.read_bytes()))

    def test_unknown_claim_failure_consumes_only_mock_attempt_and_blocks_repetition(self):
        value = deepcopy(self.value); value["paper_comparison"][0]["assessment"]["claim_ids"] = ["C999"]
        code, result, report = self.run_mock(value)
        self.assertEqual(code, 2)
        self.assertEqual(result["error_category"], "unknown_source_alias")
        self.assertEqual(result["http_status"], 200)
        self.assertFalse((self.receipt_v3.parent / "cache").exists())
        self.assertFalse((self.root / "reports/automated-research").exists())
        before = self.ledger_path.read_bytes(), self.receipt_v3.read_bytes()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("Never repeat")):
            code, result = self.invoke(self.approved(report["input_key"]))
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
        self.assertEqual(before, (self.ledger_path.read_bytes(), self.receipt_v3.read_bytes()))

    def test_authorization_is_specific_to_v3_and_all_conditions_are_required(self):
        report = self.preflight(); args = self.approved(report["input_key"])
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No unauthorized HTTP initialization")):
            for flag in ("--approve-gemini-3-5-flash-lite-v3-research", "--authorize-benchmark-content-sharing", "--confirm-free-tier-and-billing-disabled"):
                bad = args.copy(); bad.remove(flag)
                code, result = self.invoke(bad)
                self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
            for old in ("--approve-gemini-3-5-flash-lite-research", "--approve-gemini-3-5-flash-lite-v2-research"):
                bad = args.copy(); bad[bad.index("--approve-gemini-3-5-flash-lite-v3-research")] = old
                code, result = self.invoke(bad)
                self.assertEqual(code, 2); self.assertTrue(result["argument_error"])
            code, result = self.invoke([*args[:-1], "old-or-wrong-key"])
            self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
        self.assertFalse(self.receipt_v3.exists())
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 17)

    def test_http_503_has_one_mock_attempt_and_no_cache(self):
        code, result, _ = self.run_mock(error=HTTPError(URL, 503, "private", {}, BytesIO(b"private")))
        self.assertEqual(code, 2)
        self.assertEqual(result["http_attempts"], 1)
        self.assertEqual(result["error_category"], "http_503")
        self.assertFalse((self.receipt_v3.parent / "cache").exists())

    def test_export_rejects_modified_attachments_or_citation_provenance(self):
        code, result, _ = self.run_mock()
        self.assertEqual(code, 0)
        saved = json.loads(Path(result["files"]["json"]).read_text(encoding="utf-8"))
        for change in (lambda r: r.update(citation_attachment="model_generated"), lambda r: r.update(version=v2.VERSION),
                       lambda r: r.update(researcher_approved=True),
                       lambda r: r["synthesis"]["paper_comparison"][0]["assessment"]["supporting_evidence"][0].update(quote="Changed quotation")):
            bad = deepcopy(saved); change(bad)
            with self.assertRaises(ProcessingError):
                export_result(bad, self.root / "reports/forged", excel=True)


if __name__ == "__main__":
    unittest.main()
