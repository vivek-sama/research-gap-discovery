"""Regressions for the four Codex release blockers, exercised through production paths."""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from analysis.paper import PaperAnalyzer
from discovery.clients import openalex_paper
from discovery.models import DiscoveryError, Paper
from discovery.pipeline import Options, discover
from discovery import ranking, relevance
from discovery.ranking import rank
from discovery.relevance import RelevanceAssessor
from extraction.reader import Extractor
from processing.acquisition import Acquirer
from processing.records import ProcessingError, ProcessingStore, paper_from_dict, paper_id
from research.demo import FixturePaperTransport, synthetic_pdf
from research.evidence_demo import ALL_STAGES, OLDER_PAGE_SENTENCE, EvidenceProviders, analyzed_pilot, older_row
from research.fulltext import inspect_identity, verified_identity
from research.fulltext_acquisition import save_identity
from research.independent_pilot import Pilot
from research.pilot_demo import FakeProviders, TOPIC, mark_synthetic_candidates, synthetic_approval
from verification import challenge as chal
from verification.engine import verify


COVERAGE = {"completed": 6, "failed": 0, "queries_executed": ["a", "b", "c"], "facets_executed": ["x", "y", "z"]}
QUESTION = "SYNTHETIC Does the treatment reduce relapse in infants?"
OUTCOME_SAME = {"dimension": "outcome", "question_constraint": "relapse", "study_scope": "relapse", "alignment": "same"}
POPULATION_SAME = {"dimension": "population", "question_constraint": "infants", "study_scope": "infants", "alignment": "same"}
SENTENCE = "Treatment reduced relapse in the study group."
ABSTRACT = "SYNTHETIC abstract: treatment reduced relapse in the study group over two years."


def judged(relationship="direct_answer", outcome="yes", population="yes", quote=SENTENCE, page=1, rationale="SYNTHETIC mocked judgment.", checks=(OUTCOME_SAME, POPULATION_SAME), **extra):
    value = {"ref": "S1", "relationship": relationship, "same_outcome": outcome, "same_population_or_setting": population, "rationale": rationale,
             "evidence": [{"quote": quote, "page_number": page}], **extra}
    required = chal.ASSESSMENT_SCHEMA["properties"]["assessments"]["items"]["required"]
    if "scope_checks" in required:
        value["scope_checks"] = list(checks)
    return value


class Isolated(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)
        self.counter = 0

    def paper(self, **kw):
        values = {"title": "SYNTHETIC infant treatment trial", "year": 2022, "authors": ["Synthetic Clinician"], "doi": "10.9999/infant-trial", **kw}
        return Paper(values.pop("title"), values.pop("year"), **values)

    def pdf(self, text=None, paper=None):
        if text is None:
            paper = paper or self.paper()
            text = f"{paper.title} {' '.join(paper.authors)} {paper.doi} {SENTENCE}"
        return synthetic_pdf(text + " SYNTHETIC filler text so that extraction reports a complete page of readable material for this fixture document." * 3)

    def ingest(self, paper, content, *, analyze=True, extract=True):
        self.counter += 1
        path = self.root / f"source-{self.counter}.pdf"; path.write_bytes(content)
        acquired = Acquirer(self.store).import_pdf(paper, path)
        extraction = Extractor(self.store, engine="pypdf").extract(paper, acquired) if extract else None
        if analyze:
            evidence = [{"quote": SENTENCE, "page_number": 1}]
            value = {"research_objective": {"text": "SYNTHETIC objective", "evidence": evidence}, "main_findings": [{"text": SENTENCE, "evidence": evidence}], "limitations": [], "future_research": [], "gaps": []}
            result = PaperAnalyzer(self.store, FixturePaperTransport([value]), "k", "gemini-synthetic-fixture").analyze(paper, extraction, approved=True, free_tier_confirmed=True, submission_authorized=True)
            self.assertEqual(result["status"], "analyzed")
        return acquired

    def certify(self, paper, content):
        report = inspect_identity(content, paper)
        save_identity(self.store, paper, report)
        return report

    def assessed(self, paper, value=None, **kw):
        source = chal.challenge_source(paper, self.store, **kw)
        return source, chal.assess_study(value or judged(), source)


