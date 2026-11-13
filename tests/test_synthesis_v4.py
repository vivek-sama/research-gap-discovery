"""V4 architecture and private failure recovery, synthetic sources/mock HTTP only."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from analysis import exploratory as v1, exploratory_claims as v3, exploratory_crosspaper as v4
from analysis.status import usable_analysis
from processing.records import ProcessingError
from reporting.exploratory import export_result, validate_result
from research import synthesis_v4 as cli
from research.synthesis_quarantine import MAX_BYTES, STATUS, QuarantineStore, signature
from test_exploratory import provider
from test_model_test import HTTPResponse
import test_synthesis_v3 as fixtures


class V4Tests(unittest.TestCase):
    def setUp(self):
        fixtures.V3Tests.setUp(self)
        context = patch.object(cli, "ROOT", self.root)
        context.start(); self.addCleanup(context.stop)
        # Disposable test ledger only. The actual project ledger is never opened here.
        for name in ("attempt.json", "result.json"):
            path = self.receipt_v3.with_name(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"historical_v3_synthetic_fixture": name}))
            self.protected[path] = hashlib.sha256(path.read_bytes()).hexdigest()
        del self.value["paper_comparison"]
        self.receipt_v4 = self.root / "data/synthesis-v4/attempt.json"

    assert_preserved = fixtures.V3Tests.assert_preserved

    def invoke(self, args):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                code = cli.main(args)
            except SystemExit as exc:
                return exc.code, {"argument_error": True}
        self.assertNotIn("synthetic-research-key", output.getvalue())
        self.assertNotIn("CONFIDENTIAL draft marker", output.getvalue())
        return code, json.loads(output.getvalue())

    def preflight(self):
        with patch("discovery.transport.Transport.request", side_effect=AssertionError("No provider transport")), \
                patch("research.exploratory.build_opener", side_effect=AssertionError("No HTTP initialization")):
            code, report = self.invoke(["preflight", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled"])
        self.assertEqual(code, 0, report)
        self.assertEqual(report["request_version"], v4.VERSION)
        self.assertFalse(report["model_generates_paper_comparison"])
        self.assertEqual(report["deterministic_paper_count"], 4)
        return report

    def approved(self, key):
        return ["run-once", "--env-file", str(self.env), "--approve-gemini-3-5-flash-lite-v4-research",
            "--authorize-benchmark-content-sharing", "--confirm-free-tier-and-billing-disabled", "--input-key", key]

    def run_mock(self, value=None):
        report = self.preflight()
        def opening(request, **kwargs):
            self.assertEqual(self.ledger.snapshot()["gemini_attempts"], 18)
            self.assertEqual(json.loads(self.receipt_v4.read_text())["request_version"], v4.VERSION)
            body = json.loads(request.data)
            self.assertNotIn("paper_comparison", body["generationConfig"]["responseSchema"]["properties"])
            self.assertIn(v4.VERSION, body["systemInstruction"]["parts"][0]["text"])
            return HTTPResponse(json.dumps(provider(self.value if value is None else value)).encode())
        opener = Mock(side_effect=opening)
        with patch("research.exploratory.build_opener", return_value=Mock(open=opener)):
            code, result = self.invoke(self.approved(report["input_key"]))
        opener.assert_called_once()
        self.assert_preserved()
        return code, result, report

    def invalid_draft(self):
        value = deepcopy(self.value)
        invalid_relation = deepcopy(value["semantic_relationships"][0])
        invalid_relation["explanation"]["claim_ids"] = ["C999", "E1", "C1", "C1"]
        value["semantic_relationships"].append(invalid_relation)
        wrong = deepcopy(value["opportunities"][0])
        wrong["question"] = "CONFIDENTIAL draft marker"
        wrong["unanswered"]["claim_ids"] = ["C888", "C777"]
        value["opportunities"].append(wrong)
        single = deepcopy(value["opportunities"][0]); single["question"] = "SYNTHETIC one-paper inference"
        single["relationship"]["claim_ids"] = single["relationship"]["claim_ids"][:1]
        value["opportunities"].append(single)
        value["opportunities"].append(deepcopy(value["opportunities"][0]))
        return value

    def test_paper_comparisons_preserve_every_original_claim_and_source_attribution(self):
        before = deepcopy(self.catalog)
        result = v4.validate_synthesis(self.value, self.catalog)
        self.assertEqual(before, self.catalog)
        self.assertEqual(len(result["paper_comparison"]), 4)
        original_ids = set()
        for section in result["paper_comparison"]:
            pid = section["paper_id"]
            self.assertEqual(section["assembly_origin"], v4.PAPER_ORIGIN)
            self.assertFalse(section["researcher_approved"])
            self.assertEqual(section["provenance"], self.catalog["papers"][pid]["provenance"])
            for source in section["source_claims"]:
                cid = source["claim_id"]; original_ids.add(cid)
                original = self.catalog["claims"][cid]
                self.assertEqual(original["paper_id"], pid)
                self.assertEqual(source["interpretation"], original["interpretation"])
                self.assertEqual(source["role"], original["role"])
                self.assertEqual(source["citation"]["evidence_ids"], original["evidence_ids"])
                for evidence in source["citation"]["supporting_evidence"]:
                    self.assertEqual(evidence, self.catalog["evidence"][evidence["evidence_id"]])
        self.assertEqual(original_ids, set(self.catalog["claims"]))

    def test_model_cannot_override_individual_paper_sections(self):
        self.assertNotIn("paper_comparison", v4.SCHEMA["properties"])
        bad = deepcopy(self.value); bad["paper_comparison"] = []
        with self.assertRaises(v1.ValidationIssue) as exc:
            v4.validate_synthesis(bad, self.catalog)
        self.assertEqual(exc.exception.category, "schema_extra_field")

    def test_cross_paper_evidence_requirements_are_preserved(self):
        value = deepcopy(self.value)
        value["opportunities"][0]["relationship"]["claim_ids"] = value["opportunities"][0]["relationship"]["claim_ids"][:1]
        with self.assertRaises(v1.ValidationIssue) as exc:
            v4.validate_synthesis(value, self.catalog)
        self.assertEqual(exc.exception.category, "cross_paper_support")

    def test_exhausted_preflight_still_constructs_request_but_live_execution_is_blocked(self):
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 18, "metadata_attempts": 0, "pdf_attempts": 5}))
        before = self.ledger_path.read_bytes()
        report = self.preflight()
        self.assertEqual(report["status"], "prepared_offline_allowance_exhausted")
        self.assertEqual(report["remaining_gemini_attempts"], 0)
        self.assertFalse(report["technically_ready"])
        self.assertEqual(report["readiness_blockers"], ["request_allowance_exhausted"])
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No exhausted calls")):
            code, blocked = self.invoke(self.approved(report["input_key"]))
        self.assertEqual(code, 2); self.assertEqual(blocked["http_attempts"], 0)
        self.assertEqual(self.ledger_path.read_bytes(), before)
        self.assertFalse(self.receipt_v4.exists())

    def test_successful_mock_reports_and_offline_cache_recovery(self):
        code, result, _ = self.run_mock()
        self.assertEqual(code, 0, result)
        saved = json.loads(Path(result["files"]["json"]).read_text(encoding="utf-8"))
        self.assertIs(validate_result(saved), v4)
        self.assertFalse(usable_analysis(saved)); self.assertFalse(saved["researcher_approved"])
        self.assertEqual(saved["paper_comparison_assembly"], v4.PAPER_ORIGIN)
        self.assertNotIn("paper_comparison", saved["model_response"])
        self.assertEqual(saved["synthesis"]["paper_comparison"], v4.paper_sections(self.catalog))
        html = Path(result["files"]["html"]).read_text(encoding="utf-8")
        self.assertIn("Provisional source analysis assembled by Python", html)
        for source in self.catalog["claims"].values():
            original = source["interpretation"]
            self.assertIn(original.get("text", original.get("question")), html)
        with ZipFile(result["files"]["excel"]) as archive:
            self.assertIsNone(archive.testzip())
            xml = "".join(archive.read(n).decode() for n in archive.namelist() if n.endswith(".xml"))
            self.assertIn(v4.PAPER_ORIGIN, xml)
            self.assertIn("Citation links", xml)
        before = {p: p.read_bytes() for p in [self.ledger_path, self.receipt_v4, self.receipt_v4.with_name("result.json"),
            *self.receipt_v4.parent.glob("cache/*.json"), *(Path(f) for f in result["files"].values())]}
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No HTTP for report")), \
                patch("research.exploratory.AttemptLedger", side_effect=AssertionError("No ledger for report")), \
                patch.dict(os.environ, {}, clear=True):
            code, recovered = self.invoke(["report"])
        self.assertEqual(code, 0, recovered)
        self.assertEqual(recovered["http_attempts"], 0)
        self.assertTrue(recovered["cache_hit"])
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)

    def test_invalid_response_is_quarantined_without_cache_or_report(self):
        draft = self.invalid_draft()
        code, failed, preflight = self.run_mock(draft)
        self.assertEqual(code, 2)
        self.assertEqual(failed["diagnostics"]["quarantine_status"], "saved")
        self.assertFalse((self.receipt_v4.parent / "cache").exists())
        self.assertFalse((self.root / "reports/automated-research").exists())
        path = self.receipt_v4.parent / "quarantine" / (preflight["input_key"] + ".json")
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], STATUS)
        self.assertEqual(record["structured_response"], draft)
        self.assertEqual(record["source_catalog"], self.catalog)
        self.assertFalse(record["researcher_approved"])
        self.assertLessEqual(path.stat().st_size, MAX_BYTES)
        self.assertNotIn("candidates", record)
        before = path.read_bytes(), self.ledger_path.read_bytes(), self.receipt_v4.read_bytes()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No repeat after quarantine")):
            code, blocked = self.invoke(self.approved(preflight["input_key"]))
        self.assertEqual(code, 2)
        self.assertEqual(before, (path.read_bytes(), self.ledger_path.read_bytes(), self.receipt_v4.read_bytes()))

    def test_offline_diagnosis_finds_multiple_invalid_refs_and_separates_portions(self):
        diagnosis = v4.diagnose(self.invalid_draft(), self.catalog)
        paths = {e["path"] for e in diagnosis["issues"]}
        self.assertIn("$.semantic_relationships[1].explanation.claim_ids[0]", paths)
        self.assertIn("$.semantic_relationships[1].explanation.claim_ids[1]", paths)
        self.assertIn("$.semantic_relationships[1].explanation.claim_ids[3]", paths)
        self.assertIn("$.opportunities[1].unanswered.claim_ids[0]", paths)
        self.assertIn("$.opportunities[1].unanswered.claim_ids[1]", paths)
        categories = {e["category"] for e in diagnosis["issues"]}
        self.assertIn("cross_paper_support", categories)
        self.assertIn("duplicate_question", categories)
        portions = {p["path"]: p["validation_status"] for p in diagnosis["portions"]}
        self.assertEqual(portions["$.semantic_relationships[0]"], "passes_local_checks_only")
        self.assertEqual(portions["$.opportunities[0]"], "passes_local_checks_only")
        self.assertEqual(portions["$.opportunities[1]"], "invalid")
        self.assertFalse(diagnosis["fully_valid_under_current_checks"])
        self.assertFalse(diagnosis["researcher_approved"])

    def test_private_inspection_preserves_draft_and_never_promotes_valid_portions(self):
        code, failed, preflight = self.run_mock(self.invalid_draft())
        self.assertEqual(code, 2)
        key = preflight["input_key"]
        original = (self.receipt_v4.parent / "quarantine" / (key + ".json")).read_bytes()
        ledger = self.ledger_path.read_bytes()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("Offline diagnosis")), \
                patch("research.exploratory.AttemptLedger", side_effect=AssertionError("No diagnostic reservations")), \
                patch("research.synthesis_v4.os.getenv", return_value=""):
            code, summary = self.invoke(["diagnose", "--quarantine-id", key])
            self.assertEqual(code, 0, summary)
            self.assertNotIn("private_inspection_file", summary)
            code, inspection = self.invoke(["inspect", "--quarantine-id", key])
        self.assertEqual(code, 0, inspection)
        private = json.loads(Path(inspection["private_inspection_file"]).read_text(encoding="utf-8"))
        self.assertEqual(private["status"], STATUS)
        self.assertIn("CONFIDENTIAL draft marker", json.dumps(private))
        self.assertFalse(inspection["cache_promoted"])
        self.assertFalse((self.receipt_v4.parent / "cache").exists())
        self.assertEqual(self.ledger_path.read_bytes(), ledger)
        self.assertEqual((self.receipt_v4.parent / "quarantine" / (key + ".json")).read_bytes(), original)
        with self.assertRaises(ProcessingError):
            export_result(private, self.root / "reports/invalid", excel=True)
        code, result = self.invoke(["report"])
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)

    def test_quarantine_storage_is_bounded_private_and_immutable(self):
        key = self.preflight()["input_key"]
        store = QuarantineStore(self.receipt_v4.parent / "quarantine", self.catalog, v4, key, "synthetic-research-key")
        diagnostics = {}
        store.capture({"text": "x" * MAX_BYTES}, diagnostics)
        self.assertEqual(diagnostics["quarantine_status"], "size_exceeded")
        store.capture({"text": "synthetic-research-key"}, diagnostics)
        self.assertEqual(diagnostics["quarantine_status"], "credential_excluded")
        store.capture({"text": "AIza" + "a" * 35}, diagnostics)
        self.assertEqual(diagnostics["quarantine_status"], "credential_excluded")
        self.assertFalse(store.directory.exists())
        store.capture(self.invalid_draft(), diagnostics)
        self.assertEqual(diagnostics["quarantine_status"], "saved")
        before = store.path(key).read_bytes()
        store.capture(self.value, diagnostics)
        self.assertEqual(diagnostics["quarantine_status"], "already_exists")
        self.assertEqual(before, store.path(key).read_bytes())
        with self.assertRaises(ProcessingError):
            store.path("../../.env")

    def test_credential_echo_is_not_written_to_quarantine(self):
        bad = deepcopy(self.value); bad["limitations"] = ["synthetic-research-key"]
        code, result, _ = self.run_mock(bad)
        self.assertEqual(code, 2)
        self.assertEqual(result["error_category"], "credential_echo")
        self.assertFalse((self.receipt_v4.parent / "quarantine").exists())

    def test_quarantine_write_failure_retains_original_validation_error_safely(self):
        with patch("research.synthesis_quarantine.write_private", side_effect=PermissionError("CONFIDENTIAL storage detail")):
            code, result, _ = self.run_mock(self.invalid_draft())
        self.assertEqual(code, 2)
        self.assertEqual(result["error_category"], "unknown_source_alias")
        self.assertEqual(result["diagnostics"]["quarantine_status"], "storage_failed")
        self.assertNotIn("CONFIDENTIAL storage detail", json.dumps(result))
        self.assertFalse((self.receipt_v4.parent / "cache").exists())

    def test_invalid_structure_is_not_archived_as_an_academic_failure(self):
        code, result, _ = self.run_mock({"semantic_relationships": [], "opportunities": []})
        self.assertEqual(code, 2)
        self.assertEqual(result["error_category"], "schema_missing_field")
        self.assertIsNone(result["diagnostics"]["academic_evidence_validation_succeeded"])
        self.assertFalse((self.receipt_v4.parent / "quarantine").exists())

    def test_corrupt_or_changed_quarantine_sources_fail_safely(self):
        code, failed, preflight = self.run_mock(self.invalid_draft())
        self.assertEqual(code, 2)
        key = preflight["input_key"]
        path = self.receipt_v4.parent / "quarantine" / (key + ".json")
        saved = json.loads(path.read_text(encoding="utf-8"))
        changed = deepcopy(saved); changed["structured_response"]["limitations"] = ["changed"]
        path.write_text(json.dumps(changed), encoding="utf-8")
        code, result = self.invoke(["diagnose", "--quarantine-id", key])
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)
        changed = deepcopy(saved); changed["source_catalog"]["warnings"].append("different snapshot")
        changed["source_catalog_sha256"] = signature(changed["source_catalog"])
        path.write_text(json.dumps(changed), encoding="utf-8")
        code, result = self.invoke(["inspect", "--quarantine-id", key])
        self.assertEqual(code, 2); self.assertEqual(result["http_attempts"], 0)

    def test_no_automatic_repair_or_cache_promotion_even_if_draft_now_passes_checks(self):
        key = self.preflight()["input_key"]
        store = QuarantineStore(self.receipt_v4.parent / "quarantine", self.catalog, v4, key)
        store.capture(self.value, {})
        summary = store.inspect(key)
        self.assertTrue(summary["fully_valid_under_current_checks"])
        self.assertFalse(summary["cache_promoted"])
        self.assertEqual(summary["status"], "quarantined_draft_only")
        self.assertFalse((self.receipt_v4.parent / "cache").exists())

    def test_tampered_deterministic_paper_section_cannot_be_exported(self):
        code, result, _ = self.run_mock()
        self.assertEqual(code, 0)
        saved = json.loads(Path(result["files"]["json"]).read_text(encoding="utf-8"))
        saved["synthesis"]["paper_comparison"][0]["source_claims"][0]["interpretation"]["text"] = "New unsupported conclusion"
        with self.assertRaises(ProcessingError):
            export_result(saved, self.root / "reports/tampered", excel=True)

    def test_cache_corruption_fails_without_quarantine_copy_or_replacement_request(self):
        code, result, _ = self.run_mock()
        self.assertEqual(code, 0)
        path = next(self.receipt_v4.parent.glob("cache/*.json"))
        cached = json.loads(path.read_text(encoding="utf-8"))
        cached["candidates"] = provider(self.invalid_draft())["candidates"]
        path.write_text(json.dumps(cached), encoding="utf-8")
        before = self.ledger_path.read_bytes()
        with patch("research.exploratory.build_opener", side_effect=AssertionError("No cache replacement")):
            code, failed = self.invoke(["report"])
        self.assertEqual(code, 2)
        self.assertEqual(failed["http_attempts"], 0)
        self.assertEqual(before, self.ledger_path.read_bytes())
        self.assertFalse((self.receipt_v4.parent / "quarantine").exists())

    def test_diagnostics_continue_after_structural_and_unknown_reference_errors(self):
        draft = self.invalid_draft()
        del draft["opportunities"][0]["methodology"]
        draft["opportunities"][0]["PRIVATE arbitrary key"] = "content must not appear in diagnostics"
        diagnosis = v4.diagnose(draft, self.catalog)
        self.assertGreater(len(diagnosis["issues"]), 4)
        self.assertNotIn("PRIVATE arbitrary key", json.dumps(diagnosis))
        self.assertNotIn("content must not appear", json.dumps(diagnosis))
        self.assertNotIn("CONFIDENTIAL draft marker", json.dumps(diagnosis))
        self.assertFalse(diagnosis["fully_valid_under_current_checks"])


if __name__ == "__main__":
    unittest.main()
