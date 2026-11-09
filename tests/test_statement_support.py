"""Statement-to-evidence checks: the required negative cases and enforcement boundaries."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import unittest
from unittest.mock import Mock

from discovery.models import DiscoveryError
from processing.records import ProcessingError
from research.quality_benchmark import _support_statement, load
from verification import support as sup


CASES = {c["id"]: c for c in load("support_v1.json")["cases"]}


def statement(case_id):
    return _support_statement(CASES[case_id])


def answer(ref="S1", classification="SUPPORTED", explanation="SYNTHETIC reasoning.", unsupported=(), over=False, contra=False, context=False, examined=("E1",)):
    return {"statement_ref": ref, "classification": classification, "explanation": explanation, "unsupported_elements": list(unsupported),
            "overgeneralizes": over, "contradicts_evidence": contra, "needs_additional_context": context, "evidence_examined": list(examined)}


class Scripted:
    model = "scripted-verifier"

    def __init__(self, *rows):
        self.rows, self.calls = list(rows), []

    def generate(self, prompt_version, instruction, payload, schema, **kw):
        self.calls.append({"prompt_version": prompt_version, "instruction": instruction, "payload": payload, "schema": schema})
        value = self.rows.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def check(case_id, *rows):
    return sup.check_statements([statement(case_id)], Scripted(*rows))["results"][0]


class RequiredNegativeCases(unittest.TestCase):
    """The sixteen scenarios named in the assignment, in order."""

    def test_01_directly_supported(self):
        result = check("01-directly-supported", {"judgments": [answer()]})
        self.assertEqual(result["support_classification"], "SUPPORTED")
        self.assertEqual(result["review_disposition"], sup.NO_OBJECTION)
        self.assertEqual(result["deterministic_flags"], [])

    def test_02_partially_supported(self):
        result = check("02-partially-supported", {"judgments": [answer(classification="PARTIALLY_SUPPORTED", unsupported=["shortened training time"])]})
        self.assertEqual(result["support_classification"], "PARTIALLY_SUPPORTED")
        self.assertEqual(result["review_disposition"], sup.FLAGGED)
        self.assertEqual(result["unsupported_elements"], ["shortened training time"])

    def test_03_unsupported_is_blocked(self):
        result = check("03-unsupported", {"judgments": [answer(classification="UNSUPPORTED", unsupported=["fund returns"], over=True)]})
        self.assertEqual(result["support_classification"], "UNSUPPORTED")
        self.assertEqual(result["review_disposition"], sup.BLOCKED)
        self.assertFalse(result["automatic_academic_acceptance"])

    def test_04_contradicted_by_source(self):
        result = check("04-contradicted", {"judgments": [answer(classification="UNSUPPORTED", contra=True)]})
        self.assertTrue(result["contradicts_evidence"])
        self.assertEqual(result["review_disposition"], sup.BLOCKED)

    def test_05_correct_paper_wrong_passage(self):
        flags = {f["check"] for f in sup.deterministic_checks(statement("05-wrong-passage"))}
        self.assertIn("very_low_evidence_overlap", flags)

    def test_06_overstated_significance(self):
        self.assertIn("significance_not_reported_in_evidence", {f["check"] for f in sup.deterministic_checks(statement("06-overstates-significance"))})

    def test_07_correlation_as_causation(self):
        self.assertIn("causal_claim_without_causal_evidence", {f["check"] for f in sup.deterministic_checks(statement("07-correlation-as-causation"))})

    def test_08_simulated_as_realized(self):
        self.assertIn("qualification_omitted", {f["check"] for f in sup.deterministic_checks(statement("08-simulated-as-realized"))})

    def test_09_accuracy_as_financial_performance(self):
        result = check("09-accuracy-as-performance", {"judgments": [answer(classification="UNSUPPORTED", unsupported=["portfolio returns"])]})
        self.assertEqual(result["review_disposition"], sup.BLOCKED)
        flags = sup.deterministic_checks(statement("09-accuracy-as-performance"))
        self.assertIn("portfolio", " ".join(f["detail"] for f in flags))

    def test_10_omitted_methodological_qualification(self):
        self.assertIn("qualification_omitted", {f["check"] for f in sup.deterministic_checks(statement("10-omits-qualification"))})

    def test_11_multiple_papers_only_one_supports(self):
        self.assertIn("paper_without_statement_overlap", {f["check"] for f in sup.deterministic_checks(statement("11-only-one-paper-supports"))})

    def test_12_unrelated_statement_with_valid_citations_is_flagged_without_any_model(self):
        self.assertIn("very_low_evidence_overlap", {f["check"] for f in sup.deterministic_checks(statement("12-unrelated-statement"))})
        result = check("12-unrelated-statement", {"judgments": [answer()]})
        self.assertEqual(result["support_classification"], "UNCERTAIN")
        self.assertEqual(result["verifier_reported_classification"], "SUPPORTED")

    def test_13_requires_additional_source_context(self):
        result = check("13-needs-context", {"judgments": [answer(classification="UNCERTAIN", context=True)]})
        self.assertEqual(result["support_classification"], "UNCERTAIN")
        self.assertTrue(result["needs_additional_context"])
        self.assertEqual(result["review_disposition"], sup.FLAGGED)

    def test_14_malformed_verifier_output(self):
        bad = answer(); del bad["explanation"]
        result = check("14-malformed-verifier", {"judgments": [bad]})
        self.assertEqual(result["support_classification"], "UNCERTAIN")
        self.assertEqual(result["verification_status"], "malformed_verifier_output")

    def test_15_verifier_unavailable(self):
        for error in (ProcessingError("blocked"), DiscoveryError("provider down")):
            result = check("15-unavailable-verifier", error)
            self.assertEqual(result["support_classification"], "UNCERTAIN")
            self.assertEqual(result["verification_status"], "verifier_unavailable")

    def test_16_incorrect_support_for_contradictory_evidence_cannot_pass(self):
        result = check("16-verifier-wrongly-supports-contradiction", {"judgments": [answer()]})
        self.assertNotEqual(result["support_classification"], "SUPPORTED")
        self.assertEqual(result["verifier_reported_classification"], "SUPPORTED")
        self.assertEqual(result["disagreements"][0]["kind"], "deterministic_check_disagrees_with_verifier")
        self.assertEqual(result["human_academic_approval"], "pending")


class EnforcementTests(unittest.TestCase):
    def test_every_favorable_verifier_answer_still_needs_a_human(self):
        result = check("01-directly-supported", {"judgments": [answer()]})
        self.assertEqual(result["human_academic_approval"], "pending")
        self.assertTrue(result["model_judgment_is_provisional"])
        self.assertFalse(result["automatic_academic_acceptance"])

    def test_self_contradicting_support_is_lowered_and_preserved(self):
        cases = [(dict(contra=True), "UNSUPPORTED"), (dict(unsupported=["x"]), "PARTIALLY_SUPPORTED"), (dict(over=True), "PARTIALLY_SUPPORTED"), (dict(context=True), "UNCERTAIN"), (dict(examined=()), "UNCERTAIN")]
        for options, expected in cases:
            with self.subTest(options=options):
                result = check("01-directly-supported", {"judgments": [answer(**options)]})
                self.assertEqual(result["support_classification"], expected)
                self.assertEqual(result["verifier_reported_classification"], "SUPPORTED")
                self.assertTrue(result["disagreements"])

    def test_verifier_cannot_cite_evidence_it_was_not_given(self):
        result = check("01-directly-supported", {"judgments": [answer(examined=("E1", "E7"))]})
        self.assertEqual(result["verification_status"], "malformed_verifier_output")

    def test_python_can_only_lower_a_verifier_classification(self):
        rank = {"SUPPORTED": 3, "PARTIALLY_SUPPORTED": 2, "UNCERTAIN": 1, "UNSUPPORTED": 0}
        for classification in sup.CLASSIFICATIONS:
            result = check("03-unsupported", {"judgments": [answer(classification=classification)]})
            self.assertLessEqual(rank[result["support_classification"]], rank[classification])

    def test_statement_and_citations_are_never_changed(self):
        value = statement("03-unsupported"); before = deepcopy(value)
        report = sup.check_statements([value], Scripted({"judgments": [answer(classification="UNSUPPORTED", explanation="Replace this with a stronger quote.")]}))
        self.assertEqual(value, before)
        self.assertTrue(sup.preserved(report, [value]))
        self.assertEqual(report["results"][0]["statement_text"], before["statement_text"])

    def test_tampering_is_detected(self):
        value = statement("01-directly-supported")
        report = sup.check_statements([value], Scripted({"judgments": [answer()]}))
        report["results"][0]["statement_text"] = "A different sentence."
        self.assertFalse(sup.preserved(report, [value]))

    def test_schema_offers_no_way_to_supply_text_or_citations(self):
        fields = set(sup.SCHEMA["properties"]["judgments"]["items"]["properties"])
        self.assertFalse(fields & {"revised_statement", "quote", "quotation", "replacement", "citation", "claim_ids"})

    def test_duplicate_omitted_and_unknown_entries_record_no_judgment(self):
        a, b = statement("01-directly-supported"), statement("17-control-paraphrase-engineering")
        report = sup.check_statements([a, b], Scripted({"judgments": [answer(), answer(), answer("S9")]}))
        self.assertTrue(all(r["verification_status"] == "malformed_verifier_output" for r in report["results"]))
        self.assertEqual(report["status"], "partial")

    def test_failure_stops_further_requests(self):
        values = [statement("01-directly-supported")] * (sup.BATCH_SIZE + 1)
        values = [dict(v, statement_id=f"s{i}") for i, v in enumerate(values)]
        model = Scripted(ProcessingError("Allowance exhausted."), {"judgments": []})
        report = sup.check_statements(values, model)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(report["counts"]["UNCERTAIN"], len(values))

    def test_wrong_shape_is_a_failure(self):
        self.assertEqual(check("01-directly-supported", ["not", "an", "object"])["verification_status"], "verifier_unavailable")

    def test_results_carry_the_required_fields(self):
        result = check("11-only-one-paper-supports", {"judgments": [answer(classification="PARTIALLY_SUPPORTED", examined=("E1", "E2"))]})
        for field in ("support_classification", "explanation", "unsupported_elements", "overgeneralizes", "contradicts_evidence", "needs_additional_context",
                      "source_identifiers_examined", "reviewer_model", "verification_status", "paper_ids", "page_references", "claim_ids"):
            self.assertIn(field, result)
        self.assertEqual(result["reviewer_model"], "scripted-verifier")

    def test_a_blocked_statement_marks_its_owner(self):
        report = sup.check_statements([dict(statement("03-unsupported"), owner_id="opp-1")], Scripted({"judgments": [answer(classification="UNSUPPORTED")]}))
        self.assertTrue(sup.summarize_by_owner(report)["opp-1"]["blocked"])


class IndependenceTests(unittest.TestCase):
    def request(self):
        return sup.support_request([statement("11-only-one-paper-supports")])

    def test_payload_contains_only_statement_evidence_and_qualifications(self):
        _, _, payload, _ = self.request()
        self.assertEqual(set(payload), {"statements"})
        self.assertEqual(set(payload["statements"][0]), {"statement_ref", "statement", "statement_basis", "evidence", "methodological_qualifications"})

    def test_internal_identifiers_are_hidden(self):
        text = json.dumps(self.request()[2])
        self.assertNotIn("evidence-", text)
        self.assertNotIn("claim-", text)

    def test_instruction_does_not_ask_it_to_defend_the_synthesis(self):
        instruction = self.request()[1]
        self.assertIn("Disagree whenever the evidence warrants it", instruction)
        self.assertIn("did not write", instruction)
        self.assertNotIn("defend", instruction.casefold())

    def test_all_named_error_types_are_in_the_instruction(self):
        instruction = self.request()[1]
        for phrase in ("association presented as causation", "simulated or backtested", "prediction accuracy", "statistical significance", "methodological qualification", "only some of them support it"):
            self.assertIn(phrase, instruction)

    def test_module_has_no_field_specific_vocabulary_in_checks(self):
        source = Path(sup.__file__).read_text(encoding="utf-8").casefold()
        for term in ("venture", "startup", "founder", "investor", "radiology", "bankrupt"):
            self.assertNotIn(term, source, term)


class DeterministicCheckTests(unittest.TestCase):
    def flags(self, text, quote, basis="empirical_finding", field="established"):
        value = sup.make_statement("$", field, text, basis, None, ["c"], [{"evidence_id": "e", "claim_id": "c", "claim_role": "main_findings", "paper_id": "p", "paper_title": "t", "paper_year": 2024, "page_number": 1, "quote": quote, "local_context": None}])
        return {f["check"] for f in sup.deterministic_checks(value)}

    def test_faithful_statements_raise_no_high_flags(self):
        self.assertFalse(self.flags("Cracking increased with load.", "Cracking increased with load in all specimens.") & sup.HIGH)

    def test_numbers_must_appear_in_the_evidence(self):
        self.assertIn("unsupported_number", self.flags("Yields rose 40 percent.", "Yields rose substantially."))

    def test_randomized_design_permits_causal_language(self):
        self.assertNotIn("causal_claim_without_causal_evidence", self.flags("Training caused fewer errors.", "In a randomized experiment, training caused fewer errors."))

    def test_nonsignificant_evidence_is_caught(self):
        self.assertIn("evidence_reports_nonsignificance", self.flags("The effect was significant.", "The effect was not statistically significant."))

    def test_hypotheses_are_not_held_to_assertion_checks(self):
        self.assertEqual(self.flags("Exposure may cause drift of 12 units.", "Exposure and drift were measured in the study.", basis="hypothesis") & sup.HIGH, set())

    def test_accurate_negative_statement_is_not_flagged(self):
        self.assertNotIn("evidence_negates_statement", self.flags("The drug did not reduce mortality.", "The drug did not reduce mortality."))


class LoopholeRegressionTests(unittest.TestCase):
    def test_long_statements_are_checked_in_full(self):
        value = statement("01-directly-supported")
        value["statement_text"] = "SYNTHETIC opening clause. " * 200 + "Unsupported final assertion."
        payload = sup.support_request([value])[2]
        self.assertTrue(payload["statements"][0]["statement"].endswith("Unsupported final assertion."))

    def test_contradiction_reported_with_partial_support_is_lowered(self):
        result = check("02-partially-supported", {"judgments": [answer(classification="PARTIALLY_SUPPORTED", contra=True)]})
        self.assertEqual(result["support_classification"], "UNSUPPORTED")
        self.assertEqual(result["verifier_reported_classification"], "PARTIALLY_SUPPORTED")
