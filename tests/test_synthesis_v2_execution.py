"""End-to-end v2 commands, synthetic sources and mock HTTP only; sockets are blocked."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import hashlib
from html.parser import HTMLParser
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from analysis import exploratory as v1, exploratory_compact as v2
from analysis.status import usable_analysis
from discovery.models import Paper
from discovery.transport import NoRedirects
from processing.records import ProcessingError
from reporting.exploratory import export_result, validate_result
from research import synthesis_reliability as cli
from research.exploratory import URL
import test_exploratory as fixtures
from test_model_test import HTTPResponse
from test_synthesis_reliability import compact_response


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets, self.fragments = set(), set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.targets.add(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.fragments.add(attrs["href"][1:])


class V2ExecutionTests(unittest.TestCase):
    def setUp(self):
        # Explicit SYNTHETIC titles/PDFs with real-shaped publication metadata let
        # the original-workspace CLI gate be exercised without any genuine research.
        def synthetic_paper(*args, **kwargs):
            kwargs["publication_status"] = ["synthetic_software_contract_test_only"]
            return Paper(*args, **kwargs)
        with patch("external_fixtures.Paper", side_effect=synthetic_paper):
            fixtures.ExploratoryTests.setUp(self)
        context = patch.object(cli, "ROOT", self.root)
        context.start(); self.addCleanup(context.stop)
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 16, "metadata_attempts": 0, "pdf_attempts": 5}))
        for directory in ("automated-research", "gemini-model-test", "gemini-flash-lite-test"):
            for filename in ("attempt.json", "result.json"):
                path = self.root / "data" / directory / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"historical_synthetic_fixture": directory, "file": filename}))
        self.v2_receipt = self.root / "data/synthesis-reliability/attempt.json"
        self.cache_directory = self.v2_receipt.parent / "cache"
        self.protected = {p: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [self.env, *(self.root / "data").rglob("*")] if p.is_file() and p != self.ledger_path}
        self.value = compact_response(self.catalog)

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
        with patch("discovery.transport.Transport.request", side_effect=AssertionError("Preflight must not use transport")):
            code, report = self.invoke(["preflight", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"])
        self.assertEqual(code, 0, report)
        self.assertTrue(report["technically_ready"])
        self.assertTrue(report["revised_receipt_available"])
        self.assertTrue(report["original_one_shot_receipt_present"])
        self.assertEqual(report["remaining_gemini_attempts"], 2)
        return report

    def approved_args(self, key):
        return ["run-once", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled",
            "--approve-gemini-3-5-flash-lite-v2-research", "--authorize-benchmark-content-sharing", "--input-key", key]

    def assert_preserved(self):
        for path, sha in self.protected.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), sha, str(path))
        self.assertEqual(self.ledger.snapshot()["metadata_attempts"], 0)
        self.assertEqual(self.ledger.snapshot()["pdf_attempts"], 5)
        self.assertFalse(self.store.list_artifacts("analysis_reviewed"))
        self.assertFalse(self.store.list_artifacts("synthesis"))

    def run_mock(self, value=None, *, response=None, error=None, expected_key=None):
        report = self.preflight()
        if expected_key:
            self.assertEqual(report["input_key"], expected_key)
        body = response if response is not None else fixtures.provider(self.value if value is None else value)
        def opening(request, **kwargs):
            self.assertEqual(request.full_url, URL)
            self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 17)
            intent = json.loads(self.v2_receipt.read_text())
            self.assertEqual(intent["request_version"], v2.VERSION)
            self.assertEqual(intent["input_key"], report["input_key"])
            sent = json.loads(request.data)
            self.assertEqual(sent["generationConfig"]["responseSchema"], v2.SCHEMA)
            self.assertEqual(set(sent["generationConfig"]), {"responseSchema", "responseMimeType", "maxOutputTokens"})
            self.assertIn(v2.VERSION, sent["systemInstruction"]["parts"][0]["text"])
            if error:
                raise error
            return HTTPResponse(json.dumps(body).encode())
        opener = Mock(side_effect=opening)
        with patch("research.exploratory.build_opener", return_value=Mock(open=opener)) as builder:
            code, result = self.invoke(self.approved_args(report["input_key"]))
        self.assertIsInstance(builder.call_args.args[0], NoRedirects)
        opener.assert_called_once()
        self.assert_preserved()
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 17)
        return code, result, report

    def value_with_count(self, count):
        value = deepcopy(self.value)
        original = value["opportunities"][0]
        value["opportunities"] = [deepcopy(original) for _ in range(count)]
        for i, opportunity in enumerate(value["opportunities"]):
            opportunity["question"] = f"SYNTHETIC comparison scenario {i}: what should be evaluated?"
        return value

    def assert_reports(self, result, count):
        files = result["files"]
        self.assertEqual(set(files), {"html", "json", "excel"})
        self.assertTrue(all(Path(f).is_file() for f in files.values()))
        self.assertTrue(Path(files["html"]).parent.name.startswith("v2-"))
        saved = json.loads(Path(files["json"]).read_text(encoding="utf-8"))
        self.assertIs(validate_result(saved), v2)
        self.assertEqual(saved["source_catalog"], self.catalog)
        self.assertEqual(saved["source_aliases"], v2.aliases(self.catalog))
        self.assertFalse(saved["researcher_approved"])
        self.assertFalse(usable_analysis(saved))
        self.assertEqual(saved["literature_verification_status"], "not_performed")
        self.assertEqual(len(saved["synthesis"]["opportunities"]), count)
        for opportunity in saved["synthesis"]["opportunities"]:
            self.assertGreaterEqual(len(opportunity["supporting_paper_ids"]), 2)
            self.assertEqual(opportunity["human_review_status"], "pending")
            for evidence in opportunity["supporting_evidence"]:
                self.assertEqual(evidence, self.catalog["evidence"][evidence["evidence_id"]])
        html = Path(files["html"]).read_text(encoding="utf-8")
        self.assertIn(v1.LABEL, html)
        self.assertNotIn("<h2>Main themes</h2>", html)
        self.assertIn("External ChatGPT-assisted draft", html)
        self.assertIn("SYNTHETIC partial extraction warning", html)
        self.assertIn("1 quarantined claims excluded", html)
        links = Links(); links.feed(html)
        self.assertTrue(links.fragments)
        self.assertLessEqual(links.fragments, links.targets)
        self.assertEqual(links.targets, set(self.catalog["evidence"]))
        for eid, passage in self.catalog["evidence"].items():
            self.assertIn(passage["quote"], html)
            self.assertIn(f'Physical PDF page {passage["page_number"]}', html)
            self.assertIn(passage["source_content_hash"], html)
        with ZipFile(files["excel"]) as archive:
            self.assertIsNone(archive.testzip())
            xml = "".join(archive.read(n).decode() for n in archive.namelist() if n.endswith(".xml"))
            self.assertIn("Source aliases", xml)
            self.assertIn("Methodology", xml)
            self.assertIn("Feasibility rationale", xml)
            self.assertIn("Not performed", xml)
            for n in archive.namelist():
                if n.endswith(".xml"):
                    ET.fromstring(archive.read(n))
            for eid, passage in self.catalog["evidence"].items():
                self.assertIn(eid, xml)
                self.assertIn(passage["quote"], xml)
        return saved

    def test_complete_three_opportunity_execution_and_offline_regeneration(self):
        code, result, report = self.run_mock(self.value_with_count(3))
        self.assertEqual(code, 0, result)
        self.assertEqual(result["http_attempts"], 1)
        self.assertFalse(result["cache_hit"])
        self.assertEqual(result["request_summary"]["remaining_gemini_attempts"], 1)
        first = self.assert_reports(result, 3)
        outcome = json.loads(self.v2_receipt.with_name("result.json").read_text())
        self.assertTrue(outcome["synthesis_validated"])
        self.assertTrue(outcome["reports_generated"])
        self.assertEqual(outcome["files"], result["files"])
        originals = {p: p.read_bytes() for p in [self.v2_receipt, self.v2_receipt.with_name("result.json"), self.ledger_path,
                                                *self.cache_directory.glob("*.json"), *(Path(f) for f in result["files"].values())]}
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No HTTP initialization for report")), \
                patch("discovery.budget.AttemptLedger", side_effect=AssertionError("No ledger needed for report")), \
                patch("research.exploratory.load_environment", side_effect=AssertionError("No credentials needed for report")), \
                patch.dict(os.environ, {}, clear=True):
            code, regenerated = self.invoke(["report"])
        self.assertEqual(code, 0, regenerated)
        second = self.assert_reports(regenerated, 3)
        self.assertEqual(first["synthesis"], second["synthesis"])
        self.assertEqual(regenerated["execution_mode"], "cached")
        self.assertTrue(regenerated["cache_hit"])
        self.assertEqual(regenerated["http_attempts"], 0)
        self.assertNotEqual(result["files"], regenerated["files"])
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content)
        self.assert_preserved()

    def test_five_supported_opportunities_export(self):
        code, result, _ = self.run_mock(self.value_with_count(5))
        self.assertEqual(code, 0, result)
        self.assert_reports(result, 5)

    def test_fewer_than_three_supported_opportunities_export(self):
        code, result, _ = self.run_mock(self.value_with_count(1))
        self.assertEqual(code, 0, result)
        self.assert_reports(result, 1)

    def test_no_supported_opportunities_is_not_filled_with_invented_findings(self):
        code, result, _ = self.run_mock(self.value_with_count(0))
        self.assertEqual(code, 0, result)
        self.assert_reports(result, 0)
        self.assertIn("did not identify sufficiently supported", Path(result["files"]["html"]).read_text())

    def assert_failed_once(self, response, expected):
        code, result, report = self.run_mock(response=response)
        self.assertEqual(code, 2)
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["http_attempts"], 1)
        self.assertEqual(result["error_category"], expected)
        self.assertEqual(result["provider_reported_model"], v1.MODEL)
        self.assertFalse(self.cache_directory.exists())
        self.assertFalse((self.root / "reports/automated-research").exists())
        before = self.v2_receipt.read_bytes(), self.v2_receipt.with_name("result.json").read_bytes(), self.ledger_path.read_bytes()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No retry")):
            code, repeated = self.invoke(self.approved_args(report["input_key"]))
        self.assertEqual(code, 2)
        self.assertEqual(repeated["http_attempts"], 0)
        self.assertEqual(before, (self.v2_receipt.read_bytes(), self.v2_receipt.with_name("result.json").read_bytes(), self.ledger_path.read_bytes()))

    def test_truncation_consumes_one_authorization_and_retains_safe_diagnostics(self):
        response = fixtures.provider({}, finish="MAX_TOKENS", text='{"private text":')
        response["usageMetadata"] = {"candidatesTokenCount": 8192}
        self.assert_failed_once(response, "output_truncated")
        saved = json.loads(self.v2_receipt.with_name("result.json").read_text())
        self.assertTrue(saved["diagnostics"]["max_tokens_truncation"])
        self.assertEqual(saved["diagnostics"]["token_usage"]["candidatesTokenCount"], 8192)
        self.assertNotIn("private text", json.dumps(saved))

    def test_malformed_json(self):
        self.assert_failed_once(fixtures.provider({}, text='{"incomplete":'), "malformed_json")

    def test_invalid_schema(self):
        self.assert_failed_once(fixtures.provider({}), "schema_missing_field")

    def test_unknown_evidence_alias(self):
        self.value["opportunities"][0]["relationship"]["evidence_ids"] = ["E999"]
        self.assert_failed_once(fixtures.provider(self.value), "unknown_source_alias")

    def test_invalid_evidence_relationship(self):
        ref = self.value["opportunities"][0]["relationship"]
        ref["evidence_ids"].append(next(e for e in v2.aliases(self.catalog)["evidence"] if e not in ref["evidence_ids"]))
        self.assert_failed_once(fixtures.provider(self.value), "evidence_relationship")

    def test_insufficient_cross_paper_support(self):
        ref = self.value["opportunities"][0]["relationship"]
        ref["claim_ids"] = ref["claim_ids"][:1]; ref["evidence_ids"] = ref["evidence_ids"][:1]
        self.assert_failed_once(fixtures.provider(self.value), "cross_paper_support")

    def test_duplicate_questions(self):
        self.value["opportunities"].append(deepcopy(self.value["opportunities"][0]))
        self.assert_failed_once(fixtures.provider(self.value), "duplicate_question")

    def test_missing_candidate(self):
        self.assert_failed_once({"modelVersion": v1.MODEL, "candidates": []}, "provider_candidates")

    def test_blocked_candidate(self):
        self.assert_failed_once(fixtures.provider({}, finish="SAFETY"), "output_incomplete_or_blocked")

    def test_http_503_does_not_retry_or_generate_reports(self):
        error = HTTPError(URL, 503, "private provider error", {}, BytesIO(b"confidential response"))
        code, result, report = self.run_mock(error=error)
        self.assertEqual(code, 2)
        self.assertEqual(result["http_status"], 503)
        self.assertEqual(result["error_category"], "http_503")
        self.assertEqual(result["http_attempts"], 1)
        self.assertNotIn("confidential response", json.dumps(result))
        self.assertFalse(self.cache_directory.exists())
        with patch("research.exploratory.build_opener", side_effect=AssertionError("Never retry")):
            code, _ = self.invoke(self.approved_args(report["input_key"]))
        self.assertEqual(code, 2)

    def test_all_authorizations_and_exact_key_required_before_http_initialization(self):
        report = self.preflight(); args = self.approved_args(report["input_key"])
        with patch("research.exploratory.build_opener", side_effect=AssertionError("Authorization must precede HTTP initialization")):
            for flag in ("--approve-gemini-3-5-flash-lite-v2-research", "--authorize-benchmark-content-sharing", "--confirm-free-tier-and-billing-disabled"):
                missing = args.copy(); missing.remove(flag)
                code, result = self.invoke(missing)
                self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
            code, result = self.invoke(args[:-2])
            self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
            code, result = self.invoke([*args[:-1], "wrong-input-key"])
            self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
            wrong_model = args.copy(); wrong_model[wrong_model.index("--approve-gemini-3-5-flash-lite-v2-research")] = "--approve-gemini-3-5-flash-lite-research"
            code, result = self.invoke(wrong_model)
            self.assertEqual(code, 2); self.assertTrue(result["argument_error"])
        self.assertFalse(self.v2_receipt.exists())
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 16)

    def test_exhausted_ledger_and_paid_configuration_send_nothing(self):
        report = self.preflight()
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 18, "metadata_attempts": 0, "pdf_attempts": 5}))
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No over-budget calls")):
            code, result = self.invoke(self.approved_args(report["input_key"]))
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 18)
        self.assertFalse(self.v2_receipt.exists())
        with patch.dict(os.environ, {"ENABLE_PAID_API": "true"}), \
                patch("research.exploratory.build_opener", side_effect=AssertionError("No paid calls")):
            code, result = self.invoke(self.approved_args(report["input_key"]))
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)

    def test_other_workspace_and_used_successful_receipt_cannot_send_again(self):
        report = self.preflight()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No alternate research workspace")):
            code, result = self.invoke([*self.approved_args(report["input_key"]), "--data-dir", str(self.root / "other")])
        self.assertEqual(code, 2)
        self.assertEqual(result["http_attempts"], 0)
        code, result, _ = self.run_mock()
        self.assertEqual(code, 0)
        before = self.v2_receipt.read_bytes(), self.v2_receipt.with_name("result.json").read_bytes(), self.ledger_path.read_bytes()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("A cached success cannot authorize a second request")):
            code, result = self.invoke(self.approved_args(report["input_key"]))
        self.assertEqual(code, 2)
        self.assertEqual(result["http_attempts"], 0)
        self.assertEqual(before, (self.v2_receipt.read_bytes(), self.v2_receipt.with_name("result.json").read_bytes(), self.ledger_path.read_bytes()))
    def test_cache_corruption_wrong_contract_and_wrong_catalog_fail_offline(self):
        code, result, _ = self.run_mock()
        self.assertEqual(code, 0)
        cache = next(self.cache_directory.glob("*.json"))
        valid = json.loads(cache.read_text(encoding="utf-8"))
        before = self.ledger_path.read_bytes(), self.v2_receipt.read_bytes()
        wrong_catalog = deepcopy(valid); wrong_catalog["sourceCatalogSha256"] = "changed"
        wrong_version = deepcopy(valid); wrong_version["requestVersion"] = v1.VERSION
        wrong_key = deepcopy(valid); wrong_key["requestKey"] = "0" * 64
        old_response = fixtures.provider(fixtures.mock_synthesis(self.catalog))
        report_count = len(list((self.root / "reports/automated-research").iterdir()))
        for invalid in ("broken JSON", json.dumps(old_response), json.dumps(wrong_version), json.dumps(wrong_catalog), json.dumps(wrong_key)):
            cache.write_text(invalid, encoding="utf-8")
            with patch("research.exploratory.build_opener", side_effect=AssertionError("No replacement request")):
                code, failed = self.invoke(["report"])
            self.assertEqual(code, 2)
            self.assertEqual(failed["http_attempts"], 0)
            self.assertEqual(len(list((self.root / "reports/automated-research").iterdir())), report_count)
        self.assertEqual(before, (self.ledger_path.read_bytes(), self.v2_receipt.read_bytes()))

    def test_report_export_failure_is_recoverable_from_cache_without_second_request(self):
        with patch("reporting.exploratory.export_result", side_effect=OSError("private file detail")):
            code, result, report = self.run_mock()
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "report_failed")
        self.assertNotIn("private file detail", json.dumps(result))
        self.assertTrue(next(self.cache_directory.glob("*.json")).is_file())
        outcome = self.v2_receipt.with_name("result.json").read_bytes()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No retry for export failure")):
            code, blocked = self.invoke(self.approved_args(report["input_key"]))
            self.assertEqual(code, 2)
            code, regenerated = self.invoke(["report"])
        self.assertEqual(code, 0, regenerated)
        self.assert_reports(regenerated, 1)
        self.assertEqual(regenerated["http_attempts"], 0)
        self.assertEqual(outcome, self.v2_receipt.with_name("result.json").read_bytes())
        self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 17)

    def test_report_validator_dispatch_rejects_wrong_version_or_approval_or_aliases(self):
        code, result, _ = self.run_mock()
        self.assertEqual(code, 0)
        saved = json.loads(Path(result["files"]["json"]).read_text(encoding="utf-8"))
        for change in (lambda v: v.update(version=v1.VERSION), lambda v: v.update(version="unknown-version"),
                       lambda v: v.update(researcher_approved=True), lambda v: v.update(source_aliases={}),
                       lambda v: v["synthesis"]["opportunities"][0].update(supporting_paper_ids=["invented"])):
            altered = deepcopy(saved); change(altered)
            with self.assertRaises(ProcessingError):
                export_result(altered, self.root / "reports/invalid")
        with self.assertRaises(FileExistsError):
            export_result(saved, Path(result["files"]["html"]).parent, excel=True)


if __name__ == "__main__":
    unittest.main()
