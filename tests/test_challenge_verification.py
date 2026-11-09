"""Challenge verification: independence, older literature, evidence tiers and honest statuses."""
from copy import deepcopy
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import Mock

from discovery.models import DiscoveryError, Paper
from processing.records import ProcessingError, ProcessingStore
from research.ranking import score
from verification import challenge as chal


QUESTION = "SYNTHETIC Does automated triage shorten referral times in rural clinics?"
ABSTRACT = "SYNTHETIC automated triage shortened referral times in rural clinics across three regions."
QUOTE = "automated triage shortened referral times"
PAGE = "SYNTHETIC page text. The controlled study found automated triage reduced referral delay by nine days overall."
PAGE_QUOTE = "automated triage reduced referral delay"


def candidate(**extra):
    return {"candidate_id": "citation-v5-synthetic", "question": QUESTION, "verification_queries": ["synthesis suggested search"],
            "rationale": "PRIVATE SYNTHESIS RATIONALE", "claim_ids": ["claim-secret"], **extra}


def plan_response(count=6):
    return {"queries": [{"facet": chal.FACETS[i % len(chal.FACETS)], "query": f"synthetic challenge query {i}"} for i in range(count)]}


def plan(count=6):
    return chal.build_query_plan(candidate(), plan_response(count), model="scripted")


def study(title="SYNTHETIC study", year=2023, abstract=ABSTRACT, doi="10.9999/s1", **kw):
    return Paper(title, year, authors=["Synthetic Author"], abstract=abstract, doi=doi, **kw)


def source_of(paper, *, scope=None, pages=(), verified=False):
    return {"paper_id": "paper-" + re.sub(r"\W", "", paper.doi or paper.title), "paper": paper.to_dict(), "abstract": paper.abstract, "claims": [], "evidence": [],
            "pages": list(pages), "scope": scope or ("abstract_only" if paper.abstract else "metadata_only"), "identity_verified": verified}


def raw(ref="S1", relationship="direct_answer", same="yes", quote=QUOTE, page=0, rationale="Addresses the outcome.", **extra):
    return {"ref": ref, "relationship": relationship, "same_outcome": same, "same_population_or_setting": "yes", "rationale": rationale,
            "scope_checks": [{"dimension": "outcome", "question_constraint": "referral times", "study_scope": "referral times", "alignment": "same"}],
            "evidence": [{"quote": quote, "page_number": page}], **extra}


class FixtureSource:
    name = "offline"

    def __init__(self, papers=(), fail=False):
        self.papers, self.fail, self.log, self.queries = list(papers), fail, [], []

    def search(self, query):
        self.queries.append(query)
        if self.fail:
            raise DiscoveryError("synthetic provider failure")
        return deepcopy(self.papers)


COVERAGE = {"completed": 6, "failed": 0, "queries_executed": ["a", "b", "c"], "facets_executed": ["x", "y", "z"]}


class IndependentQueryTests(unittest.TestCase):
    def test_query_step_receives_only_the_question(self):
        _, instruction, payload, _ = chal.query_request(candidate())
        self.assertEqual(set(payload), {"research_question", "maximum_queries"})
        text = str(payload)
        for secret in ("PRIVATE SYNTHESIS RATIONALE", "claim-secret", "synthesis suggested search"):
            self.assertNotIn(secret, text)

    def test_instruction_seeks_to_invalidate_the_gap(self):
        _, instruction, _, _ = chal.query_request(candidate())
        self.assertIn("Assume it may already have been answered", instruction)
        self.assertIn("Do not try to show that the question is open", instruction)
        for facet in chal.FACETS:
            self.assertIn(facet.split("_")[0], instruction)

    def test_queries_copied_from_the_synthesis_are_rejected(self):
        response = {"queries": [{"facet": "exact_conceptual_match", "query": "Synthesis Suggested Search"}, {"facet": "same_outcome", "query": "independent wording"}]}
        result = chal.build_query_plan(candidate(), response)
        self.assertEqual([q["query"] for q in result["queries"]], ["independent wording"])
        self.assertEqual(result["rejected_queries"][0]["reason"], "duplicates_a_synthesis_suggested_query")

    def test_plan_spreads_across_facets_before_repeating_one(self):
        rows = [{"facet": "same_outcome", "query": f"same outcome {i}"} for i in range(6)] + [{"facet": "earlier_foundational_work", "query": "older work"}, {"facet": "contradicting_evidence", "query": "contrary work"}]
        result = chal.build_query_plan(candidate(), {"queries": rows}, max_queries=3)
        self.assertEqual(set(result["facets_covered"]), {"same_outcome", "earlier_foundational_work", "contradicting_evidence"})

    def test_plan_is_auditable(self):
        result = plan()
        self.assertEqual(result["prompt_version"], chal.QUERY_PROMPT_VERSION)
        self.assertEqual(result["independence"]["synthesis_suggested_queries_used"], 0)
        self.assertFalse(result["independence"]["synthesis_rationale_shared"])

    def test_operator_queries_and_bad_shapes_are_refused(self):
        response = {"queries": [{"facet": "same_outcome", "query": "a AND b"}, {"facet": "not_a_facet", "query": "valid words"}]}
        with self.assertRaises(ProcessingError):
            chal.build_query_plan(candidate(), response)
        with self.assertRaises(ProcessingError):
            chal.build_query_plan(candidate(), ["wrong"])


