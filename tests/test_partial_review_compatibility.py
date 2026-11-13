"""Original v5 partial snapshots retain their exact pre-v5.1 diagnostics format."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analysis import citation_synthesis as v5
from analysis.exploratory import ValidationIssue, build_catalog
from analysis.external import read_document
from citation_fixtures import response
from minimal_fixtures import minimal_fixture
from processing.records import ProcessingError
from reporting.exploratory import validate_result
from research.partial_review import validate_partial
from research.synthesis_quarantine import signature


class PartialReviewCompatibilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        for target in ("socket.socket.connect", "research.exploratory.build_opener",
                       "processing.acquisition.PublicPDFDownloader.download"):
            guard = patch(target, side_effect=AssertionError("No external research requests"))
            guard.start()
            self.addCleanup(guard.stop)
        service = minimal_fixture(Path(temp.name))
        catalog = build_catalog(service.store, read_document(service.data_dir / "benchmark-papers.json"))
        raw = response(catalog)
        raw["opportunities"][0]["established"]["claim_ids"] = ["C999"]
        synthesis, diagnosis = v5.partial_synthesis(raw, catalog)
        # The exact four-field diagnostics representation accepted at f68c9db.
        diagnosis.pop("validation_rules_version")
        request_key = "a" * 64
        self.historical = {
            "version": v5.ORIGINAL_VERSION, "status": "partial_review_only", "execution_mode": "partial_review",
            "input_key": "partial-v5-" + signature([request_key, raw, catalog]),
            "original_request_key": request_key, "original_response": raw, "source_catalog": catalog,
            "synthesis": synthesis, "portion_diagnostics": diagnosis,
            "researcher_approved": False, "cache_promoted": False, "full_synthesis_validated": False,
            "human_review_status": "pending", "literature_verification_status": "not_performed",
            "source_aliases": v5.aliases(catalog), "citation_attachment": v5.CITATION_ORIGIN,
            "paper_comparison_assembly": v5.PAPER_ORIGIN, "http_attempts": 0,
        }

    def assertRejected(self, record):
        with self.assertRaises((ProcessingError, ValidationIssue)):
            validate_result(record)

    def test_historical_f68_partial_record_loads_without_migration_or_mutation(self):
        record = json.loads(json.dumps(self.historical))
        before = deepcopy(record)
        self.assertIs(validate_partial(record), v5)
        self.assertIs(validate_result(record), v5)
        self.assertEqual(record, before)
        self.assertNotIn("validation_rules_version", record["portion_diagnostics"])
        self.assertEqual(record["version"], v5.ORIGINAL_VERSION)

    def test_current_v51_record_still_loads(self):
        record = deepcopy(self.historical)
        record["version"] = v5.VERSION
        record["portion_diagnostics"]["validation_rules_version"] = v5.VALIDATION_RULES_VERSION
        self.assertIs(validate_result(record), v5)

    def test_current_v51_record_cannot_omit_rules_metadata(self):
        record = deepcopy(self.historical)
        record["version"] = v5.VERSION
        self.assertRejected(record)

    def test_historical_record_with_incorrect_rules_metadata_is_rejected(self):
        for rules in (None, "incorrect-rules"):
            with self.subTest(rules=rules):
                record = deepcopy(self.historical)
                record["portion_diagnostics"]["validation_rules_version"] = rules
                self.assertRejected(record)

    def test_other_missing_or_extra_diagnostic_fields_are_rejected(self):
        for field in self.historical["portion_diagnostics"]:
            with self.subTest(missing=field):
                record = deepcopy(self.historical)
                del record["portion_diagnostics"][field]
                self.assertRejected(record)
        record = deepcopy(self.historical)
        record["portion_diagnostics"]["unexpected_field"] = True
        self.assertRejected(record)

    def test_changed_validation_findings_and_portion_status_are_rejected(self):
        changes = (
            lambda d: d.update(issues=[]),
            lambda d: d.update(fully_valid_under_current_checks=True),
            lambda d: d.update(semantic_review="approved"),
            lambda d: d["portions"][0].update(validation_status="approved"),
        )
        for change in changes:
            with self.subTest(change=change):
                record = deepcopy(self.historical)
                change(record["portion_diagnostics"])
                self.assertRejected(record)

    def test_incorrect_stored_quotation_and_relationship_are_rejected(self):
        def change_quote(value):
            if isinstance(value, dict):
                if "quote" in value:
                    value["quote"] = "SYNTHETIC quotation not in the source."
                    return True
                return any(change_quote(item) for item in value.values())
            return isinstance(value, list) and any(change_quote(item) for item in value)
        record = deepcopy(self.historical)
        self.assertTrue(change_quote(record["synthesis"]))
        self.assertRejected(record)
        record = deepcopy(self.historical)
        record["synthesis"]["semantic_relationships"][0]["kind"] = "incorrect_relationship"
        self.assertRejected(record)
        record = deepcopy(self.historical)
        record["original_response"]["semantic_relationships"][0]["supporting_paper_ids"] = []
        self.assertRejected(record)

    def test_provenance_lineage_and_provisional_safeguards_are_unchanged(self):
        for field, value in (("source_aliases", {}), ("citation_attachment", "wrong-origin"),
                             ("paper_comparison_assembly", "wrong-origin"), ("input_key", "wrong-key"),
                             ("http_attempts", 1), ("cache_promoted", True),
                             ("researcher_approved", True), ("full_synthesis_validated", True)):
            with self.subTest(field=field):
                record = deepcopy(self.historical)
                record[field] = value
                self.assertRejected(record)

    def test_unknown_contract_does_not_get_historical_compatibility(self):
        record = deepcopy(self.historical)
        record["version"] = "unknown-contract"
        self.assertRejected(record)


if __name__ == "__main__":
    unittest.main()