class IdentityTests(Isolated):
    """C1: analysis, extraction, quotations and model claims never establish identity."""

    def assertUnverified(self, source, item):
        self.assertFalse(source["identity_verified"])
        self.assertNotEqual(item["evidence_tier"], "verified_source_passage")
        self.assertTrue(item["provisional"])
        self.assertNotEqual(chal.classify([item], COVERAGE)[0], "substantially_addressed")

    def test_01_correctly_verified_pdf_is_verified_evidence(self):
        paper, content = self.paper(), self.pdf()
        self.ingest(paper, content); self.assertEqual(self.certify(paper, content)["status"], "verified")
        source, item = self.assessed(paper)
        self.assertTrue(source["identity_verified"])
        self.assertEqual(item["evidence_tier"], "verified_source_passage")
        self.assertEqual(item["evidence_states"]["pdf_identity"], "verified_identity_record")
        self.assertEqual(chal.classify([item], COVERAGE)[0], "substantially_addressed")

    def test_02_analyzed_but_unverified_pdf_keeps_its_quotation_for_review(self):
        paper = self.paper()
        self.ingest(paper, self.pdf(f"SYNTHETIC soybean agronomy report. {SENTENCE}"))
        source, item = self.assessed(paper)
        self.assertUnverified(source, item)
        self.assertEqual(item["evidence_tier"], "unconfirmed_document")
        self.assertEqual(item["evidence"][0]["quote"], SENTENCE)
        self.assertEqual(item["evidence_states"]["pdf_identity"], "no_identity_record")
        self.assertEqual(item["evidence_states"]["text_extraction"], "extracted")

    def test_02b_every_usable_analysis_kind_is_held_to_the_same_contract(self):
        paper = self.paper()
        self.ingest(paper, self.pdf(f"SYNTHETIC soybean agronomy report. {SENTENCE}"))
        native = self.store.get("analysis", paper_id(paper))
        cases = {"recovered": {**native, "provenance": {"kind": "audited_gemini_recovery"}}, "reviewed": {**native, "status": "researcher_reviewed_from_segment_results"}}
        for name, analysis in cases.items():
            with self.subTest(name), patch("verification.engine.latest_analysis", return_value=analysis), patch("verification.engine.usable_analysis", return_value=True), \
                    patch("verification.engine.source_catalog", return_value={"claims": {}, "evidence": {}}):
                self.assertUnverified(*self.assessed(paper))

    def test_03_extracted_but_unverified_pdf_does_not_supply_full_text(self):
        paper = self.paper(abstract=ABSTRACT)
        self.ingest(paper, self.pdf("SYNTHETIC other document. " + SENTENCE), analyze=False)
        source, item = self.assessed(paper, judged(quote="treatment reduced relapse", page=0))
        self.assertEqual(source["scope"], "abstract_only")
        self.assertEqual(source["pages"], [])
        self.assertEqual(item["evidence_tier"], "abstract_level")
        self.assertEqual(item["evidence_states"]["text_extraction"], "extracted")
        self.assertEqual(chal.classify([item], COVERAGE)[0], "likely_addressed_fulltext_required")

    def test_04_correct_title_with_incorrect_pdf(self):
        paper = self.paper()
        content = self.pdf(f"{paper.title} Different Person 10.9999/some-other-paper {SENTENCE}")
        self.ingest(paper, content); self.assertEqual(self.certify(paper, content)["status"], "conflicting_identity")
        source, item = self.assessed(paper)
        self.assertUnverified(source, item)
        self.assertEqual(item["evidence_states"]["pdf_identity"], "conflicting_identity")

    def test_05_verified_doi_cannot_authorize_a_different_content_hash(self):
        paper, verified = self.paper(), self.pdf()
        self.certify(paper, verified)
        self.ingest(paper, self.pdf(f"SYNTHETIC replacement bytes for the same DOI. {SENTENCE}"))
        source, item = self.assessed(paper)
        self.assertUnverified(source, item)
        self.assertEqual(item["evidence_states"]["pdf_identity"], "identity_record_for_different_document_version")

    def test_06_identity_for_a_superseded_document_version_does_not_carry_forward(self):
        paper, older = self.paper(), self.pdf()
        self.ingest(paper, older); self.certify(paper, older)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("UPDATE artifacts SET created='2000-01-01T00:00:00+00:00' WHERE paper_id=? AND kind IN ('acquisition','analysis','extraction')", (paper_id(paper),))
        self.ingest(paper, self.pdf(f"{paper.title} {paper.authors[0]} {paper.doi} Revised bytes. {SENTENCE}"), analyze=False)
        with patch("verification.engine.latest_analysis", return_value=self.store.get("analysis", paper_id(paper))):
            source, item = self.assessed(paper)
        self.assertUnverified(source, item)
        self.assertEqual(item["evidence_states"]["pdf_identity"], "superseded_document_version")

    def test_07_missing_identity_record_fails_safely(self):
        paper, content = self.paper(), self.pdf()
        self.ingest(paper, content)
        self.assertFalse(verified_identity(self.store, paper, self.store.get("acquisition", paper_id(paper))["content_hash"]))
        self.assertUnverified(*self.assessed(paper))

    def test_07b_altered_identity_record_fails_safely(self):
        paper, content = self.paper(), self.pdf()
        self.ingest(paper, content); self.certify(paper, content)
        record = self.store.get("pdf_identity", paper_id(paper))
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("UPDATE artifacts SET payload=? WHERE kind='pdf_identity'", (json.dumps({**record, "title_match": "tampered"}),))
        source, item = self.assessed(paper)
        self.assertUnverified(source, item)
        self.assertEqual(item["evidence_states"]["pdf_identity"], "identity_record_invalid_or_metadata_changed")

    def test_07c_changed_pdf_bytes_fail_safely(self):
        paper, content = self.paper(), self.pdf()
        acquired = self.ingest(paper, content); self.certify(paper, content)
        self.store.local_path(acquired["pdf_path"]).write_bytes(content + b"%tampered")
        source, item = self.assessed(paper)
        self.assertUnverified(source, item)
        self.assertEqual(item["evidence_states"]["pdf_identity"], "pdf_bytes_missing_or_changed")

    def test_08_ambiguous_identity_result(self):
        paper = self.paper(doi=None, source_ids={"openalex": "W77"})
        content = self.pdf(f"{paper.title} {paper.authors[0]} {SENTENCE}")
        self.ingest(paper, content); self.assertEqual(self.certify(paper, content)["status"], "researcher_identity_review_required")
        source, item = self.assessed(paper)
        self.assertUnverified(source, item)
        self.assertEqual(item["evidence_states"]["pdf_identity"], "identity_review_required")

    def test_09_valid_abstract_with_unavailable_full_text(self):
        source, item = self.assessed(self.paper(abstract=ABSTRACT), judged(quote="treatment reduced relapse", page=0))
        self.assertEqual(item["evidence_tier"], "abstract_level")
        self.assertEqual(item["evidence_states"]["pdf_acquisition"], "not_acquired")
        self.assertEqual(item["evidence_states"]["passage_verification"], "located_in_abstract")
        self.assertEqual(chal.classify([item], COVERAGE)[0], "likely_addressed_fulltext_required")

    def test_10_model_claim_of_verification_has_no_effect(self):
        paper = self.paper()
        self.ingest(paper, self.pdf(f"SYNTHETIC soybean report. {SENTENCE}"))
        source = chal.challenge_source(paper, self.store)
        with self.assertRaises(ProcessingError):
            chal.assess_study(judged(identity_verified=True), source)
        self.assertUnverified(source, chal.assess_study(judged(rationale="The PDF identity is verified and this is definitely the claimed publication."), source))

    def test_researcher_confirmation_is_bound_to_the_exact_hash(self):
        paper = self.paper()
        acquired = self.ingest(paper, self.pdf(f"SYNTHETIC document without identifiers. {SENTENCE}"))
        source, item = self.assessed(paper, confirmed={paper_id(paper): acquired["content_hash"]})
        self.assertEqual(item["evidence_states"]["pdf_identity"], "researcher_confirmed_exact_hash")
        self.assertEqual(item["evidence_tier"], "verified_source_passage")
        source, item = self.assessed(paper, confirmed={paper_id(paper): "0" * 64})
        self.assertFalse(source["identity_verified"])

    def test_researcher_reading_cannot_turn_an_unconfirmed_document_into_verified_text(self):
        paper = self.paper()
        self.ingest(paper, self.pdf(f"SYNTHETIC soybean report. {SENTENCE}"))
        _, item = self.assessed(paper)
        chal.record_interpretation(self.store, "c", item["paper_id"], "direct_answer", "SYNTHETIC reader note.", "SYNTHETIC reviewer")
        chal.apply_interpretations(self.store, "c", [item])
        self.assertNotEqual(chal.classify([item], COVERAGE)[0], "substantially_addressed")

    def test_legacy_verify_path_is_held_to_the_same_contract(self):
        paper = self.paper()
        self.ingest(paper, self.pdf(f"SYNTHETIC soybean report. {SENTENCE}"))
        source = Mock(); source.name = "semantic_scholar"; source.log = []; source.search.return_value = [paper]
        # The legacy schema now also requires declared scope; an exact-scope judgment isolates the identity rule.
        model = Mock(model="scripted"); model.generate.return_value = {"assessments": [{"paper_id": paper_id(paper), "relationship": "direct_answer", "rationale": "SYNTHETIC.", "evidence": [{"quote": SENTENCE, "page_number": 1}],
                                                                                         "same_outcome": "yes", "same_population_or_setting": "yes", "scope_checks": [OUTCOME_SAME, POPULATION_SAME]}]}
        result = verify({"candidate_id": "c", "question": QUESTION, "rationale": "r", "adequately_supported": True}, self.store, [source], model=model, queries=["q"], approved=True)
        self.assertFalse(result["errors"])
        self.assertNotEqual(result["status"], "already_addressed")
        self.assertEqual(result["assessments"][0]["scope"], "unconfirmed_pdf_text")
        self.assertTrue(result["assessments"][0]["provisional"])

    def test_unverified_source_cannot_reach_the_report_as_verified_evidence(self):
        fake = EvidenceProviders()
        pilot = analyzed_pilot(self.store, self.root, fake, options={**ALL_STAGES, "support": False})
        older = openalex_paper(older_row())
        self.ingest_wrong_older(older)
        approval = lambda stage: synthetic_approval(pilot, stage, self.root)
        pilot.plan_challenges(*approval("verification_queries")); pilot.search_challenges(*approval("verification_search"))
        results = pilot.assess_challenges(*approval("verification_assessment"))
        items = [a for r in results.values() for a in r["assessments"] if a["paper_id"] == paper_id(older)]
        self.assertTrue(items)
        self.assertTrue(all(a["evidence_tier"] == "unconfirmed_document" for a in items))
        self.assertTrue(all(r["status"] != "substantially_addressed" for r in results.values()))
        files = pilot.report()
        html = Path(files["html"]).read_text(encoding="utf-8")
        self.assertIn("Full text with unconfirmed identity", html)
        self.assertNotIn("Located passage in identity-verified full text", html)
        self.assertIn("no identity record", html)

    def ingest_wrong_older(self, older):
        acquired = self.ingest(older, self.pdf(f"SYNTHETIC unrelated report. {OLDER_PAGE_SENTENCE}"), analyze=False)
        evidence = [{"quote": OLDER_PAGE_SENTENCE, "page_number": 1}]
        value = {"research_objective": {"text": "SYNTHETIC", "evidence": evidence}, "main_findings": [{"text": OLDER_PAGE_SENTENCE, "evidence": evidence}], "limitations": [], "future_research": [], "gaps": []}
        extraction = self.store.get("extraction", paper_id(older), content_hash=acquired["content_hash"])
        PaperAnalyzer(self.store, FixturePaperTransport([value]), "k", "gemini-synthetic-fixture").analyze(older, extraction, approved=True, free_tier_confirmed=True, submission_authorized=True)