class OlderLiteratureTests(unittest.TestCase):
    def test_no_year_floor_by_default(self):
        result = chal.search_challenge(plan(1), [FixtureSource([study(year=1998)])])
        self.assertEqual([p["year"] for p in result["papers"]], [1998])
        self.assertIsNone(result["coverage"]["date_constraint"])
        self.assertEqual(result["coverage"]["earliest_year"], 1998)

    def test_explicit_constraint_is_honored_and_recorded(self):
        papers = [study(year=2010, doi="10.9999/a"), study(year=2022, doi="10.9999/b")]
        result = chal.search_challenge(plan(1), [FixtureSource(papers)], date_constraint={"from": 2020})
        self.assertEqual([p["year"] for p in result["papers"]], [2022])
        self.assertEqual(result["coverage"]["date_constraint"], {"from": 2020, "to": None})

    def test_invalid_constraints_are_rejected(self):
        for value in ({"from": 2024, "to": 2020}, {"from": "2020"}, {"since": 2020}):
            with self.assertRaises(ProcessingError):
                chal.normalize_dates(value)

    def test_clients_can_search_without_a_lower_bound(self):
        from discovery.clients import OpenAlex, SemanticScholar
        self.assertEqual(OpenAlex(None, start_year=None, end_year=2026).years, "to_publication_date:2026-12-31")
        transport = Mock(); transport.request.return_value = {"data": []}
        SemanticScholar(transport, start_year=None, end_year=2026).search("words")
        self.assertEqual(transport.request.call_args.kwargs["params"]["year"], "-2026")

    def test_existing_client_year_filters_are_unchanged(self):
        from discovery.clients import OpenAlex
        self.assertEqual(OpenAlex(None, start_year=2020, end_year=2026).years, "from_publication_date:2020-01-01,to_publication_date:2026-12-31")


class SearchTests(unittest.TestCase):
    def test_failures_are_recorded(self):
        result = chal.search_challenge(plan(2), [FixtureSource(fail=True)])
        self.assertEqual(result["coverage"]["failed"], 2)
        self.assertEqual(result["papers"], [])

    def test_alternative_terminology_hits_are_not_crowded_out(self):
        class ByQuery:
            name = "offline"; log = []
            def search(self, query):
                if query.endswith("0"):
                    return [study(f"SYNTHETIC first query {i}", doi=f"10.9999/f{i}") for i in range(5)]
                return [study("SYNTHETIC synonym hit", doi="10.9999/syn")]
        result = chal.search_challenge(plan(2), [ByQuery()])
        selected = [p["title"] for p in result["papers"] if p["paper_id"] in result["order"][:2]]
        self.assertIn("SYNTHETIC synonym hit", selected)

    def test_found_by_records_the_query_and_facet(self):
        result = chal.search_challenge(plan(1), [FixtureSource([study()])])
        row = next(iter(result["found_by"].values()))[0]
        self.assertEqual(row["facet"], "exact_conceptual_match")


