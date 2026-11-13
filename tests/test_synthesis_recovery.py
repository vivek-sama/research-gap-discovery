"""Offline correction replay, provenance and exports; disposable synthetic sources only."""

from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from analysis import exploratory_crosspaper as v4
from analysis.exploratory import ValidationIssue
from processing.records import ProcessingError, digest
from reporting.exploratory import validate_result, export_result
from research.exploratory import request_body
from research.model_test import FLASH_LITE_PROFILE, wire_body
from research.synthesis_quarantine import QuarantineStore, signature
from research import synthesis_recovery as recovery
import test_synthesis_v4 as fixtures


class RecoveryTests(TestCase):
    def setUp(self):
        fixtures.V4Tests.setUp(self)
        self.original = deepcopy(self.value)
        self.original["opportunities"][0]["established"]["claim_ids"] = ["C999"]
        self.key = digest(json.dumps(wire_body(request_body(self.catalog, contract=v4), FLASH_LITE_PROFILE)).encode())
        self.quarantine = QuarantineStore(self.root / "data/synthesis-v4/quarantine", self.catalog, v4, self.key)
        self.quarantine.capture(self.original, {})
        self.record = self.quarantine.load(self.key)
        self.original_bytes = self.quarantine.path(self.key).read_bytes()
        self.ledger_path.write_text(json.dumps({"gemini_attempts": 18, "pdf_attempts": 5, "metadata_attempts": 0}))
        self.evaluation = self.root / "data/v4-evaluation-1/allowance.json"
        self.evaluation.parent.mkdir(parents=True)
        self.evaluation.write_text('{"gemini_attempts":1}')
        self.ledgers = {p: p.read_bytes() for p in (self.ledger_path, self.evaluation)}
        self.plan = {"request_version": v4.VERSION, "source_catalog_sha256": self.record["source_catalog_sha256"],
            "original_response_sha256": self.record["response_sha256"], "changes": [{
                "path": "$.opportunities[0].established", "original": deepcopy(self.original["opportunities"][0]["established"]),
                "replacement": deepcopy(self.value["opportunities"][0]["established"]),
                "rationale": "SYNTHETIC correction: remove unknown alias and retain original valid source citation."}],
            "external_verification_leads": [{"title": "SYNTHETIC externally supplied study", "year": 2025,
                "publication": "SYNTHETIC journal", "doi": "10.1234/synthetic", "url": "https://example.org/study",
                "relevance": "SYNTHETIC possible overlap; not reviewed.", "opportunity_indexes": [0], "status": recovery.LEAD_STATUS}]}

    def corrected(self):
        return recovery.make_result(self.record, self.plan)

    def test_original_and_catalog_preserved_and_corrections_have_own_identity(self):
        before = deepcopy(self.catalog)
        result = self.corrected()
        self.assertIs(validate_result(result), v4)
        self.assertEqual(before, self.catalog)
        self.assertEqual(self.original_bytes, self.quarantine.path(self.key).read_bytes())
        self.assertEqual(result["correction_record"]["original_response"], self.original)
        self.assertEqual(result["correction_record"]["changes"], self.plan["changes"])
        self.assertNotEqual(result["input_key"], self.key)
        self.assertTrue(result["input_key"].startswith("corrected-v4-"))
        self.assertNotIn("model_response", result)
        self.assertEqual(result["execution_mode"], "offline_correction")
        self.assertFalse(result["researcher_approved"])
        self.assertEqual(result["correction_record"]["correction_acceptance"], "pending")
        self.assertFalse(result["cache_promoted"])
        with self.assertRaises(ProcessingError):
            export_result(result, self.root / "wrong-gemini-export")

    def test_claim_aliases_attach_exact_original_evidence_without_reordering(self):
        shuffled = deepcopy(self.record)
        shuffled["source_catalog"]["claims"] = dict(reversed(list(self.catalog["claims"].items())))
        result = recovery.make_result(shuffled, self.plan)
        self.assertEqual(result["source_aliases"], v4.aliases(self.catalog))
        for section in result["synthesis"]["paper_comparison"]:
            for source in section["source_claims"]:
                original = self.catalog["claims"][source["claim_id"]]
                self.assertEqual(source["citation"]["evidence_ids"], original["evidence_ids"])
                for e in source["citation"]["supporting_evidence"]:
                    self.assertEqual(e, self.catalog["evidence"][e["evidence_id"]])

    def test_unknown_duplicate_and_single_paper_claims_still_rejected(self):
        refs = self.value["opportunities"][0]["relationship"]["claim_ids"]
        for bad in (["C999"], [refs[0], refs[0]], [refs[0]]):
            plan = deepcopy(self.plan)
            plan["changes"].append({"path": "$.opportunities[0].relationship.claim_ids",
                "original": refs, "replacement": bad, "rationale": "SYNTHETIC invalid reference test."})
            with self.assertRaises(ValidationIssue):
                recovery.make_result(self.record, plan)

    def test_wrong_paper_scope_remains_rejected(self):
        result = self.corrected()
        scope = result["synthesis"]["opportunities"][0]["supporting_paper_ids"]
        outside = next(a for a, cid in v4.aliases(self.catalog)["claims"].items()
            if self.catalog["claims"][cid]["paper_id"] not in scope)
        plan = deepcopy(self.plan)
        plan["changes"][0]["replacement"]["claim_ids"] = [outside]
        with self.assertRaises(ValidationIssue) as caught:
            recovery.make_result(self.record, plan)
        self.assertEqual(caught.exception.category, "opportunity_paper_scope")

    def test_unsupported_novelty_is_rejected_and_semantic_checks_not_claimed(self):
        plan = deepcopy(self.plan)
        plan["changes"][0]["replacement"]["text"] = "No prior research exists."
        with self.assertRaises(ValidationIssue):
            recovery.make_result(self.record, plan)
        self.assertIn("do not establish semantic correctness", " ".join(self.corrected()["warnings"]))

    def test_before_values_rationales_overlapping_paths_and_digests_enforced(self):
        for field in ("original_response_sha256", "source_catalog_sha256", "request_version"):
            plan = deepcopy(self.plan); plan[field] = "tampered"
            with self.assertRaises(ProcessingError): recovery.make_result(self.record, plan)
        for field, value in (("original", {}), ("rationale", ""), ("path", "$.opportunities[99].established")):
            plan = deepcopy(self.plan); plan["changes"][0][field] = value
            with self.assertRaises(ProcessingError): recovery.make_result(self.record, plan)
        plan = deepcopy(self.plan); plan["changes"].append(deepcopy(plan["changes"][0]))
        with self.assertRaises(ProcessingError): recovery.make_result(self.record, plan)

    def test_modified_history_attachments_and_approval_fail_export_validation(self):
        result = self.corrected()
        mutations = [("researcher_approved", True), ("derived_id", self.key), ("input_key", self.key),
            ("execution_mode", "live"), ("cache_promoted", True), ("requested_model", "gemini-test")]
        for field, value in mutations:
            changed = deepcopy(result); changed[field] = value
            with self.assertRaises(ProcessingError): validate_result(changed)
        changed = deepcopy(result); changed["correction_record"]["changes"][0]["rationale"] += " altered"
        with self.assertRaises(ProcessingError): validate_result(changed)
        changed = deepcopy(result); changed["synthesis"]["paper_comparison"][0]["source_claims"][0]["citation"]["supporting_evidence"][0]["quote"] += " altered"
        with self.assertRaises(ProcessingError): validate_result(changed)

    def test_external_leads_cannot_become_completed_searches(self):
        plan = deepcopy(self.plan); plan["external_verification_leads"][0]["status"] = "verified_full_text"
        with self.assertRaises(ProcessingError): recovery.make_result(self.record, plan)
        plan = deepcopy(self.plan); plan["external_verification_leads"][0]["search_log"] = {"fabricated": True}
        with self.assertRaises(ProcessingError): recovery.make_result(self.record, plan)

    def test_complete_offline_recovery_reports_no_network_no_cache_and_no_ledger_changes(self):
        with patch("socket.socket", side_effect=AssertionError("No sockets")), \
                patch("discovery.transport.Transport.request", side_effect=AssertionError("No providers")), \
                patch("research.exploratory.build_opener", side_effect=AssertionError("No HTTP initialization")):
            summary = recovery.recover(self.root, self.key, self.plan)
        self.assertEqual(summary["real_http_requests"], 0)
        self.assertFalse(summary["researcher_approved"])
        from pathlib import Path
        run = json.loads(Path(summary["files"]["json"]).read_text(encoding="utf-8"))
        self.assertIn(recovery.LABEL, run["execution_notice"])
        self.assertEqual(run["external_verification_leads"], self.plan["external_verification_leads"])
        self.assertFalse(run["contains_simulated_results"])
        for verification in run["verification"].values():
            self.assertEqual(verification["status"], "uncertain")
            self.assertEqual(verification["coverage"]["operations"], [])
        for ranking in run["rankings"]:
            self.assertEqual(ranking["human_review_status"], "pending")
            self.assertEqual(len(ranking["scores"]), 4)
        html = Path(summary["files"]["html"]).read_text(encoding="utf-8")
        self.assertIn("Original Gemini wording", html)
        self.assertIn("externally supplied study", html)
        self.assertIn("not confirmed answers", html)
        with ZipFile(summary["files"]["excel"]) as workbook:
            self.assertIsNone(workbook.testzip())
            listing = workbook.read("xl/workbook.xml").decode()
            self.assertIn("Correction history", listing)
            self.assertIn("External verification leads", listing)
        for path, before in self.ledgers.items(): self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.original_bytes, self.quarantine.path(self.key).read_bytes())
        self.assertFalse((self.root / "data/synthesis-v4/cache").exists())
        verification_plan = json.loads(Path(summary["verification_plan"]).read_text())
        self.assertEqual(verification_plan["status"], "prepared_only_not_authorized_or_executed")
        with self.assertRaises(FileExistsError): recovery.recover(self.root, self.key, self.plan)
        with patch.object(recovery, "ROOT", self.root), redirect_stdout(StringIO()):
            self.assertEqual(recovery.main(["inspect", "--derived-id", summary["derived_id"]]), 0)
            self.assertEqual(recovery.main(["report", "--derived-id", summary["derived_id"]]), 0)

    def test_corrupt_or_changed_original_blocks_recovery(self):
        record = json.loads(self.original_bytes)
        record["structured_response"]["limitations"].append("SYNTHETIC tamper")
        self.quarantine.path(self.key).write_text(json.dumps(record))
        with self.assertRaises(ProcessingError): recovery.recover(self.root, self.key, self.plan)