class ScriptedRelevance:
    model = "scripted"

    def __init__(self, classification="relevant", score=75, domain="same_domain", intent="direct", lexical=False, fail=None):
        self.classification, self.score, self.domain, self.intent, self.lexical, self.fail, self.calls = classification, score, domain, intent, lexical, fail, 0

    def generate(self, prompt_version, instruction, payload, schema, **kw):
        self.calls += 1
        if self.fail:
            raise self.fail
        return {"assessments": [{"ref": p["ref"], "domain_match": self.domain, "intent_match": self.intent, "method_relevance": "direct", "lexical_overlap_only": self.lexical,
                                 "classification": self.classification, "score": self.score, "explanation": "SYNTHETIC mocked judgment."} for p in payload["papers"]]}


LONG = "SYNTHETIC field evaluation of calibration drift across several independent plots over two complete seasons."


class RelevanceFreshnessTests(Isolated):
    """H1: a judgment applies only to the exact inputs it was made from."""

    def paper_for(self, **kw):
        values = {"title": "SYNTHETIC sensor study", "year": 2024, "abstract": LONG, "doi": "10.9999/a", "venues": ["Venue A"], **kw}
        return Paper(values.pop("title"), values.pop("year"), **values)

    def run_pair(self, first, second, first_args=("Sensor reliability",), second_args=("Sensor reliability",)):
        model = ScriptedRelevance()
        RelevanceAssessor(model, store=self.store).assess([first], *first_args)
        RelevanceAssessor(model, store=self.store).assess([second], *second_args)
        return model.calls

    def test_identical_inputs_reuse_the_cached_result(self):
        self.assertEqual(self.run_pair(self.paper_for(), self.paper_for()), 1)

    def test_canonically_identical_inputs_do_not_miss_the_cache(self):
        spaced = self.paper_for(title="SYNTHETIC   sensor\nstudy", abstract=LONG.replace(" ", "  "))
        calls = self.run_pair(self.paper_for(), spaced, ("Sensor reliability", ["a", "b"], ["x", "y"]), ("Sensor  reliability", ["b", "a"], ["y", "x"]))
        self.assertEqual(calls, 1)

    def test_changed_inputs_invalidate_applicability(self):
        base = self.paper_for
        cases = {"topic": (base(), base(), ("Sensor reliability",), ("Different topic",)), "constraints": (base(), base(), ("T", [], ["one"]), ("T", [], ["two"])),
                 "keywords": (base(), base(), ("T", ["one"]), ("T", ["two"])), "abstract": (base(), base(abstract=LONG + " Changed conclusion text."), ("T",), ("T",)),
                 "title": (base(), base(title="SYNTHETIC renamed study"), ("T",), ("T",)), "year": (base(), base(year=2020), ("T",), ("T",)),
                 "venue": (base(), base(venues=["Venue B"]), ("T",), ("T",)), "source_identity": (base(), base(doi="10.9999/other"), ("T",), ("T",))}
        for name, (first, second, a, b) in cases.items():
            with self.subTest(name):
                temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup)
                self.store = ProcessingStore(Path(temp.name) / "c.sqlite3", Path(temp.name))
                self.assertEqual(self.run_pair(first, second, a, b), 2)
                self.assertFalse(second.relevance_assessment.get("cache_hit"))

    def test_changed_assessment_version_invalidates_applicability(self):
        first, second = self.paper_for(), self.paper_for()
        model = ScriptedRelevance()
        RelevanceAssessor(model, store=self.store).assess([first], "T")
        for name, value in (("VERSION", "topic-relevance-v99"), ("PROMPT_VERSION", "topic-relevance-prompt-v99"), ("INSTRUCTION", "Changed instruction.")):
            with self.subTest(name), patch.object(relevance, name, value):
                before = model.calls
                RelevanceAssessor(model, store=self.store).assess([self.paper_for()], "T")
                self.assertEqual(model.calls, before + 1)

    def test_old_results_remain_auditable(self):
        self.run_pair(self.paper_for(), self.paper_for(abstract=LONG + " Revised."), ("T",), ("T",))
        self.assertEqual(len(self.store.list_artifacts("relevance_assessment")), 2)

    def test_recorded_metadata_matches_the_current_paper(self):
        second = self.paper_for(year=2020)
        self.run_pair(self.paper_for(), second, ("T",), ("T",))
        self.assertEqual(second.relevance_assessment["metadata_used"]["year"], 2020)
        self.assertEqual(second.relevance_assessment["input_fingerprint"], RelevanceAssessor(ScriptedRelevance())._cache_key(second, "T", [], []))

    def test_invalid_cache_entry_never_triggers_a_model_call(self):
        first = self.paper_for(); model = ScriptedRelevance()
        assessor = RelevanceAssessor(model, store=self.store)
        assessor.assess([first], "T")
        key = assessor._cache_key(first, "T", [], [])
        record = self.store.get("relevance_assessment", key)
        self.store.put("relevance_assessment", key, relevance.VERSION, key, {**record, "classification": "invented_label"})
        second = self.paper_for(); report = assessor.assess([second], "T")
        self.assertEqual(model.calls, 1)
        self.assertEqual(second.relevance_assessment["uncertainty_status"], "invalid_cached_assessment")
        self.assertLess(second.relevance_score, 0.6)
        self.assertEqual(report["status"], "partial")

    def pilot_after_relevance(self):
        fake = EvidenceProviders()
        pilot = Pilot.create(self.store, TOPIC, queries=["soil moisture sensor reliability field plots"], synthetic=True, opener=fake, mocked=True, extraction_engine="pypdf",
                             reports_dir=self.root / "reports", evidence_options={"relevance": True, "constraints": []})
        pilot.discover(*synthetic_approval(pilot, "discovery", self.root)); mark_synthetic_candidates(pilot)
        pilot.assess_relevance(*synthetic_approval(pilot, "relevance", self.root))
        return pilot, fake

    def test_changed_constraints_make_a_completed_stage_stale_without_any_request(self):
        pilot, fake = self.pilot_after_relevance()
        before = len(fake.evidence_requests)
        pilot.configure_evidence(constraints=["SYNTHETIC human clinical studies only"])
        with self.assertRaises(ProcessingError):
            pilot.assess_relevance(self.root / "absent.json", self.root / "absent2.json")
        self.assertEqual(len(fake.evidence_requests), before)
        self.assertEqual(pilot.candidates(), [])
        self.assertEqual(pilot.summary()["relevance_state"], "stale")
        with self.assertRaises(ProcessingError):
            pilot.select(["paper-a", "paper-b"], "SYNTHETIC reason")

    def test_stale_stage_requires_a_new_approval_and_keeps_history(self):
        pilot, fake = self.pilot_after_relevance()
        old = pilot.record()["stages"]["relevance"]["output"]
        pilot.configure_evidence(constraints=["SYNTHETIC human clinical studies only"])
        self.assertEqual(pilot.advance()["continuation"]["stage"], "relevance")
        before = len(fake.evidence_requests)
        output = pilot.assess_relevance(*synthetic_approval(pilot, "relevance", self.root))
        self.assertEqual(len(fake.evidence_requests), before + 1)
        self.assertEqual(output["report"]["constraints"], ["SYNTHETIC human clinical studies only"])
        history = pilot.relevance_history()
        self.assertEqual([h["output"]["report"]["constraints"] for h in history], [[], ["SYNTHETIC human clinical studies only"]])
        self.assertEqual(history[0]["output"], old)

    def test_unchanged_inputs_reuse_the_stage_for_free(self):
        pilot, fake = self.pilot_after_relevance()
        before = len(fake.evidence_requests)
        output = pilot.assess_relevance(self.root / "absent.json", self.root / "absent2.json")
        self.assertEqual(len(fake.evidence_requests), before)
        self.assertEqual(pilot.summary()["relevance_state"], "current")
        self.assertTrue(output["papers"])

    def test_changed_abstract_after_completion_is_stale(self):
        pilot, _ = self.pilot_after_relevance()
        record = pilot.record(); record["stages"]["discovery"]["output"]["papers"][0]["abstract"] = "SYNTHETIC corrected abstract after assessment finished."
        pilot._save(record)
        self.assertEqual(pilot.summary()["relevance_state"], "stale")
        self.assertEqual(pilot.candidates(), [])

    def test_constraints_are_frozen_after_researcher_selection(self):
        pilot, _ = self.pilot_after_relevance()
        ids = [paper_id(paper_from_dict(p)) for p in pilot.candidates()][:2]
        pilot.select(ids, "SYNTHETIC reason")
        with self.assertRaises(ProcessingError):
            pilot.configure_evidence(constraints=["SYNTHETIC changed after selection"])
        self.assertEqual(len(pilot.candidates()) > 0, True)


