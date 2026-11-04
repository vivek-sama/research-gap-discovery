"""Offline diagnostics and compact synthesis using only synthetic fixtures/mock HTTP."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from analysis import exploratory_compact as compact
from analysis.exploratory import MODEL, ValidationIssue
from analysis.status import usable_analysis
from discovery.models import DiscoveryError
from processing.records import ProcessingError, digest
from research.exploratory import (ExploratoryTransport, ValidatedCache, parse_provider,
    prepare, request_body, synthesize)
from research.model_test import FLASH_LITE_PROFILE, wire_body
from research.synthesis_diagnostics import empty_diagnostics
from research.synthesis_reliability import main
import test_exploratory as legacy_tests
from test_model_test import HTTPResponse


def compact_response(catalog):
    """Adapt a synthetic fixture, never a real result or fallback synthesis."""
    old = legacy_tests.mock_synthesis(catalog)
    value = {"paper_comparison": [{"paper_id": p["paper_id"], "assessment": p["summary"]} for p in old["paper_comparison"]],
        "semantic_relationships": old["semantic_relationships"], "opportunities": old["opportunities"], "limitations": old["limitations"]}
    reverse = {ident: alias for group in compact.aliases(catalog).values() for alias, ident in group.items()}
    def encode(item):
        if isinstance(item, dict):
            return {k: reverse[v] if k == "paper_id" else [reverse[x] for x in v] if k in {"claim_ids", "evidence_ids"}
                    else encode(v) for k, v in item.items()}
        if isinstance(item, list):
            return [encode(v) for v in item]
        return item
    return encode(value)


class SynthesisReliabilityTests(unittest.TestCase):
    def setUp(self):
        legacy_tests.ExploratoryTests.setUp(self)
        self.compact_value = compact_response(self.catalog)

    def transport(self, response, *, contract=compact, live=True):
        cache = ValidatedCache(self.root / "compact-cache", self.catalog, "synthetic-research-key", contract=contract)
        opener = Mock(return_value=HTTPResponse(json.dumps(response).encode()))
        transport = ExploratoryTransport(cache, self.catalog, "synthetic-research-key", self.receipt,
            ledger=self.ledger, live=live, opener=opener, recheck=lambda: transport.input_key, contract=contract)
        return transport, opener, cache

    def test_valid_http_200_with_usage_metadata_and_no_approvals(self):
        response = legacy_tests.provider(self.compact_value)
        response["usageMetadata"] = {"promptTokenCount": 1234, "candidatesTokenCount": 321,
            "totalTokenCount": 1600, "thoughtsTokenCount": 45, "privateExtra": "not logged"}
        transport, opener, cache = self.transport(response)
        result = synthesize(self.catalog, transport, execution_mode="mocked")
        self.assertEqual(transport.http_status, 200)
        self.assertEqual(result["provider_reported_model"], MODEL)
        self.assertEqual(result["version"], compact.VERSION)
        self.assertFalse(result["researcher_approved"])
        self.assertFalse(usable_analysis(result))
        self.assertEqual(result["literature_verification_status"], "not_performed")
        self.assertEqual(result["source_catalog"], self.catalog)
        diagnostics = result["diagnostics"]
        for field in ("json_parsing_succeeded", "structural_schema_validation_succeeded", "academic_evidence_validation_succeeded"):
            self.assertIs(diagnostics[field], True)
        self.assertEqual(diagnostics["candidate_finish_reason"], "STOP")
        self.assertFalse(diagnostics["max_tokens_truncation"])
        self.assertEqual(diagnostics["output_text_length"], len(json.dumps(self.compact_value)))
        self.assertEqual(diagnostics["token_usage"]["thoughtsTokenCount"], 45)
        self.assertNotIn("privateExtra", json.dumps(diagnostics))
        self.assertEqual(transport.requests, 1)
        opener.assert_called_once()
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 16)
        self.assertTrue(cache.directory.exists())

    def test_truncation_retains_model_finish_usage_before_failure_and_never_retries(self):
        response = legacy_tests.provider({}, finish="MAX_TOKENS", text='{"private research":')
        response["usageMetadata"] = {"candidatesTokenCount": 8192}
        transport, opener, cache = self.transport(response)
        with self.assertRaises(ValidationIssue):
            synthesize(self.catalog, transport, execution_mode="mocked")
        diagnostics = transport.diagnostics
        self.assertEqual(transport.http_status, 200)
        self.assertEqual(transport.provider_model, MODEL)
        self.assertEqual(diagnostics["validation_error_category"], "output_truncated")
        self.assertEqual(diagnostics["candidate_finish_reason"], "MAX_TOKENS")
        self.assertTrue(diagnostics["max_tokens_truncation"])
        self.assertIsNone(diagnostics["json_parsing_succeeded"])
        self.assertEqual(diagnostics["token_usage"]["candidatesTokenCount"], 8192)
        self.assertEqual(diagnostics["output_text_length"], 20)
        self.assertNotIn("private research", json.dumps(diagnostics))
        self.assertFalse(cache.directory.exists())
        receipt = self.receipt.read_bytes()
        with self.assertRaises(ProcessingError):
            synthesize(self.catalog, transport, execution_mode="mocked")
        second, second_opener, _ = self.transport(response)
        with self.assertRaises(FileExistsError):
            synthesize(self.catalog, second, execution_mode="mocked")
        opener.assert_called_once(); second_opener.assert_not_called()
        self.assertEqual(receipt, self.receipt.read_bytes())
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 16)

    def diagnose(self, response, *, contract=compact):
        diagnostics = empty_diagnostics()
        with self.assertRaises(ValidationIssue):
            parse_provider(response, self.catalog, "synthetic-research-key", contract=contract, diagnostics=diagnostics)
        self.assertEqual(diagnostics["provider_reported_model"], MODEL)
        return diagnostics

    def test_malformed_json_is_distinct_from_structural_failure(self):
        for text in ('{"secret":', '{"x":1,"x":2}', '{"x":NaN}'):
            diagnostic = self.diagnose(legacy_tests.provider({}, text=text))
            self.assertEqual(diagnostic["validation_error_category"], "malformed_json")
            self.assertFalse(diagnostic["json_parsing_succeeded"])
            self.assertIsNone(diagnostic["structural_schema_validation_succeeded"])

    def test_missing_fields_and_untrusted_extra_keys_have_safe_paths(self):
        value = deepcopy(self.compact_value); del value["opportunities"][0]["methodology"]
        diagnostic = self.diagnose(legacy_tests.provider(value))
        self.assertTrue(diagnostic["json_parsing_succeeded"])
        self.assertFalse(diagnostic["structural_schema_validation_succeeded"])
        self.assertIsNone(diagnostic["academic_evidence_validation_succeeded"])
        self.assertEqual(diagnostic["validation_field_path"], "$.opportunities[0].methodology")
        value = deepcopy(self.compact_value); value["PRIVATE raw source quotation"] = "private"
        diagnostic = self.diagnose(legacy_tests.provider(value))
        self.assertEqual(diagnostic["validation_error_category"], "schema_extra_field")
        self.assertEqual(diagnostic["validation_field_path"], "$")
        self.assertNotIn("PRIVATE", json.dumps(diagnostic))

    def test_incorrect_alias_and_valid_json_invalid_evidence_relationship(self):
        value = deepcopy(self.compact_value)
        value["opportunities"][0]["relationship"]["claim_ids"] = ["C999"]
        diagnostic = self.diagnose(legacy_tests.provider(value))
        self.assertTrue(diagnostic["structural_schema_validation_succeeded"])
        self.assertFalse(diagnostic["academic_evidence_validation_succeeded"])
        self.assertEqual(diagnostic["validation_error_category"], "unknown_source_alias")
        self.assertEqual(diagnostic["validation_field_path"], "$.opportunities[0].relationship.claim_ids")
        value = deepcopy(self.compact_value)
        claimed = value["opportunities"][0]["relationship"]["evidence_ids"]
        wrong = next(e for e in compact.aliases(self.catalog)["evidence"] if e not in claimed)
        value["opportunities"][0]["relationship"]["evidence_ids"].append(wrong)
        diagnostic = self.diagnose(legacy_tests.provider(value))
        self.assertEqual(diagnostic["validation_error_category"], "evidence_relationship")
        self.assertEqual(diagnostic["validation_field_path"], "$.opportunities[0].relationship")

    def test_at_least_two_distinct_papers_is_still_required(self):
        value = deepcopy(self.compact_value)
        reference = value["opportunities"][0]["relationship"]
        reference["claim_ids"] = reference["claim_ids"][:1]
        reference["evidence_ids"] = reference["evidence_ids"][:1]
        diagnostic = self.diagnose(legacy_tests.provider(value))
        self.assertEqual(diagnostic["validation_error_category"], "cross_paper_support")

    def test_duplicate_questions_have_category_and_field_path(self):
        value = deepcopy(self.compact_value); value["opportunities"].append(deepcopy(value["opportunities"][0]))
        diagnostic = self.diagnose(legacy_tests.provider(value))
        self.assertEqual(diagnostic["validation_error_category"], "duplicate_question")
        self.assertEqual(diagnostic["validation_field_path"], "$.opportunities[1].question")

    def test_alias_encoding_is_lossless_deterministic_and_never_edits_quotes(self):
        encoded = compact.request_catalog(self.catalog)
        decoded = deepcopy(encoded)
        mapping = decoded.pop("source_aliases")
        decoded.pop("source_catalog_sha256")
        for group in ("papers", "claims", "evidence"):
            records = {}
            for alias, record in decoded[group].items():
                for field, target in (("paper_id", "papers"), ("claim_id", "claims"), ("evidence_id", "evidence")):
                    if field in record:
                        record[field] = mapping[target][record[field]]
                if "evidence_ids" in record:
                    record["evidence_ids"] = [mapping["evidence"][e] for e in record["evidence_ids"]]
                records[mapping[group][alias]] = record
            decoded[group] = records
        self.assertEqual(decoded, self.catalog)
        reverse = deepcopy(self.catalog)
        for group in ("papers", "claims", "evidence"):
            reverse[group] = dict(reversed(list(reverse[group].items())))
        self.assertEqual(compact.request_catalog(reverse), encoded)
        materialized = compact.validate_synthesis(self.compact_value, self.catalog)
        self.assertEqual(len(materialized["opportunities"][0]["supporting_paper_ids"]), 2)
        for passage in materialized["opportunities"][0]["supporting_evidence"]:
            self.assertEqual(passage, self.catalog["evidence"][passage["evidence_id"]])

    def test_compact_response_cache_revalidated_and_corruption_cannot_trigger_http(self):
        transport, _, cache = self.transport(legacy_tests.provider(self.compact_value))
        first = synthesize(self.catalog, transport, execution_mode="mocked")
        offline, opener, _ = self.transport({}, live=False)
        second = synthesize(self.catalog, offline, execution_mode="cached")
        self.assertEqual(first["synthesis"], second["synthesis"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(second["http_attempts"], 0)
        opener.assert_not_called()
        path = next(cache.directory.glob("*.json"))
        bad = deepcopy(self.compact_value); bad["opportunities"][0]["relationship"]["claim_ids"] = ["C999"]
        path.write_text(json.dumps(legacy_tests.provider(bad)), encoding="utf-8")
        failed, opener, _ = self.transport({}, live=False)
        with self.assertRaises(ValidationIssue):
            synthesize(self.catalog, failed, execution_mode="cached")
        self.assertEqual(failed.provider_model, MODEL)
        self.assertEqual(failed.diagnostics["validation_error_category"], "unknown_source_alias")
        opener.assert_not_called()
        path.write_text("invalid cached JSON", encoding="utf-8")
        failed, opener, _ = self.transport({}, live=False)
        with self.assertRaises(ValidationIssue):
            synthesize(self.catalog, failed, execution_mode="cached")
        self.assertEqual(failed.diagnostics["validation_error_category"], "invalid_cache_json")
        opener.assert_not_called()

    def test_usage_and_finish_metadata_allowlist_excludes_private_content(self):
        response = legacy_tests.provider({}, finish="private finish text")
        response["usageMetadata"] = {"promptTokenCount": "private", "candidatesTokenCount": True,
            "totalTokenCount": -1, "thoughtsTokenCount": 2, "private": "confidential"}
        response["private"] = "raw research quotation"
        diagnostic = self.diagnose(response)
        self.assertEqual(diagnostic["candidate_finish_reason"], "UNKNOWN")
        self.assertEqual(diagnostic["token_usage"], {"thoughtsTokenCount": 2})
        self.assertNotIn("private", json.dumps(diagnostic))
        self.assertEqual(diagnostic["validation_error_category"], "output_incomplete_or_blocked")

    def test_malformed_provider_envelope_and_secret_echo_fail_without_cache(self):
        transport, opener, cache = self.transport({})
        opener.return_value = HTTPResponse(b"not JSON")
        with self.assertRaises(DiscoveryError):
            synthesize(self.catalog, transport, execution_mode="mocked")
        self.assertEqual(transport.diagnostics["validation_error_category"], "malformed_provider_json")
        self.assertFalse(cache.directory.exists())
        opener.assert_called_once()
        response = legacy_tests.provider(self.compact_value)
        response["modelVersion"] = "gemini-synthetic-research-key"
        diagnostics = empty_diagnostics()
        with self.assertRaises(ValidationIssue):
            parse_provider(response, self.catalog, "synthetic-research-key", contract=compact, diagnostics=diagnostics)
        self.assertIsNone(diagnostics["provider_reported_model"])
        self.assertNotIn("synthetic-research-key", json.dumps(diagnostics))

    def test_v1_provider_model_is_retained_when_schema_validation_fails(self):
        import analysis.exploratory as v1
        transport, opener, cache = self.transport(legacy_tests.provider({}), contract=v1)
        with self.assertRaises(ValidationIssue):
            synthesize(self.catalog, transport, execution_mode="mocked")
        self.assertEqual(transport.provider_model, MODEL)
        self.assertEqual(transport.http_status, 200)
        self.assertEqual(transport.diagnostics["validation_error_category"], "schema_missing_field")
        self.assertFalse(cache.directory.exists())
        opener.assert_called_once()

    def test_offline_preflight_preserves_old_receipt_budget_and_v1_request(self):
        self.receipt.parent.mkdir(parents=True, exist_ok=True)
        self.receipt.write_text("original immutable receipt", encoding="utf-8")
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 16, "pdf_attempts": 5, "metadata_attempts": 0}))
        before = self.receipt.read_bytes(), self.ledger_path.read_bytes(), self.store.path.read_bytes(), self.env.read_bytes()
        old_body = wire_body(request_body(self.catalog), FLASH_LITE_PROFILE)
        with patch("discovery.transport.Transport.request", side_effect=AssertionError("No HTTP")):
            with patch.dict(os.environ, {"GEMINI_API_KEY": "synthetic-research-key", "FREE_TIER_CONFIRMED": "true"}):
                _, _, _, receipt, report, wire = prepare(self.root, self.store.data_dir, self.papers_file,
                    self.env, free_confirmed=True, contract=compact)
        self.assertEqual(report["remaining_gemini_attempts"], 2)
        self.assertEqual(report["max_output_tokens"], 8192)
        self.assertNotEqual(digest(json.dumps(old_body).encode()), report["input_key"])
        self.assertEqual(old_body, wire_body(request_body(self.catalog), FLASH_LITE_PROFILE))
        self.assertEqual(before, (self.receipt.read_bytes(), self.ledger_path.read_bytes(), self.store.path.read_bytes(), self.env.read_bytes()))
        self.assertNotEqual(self.receipt, receipt)
        self.assertFalse(receipt.exists())
        output = StringIO()
        with patch("research.synthesis_reliability.ROOT", self.root), redirect_stdout(output):
            code = main(["preflight", "--data-dir", str(self.store.data_dir), "--papers", str(self.papers_file),
                         "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"])
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(output.getvalue())["execution_enabled"])
        self.assertNotIn("synthetic-research-key", output.getvalue())

    def test_compact_contract_does_not_accept_approval_flags_or_old_schema(self):
        value = deepcopy(self.compact_value); value["researcher_approved"] = True
        with self.assertRaises(ValidationIssue):
            compact.validate_synthesis(value, self.catalog)
        with self.assertRaises(ValidationIssue):
            compact.validate_synthesis(self.value, self.catalog)
        value = deepcopy(self.compact_value); value["opportunities"] = []
        self.assertEqual(compact.validate_synthesis(value, self.catalog)["opportunities"], [])

    def test_three_and_five_concise_opportunities_validate_with_all_source_ids(self):
        # Software fixtures only; distinct wording does not establish distinct scientific ideas.
        for count in (3, 5):
            value = deepcopy(self.compact_value)
            value["opportunities"] = [deepcopy(value["opportunities"][0]) for _ in range(count)]
            for i, opportunity in enumerate(value["opportunities"]):
                opportunity["question"] = f"SYNTHETIC software scenario {i}: what would be investigated?"
            raw, validated = parse_provider(legacy_tests.provider(value), self.catalog, contract=compact)
            self.assertEqual(len(validated["opportunities"]), count)
            for opportunity in validated["opportunities"]:
                self.assertGreaterEqual(len(opportunity["supporting_paper_ids"]), 2)
                self.assertEqual(opportunity["human_review_status"], "pending")

    def test_rejected_cli_result_persists_only_sanitized_diagnostics(self):
        # Reuse the original guarded CLI, with a synthetic real-shaped fixture and mocked HTTP.
        import research.exploratory as cli
        catalog = deepcopy(self.catalog); catalog["synthetic"] = False
        cache = ValidatedCache(self.root / "cli-cache", catalog, "synthetic-research-key")
        response = legacy_tests.provider({}, finish="MAX_TOKENS", text='{"private draft":')
        response["usageMetadata"] = {"totalTokenCount": 9000}
        opener = Mock(return_value=HTTPResponse(json.dumps(response).encode()))
        wire = wire_body(request_body(catalog), FLASH_LITE_PROFILE)
        input_key = digest(json.dumps(wire).encode())
        report = {"input_key": input_key, "status": "prepared"}
        output = StringIO()
        with patch.dict(os.environ, {"GEMINI_API_KEY": "synthetic-research-key"}), \
                patch.object(cli, "prepare", return_value=(catalog, cache, self.ledger, self.receipt, report, wire)), \
                patch.object(cli, "build_catalog", return_value=catalog), \
                patch.object(cli, "build_opener", return_value=Mock(open=opener)), redirect_stdout(output):
            code = cli.main(["run-once", "--data-dir", str(self.store.data_dir), "--papers", str(self.papers_file),
                "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled",
                "--approve-gemini-3-5-flash-lite-research", "--authorize-benchmark-content-sharing", "--input-key", input_key])
        self.assertEqual(code, 2)
        recorded = json.loads(self.receipt.with_name("result.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["error_category"], "output_truncated")
        self.assertEqual(recorded["provider_reported_model"], MODEL)
        self.assertEqual(recorded["http_status"], 200)
        self.assertEqual(recorded["http_attempts"], 1)
        self.assertEqual(recorded["diagnostics"]["token_usage"], {"totalTokenCount": 9000})
        self.assertNotIn("private draft", json.dumps(recorded))
        self.assertNotIn("synthetic-research-key", output.getvalue())
        opener.assert_called_once()


if __name__ == "__main__":
    unittest.main()
