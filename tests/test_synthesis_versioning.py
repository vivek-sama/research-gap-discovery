"""source-aware-synthesis-v5.1: honest versioning of the current rules, and the two-paper schema constraint.

v5.1 is the instruction and source-role rules in force since a745f88 plus minItems 2 on
supporting_paper_ids. Records saved as the original v5 stay readable and keep their label.
SYNTHETIC fixtures only; no network. The provider is a local mock that records each wire body.
"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analysis import citation_synthesis as v5
from analysis.exploratory import ValidationIssue, build_catalog, check_schema
from analysis.external import read_document
from citation_fixtures import response
from execution_fixtures import authorization, authorize_mock
from minimal_fixtures import minimal_fixture
from processing.records import digest
from research.contracts import STRINGS
from research.session_execution import prepare_sources
from research.synthesis_quarantine import QuarantineStore
from research.workflow import build_run, export_run


def paper_ids_schema(schema):
    props = schema["properties"]
    return (props["semantic_relationships"]["items"]["properties"]["supporting_paper_ids"],
            props["opportunities"]["items"]["properties"]["supporting_paper_ids"])


class SynthesisVersioningTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = minimal_fixture(self.root)
        self.service.synthesis_contract = v5.VERSION
        self.sessions = self.service.sessions
        self.catalog = build_catalog(self.service.store, read_document(self.root / "data/benchmark-papers.json"))
        self.value = response(self.catalog)
        # The same guard as the reliability audit: no socket, real HTTP opener or PDF download can run.
        for target in ("socket.socket.connect", "research.exploratory.build_opener", "processing.acquisition.PublicPDFDownloader.download"):
            guard = patch(target, side_effect=AssertionError("No live provider or network call is permitted")); guard.start(); self.addCleanup(guard.stop)

    def session(self, contract=None):
        record = self.sessions.create({"title": "SYNTHETIC versioning session", "prompt": "Compare sensor limitations across independent test environments.",
                                       "specifications": self.sessions.index()["defaults"], "notes": ""})
        self.sessions.start(record["session_id"], {"revision": 1})
        current = self.sessions._get(record["session_id"])
        if contract is not None:
            current = {**current, "synthesis_contract": contract}
        return current

    def executed(self, value=None):
        current = self.session()
        calls, _, _ = authorize_mock(self.service, current, value=value or self.value)
        status = self.sessions.execution.execute(current, authorization(self.sessions.detail(current["session_id"])))
        return current, calls, status

    # --- the version and the schema -------------------------------------------------

    def test_version_and_rules_are_named(self):
        self.assertEqual(v5.VERSION, "source-aware-synthesis-v5.1")
        self.assertEqual(v5.VALIDATION_RULES_VERSION, "source-aware-synthesis-v5.1-rules")
        self.assertEqual(v5.READABLE_VERSIONS, ("source-aware-synthesis-v5.1", "source-aware-synthesis-v5"))
        self.assertEqual(v5.rules_label("source-aware-synthesis-v5"), "source-aware-synthesis-v5 original rules (git commit 1742604)")
        self.assertIsNone(v5.rules_label("exploratory-crosspaper-v4"))

    def test_v51_schema_requires_two_supporting_papers_in_both_places(self):
        for field in paper_ids_schema(v5.SCHEMA):
            self.assertEqual(field, {"type": "ARRAY", "items": {"type": "STRING"}, "minItems": 2})
        self.assertNotIn("minItems", STRINGS)  # the shared builder is unchanged for every other schema

    def test_wire_body_sent_for_a_v51_request_contains_the_constraint(self):
        current, calls, status = self.executed()
        self.assertEqual((status["state"], len(calls)), ("ready", 1))
        sent = calls[0]["generationConfig"]
        schema = sent.get("responseSchema") or sent.get("response_schema") or sent["responseJsonSchema"]
        for field in paper_ids_schema(schema):
            self.assertEqual(field.get("minItems"), 2)
        self.assertEqual(prepare_sources(self.service, current)["context"]["synthesis_contract"], v5.VERSION)

    def test_no_v5_authorization_or_cache_can_serve_a_v51_request(self):
        plan = prepare_sources(self.service, self.session())
        legacy_schema = deepcopy(plan["body"])
        config = legacy_schema["generationConfig"]
        schema = config.get("responseSchema") or config.get("response_schema") or config["responseJsonSchema"]
        for field in paper_ids_schema(schema):
            field.pop("minItems")
        # The same request without the constraint has a different identity, so approvals and cache entries bound to it do not match.
        self.assertNotEqual(digest(json.dumps(legacy_schema).encode()), plan["request_key"])
        self.assertNotEqual(plan["request_key"], "d680587ae69d08b70841d3ac6041c1b29347518c8aab4dc6702b74848c87b790")  # the Phase 4 v5 request
        # A legacy v5 session builds no request at all, so compatible() can reuse nothing for it.
        legacy = self.session(contract=v5.ORIGINAL_VERSION)
        blocked = prepare_sources(self.service, legacy)
        self.assertIsNone(blocked.get("request_key"))
        self.assertIn("source-aware-synthesis-v5", blocked["blockers"][0])
        self.assertIsNone(self.sessions.execution.compatible(legacy))

    # --- recording which rules judged an artifact ----------------------------------------

    def test_v51_result_and_diagnostics_record_the_rules_version(self):
        current, _, _ = self.executed()
        result = self.sessions.execution.result(self.sessions._get(current["session_id"]))["model_result"]
        self.assertEqual((result["version"], result["validation_rules_version"]), (v5.VERSION, v5.VALIDATION_RULES_VERSION))
        self.assertEqual(v5.diagnose(self.value, result["source_catalog"])["validation_rules_version"], v5.VALIDATION_RULES_VERSION)

    def test_quarantine_capture_records_rules_and_original_v5_records_still_load(self):
        store = QuarantineStore(self.root / "q", self.catalog, v5, "a" * 64)
        diagnostics = {}
        store.capture(self.value, diagnostics)
        self.assertEqual(diagnostics["quarantine_status"], "saved")
        record = store.load("a" * 64)
        self.assertEqual((record["request_version"], record["validation_rules_version"]), (v5.VERSION, v5.VALIDATION_RULES_VERSION))
        # A record written under the original v5 (no rules field, v5 request_version) is still readable as it was saved.
        original = {k: v for k, v in record.items() if k != "validation_rules_version"}
        original.update(request_version=v5.ORIGINAL_VERSION, input_key="b" * 64)
        (self.root / "q" / ("b" * 64 + ".json")).write_text(json.dumps(original), encoding="utf-8")
        loaded = QuarantineStore(self.root / "q", self.catalog, v5, "b" * 64).load("b" * 64)
        self.assertEqual((loaded["request_version"], loaded.get("validation_rules_version")), (v5.ORIGINAL_VERSION, None))
        # An unrelated version is still refused.
        original.update(request_version="exploratory-crosspaper-v4", input_key="c" * 64)
        (self.root / "q" / ("c" * 64 + ".json")).write_text(json.dumps(original), encoding="utf-8")
        with self.assertRaises(Exception):
            QuarantineStore(self.root / "q", self.catalog, v5, "c" * 64).load("c" * 64)

    # --- historical v5 records remain readable --------------------------------------------

    def test_stored_v5_record_renders_in_reports_and_the_dashboard_api(self):
        current, _, _ = self.executed()
        stored = deepcopy(self.sessions.execution.result(self.sessions._get(current["session_id"]))["model_result"])
        stored["version"] = v5.ORIGINAL_VERSION  # as saved before v5.1 existed
        stored.pop("validation_rules_version")
        run = build_run("SYNTHETIC v5 history", self.service.store, [], exploratory_result=stored, exploratory_catalog=stored["source_catalog"],
                        synthetic=True, max_verify=0, execution_provenance={"source_material": "stored_v5_record", "synthesis": "saved_v5", "verification": "not_run"})
        self.assertEqual((run["method_versions"]["synthesis"], run["method_versions"]["synthesis_validation_rules"]),
                         (v5.ORIGINAL_VERSION, "source-aware-synthesis-v5 original rules (git commit 1742604)"))
        # The dashboard library lists only runs whose papers carry the synthetic marker; exploratory catalog papers do not, so mark them here.
        for paper in run["papers"]:
            paper["publication_status"] = ["synthetic_fixture"]
        self.service.store.update_run(run)
        files = export_run(run, self.service.reports_dir / run["run_id"], excel=True, academic=True)
        html = Path(files["html"]).read_text(encoding="utf-8")
        self.assertIn("source-aware-synthesis-v5 original rules (git commit 1742604)", html)
        self.assertNotIn("source-aware-synthesis-v5.1", html)
        report = next(r for r in self.service.reports() if r["created_at"] == run["created_at"])
        document = self.service.report_view(report["report_id"])["document"]
        self.assertIn("source-aware-synthesis-v5 original rules (git commit 1742604)", json.dumps(document))

    def test_historical_v5_session_still_displays_but_cannot_run(self):
        legacy = self.session(contract=v5.ORIGINAL_VERSION)
        self.sessions._write({**self.sessions._get(legacy["session_id"]), "synthesis_contract": v5.ORIGINAL_VERSION}, legacy["revision"])
        detail = self.sessions.detail(legacy["session_id"])
        self.assertEqual((detail["synthesis_contract"], detail["session_id"]), (v5.ORIGINAL_VERSION, legacy["session_id"]))
        self.assertIn(legacy["session_id"], [s["session_id"] for s in self.sessions.index()["sessions"]])

    # --- the local check stays -----------------------------------------------------------------

    def test_single_paper_relationship_is_still_rejected_locally(self):
        value = deepcopy(self.value)
        value["semantic_relationships"][0]["supporting_paper_ids"] = value["semantic_relationships"][0]["supporting_paper_ids"][:1]
        check_schema(value, v5.SCHEMA)  # the local schema check does not enforce minItems ...
        with self.assertRaises(ValidationIssue):  # ... the citation rules still do
            v5.validate_synthesis(value, self.catalog)
        self.assertTrue(any("supporting_paper_ids" in i["path"] for i in v5.diagnose(value, self.catalog)["issues"]))


if __name__ == "__main__":
    unittest.main()