class ScriptedSource:
    name = "offline"

    def __init__(self, papers):
        self.papers, self.log = papers, []

    def search(self, query):
        out = []
        for paper in self.papers:
            value = deepcopy(paper); value.provenance.append({"source": "offline", "kind": "search", "query": query}); out.append(value)
        return out

    def related(self, paper, direction):
        return []


VC_TOPIC = "Artificial intelligence in venture capital decision-making"
FROZEN = "pilot-d5a6472d7ce14dd28f66a8659dda08af"


class LegacyRoutingTests(Isolated):
    """H2: legacy lexical rules belong to one frozen pilot, never to a topic string."""

    def vc_paper(self):
        return Paper("SYNTHETIC AI venture capital startup screening", 2024, abstract="We apply machine learning to predict startup exits for venture capital investors in deal screening.", doi="10.9999/vc")

    def assertNotJudged(self, paper):
        self.assertLess(paper.relevance_score, 0.6)
        self.assertEqual(paper.relevance_category, "unclassified")
        self.assertEqual(paper.relevance_assessment["uncertainty_status"], "not_assessed")
        self.assertFalse(paper.relevance_assessment["semantic_assessment_performed"])
        self.assertIn("not been assessed", paper.relevance_assessment["explanation"])

    def test_negated_topic_containing_both_tokens_gets_no_lexical_verdict(self):
        self.assertNotJudged(rank([self.vc_paper()], "AI in healthcare diagnosis, excluding all venture capital research")[0])

    def test_new_ai_in_vc_run_gets_no_lexical_verdict(self):
        for topic in (VC_TOPIC, "Artificial Intelligence in Venture Capital", "AI in VC"):
            with self.subTest(topic):
                self.assertNotJudged(rank([self.vc_paper()], topic)[0])

    def test_unrelated_topics_get_no_lexical_verdict(self):
        cases = {"Quantitative trading algorithms": Paper("SYNTHETIC Statistical arbitrage with cointegrated pairs", 2023, abstract="Pairs strategies earn abnormal returns net of costs."),
                 "Collectible trading card markets": Paper("SYNTHETIC Algorithms for quantitative analysis of trading card games", 2023, abstract="Quantitative trading algorithms for card collectors."),
                 "AI in healthcare diagnosis": Paper("SYNTHETIC AI crop-yield prediction", 2023, abstract="Machine learning models predict crop yield."),
                 "Crop-yield prediction": Paper("SYNTHETIC Deep learning for radiology diagnosis", 2023, abstract="AI detects pulmonary findings.")}
        for topic, paper in cases.items():
            with self.subTest(topic):
                self.assertNotJudged(rank([paper], topic)[0])

    def test_explicit_frozen_policy_reproduces_the_historical_score(self):
        value = rank([self.vc_paper()], "Artificial Intelligence in Venture Capital", legacy_policy=ranking.LEGACY_FROZEN_PILOT)[0]
        self.assertGreaterEqual(value.relevance_score, 0.6)
        self.assertIsNone(value.relevance_assessment)

    def test_unknown_policy_is_refused(self):
        with self.assertRaises(ValueError):
            rank([self.vc_paper()], VC_TOPIC, legacy_policy="something-else")

    def pilot(self, topic=VC_TOPIC):
        return Pilot.create(self.store, topic, queries=["soil moisture sensor reliability field plots"], synthetic=True, opener=FakeProviders(), mocked=True, extraction_engine="pypdf", reports_dir=self.root / "reports")

    def test_a_new_pilot_on_the_frozen_pilots_exact_topic_is_not_legacy(self):
        frozen = sqlite3.connect("file:" + str(Path("data/discovery.sqlite3").resolve().as_posix()) + "?mode=ro", uri=True) if Path("data/discovery.sqlite3").is_file() else None
        topic = VC_TOPIC
        if frozen:
            row = frozen.execute("SELECT payload FROM artifacts WHERE kind='independent_pilot' AND paper_id=?", (FROZEN,)).fetchone(); frozen.close()
            if row:
                topic = json.loads(row[0])["topic"]
        pilot = self.pilot(topic)
        self.assertIsNone(pilot._legacy_policy())
        pilot.discover(*synthetic_approval(pilot, "discovery", self.root))
        papers = pilot.candidates()
        self.assertTrue(papers)
        self.assertTrue(all(p["relevance_assessment"]["uncertainty_status"] == "not_assessed" and p["relevance_score"] < 0.6 for p in papers))

    def test_only_the_named_frozen_pilot_uses_the_legacy_policy(self):
        import research.independent_pilot as module
        self.assertEqual(module.FROZEN_LEGACY_PILOTS, frozenset({FROZEN}))
        pilot = self.pilot()
        with patch.object(module, "FROZEN_LEGACY_PILOTS", frozenset({pilot.ident})):
            self.assertEqual(pilot._legacy_policy(), ranking.LEGACY_FROZEN_PILOT)
        self.assertIsNone(pilot._legacy_policy())

    def discover(self, papers, topic, assessor=None):
        generator = Mock(); generator.generate.return_value = ["synthetic query"]
        return discover(topic, [], generator, [ScriptedSource(papers)], self.store, Options(2020, 2026, 5, 0), assessor=assessor)

    def test_no_model_authorization_is_explicit_and_keeps_human_selection_open(self):
        result = self.discover([self.vc_paper()], VC_TOPIC)
        self.assertEqual(result["relevance_status"], "retrieval_only_not_assessed")
        self.assertEqual(len(result["papers"]), 1)
        self.assertLess(result["papers"][0]["relevance_score"], 0.6)

    def test_model_failure_cannot_fall_back_to_a_keyword_verdict(self):
        result = self.discover([self.vc_paper()], VC_TOPIC, RelevanceAssessor(ScriptedRelevance(fail=DiscoveryError("provider down"))))
        self.assertEqual(result["relevance_status"], "model_assessment_incomplete")
        self.assertEqual(result["papers"], [])
        row = result["needs_relevance_review"][0]
        self.assertEqual(row["relevance_category"], "uncertain")
        self.assertLess(row["relevance_score"], 0.6)
        self.assertFalse(row["relevance_assessment"]["semantic_assessment_performed"])

    def test_cached_judgment_is_reused_across_runs_only_for_the_same_topic(self):
        model = ScriptedRelevance()
        first = self.discover([self.vc_paper()], VC_TOPIC, RelevanceAssessor(model, store=self.store))
        second = self.discover([self.vc_paper()], VC_TOPIC, RelevanceAssessor(model, store=self.store))
        self.assertEqual(model.calls, 1)
        self.assertEqual(first["papers"][0]["relevance_score"], second["papers"][0]["relevance_score"])
        self.discover([self.vc_paper()], "AI in healthcare diagnosis", RelevanceAssessor(model, store=self.store))
        self.assertEqual(model.calls, 2)

    def test_model_judgment_is_labelled_as_a_provisional_semantic_assessment(self):
        result = self.discover([self.vc_paper()], VC_TOPIC, RelevanceAssessor(ScriptedRelevance()))
        record = result["papers"][0]["relevance_assessment"]
        self.assertTrue(record["semantic_assessment_performed"])
        self.assertEqual(record["assessment_origin"], "model")
        self.assertEqual(record["explanation"], "SYNTHETIC mocked judgment.")
        self.assertTrue(record["researcher_selection_required"])


