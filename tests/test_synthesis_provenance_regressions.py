"""Focused regression tests verifying recovery checkpoint binding, lookup error handling,
and model-facing operational metadata minimization in source-aware-synthesis-v5.
"""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from processing.records import ProcessingStore, ProcessingError, paper_from_dict, stable_id, digest
from analysis.paper import analysis_keys, analysis_segments
from analysis import citation_synthesis as v5


def _create_mock_paper_and_extraction(pid, title="Test Study", year=2025, extraction_ver="page-text-v2:pypdf:6.21.4"):
    # Create 2 pages each with 1200 characters to produce 2 segments with segment_chars=2000
    page1_text = ("Sample page 1 text for paper " + pid + ". Findings: AI improves decision speed. ") * 20
    page2_text = ("Sample page 2 text for paper " + pid + ". Limitations: Limited data sample observed. ") * 20
    pages = [
        {"page_number": 1, "text": page1_text},
        {"page_number": 2, "text": page2_text}
    ]
    content_hash = digest(json.dumps(pages, sort_keys=True).encode())
    paper_dict = {
        "title": title,
        "year": year,
        "authors": ["Author One", "Author Two"],
        "paper_id": pid,
        "doi": f"10.1000/{pid}",
        "content_hash": content_hash
    }
    extraction = {
        "paper_id": pid,
        "status": "extracted",
        "analysis_scope": "full_pdf_text",
        "extraction_version": extraction_ver,
        "content_hash": content_hash,
        "pages": pages,
        "warnings": []
    }
    return paper_dict, extraction


class SynthesisProvenanceRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.temp_dir.name)
        self.db_path = self.data_dir / "discovery.sqlite3"
        self.store = ProcessingStore(str(self.db_path), str(self.data_dir))

    def tearDown(self):
        self.temp_dir.cleanup()

    def _setup_two_segment_paper(self, pid="paper-test-1", title="Two Segment Study"):
        paper_dict, extraction = _create_mock_paper_and_extraction(pid, title=title)
        self.store.put("extraction", pid, extraction["extraction_version"], extraction["content_hash"], extraction)
        
        paper_obj = paper_from_dict(paper_dict)
        segment_chars = 2000
        contract_version = "individual-paper-v6"
        model = "gemini-3.5-flash-lite"
        profile = "flash-lite-minimal-v1"

        chunks = analysis_segments(paper_obj, extraction, segment_chars, contract_version)
        self.assertEqual(len(chunks), 2, "Expected exactly 2 chunks for this fixture")

        version, analysis_version, content_key = analysis_keys(
            paper_obj, extraction, chunks, segment_chars, model, profile, contract_version=contract_version
        )
        aid = "analysis-" + stable_id(pid, analysis_version, content_key)

        analysis = {
            "paper_id": pid,
            "paper": paper_dict,
            "analysis_id": aid,
            "model": model,
            "request_profile": profile,
            "prompt_version": contract_version,
            "source_analysis_contract": contract_version,
            "content_hash": extraction["content_hash"],
            "extraction_version": extraction["extraction_version"],
            "extraction_status": "extracted",
            "segments": len(chunks),
            "segment_chars": segment_chars,
            "status": "analyzed",
            "warnings": [],
            "research_objective": {"text": "Objective text", "evidence": [{"quote": "Sample page 1 text", "page_number": 1}]},
            "main_findings": [{"text": "Finding 1", "evidence": [{"quote": "Sample page 1 text", "page_number": 1}]}],
            "limitations": [{"text": "Limitation 1", "evidence": [{"quote": "Sample page 2 text", "page_number": 2}]}],
            "future_research": [],
            "gaps": []
        }

        # Put valid segment checkpoints in store
        valid_response = {
            "research_objective": {"text": "Objective text", "evidence": [{"quote": "Sample page 1 text", "page_number": 1}]},
            "main_findings": [],
            "limitations": [],
            "future_research": [],
            "gaps": []
        }
        for idx, chunk in enumerate(chunks):
            chunk_key = stable_id(content_key, idx, chunk)
            ck = {
                "paper_id": pid,
                "response": valid_response,
                "segment_number": idx + 1,
                "total_segments": len(chunks),
                "source_pdf_hash": extraction["content_hash"],
                "extraction_version": extraction["extraction_version"],
                "segment_chars": segment_chars,
                "page_fragments": [{k: f[k] for k in ("page_number", "start", "end")} for f in chunk]
            }
            self.store.put("analysis_segment", pid, version, chunk_key, ck)

        catalog = {
            "papers": {pid: deepcopy(paper_dict)},
            "claims": {
                "C1": {"claim_id": "C1", "paper_id": pid, "type": "main_findings", "text": "Finding 1", "evidence_ids": ["E1"]},
                "C2": {"claim_id": "C2", "paper_id": pid, "type": "limitations", "text": "Limitation 1", "evidence_ids": ["E2"]}
            },
            "evidence": {
                "E1": {"evidence_id": "E1", "claim_id": "C1", "paper_id": pid, "quote": "Sample page 1 text", "page_number": 1, "source_content_hash": extraction["content_hash"], "validation_status": "verified_quote"},
                "E2": {"evidence_id": "E2", "claim_id": "C2", "paper_id": pid, "quote": "Sample page 2 text", "page_number": 2, "source_content_hash": extraction["content_hash"], "validation_status": "verified_quote"}
            },
            "warnings": []
        }
        return paper_dict, extraction, analysis, catalog, version, content_key, chunks

    def test_a_unrelated_historical_checkpoint_excluded(self):
        """Test A: An older checkpoint contains a recovery event; newer analysis must not inherit it."""
        pid = "paper-test-a"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Inject an obsolete checkpoint with an older/different version key into the store
        obsolete_version = "individual-paper-v6:gemini-1.5-pro:page-text-v1"
        obsolete_key = "obsolete-historical-key-12345"
        self.store.put("analysis_segment", pid, obsolete_version, obsolete_key, {
            "paper_id": pid,
            "segment_number": 1,
            "total_segments": 1,
            "source_pdf_hash": "old-hash",
            "extraction_version": "page-text-v1",
            "recovery_audit": {
                "kind": "audited_segment_recovery_v1",
                "policy": "source-span-literal-prefix-v1",
                "capture_artifact_id": "failure-old-obsolete-capture"
            }
        })

        # Run from_analyses on current clean analysis
        adapted = v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        paper_res = adapted["papers"][pid]
        self.assertIsNone(paper_res["provenance"].get("kind"))
        self.assertNotIn("recovered_segments", paper_res["provenance"])

    def test_b_incorrect_segment_ownership_rejected(self):
        """Test B: A recovery record with incorrect segment number is rejected."""
        pid = "paper-test-b"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Corrupt segment 1 checkpoint to claim segment_number 99
        chunk_key_0 = stable_id(content_key, 0, chunks[0])
        ck_0 = self.store.get("analysis_segment", pid, version, chunk_key_0)
        ck_0["segment_number"] = 99
        ck_0["recovery_audit"] = {
            "kind": "audited_segment_recovery_v1",
            "policy": "source-span-literal-prefix-v1",
            "capture_artifact_id": "failure-test-b"
        }
        self.store.put("analysis_segment", pid, version, chunk_key_0, ck_0)

        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        self.assertIn("lineage does not match", str(ctx.exception).lower())

    def test_c_incorrect_extraction_version_rejected(self):
        """Test C: Checkpoint extraction_version mismatch fails closed."""
        pid = "paper-test-c"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Corrupt segment 1 checkpoint extraction_version
        chunk_key_0 = stable_id(content_key, 0, chunks[0])
        ck_0 = self.store.get("analysis_segment", pid, version, chunk_key_0)
        ck_0["extraction_version"] = "page-text-v0:unsupported"
        self.store.put("analysis_segment", pid, version, chunk_key_0, ck_0)

        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        self.assertIn("lineage does not match", str(ctx.exception).lower())

    def test_d_database_lookup_failure_fails_closed(self):
        """Test D: Storage exception raises explicit ProcessingError, never empty recovery."""
        pid = "paper-test-d"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        class BrokenStore:
            def get(self, kind, ident, version=None, content_hash=None):
                if kind == "analysis_segment":
                    raise sqlite3.OperationalError("Disk I/O failure or database locked")
                return extraction if kind == "extraction" else None

        broken_store = BrokenStore()
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [analysis], broken_store, synthetic=True)
        self.assertIn("storage lookup failed", str(ctx.exception).lower())
        self.assertIn("disk i/o failure", str(ctx.exception).lower())

    def test_e_valid_unrecovered_paper_handled_cleanly(self):
        """Test E: A paper genuinely having no recovery history succeeds without recovery markings."""
        pid = "paper-test-e"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        adapted = v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        paper_res = adapted["papers"][pid]
        self.assertIsNone(paper_res["provenance"].get("kind"))
        self.assertNotIn("recovered_segments", paper_res["provenance"])

    def test_f_valid_recovered_paper_preserves_lineage(self):
        """Test F: A valid recovered checkpoint attaches exact segment recovery provenance."""
        pid = "paper-test-f"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Attach valid recovery audit to segment 2
        chunk_key_1 = stable_id(content_key, 1, chunks[1])
        ck_1 = self.store.get("analysis_segment", pid, version, chunk_key_1)
        ck_1["recovery_audit"] = {
            "kind": "audited_segment_recovery_v1",
            "policy": "source-span-literal-prefix-v1",
            "capture_artifact_id": "failure-test-f-valid",
            "captured_response_sha256": "deadbeef" * 8,
            "original_execution_id": "exec-1234",
            "original_receipt_id": "receipt-5678",
            "authorized_by": "Researcher Test Auth",
            "imported_at": "2026-11-08T00:00:00Z",
            "canonicalizations_count": 3,
            "technical_validation_status": "passed",
            "researcher_approved": False
        }
        self.store.put("analysis_segment", pid, version, chunk_key_1, ck_1)

        adapted = v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        paper_res = adapted["papers"][pid]
        self.assertEqual(paper_res["provenance"]["kind"], "audited_segment_recovery")
        self.assertEqual(paper_res["provenance"]["validation_policy"], "source-span-literal-prefix-v1")
        self.assertEqual(len(paper_res["provenance"]["recovered_segments"]), 1)
        seg_rec = paper_res["provenance"]["recovered_segments"][0]
        self.assertEqual(seg_rec["segment_number"], 2)
        self.assertEqual(seg_rec["capture_artifact_id"], "failure-test-f-valid")
        self.assertEqual(seg_rec["canonicalizations_count"], 3)

    def test_g_conflicting_paper_ownership_in_recovery_rejected(self):
        """Test G: Recovery audit containing conflicting paper_id is rejected."""
        pid = "paper-test-g"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Attach recovery audit with conflicting paper_id
        chunk_key_0 = stable_id(content_key, 0, chunks[0])
        ck_0 = self.store.get("analysis_segment", pid, version, chunk_key_0)
        ck_0["recovery_audit"] = {
            "paper_id": "paper-DIFFERENT-CONFLICTING-ID",
            "kind": "audited_segment_recovery_v1",
            "policy": "source-span-literal-prefix-v1",
            "capture_artifact_id": "failure-test-g"
        }
        self.store.put("analysis_segment", pid, version, chunk_key_0, ck_0)

        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        self.assertIn("conflicting paper ownership", str(ctx.exception).lower())

    def test_model_facing_request_excludes_internal_operational_metadata(self):
        """Verify model-facing serialized request excludes operational IDs, auth names, timestamps, and hashes."""
        pid = "paper-test-wire"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        chunk_key_1 = stable_id(content_key, 1, chunks[1])
        ck_1 = self.store.get("analysis_segment", pid, version, chunk_key_1)
        ck_1["recovery_audit"] = {
            "kind": "audited_segment_recovery_v1",
            "policy": "source-span-literal-prefix-v1",
            "capture_artifact_id": "failure-secret-capture-id-9999",
            "captured_response_sha256": "secret_resp_hash_1111",
            "original_execution_id": "pilot-approval-secret-exec-2222",
            "original_receipt_id": "secret-receipt-id-3333",
            "authorized_by": "Researcher Jane Doe Explicit Auth",
            "imported_at": "2026-11-08T12:34:56.789Z",
            "canonicalizations_count": 5,
            "technical_validation_status": "passed",
            "researcher_approved": False
        }
        self.store.put("analysis_segment", pid, version, chunk_key_1, ck_1)

        adapted = v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        
        # 1. Verify LOCAL provenance retains complete audit detail
        local_seg = adapted["papers"][pid]["provenance"]["recovered_segments"][0]
        self.assertEqual(local_seg["capture_artifact_id"], "failure-secret-capture-id-9999")
        self.assertEqual(local_seg["authorized_by"], "Researcher Jane Doe Explicit Auth")
        self.assertEqual(local_seg["imported_at"], "2026-11-08T12:34:56.789Z")

        # 2. Verify MODEL-FACING request strips all internal operational details
        wire_cat = v5.request_catalog(adapted)
        wire_json = json.dumps(wire_cat)

        self.assertNotIn("failure-secret-capture-id-9999", wire_json)
        self.assertNotIn("secret_resp_hash_1111", wire_json)
        self.assertNotIn("pilot-approval-secret-exec-2222", wire_json)
        self.assertNotIn("secret-receipt-id-3333", wire_json)
        self.assertNotIn("Researcher Jane Doe Explicit Auth", wire_json)
        self.assertNotIn("2026-11-08T12:34:56.789Z", wire_json)
        self.assertNotIn("canonicalizations_count", wire_json)

        # 3. Verify MODEL-FACING request retains essential research context
        paper_wire = wire_cat["papers"]["P1"]
        prov = paper_wire["provenance"]
        self.assertEqual(prov["kind"], "audited_segment_recovery")
        self.assertEqual(prov["validation_policy"], "source-span-literal-prefix-v1")
        self.assertEqual(prov["recovered_segments"], [{
            "segment_number": 2,
            "policy": "source-span-literal-prefix-v1",
            "technical_validation_status": "passed",
            "researcher_approved": False
        }])
        self.assertEqual(paper_wire["title"], "Two Segment Study")
        self.assertIn("C1", wire_cat["claims"])
        self.assertIn("E1", wire_cat["evidence"])

    def test_paper_sections_report_export_preserves_local_provenance(self):
        """Verify validate_synthesis and paper_sections maintain full local provenance."""
        pid = "paper-test-sections"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        chunk_key_0 = stable_id(content_key, 0, chunks[0])
        ck_0 = self.store.get("analysis_segment", pid, version, chunk_key_0)
        ck_0["recovery_audit"] = {
            "kind": "audited_segment_recovery_v1",
            "policy": "source-span-exact-mapping-v1",
            "capture_artifact_id": "failure-audit-keep-local",
            "technical_validation_status": "passed",
            "researcher_approved": False
        }
        self.store.put("analysis_segment", pid, version, chunk_key_0, ck_0)

        adapted = v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        sections = v5.paper_sections(adapted)
        self.assertEqual(len(sections), 1)
        sec = sections[0]
        self.assertEqual(sec["paper_id"], pid)
        self.assertEqual(sec["provenance"]["recovered_segments"][0]["capture_artifact_id"], "failure-audit-keep-local")

    def _setup_single_segment_paper(self, pid="paper-single-1", title="Single Segment Study", put_checkpoint=True):
        page1_text = ("Sample single page text for paper " + pid + ". Findings: Fast processing. ") * 10
        pages = [{"page_number": 1, "text": page1_text}]
        content_hash = digest(json.dumps(pages, sort_keys=True).encode())
        paper_dict = {
            "title": title,
            "year": 2025,
            "authors": ["Solo Author"],
            "paper_id": pid,
            "doi": f"10.1000/{pid}",
            "content_hash": content_hash
        }
        extraction = {
            "paper_id": pid,
            "status": "extracted",
            "analysis_scope": "full_pdf_text",
            "extraction_version": "page-text-v2:pypdf:6.21.4",
            "content_hash": content_hash,
            "pages": pages,
            "warnings": []
        }
        self.store.put("extraction", pid, extraction["extraction_version"], extraction["content_hash"], extraction)
        
        paper_obj = paper_from_dict(paper_dict)
        segment_chars = 2000
        contract_version = "individual-paper-v6"
        model = "gemini-3.5-flash-lite"
        profile = "flash-lite-minimal-v1"
        chunks = analysis_segments(paper_obj, extraction, segment_chars, contract_version)
        self.assertEqual(len(chunks), 1)

        version, analysis_version, content_key = analysis_keys(
            paper_obj, extraction, chunks, segment_chars, model, profile, contract_version=contract_version
        )
        aid = "analysis-" + stable_id(pid, analysis_version, content_key)

        analysis = {
            "paper_id": pid,
            "paper": paper_dict,
            "analysis_id": aid,
            "model": model,
            "request_profile": profile,
            "prompt_version": contract_version,
            "source_analysis_contract": contract_version,
            "content_hash": extraction["content_hash"],
            "extraction_version": extraction["extraction_version"],
            "extraction_status": "extracted",
            "segments": 1,
            "segment_chars": segment_chars,
            "status": "analyzed",
            "warnings": [],
            "research_objective": {"text": "Objective", "evidence": [{"quote": "Sample single page text", "page_number": 1}]},
            "main_findings": [{"text": "Finding 1", "evidence": [{"quote": "Sample single page text", "page_number": 1}]}],
            "limitations": [],
            "future_research": [],
            "gaps": []
        }

        chunk_key_0 = stable_id(content_key, 0, chunks[0])
        ck_0 = {
            "paper_id": pid,
            "segment_number": 1,
            "total_segments": 1,
            "source_pdf_hash": extraction["content_hash"],
            "extraction_version": extraction["extraction_version"],
            "segment_chars": segment_chars,
            "page_fragments": [{"page_number": 1, "start": 0, "end": len(page1_text)}],
            "response": {"research_objective": {"text": "Objective", "evidence": [{"quote": "Sample single page text", "page_number": 1}]}, "main_findings": [], "limitations": [], "future_research": [], "gaps": []}
        }
        if put_checkpoint:
            self.store.put("analysis_segment", pid, version, chunk_key_0, ck_0)

        catalog = {
            "papers": {pid: {**paper_dict, "physical_pdf_pages": 1}},
            "claims": {
                f"claim-{pid}-mf": {
                    "claim_id": f"claim-{pid}-mf",
                    "paper_id": pid,
                    "type": "main_findings",
                    "role": "main_findings",
                    "text": "Finding 1",
                    "evidence_ids": [f"ev-{pid}-1"],
                    "source_validation_status": "verified",
                    "status": "saved_source_interpretation"
                }
            },
            "evidence": {
                f"ev-{pid}-1": {
                    "evidence_id": f"ev-{pid}-1",
                    "paper_id": pid,
                    "source_content_hash": extraction["content_hash"],
                    "page_number": 1,
                    "quote": "Sample single page text",
                    "validation_status": "verified_quote"
                }
            },
            "warnings": []
        }
        return paper_dict, extraction, analysis, catalog, version, content_key, chunks

    def test_h_missing_and_empty_analysis_id_rejected(self):
        """Test H: Missing, None, empty, or whitespace analysis_id is rejected."""
        pid = "paper-test-h"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Missing analysis_id
        bad_analysis = deepcopy(analysis)
        del bad_analysis["analysis_id"]
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("missing or empty analysis identity", str(ctx.exception).lower())

        # None analysis_id
        bad_analysis = deepcopy(analysis)
        bad_analysis["analysis_id"] = None
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("missing or empty analysis identity", str(ctx.exception).lower())

        # Empty analysis_id
        bad_analysis = deepcopy(analysis)
        bad_analysis["analysis_id"] = ""
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("missing or empty analysis identity", str(ctx.exception).lower())

        # Whitespace analysis_id
        bad_analysis = deepcopy(analysis)
        bad_analysis["analysis_id"] = "   "
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("missing or empty analysis identity", str(ctx.exception).lower())

    def test_i_malformed_and_incorrect_analysis_id_rejected(self):
        """Test I: Malformed analysis_id and canonically formatted but incorrect IDs are rejected."""
        pid = "paper-test-i"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Arbitrary custom string
        bad_analysis = deepcopy(analysis)
        bad_analysis["analysis_id"] = "custom-analysis-identifier"
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("malformed analysis identity", str(ctx.exception).lower())

        # Non-hex characters
        bad_analysis = deepcopy(analysis)
        bad_analysis["analysis_id"] = "analysis-" + "z" * 32
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("malformed analysis identity", str(ctx.exception).lower())

        # Wrong length
        bad_analysis = deepcopy(analysis)
        bad_analysis["analysis_id"] = "analysis-" + "0" * 31
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("malformed analysis identity", str(ctx.exception).lower())

        # Canonically formatted (32 hex) but wrong hash
        bad_analysis = deepcopy(analysis)
        bad_analysis["analysis_id"] = "analysis-" + "f" * 32
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("identity mismatch", str(ctx.exception).lower())

        # Canonical legitimate ID passes
        adapted = v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        self.assertIn(pid, adapted["papers"])

    def test_j_analysis_paper_ownership_mismatch_rejected(self):
        """Test J: Conflicting paper ownership between analysis record and paper dict is rejected."""
        pid = "paper-test-j"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_two_segment_paper(pid)

        # Mismatch in analysis["paper_id"]
        bad_analysis = deepcopy(analysis)
        bad_analysis["paper_id"] = "paper-OTHER-ID"
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("missing from provided analysis list", str(ctx.exception).lower())

        # Mismatch in analysis["paper"]["paper_id"]
        bad_analysis = deepcopy(analysis)
        bad_analysis["paper"]["paper_id"] = "paper-CONFLICTING-PAPER"
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog, [bad_analysis], self.store, synthetic=True)
        self.assertIn("conflicting paper ownership", str(ctx.exception).lower())

    def test_k_single_segment_paper_missing_checkpoint_rejected(self):
        """Test K: Missing required single-segment checkpoint causes explicit failure."""
        pid_clean = "paper-single-clean"
        _, _, analysis_clean, catalog_clean, _, _, _ = self._setup_single_segment_paper(pid_clean, put_checkpoint=True)
        adapted = v5.from_analyses(catalog_clean, [analysis_clean], self.store, synthetic=True)
        self.assertEqual(adapted["papers"][pid_clean]["provenance"]["origin"], "analyzed")

        pid_missing = "paper-single-missing"
        _, _, analysis_missing, catalog_missing, _, _, _ = self._setup_single_segment_paper(pid_missing, put_checkpoint=False)
        with self.assertRaises(ProcessingError) as ctx:
            v5.from_analyses(catalog_missing, [analysis_missing], self.store, synthetic=True)
        self.assertIn("missing analysis segment checkpoint", str(ctx.exception).lower())
        self.assertIn("segment 1/1", str(ctx.exception))

    def test_l_single_segment_paper_with_recovery_lineage_preserved(self):
        """Test L: Single-segment paper with audited segment recovery retains complete lineage."""
        pid = "paper-single-l"
        paper_dict, extraction, analysis, catalog, version, content_key, chunks = self._setup_single_segment_paper(pid, put_checkpoint=True)

        chunk_key_0 = stable_id(content_key, 0, chunks[0])
        ck_0 = self.store.get("analysis_segment", pid, version, chunk_key_0)
        ck_0["recovery_audit"] = {
            "kind": "audited_segment_recovery_v1",
            "policy": "source-span-literal-prefix-v1",
            "capture_artifact_id": "failure-single-seg-capture",
            "technical_validation_status": "passed",
            "researcher_approved": False
        }
        self.store.put("analysis_segment", pid, version, chunk_key_0, ck_0)

        adapted = v5.from_analyses(catalog, [analysis], self.store, synthetic=True)
        paper_prov = adapted["papers"][pid]["provenance"]
        self.assertEqual(paper_prov["kind"], "audited_segment_recovery")
        self.assertEqual(paper_prov["validation_policy"], "source-span-literal-prefix-v1")
        self.assertEqual(len(paper_prov["recovered_segments"]), 1)
        self.assertEqual(paper_prov["recovered_segments"][0]["segment_number"], 1)

    def test_m_hypothesis_loophole_unanswered_rejected(self):
        """Test M: In unanswered statements, basis 'hypothesis' is rejected even when citing valid findings."""
        from test_citation_reliability import CitationReliabilityTests
        from analysis.exploratory import ValidationIssue
        t = CitationReliabilityTests()
        t.setUp()
        try:
            val = deepcopy(t.value)

            # Empirical finding as unresolved hypothesis in unanswered -> rejected
            val1 = deepcopy(val)
            val1["opportunities"][0]["unanswered"] = {
                "text": "Hypothetical unresolved question from finding.",
                "claim_ids": [t.alias("P1", "main_findings")],
                "basis": "hypothesis"
            }
            with self.assertRaises(ValidationIssue) as ctx:
                v5.validate_synthesis(val1, t.catalog)
            self.assertEqual(ctx.exception.category, "claim_role_mismatch")

            # Limitation as unresolved hypothesis in unanswered -> rejected
            val2 = deepcopy(val)
            val2["opportunities"][0]["unanswered"] = {
                "text": "Hypothetical unresolved question from limitation.",
                "claim_ids": [t.alias("P1", "limitations")],
                "basis": "hypothesis"
            }
            with self.assertRaises(ValidationIssue) as ctx:
                v5.validate_synthesis(val2, t.catalog)
            self.assertEqual(ctx.exception.category, "claim_role_mismatch")
        finally:
            t.doCleanups()

    def test_n_hypothesis_loophole_research_objective_rejected(self):
        """Test N: Research objective cannot be relabeled under basis 'hypothesis' to bypass role checks."""
        from test_citation_reliability import CitationReliabilityTests
        from analysis.exploratory import ValidationIssue
        t = CitationReliabilityTests()
        t.setUp()
        try:
            val = deepcopy(t.value)

            # Relabel research_objective as hypothesis in relationship explanation
            rel = val["semantic_relationships"][0]
            rel["explanation"]["basis"] = "hypothesis"
            rel["explanation"]["claim_ids"] = [t.alias("P1", "research_objective"), t.alias("P2", "research_objective")]
            with self.assertRaises(ValidationIssue) as ctx:
                v5.validate_synthesis(val, t.catalog)
            self.assertEqual(ctx.exception.category, "claim_role_mismatch")
        finally:
            t.doCleanups()

    def test_o_genuinely_supported_hypothesis_in_potential_counterevidence_passes(self):
        """Test O: Genuinely supported hypothesis in potential_counterevidence passes validation."""
        from test_citation_reliability import CitationReliabilityTests
        t = CitationReliabilityTests()
        t.setUp()
        try:
            val = deepcopy(t.value)

            # Valid hypothesis in potential_counterevidence citing future_research
            ce = val["opportunities"][0]["potential_counterevidence"][0]
            ce.update(
                basis="hypothesis",
                claim_ids=[t.alias("P1", "future_research")],
                text="Theoretical counterargument grounded in cited future research."
            )
            res = v5.validate_synthesis(val, t.catalog)
            self.assertIsNotNone(res)
            opp = res["opportunities"][0]
            self.assertEqual(opp["potential_counterevidence"][0]["basis"], "hypothesis")
        finally:
            t.doCleanups()

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "data" / "research-sessions/source-0e1176f31119a2d05382fe27e5b92ecf/q/d680587ae69d08b70841d3ac6041c1b29347518c8aab4dc6702b74848c87b790.json").is_file(),
                         "Requires the local, gitignored Phase 4 quarantine record under data/research-sessions (absent on a clean clone).")
    def test_p_original_quarantined_synthesis_remains_rejected(self):
        """Test P: The original Phase 4 response, requested and rejected under source-aware-synthesis-v5 (original
        rules, git commit 1742604), is also rejected when re-checked under source-aware-synthesis-v5.1-rules."""
        from analysis.exploratory import ValidationIssue
        q_path = Path(__file__).resolve().parents[1] / "data" / "research-sessions/source-0e1176f31119a2d05382fe27e5b92ecf/q/d680587ae69d08b70841d3ac6041c1b29347518c8aab4dc6702b74848c87b790.json"
        self.assertTrue(q_path.is_file())
        q_data = json.loads(q_path.read_text(encoding="utf-8"))
        cat = q_data["source_catalog"]
        resp = q_data["structured_response"]

        with self.assertRaises(ValidationIssue):
            v5.validate_synthesis(resp, cat)

        diag = v5.diagnose(resp, cat)
        self.assertFalse(diag["fully_valid_under_current_checks"])
        self.assertEqual(len(diag["issues"]), 8)


if __name__ == "__main__":
    unittest.main()