class EvidenceTierTests(unittest.TestCase):
    def tier(self, source, value):
        return chal.assess_study(value, source)

    def test_abstract_quote_is_abstract_level_and_provisional(self):
        item = self.tier(source_of(study()), raw())
        self.assertEqual(item["evidence_tier"], "abstract_level")
        self.assertTrue(item["provisional"])

    def test_located_page_in_verified_document_is_a_source_passage(self):
        source = source_of(study(), scope="full_pdf_text", pages=[{"page_number": 4, "text": PAGE}], verified=True)
        item = self.tier(source, raw(quote=PAGE_QUOTE, page=4))
        self.assertEqual(item["evidence_tier"], "verified_source_passage")
        self.assertFalse(item["provisional"])

    def test_unconfirmed_document_never_reaches_passage_tier(self):
        source = source_of(study(), scope="full_pdf_text", pages=[{"page_number": 4, "text": PAGE}], verified=False)
        self.assertNotEqual(self.tier(source, raw(quote=PAGE_QUOTE, page=4))["evidence_tier"], "verified_source_passage")

    def test_title_only_record_is_metadata_tier(self):
        item = self.tier(source_of(study(abstract=None)), raw(quote="anything"))
        self.assertEqual(item["evidence_tier"], "metadata_only")
        self.assertFalse(item["evidence_located"])

    def test_fabricated_quote_is_not_located(self):
        self.assertFalse(self.tier(source_of(study()), raw(quote="words that are absent from the abstract"))["evidence_located"])

    def test_full_text_read_without_located_passage_is_distinct(self):
        source = source_of(study(abstract=None), scope="full_pdf_text", pages=[{"page_number": 1, "text": PAGE}], verified=True)
        item = self.tier(source, raw(quote="absent words", page=1))
        self.assertEqual(item["evidence_tier"], "verified_full_text")
        self.assertFalse(item["evidence_located"])

    def test_direct_answer_on_a_different_outcome_is_downgraded_and_preserved(self):
        item = self.tier(source_of(study()), raw(same="no"))
        self.assertEqual(item["relationship"], "related")
        self.assertEqual(item["model_relationship"], "direct_answer")
        self.assertIn("direct_answer_downgraded_outcome_not_established", item["flags"])

    def test_unclear_outcome_cannot_be_a_direct_answer(self):
        self.assertEqual(self.tier(source_of(study()), raw(same="unclear"))["relationship"], "partial_answer")

    def test_malformed_assessment_raises(self):
        with self.assertRaises(ProcessingError):
            self.tier(source_of(study()), {"ref": "S1", "relationship": "direct_answer"})


class ClassificationTests(unittest.TestCase):
    def item(self, relationship="related", tier="abstract_level", located=True, model=None):
        return {"relationship": relationship, "model_relationship": model or relationship, "evidence_tier": tier, "evidence_located": located}

    def status(self, items, coverage=COVERAGE, **kw):
        return chal.classify(items, coverage, **kw)[0]

    def test_abstract_direct_answer_triggers_provisional_challenge_only(self):
        status, reason = chal.classify([self.item("direct_answer")], COVERAGE)
        self.assertEqual(status, "likely_addressed_fulltext_required")
        self.assertIn("Full-text confirmation is required", reason)

    def test_located_passage_is_required_for_substantially_addressed(self):
        self.assertEqual(self.status([self.item("direct_answer", "verified_source_passage")]), "substantially_addressed")

    def test_researcher_interpretation_counts_as_strong_evidence(self):
        self.assertEqual(self.status([self.item("direct_answer", "researcher_interpretation")]), "substantially_addressed")

    def test_partial_answers(self):
        self.assertEqual(self.status([self.item("partial_answer", "verified_source_passage")]), "partially_addressed")
        status, reason = chal.classify([self.item("partial_answer")], COVERAGE)
        self.assertEqual(status, "partially_addressed")
        self.assertIn("Full-text confirmation", reason)

    def test_conflict_takes_precedence_over_an_answer(self):
        self.assertEqual(self.status([self.item("direct_answer", "verified_source_passage"), self.item("conflicting")]), "conflicting_evidence_human_review")

    def test_underexplored_needs_examined_studies_and_clean_searches(self):
        examined = [self.item() for _ in range(3)]
        self.assertEqual(self.status(examined), "potentially_underexplored")
        self.assertEqual(self.status(examined[:2]), "insufficient_evidence")
        self.assertEqual(self.status(examined, {**COVERAGE, "failed": 1}), "insufficient_evidence")
        self.assertEqual(self.status(examined, {**COVERAGE, "queries_executed": ["a"]}), "insufficient_evidence")
        self.assertEqual(self.status(examined, {**COVERAGE, "facets_executed": ["x"]}), "insufficient_evidence")
        self.assertEqual(self.status(examined, malformed=1), "insufficient_evidence")

    def test_no_results_is_not_novelty(self):
        self.assertEqual(self.status([], {**COVERAGE, "completed": 6}), "insufficient_evidence")

    def test_inaccessible_text_is_not_novelty(self):
        metadata = [self.item(tier="metadata_only", located=False) for _ in range(5)]
        self.assertEqual(self.status(metadata), "insufficient_evidence")

    def test_unlocated_challenge_blocks_favorable_outcome(self):
        items = [self.item() for _ in range(3)] + [self.item("related", "abstract_level", False, model="direct_answer")]
        self.assertEqual(self.status(items), "insufficient_evidence")

    def test_no_status_claims_novelty(self):
        for status in chal.STATUSES:
            self.assertNotIn("novel", status)


class RunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup)
        self.store = ProcessingStore(Path(temp.name) / "d.sqlite3", Path(temp.name))

    def model(self, *rows):
        value = Mock(model="scripted"); value.generate.side_effect = list(rows); return value

    def test_requires_explicit_approval(self):
        model = self.model(plan_response())
        with self.assertRaises(ProcessingError):
            chal.run_challenge(candidate(), self.store, [FixtureSource()], model)
        model.generate.assert_not_called()

    def test_older_study_answers_a_gap_end_to_end(self):
        model = self.model(plan_response(), {"assessments": [raw()]})
        result = chal.run_challenge(candidate(), self.store, [FixtureSource([study(year=2014)])], model, approved=True)
        self.assertEqual(result["status"], "likely_addressed_fulltext_required")
        self.assertEqual(result["papers"][0]["year"], 2014)
        self.assertTrue(result["human_confirmation_required"])
        self.assertIn("never establishes", result["novelty_statement"])

    def test_results_are_cached_and_reused(self):
        source = FixtureSource([study()])
        model = self.model(plan_response(), {"assessments": [raw()]})
        chal.run_challenge(candidate(), self.store, [source], model, approved=True)
        second = chal.run_challenge(candidate(), self.store, [source], model, approved=True)
        self.assertTrue(second["cache_hit"])
        self.assertEqual(model.generate.call_count, 2)

    def test_query_failure_runs_no_searches(self):
        source = FixtureSource([study()])
        model = self.model(ProcessingError("model unavailable"))
        result = chal.run_challenge(candidate(), self.store, [source], model, approved=True)
        self.assertEqual(source.queries, [])
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertTrue(result["errors"])

    def test_assessment_failure_records_no_judgment(self):
        model = self.model(plan_response(), ProcessingError("malformed"))
        result = chal.run_challenge(candidate(), self.store, [FixtureSource([study()])], model, approved=True)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["assessments"], [])

    def test_failed_runs_are_not_cached(self):
        source = FixtureSource([study()])
        model = self.model(plan_response(), ProcessingError("down"), plan_response(), {"assessments": [raw()]})
        chal.run_challenge(candidate(), self.store, [source], model, approved=True)
        self.assertEqual(chal.run_challenge(candidate(), self.store, [source], model, approved=True)["status"], "likely_addressed_fulltext_required")

    def test_malformed_and_unknown_entries_never_favor_a_gap(self):
        papers = [study(f"SYNTHETIC {i}", doi=f"10.9999/m{i}") for i in range(3)]
        response = {"assessments": [raw("S1", "related"), raw("S2", "related"), {"ref": "S3"}, raw("S9", "related")]}
        result = chal.run_challenge(candidate(), self.store, [FixtureSource(papers)], self.model(plan_response(), response), approved=True)
        self.assertEqual(result["status"], "insufficient_evidence")

    def test_assessment_payload_excludes_the_synthesis(self):
        model = self.model(plan_response(), {"assessments": [raw()]})
        chal.run_challenge(candidate(), self.store, [FixtureSource([study()])], model, approved=True)
        payload = str(model.generate.call_args_list[1].args[2])
        self.assertNotIn("PRIVATE SYNTHESIS RATIONALE", payload)
        self.assertNotIn("claim-secret", payload)

    def test_researcher_interpretation_is_append_only_and_outranks_the_model(self):
        model = self.model(plan_response(), {"assessments": [raw()]})
        source = FixtureSource([study()])
        first = chal.run_challenge(candidate(), self.store, [source], model, approved=True)
        chal.record_interpretation(self.store, candidate()["candidate_id"], first["assessments"][0]["paper_id"], "irrelevant", "SYNTHETIC reader note.", "SYNTHETIC reviewer")
        model = self.model(plan_response(), {"assessments": [raw()]})
        second = chal.run_challenge(candidate(), self.store, [source], model, approved=True, refresh=True)
        item = second["assessments"][0]
        self.assertEqual(item["evidence_tier"], "researcher_interpretation")
        self.assertEqual(item["relationship"], "irrelevant")
        self.assertEqual(item["model_relationship"], "direct_answer")

    def test_interpretation_requires_a_reviewer_and_note(self):
        with self.assertRaises(ProcessingError):
            chal.record_interpretation(self.store, "c", "p", "related", "", "reviewer")


class RankingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock(); self.store.events.return_value = []

    def result(self, status):
        value = {"candidate_id": "c", "supporting_evidence": [], "importance_basis": "exploratory", "feasibility_basis": "unknown",
                 "importance_reason": "x", "feasibility_reason": "y", "uncertainty": "z", "adequately_supported": True}
        return score(value, {"status": status, "coverage": {}}, self.store)

    def test_challenged_gaps_are_not_priority_opportunities(self):
        for status in ("substantially_addressed", "likely_addressed_fulltext_required"):
            self.assertFalse(self.result(status)["priority_eligible"], status)

    def test_other_statuses_stay_visible(self):
        for status in ("partially_addressed", "conflicting_evidence_human_review", "potentially_underexplored", "insufficient_evidence"):
            self.assertTrue(self.result(status)["priority_eligible"], status)

    def test_favorable_status_does_not_exceed_previous_scale_without_approval(self):
        self.assertEqual(self.result("potentially_underexplored")["scores"]["apparent_novelty"]["value"], 3)
        self.assertEqual(self.result("insufficient_evidence")["scores"]["apparent_novelty"]["value"], 1)

    def test_no_verification_outcome_implies_human_approval(self):
        for status in chal.STATUSES:
            self.assertEqual(self.result(status)["human_review_status"], "pending")


class SavedResultTests(RunTests):
    def test_later_researcher_reading_needs_no_model_call_and_preserves_the_original(self):
        model = self.model(plan_response(), {"assessments": [raw()]})
        saved = chal.run_challenge(candidate(), self.store, [FixtureSource([study()])], model, approved=True)
        chal.record_interpretation(self.store, candidate()["candidate_id"], saved["assessments"][0]["paper_id"], "partial_answer", "SYNTHETIC note.", "SYNTHETIC reviewer")
        updated = chal.with_interpretations(saved, self.store)
        self.assertEqual(model.generate.call_count, 2)
        self.assertEqual(updated["status"], "partially_addressed")
        self.assertEqual(saved["status"], "likely_addressed_fulltext_required")
        self.assertEqual(updated["assessments"][0]["model_relationship"], "direct_answer")

    def test_modules_are_free_of_field_specific_vocabulary(self):
        source = Path(chal.__file__).read_text(encoding="utf-8").casefold()
        for term in ("venture", "startup", "investor", "founder", "radiology", "bankrupt"):
            self.assertNotIn(term, source, term)

    def test_recomputing_a_saved_result_cannot_turn_a_malformed_run_favorable(self):
        papers = [study(f"SYNTHETIC {i}", doi=f"10.9999/z{i}") for i in range(4)]
        response = {"assessments": [raw(f"S{i}", "related") for i in (1, 2, 3)] + [{"ref": "S4"}]}
        saved = chal.run_challenge(candidate(), self.store, [FixtureSource(papers)], self.model(plan_response(), response), approved=True)
        self.assertEqual(saved["status"], "insufficient_evidence")
        self.assertEqual(chal.with_interpretations(saved, self.store)["status"], "insufficient_evidence")