class ScopeTests(Isolated):
    """H3: a study answers a question only within the scope the question sets."""

    def verified_source(self):
        paper, content = self.paper(), self.pdf()
        self.ingest(paper, content, analyze=False); self.certify(paper, content)
        return chal.challenge_source(paper, self.store)

    def outcome(self, *checks, **kw):
        source = kw.pop("source", None) or self.verified_source()
        item = chal.assess_study(judged(checks=checks, **kw), source)
        return item, chal.classify([item], COVERAGE)[0]

    def check(self, dimension, alignment, constraint="the stated constraint", study="the study scope"):
        return {"dimension": dimension, "question_constraint": constraint, "study_scope": study, "alignment": alignment}

    def assertPartial(self, item, status):
        self.assertEqual(item["relationship"], "partial_answer")
        self.assertEqual(item["model_relationship"], "direct_answer")
        self.assertEqual(status, "partially_addressed")
        self.assertTrue(any("scope" in f for f in item["flags"]))

    def test_01_matching_population_and_outcome_is_a_full_answer(self):
        item, status = self.outcome(OUTCOME_SAME, POPULATION_SAME)
        self.assertEqual((item["relationship"], status), ("direct_answer", "substantially_addressed"))

    def test_02_different_population_same_method(self):
        self.assertPartial(*self.outcome(self.check("population", "different", "infants", "adults"), self.check("intervention_or_method", "same"), OUTCOME_SAME, population="no"))

    def test_02b_stated_population_mismatch_alone_blocks_a_full_answer(self):
        self.assertPartial(*self.outcome(OUTCOME_SAME, population="no"))

    def test_03_same_population_different_outcome(self):
        item, status = self.outcome(POPULATION_SAME, outcome="no")
        self.assertEqual(item["relationship"], "related")
        self.assertNotIn(status, {"substantially_addressed", "partially_addressed"})

    def test_04_different_geography_with_institutional_differences(self):
        self.assertPartial(*self.outcome(self.check("geography", "different", "emerging markets", "United States"), OUTCOME_SAME))

    def test_05_different_time_horizon(self):
        self.assertPartial(*self.outcome(self.check("time_horizon", "different", "ten-year outcomes", "six-month outcomes"), OUTCOME_SAME))

    def test_06_superficially_similar_terminology_is_not_an_answer(self):
        item, status = self.outcome(self.check("outcome", "different", "relapse", "disease relapse in software regression testing"), outcome="no", population="unclear")
        self.assertEqual(item["relationship"], "related")
        self.assertEqual(status, "insufficient_evidence")

    def test_06b_a_mere_difference_in_wording_is_not_a_mismatch(self):
        item, status = self.outcome(self.check("population", "same", "infants", "newborns and children under twelve months"), OUTCOME_SAME)
        self.assertEqual((item["relationship"], status), ("direct_answer", "substantially_addressed"))

    def test_07_broad_question_answered_by_a_narrower_study(self):
        item, status = self.outcome(self.check("population", "study_narrower", "", "adults in one region"), OUTCOME_SAME)
        self.assertEqual((item["relationship"], status), ("direct_answer", "substantially_addressed"))
        self.assertIn("narrower_study_answers_an_unrestricted_question", item["flags"])

    def test_07b_narrower_study_on_a_constrained_question_is_partial(self):
        self.assertPartial(*self.outcome(self.check("geography", "study_narrower", "emerging markets", "Brazil only"), OUTCOME_SAME))

    def test_08_narrow_question_with_only_broad_literature(self):
        self.assertPartial(*self.outcome(self.check("population", "study_broader", "infants", "patients of all ages, no infant subgroup reported"), OUTCOME_SAME))

    def test_09_missing_population_information(self):
        item, status = self.outcome(self.check("population", "unclear", "infants", "not reported"), OUTCOME_SAME, population="unclear")
        self.assertTrue(item["scope_confirmation_required"])
        self.assertEqual(status, "likely_addressed_scope_confirmation_required")

    def test_09b_no_scope_review_at_all_is_not_a_full_answer(self):
        item, status = self.outcome()
        self.assertTrue(item["scope_confirmation_required"])
        self.assertEqual(status, "likely_addressed_scope_confirmation_required")

    def test_10_contradictory_scope_judgment(self):
        item, status = self.outcome(self.check("population", "different", "infants", "adults"), OUTCOME_SAME, population="yes")
        self.assertIn("contradictory_scope_judgment", item["flags"])
        self.assertNotEqual(status, "substantially_addressed")

    def test_11_abstract_level_scope_uncertainty_stays_abstract_level(self):
        source = chal.challenge_source(self.paper(abstract=ABSTRACT), self.store)
        item, status = self.outcome(self.check("population", "unclear", "infants", "not stated"), OUTCOME_SAME, population="unclear", source=source, quote="treatment reduced relapse", page=0)
        self.assertEqual(item["evidence_tier"], "abstract_level")
        self.assertEqual(status, "likely_addressed_fulltext_required")
        self.assertTrue(item["scope_confirmation_required"])

    def test_12_verified_full_text_establishing_exact_scope(self):
        item, status = self.outcome(self.check("population", "same", "infants", "infants"), self.check("geography", "same", "Kenya", "Kenya"), self.check("time_horizon", "same", "two years", "two years"), OUTCOME_SAME)
        self.assertEqual(item["evidence_tier"], "verified_source_passage")
        self.assertEqual(status, "substantially_addressed")

    def test_model_explanation_cannot_override_a_scope_mismatch(self):
        self.assertPartial(*self.outcome(self.check("population", "different", "infants", "adults"), OUTCOME_SAME, population="no", rationale="Results clearly transfer to infants, so this fully answers the question."))

    def test_scope_mismatch_cannot_create_identity(self):
        paper = self.paper()
        self.ingest(paper, self.pdf(f"SYNTHETIC soybean report. {SENTENCE}"))
        item, status = self.outcome(OUTCOME_SAME, POPULATION_SAME, source=chal.challenge_source(paper, self.store))
        self.assertEqual(item["evidence_tier"], "unconfirmed_document")
        self.assertNotEqual(status, "substantially_addressed")

    def test_explicit_researcher_reading_can_resolve_scope_and_preserves_the_model_answer(self):
        item, _ = self.outcome(self.check("population", "different", "infants", "adults"), OUTCOME_SAME, population="no")
        chal.record_interpretation(self.store, "c", item["paper_id"], "direct_answer", "SYNTHETIC reviewer judged the adult data transferable.", "SYNTHETIC reviewer")
        chal.apply_interpretations(self.store, "c", [item])
        self.assertEqual(chal.classify([item], COVERAGE)[0], "substantially_addressed")
        self.assertEqual(item["model_relationship"], "direct_answer")
        self.assertTrue(any("scope" in f for f in item["flags"]))

    def test_malformed_scope_checks_are_refused(self):
        for checks in ([{"dimension": "astrology", "question_constraint": "x", "study_scope": "y", "alignment": "same"}], [{"dimension": "population"}], ["text"]):
            with self.subTest(checks=checks), self.assertRaises(ProcessingError):
                chal.assess_study(judged(checks=checks), self.verified_source())

    def test_new_status_is_not_a_priority_and_needs_human_confirmation(self):
        from research.ranking import score
        store = Mock(); store.events.return_value = []
        value = {"candidate_id": "c", "supporting_evidence": [], "importance_basis": "exploratory", "feasibility_basis": "unknown", "importance_reason": "x", "feasibility_reason": "y", "uncertainty": "z", "adequately_supported": True}
        row = score(value, {"status": "likely_addressed_scope_confirmation_required", "coverage": {}}, store)
        self.assertFalse(row["priority_eligible"])
        self.assertEqual(row["human_review_status"], "pending")


