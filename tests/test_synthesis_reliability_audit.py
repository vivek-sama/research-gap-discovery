"""Targeted reliability audit tests for V5 cross-paper synthesis.

Covers all 14 Section 10 verification dimensions using deterministic mocked responses.
"""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from analysis import citation_synthesis as v5
from analysis.exploratory import build_catalog, ValidationIssue
from analysis.external import read_document
from citation_fixtures import response
from minimal_fixtures import minimal_fixture
from execution_fixtures import authorize_mock, authorization
from processing.records import ProcessingStore
from research.independent_pilot import Pilot
from research.session_execution import prepare_sources
from research.synthesis_quarantine import QuarantineStore

# Tests 12, 13, 15 and 16 use the researcher's local, gitignored pilot data. Paths resolve from the
# repository root, not the working directory, and the tests skip on a clean clone without that data.
LOCAL_DATA = Path(__file__).resolve().parents[1] / "data"
PILOT_ID = "pilot-d5a6472d7ce14dd28f66a8659dda08af"
PHASE4_QUARANTINE = LOCAL_DATA / "research-sessions/source-0e1176f31119a2d05382fe27e5b92ecf/q/d680587ae69d08b70841d3ac6041c1b29347518c8aab4dc6702b74848c87b790.json"
needs_local_pilot = unittest.skipUnless((LOCAL_DATA / "discovery.sqlite3").is_file(),
    "Requires the local, gitignored five-paper pilot database data/discovery.sqlite3 (absent on a clean clone).")
needs_phase4_quarantine = unittest.skipUnless(PHASE4_QUARANTINE.is_file(),
    "Requires the local, gitignored Phase 4 quarantine record under data/research-sessions (absent on a clean clone).")


def local_pilot(test):
    """The five-paper pilot opened on a private temporary copy of the local data.

    ProcessingStore and the pilot's ResearchService always open their database writable, so the
    original is never given a connection: only discovery.sqlite3 (with any -wal/-shm sidecars),
    discovery.json and the five selected papers' PDFs are copied, read-only, into a temporary directory.
    """
    temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    test.addCleanup(temp.cleanup)
    copy = Path(temp.name)
    for name in ("discovery.sqlite3", "discovery.sqlite3-wal", "discovery.sqlite3-shm", "discovery.json"):
        if (LOCAL_DATA / name).is_file():
            shutil.copy2(LOCAL_DATA / name, copy / name)
    store = ProcessingStore(copy / "discovery.sqlite3", copy)
    pilot = Pilot(store, PILOT_ID, analysis_contract="individual-paper-v6")
    for pid in pilot.record()["selected"]:
        relative = store.get("acquisition", pid)["pdf_path"]
        (copy / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LOCAL_DATA / relative, copy / relative)
    return pilot


class SynthesisReliabilityAuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = minimal_fixture(self.root)
        self.service.synthesis_contract = v5.VERSION
        self.sessions = self.service.sessions
        self.catalog = build_catalog(self.service.store, read_document(self.root / "data/benchmark-papers.json"))
        self.value = response(self.catalog)

        # Ensure zero network calls
        for target in ("socket.socket.connect", "research.exploratory.build_opener", "processing.acquisition.PublicPDFDownloader.download"):
            guard = patch(target, side_effect=AssertionError("No network allowed"))
            guard.start()
            self.addCleanup(guard.stop)

    def alias(self, paper, role):
        m = v5.aliases(self.catalog)
        available = [(a, self.catalog["claims"][c]) for a, c in m["claims"].items() if self.catalog["claims"][c]["paper_id"] == m["papers"][paper]]
        return next((a for a, c in available if c["role"] == role), next((a for a, c in available if role == "future_research" and c["role"] == "gaps"), None))

    def test_01_valid_cross_paper_relationships(self):
        """1. Valid cross-paper relationships spanning at least two papers pass."""
        result = v5.validate_synthesis(self.value, self.catalog)
        self.assertGreaterEqual(len(result["semantic_relationships"]), 1)
        rel = result["semantic_relationships"][0]
        self.assertGreaterEqual(len(rel["supporting_paper_ids"]), 2)
        self.assertEqual(rel["semantic_review"], v5.SEMANTIC_STATUS)

    def test_02_relationships_citing_only_one_paper(self):
        """2. Relationships declaring only one paper or citing one paper fail."""
        # Case A: Declaring only one paper in supporting_paper_ids
        val_single_decl = deepcopy(self.value)
        val_single_decl["semantic_relationships"][0]["supporting_paper_ids"] = ["P1"]
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(val_single_decl, self.catalog)
        self.assertEqual(exc.exception.category, "reference_bounds")

        # Case B: Declaring two papers but explanation only cites claims from one
        val_single_cite = deepcopy(self.value)
        val_single_cite["semantic_relationships"][0]["supporting_paper_ids"] = ["P1", "P2"]
        val_single_cite["semantic_relationships"][0]["explanation"]["claim_ids"] = [self.alias("P1", "main_findings")]
        with self.assertRaises(ValidationIssue) as exc2:
            v5.validate_synthesis(val_single_cite, self.catalog)
        self.assertEqual(exc2.exception.category, "declared_paper_support")

    def test_03_correct_and_incorrect_claim_roles(self):
        """3. Correct and incorrect claim roles strictly enforced per BASES."""
        # empirical_finding citing limitations -> fails
        val = deepcopy(self.value)
        val["opportunities"][0]["established"]["claim_ids"] = [self.alias("P1", "limitations")]
        val["opportunities"][0]["established"]["basis"] = "empirical_finding"
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(val, self.catalog)
        self.assertEqual(exc.exception.category, "claim_role_mismatch")

        # research_objective citing gaps -> fails (the exact failure observed in live Gemini synthesis!)
        val_obj = deepcopy(self.value)
        val_obj["opportunities"][0]["unanswered"]["claim_ids"] = [self.alias("P1", "gaps")]
        val_obj["opportunities"][0]["unanswered"]["basis"] = "research_objective"
        with self.assertRaises(ValidationIssue) as exc2:
            v5.validate_synthesis(val_obj, self.catalog)
        self.assertEqual(exc2.exception.category, "claim_role_mismatch")

        # source_limitation citing gaps -> passes!
        val_valid_gap = deepcopy(self.value)
        val_valid_gap["opportunities"][0]["unanswered"]["claim_ids"] = [self.alias("P1", "gaps")]
        val_valid_gap["opportunities"][0]["unanswered"]["basis"] = "source_limitation"
        res = v5.validate_synthesis(val_valid_gap, self.catalog)
        self.assertIsNotNone(res)

    def test_04_valid_research_opportunities(self):
        """4. Valid research opportunities pass validation and attach evidence."""
        result = v5.validate_synthesis(self.value, self.catalog)
        self.assertEqual(len(result["opportunities"]), 3)
        for opp in result["opportunities"]:
            self.assertIn("opportunity_id", opp)
            self.assertEqual(opp["human_review_status"], "pending")
            self.assertEqual(opp["literature_verification_status"], "not_performed")

    def test_05_invalid_opportunity_evidence(self):
        """5. Opportunity relationship with only objective claims fails."""
        val = deepcopy(self.value)
        # Set relationship claims to only research_objective
        val["opportunities"][0]["relationship"]["claim_ids"] = [
            self.alias("P1", "research_objective"),
            self.alias("P2", "research_objective")
        ]
        val["opportunities"][0]["relationship"]["basis"] = "research_objective"
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(val, self.catalog)
        self.assertEqual(exc.exception.category, "objective_only_cross_paper_support")

    def test_06_paper_scope_mismatches(self):
        """6. Opportunity citing claim outside declared boundary fails."""
        val = deepcopy(self.value)
        # Opportunity declared on P1, P2; counterevidence cites P3
        val["opportunities"][0]["supporting_paper_ids"] = ["P1", "P2"]
        val["opportunities"][0]["potential_counterevidence"] = [{
            "text": "Counterevidence from outside declared scope",
            "claim_ids": [self.alias("P3", "limitations")],
            "basis": "source_limitation"
        }]
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(val, self.catalog)
        self.assertEqual(exc.exception.category, "opportunity_paper_scope")

    def test_07_missing_claim_identifiers(self):
        """7. Missing/empty claim identifiers rejected."""
        val = deepcopy(self.value)
        val["opportunities"][0]["established"]["claim_ids"] = []
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(val, self.catalog)
        self.assertEqual(exc.exception.category, "reference_bounds")

    def test_08_fabricated_claim_identifiers(self):
        """8. Fabricated claim identifiers like C999 rejected."""
        val = deepcopy(self.value)
        val["opportunities"][0]["established"]["claim_ids"] = ["C999"]
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(val, self.catalog)
        self.assertEqual(exc.exception.category, "unknown_source_alias")

    def test_09_insufficient_evidence_omission_allowed(self):
        """9. Insufficient evidence: fewer relationships/opportunities allowed without padding."""
        val = deepcopy(self.value)
        # 1 relationship and 1 opportunity is permitted by schema
        val["semantic_relationships"] = val["semantic_relationships"][:1]
        val["opportunities"] = val["opportunities"][:1]
        result = v5.validate_synthesis(val, self.catalog)
        self.assertEqual(len(result["semantic_relationships"]), 1)
        self.assertEqual(len(result["opportunities"]), 1)

    def test_10_preservation_of_original_source_provenance(self):
        """10. Preservation of original source provenance, page numbers, and quotes."""
        result = v5.validate_synthesis(self.value, self.catalog)
        self.assertEqual(result["paper_comparison"][0]["assembly_origin"], v5.PAPER_ORIGIN)
        # Verify evidence passages match catalog exactly
        for opp in result["opportunities"]:
            for e in opp["relationship"]["supporting_evidence"]:
                cat_e = self.catalog["evidence"][e["evidence_id"]]
                self.assertEqual(e["quote"], cat_e["quote"])
                self.assertEqual(e["page_number"], cat_e["page_number"])
                self.assertEqual(e["source_content_hash"], cat_e["source_content_hash"])

    def test_11_rejection_of_unsupported_novelty_claims(self):
        """11. Rejection of unsupported novelty claims where enforced by contract."""
        val = deepcopy(self.value)
        val["opportunities"][0]["question"] = "This is the first paper to prove that AI creates novel insights."
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(val, self.catalog)
        self.assertEqual(exc.exception.category, "unverified_novelty")

    @needs_local_pilot
    def test_12_five_paper_synthesis_request_size_ceiling(self):
        """12. Five-paper synthesis request size is strictly below 180,000 bytes with headroom."""
        pilot = local_pilot(self)
        service = pilot._service()
        session = {**pilot._session_fields(), "synthesis_contract": v5.VERSION}
        plan = prepare_sources(service, session)
        request_bytes = plan["request_bytes"]
        self.assertLess(request_bytes, 180_000, f"Request size {request_bytes} exceeds 180,000 ceiling")
        self.assertGreater(180_000 - request_bytes, 10_000, f"Headroom {180000 - request_bytes} is under 10KB")

    @needs_phase4_quarantine
    def test_13_quarantine_behavior_and_regression_fixture(self):
        """13. The original Phase 4 v5 quarantined response is loaded and, re-checked under
        source-aware-synthesis-v5.1-rules, still fails and exhibits all 8 issues."""
        q_path = PHASE4_QUARANTINE
        self.assertTrue(q_path.is_file(), "Quarantine fixture must exist")
        q_data = json.loads(q_path.read_text(encoding="utf-8"))
        cat = q_data["source_catalog"]
        resp = q_data["structured_response"]

        # 1. validate_synthesis must reject the quarantined response
        with self.assertRaises(ValidationIssue):
            v5.validate_synthesis(resp, cat)

        # 2. diagnose must find all 8 issues
        diag = v5.diagnose(resp, cat)
        self.assertFalse(diag["fully_valid_under_current_checks"])
        self.assertEqual(len(diag["issues"]), 8)

        # 3. partial_synthesis finds exactly 3 passing relationships
        part, p_diag = v5.partial_synthesis(resp, cat)
        self.assertEqual(len(part["semantic_relationships"]), 3)
        self.assertEqual(len(part["opportunities"]), 0)

    def test_14_successful_validated_synthesis_persistence(self):
        """14. Mock execution with valid response transitions session to ready and persists."""
        record = self.sessions.create({
            "title": "SYNTHETIC Valid V5 Session",
            "prompt": "Compare sensor limitations across independent test environments.",
            "specifications": self.sessions.index()["defaults"],
            "notes": "Testing persistence"
        })
        self.sessions.start(record["session_id"], {"revision": 1})
        current = self.sessions._get(record["session_id"])
        calls, ledger, _ = authorize_mock(self.service, current, value=self.value)
        status = self.sessions.execution.execute(current, authorization(self.sessions.detail(record["session_id"])))
        self.assertEqual(status["state"], "ready")
        self.assertEqual(len(calls), 1)
        detail = self.sessions.detail(record["session_id"])
        self.assertEqual(len(detail["questions"]), 3)
        self.assertEqual(detail["status"], "saved_provisional")
        self.assertEqual(detail["execution"]["state"], "ready")

    @needs_local_pilot
    def test_15_safe_author_name_normalization_and_preservation(self):
        """15. Safe author normalization preserves legitimate names and fixes only verified Vismara artifact."""
        # 1. Test verified Vismara paper normalization
        pilot = local_pilot(self)
        service = pilot._service()
        session = {**pilot._session_fields(), "synthesis_contract": v5.VERSION}
        plan = prepare_sources(service, session)
        catalog = plan["catalog"]

        vismara_pid = "paper-5d80c954e51dff6ecd495e4cfa76d861"
        vismara = catalog["papers"][vismara_pid]
        self.assertEqual(vismara["authors"], ["Silvio Vismara", "Gresa Latifi", "Leonard Meinzinger", "Alexander Pass"])
        self.assertEqual(vismara["original_authors"], ["Silvio Vismara A", "Gresa Latifi", "Leonard Meinzinger", "Alexander Pass"])
        self.assertTrue(vismara["author_normalization"]["applied"])
        self.assertEqual(vismara["author_normalization"]["source"], "verified_publisher_record")
        self.assertEqual(vismara["author_normalization"]["doi"], "10.1016/j.irfa.2025.104748")

        # 2. Test that edge-case names on non-target papers are NEVER modified
        mock_analyses = [
            {
                "paper_id": "paper-synthetic-test",
                "paper": {
                    "title": "SYNTHETIC Author Edge Cases",
                    "year": 2025,
                    "authors": [
                        "David A",                # Legitimate trailing initial
                        "Carlos A",               # Legitimate trailing initial
                        "Synthetic Author A",     # Trailing initial
                        "Renata Paola Dameri",    # Multi-part name
                        "Ludwig van Beethoven",   # Multi-part name with particle
                        "John Smith Jr.",         # Name suffix
                        "Martin Luther King III", # Roman numeral suffix
                        "J. K. Rowling",          # Punctuation
                        "A.-B. C",                # Hyphen and periods
                        "François Müller",        # Diacritics
                        "José García"             # Diacritics
                    ]
                },
                "status": "analyzed",
                "analysis_id": "analysis-" + "0" * 32,
                "analysis_scope": "full_pdf_text",
                "extraction_status": "extracted",
                "content_hash": "dummy",
                "main_findings": [],
                "limitations": [],
                "future_research": [],
                "gaps": []
            }
        ]
        mock_cat = {"papers": {a["paper_id"]: {**a["paper"], "paper_id": a["paper_id"]} for a in mock_analyses}, "claims": {}, "evidence": {}, "warnings": []}
        adapted = v5.from_analyses(mock_cat, mock_analyses, None, synthetic=True)
        adapted_paper = adapted["papers"]["paper-synthetic-test"]
        # All author names must be preserved verbatim
        self.assertEqual(adapted_paper["authors"], [
            "David A",
            "Carlos A",
            "Synthetic Author A",
            "Renata Paola Dameri",
            "Ludwig van Beethoven",
            "John Smith Jr.",
            "Martin Luther King III",
            "J. K. Rowling",
            "A.-B. C",
            "François Müller",
            "José García"
        ])
        self.assertNotIn("author_normalization", adapted_paper)

    @needs_local_pilot
    def test_16_complete_recovery_provenance_all_five_papers(self):
        """16. Complete recovery provenance is preserved and disclosed for all five pilot papers."""
        pilot = local_pilot(self)
        service = pilot._service()
        session = {**pilot._session_fields(), "synthesis_contract": v5.VERSION}
        plan = prepare_sources(service, session)
        catalog = plan["catalog"]

        p1_alphavc = catalog["papers"]["paper-13fb7f89f820773cc9c3d337ea40414c"]
        p2_perazzo = catalog["papers"]["paper-1c0a8ff08a2e17299bf5b581de4571e6"]
        p3_vismara = catalog["papers"]["paper-5d80c954e51dff6ecd495e4cfa76d861"]
        p4_bai_zhao = catalog["papers"]["paper-701f37ab0f28bf2fa83723585089ac2d"]
        p5_setty = catalog["papers"]["paper-9650c7a259eaa22d9f40f2c40bef4720"]

        # AlphaVC: Segment 2 recovered with source-span-literal-prefix-v1
        self.assertEqual(p1_alphavc["provenance"]["kind"], "audited_segment_recovery")
        self.assertEqual(p1_alphavc["provenance"]["validation_policy"], "source-span-literal-prefix-v1")
        self.assertEqual(len(p1_alphavc["provenance"]["recovered_segments"]), 1)
        self.assertEqual(p1_alphavc["provenance"]["recovered_segments"][0]["segment_number"], 2)
        self.assertEqual(p1_alphavc["provenance"]["recovered_segments"][0]["capture_artifact_id"], "failure-8231e93d0251493589d332f759066db1")

        # Perazzo: Single-paper recovery with source-span-literal-prefix-v1
        self.assertEqual(p2_perazzo["provenance"]["kind"], "audited_gemini_recovery")
        self.assertEqual(p2_perazzo["provenance"]["validation_policy"], "source-span-literal-prefix-v1")
        self.assertEqual(p2_perazzo["provenance"]["capture_artifact_id"], "failure-82bb3802f3614393a1cc15b690b59105")

        # Vismara: Segment 1 recovered with source-span-exact-mapping-v1
        self.assertEqual(p3_vismara["provenance"]["kind"], "audited_segment_recovery")
        self.assertEqual(p3_vismara["provenance"]["validation_policy"], "source-span-exact-mapping-v1")
        self.assertEqual(len(p3_vismara["provenance"]["recovered_segments"]), 1)
        self.assertEqual(p3_vismara["provenance"]["recovered_segments"][0]["segment_number"], 1)
        self.assertEqual(p3_vismara["provenance"]["recovered_segments"][0]["capture_artifact_id"], "failure-85b35f1a87994dbe94b187678b9a1490")

        # Bai/Zhao: Unrecovered single segment
        self.assertIsNone(p4_bai_zhao["provenance"].get("kind"))
        self.assertNotIn("recovered_segments", p4_bai_zhao["provenance"])

        # Setty: Segment 2 recovered with source-span-literal-prefix-v1
        self.assertEqual(p5_setty["provenance"]["kind"], "audited_segment_recovery")
        self.assertEqual(p5_setty["provenance"]["validation_policy"], "source-span-literal-prefix-v1")
        self.assertEqual(len(p5_setty["provenance"]["recovered_segments"]), 1)
        self.assertEqual(p5_setty["provenance"]["recovered_segments"][0]["segment_number"], 2)
        self.assertEqual(p5_setty["provenance"]["recovered_segments"][0]["capture_artifact_id"], "failure-b2f2014f139c43619365e3614280e9cc")

        # Ensure no cross-contamination of recovery policies or artifact IDs
        all_artifacts = [
            p1_alphavc["provenance"]["recovered_segments"][0]["capture_artifact_id"],
            p2_perazzo["provenance"]["capture_artifact_id"],
            p3_vismara["provenance"]["recovered_segments"][0]["capture_artifact_id"],
            p5_setty["provenance"]["recovered_segments"][0]["capture_artifact_id"]
        ]
        self.assertEqual(len(all_artifacts), len(set(all_artifacts)))

        # Verify model-facing wire projection excludes internal operational metadata for all 5 papers
        wire_cat = v5.request_catalog(catalog)
        wire_str = json.dumps(wire_cat)
        for art_id in all_artifacts:
            self.assertNotIn(art_id, wire_str, f"Internal capture ID {art_id} must not enter model wire request")
        self.assertNotIn("authorized_by", wire_str)
        self.assertNotIn("imported_at", wire_str)
        self.assertNotIn("original_execution_id", wire_str)
        self.assertNotIn("original_receipt_id", wire_str)
        self.assertNotIn("captured_response_sha256", wire_str)

        # But model-facing summary is retained
        for p_alias in ("P1", "P3", "P5"):
            self.assertEqual(wire_cat["papers"][p_alias]["provenance"]["kind"], "audited_segment_recovery")
            self.assertTrue(len(wire_cat["papers"][p_alias]["provenance"]["recovered_segments"]) >= 1)
        self.assertEqual(wire_cat["papers"]["P2"]["provenance"]["kind"], "audited_gemini_recovery")
        self.assertIsNone(wire_cat["papers"]["P4"]["provenance"].get("kind"))


if __name__ == "__main__":
    unittest.main()