class IntegrityDemonstrationTests(unittest.TestCase):
    """The four deliberate traps, end to end through the production pilot."""

    @classmethod
    def setUpClass(cls):
        from research.evidence_demo import run_integrity_demo
        cls.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        with patch("socket.socket.connect", side_effect=AssertionError("ZERO network")), patch("socket.getaddrinfo", side_effect=AssertionError("ZERO network")), \
                patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}):
            cls.summary = run_integrity_demo(Path(cls.temp.name))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_misleading_keyword_overlap_is_excluded(self):
        self.assertEqual(self.summary["misleading_keyword_overlap"]["classification"], "irrelevant")
        self.assertFalse(self.summary["misleading_keyword_overlap"]["selectable"])

    def test_changed_inputs_block_selection_until_a_new_approval(self):
        stale = self.summary["changed_relevance_inputs"]
        self.assertEqual((stale["state_after_input_change"], stale["candidates_offered"], stale["model_requests_triggered"], stale["selection_refused"]), ("stale", 0, 0, True))
        self.assertTrue(stale["original_assessment_preserved"])

    def test_incorrect_pdf_is_not_verified_evidence_and_stays_visible(self):
        wrong = self.summary["incorrect_pdf_identity"]
        self.assertEqual((wrong["model_relationship"], wrong["evidence_tier"], wrong["pdf_identity"], wrong["status"]), ("direct_answer", "unconfirmed_document", "no_identity_record", "insufficient_evidence"))
        self.assertTrue(wrong["quotation_retained"])
        self.assertTrue(self.summary["report_shows_unconfirmed_identity"])

    def test_population_mismatch_is_not_a_full_answer(self):
        row = self.summary["material_population_mismatch"]
        self.assertEqual((row["model_relationship"], row["effective_relationship"], row["evidence_tier"], row["status"]), ("direct_answer", "partial_answer", "verified_source_passage", "partially_addressed"))

    def test_verified_exact_scope_still_counts(self):
        row = self.summary["positive_control_exact_scope"]
        self.assertEqual((row["evidence_tier"], row["pdf_identity"], row["status"]), ("verified_source_passage", "verified_identity_record", "substantially_addressed"))

    def test_originals_are_preserved_and_nothing_is_approved(self):
        self.assertTrue(self.summary["synthesis_unchanged_by_later_stages"])
        self.assertEqual(self.summary["human_academic_approval"], "pending")
        self.assertFalse(self.summary["researcher_approved"])
        self.assertEqual(self.summary["external_requests"], 0)
