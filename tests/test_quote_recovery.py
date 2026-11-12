"""Synthetic, offline-only quotation recovery and versioned pilot integration."""
from copy import deepcopy
from io import StringIO
import hashlib
import json
import unittest
from unittest.mock import Mock, patch

from analysis.paper import PaperAnalyzer, analysis_keys, segments
from analysis.quote_recovery import recover_quotes, METHOD, WHITESPACE_METHOD
from analysis.schema import (RECOVERY_CONTRACT, RECOVERY_INSTRUCTIONS,
    BOUNDED_CONTRACT, BOUNDED_INSTRUCTIONS, LEGACY_CONTRACT, ValidationFailure)
from research.independent_pilot import MODEL, PROFILE
from research.pilot_cli import main
from research.pilot_demo import Response, provider
from processing.records import ProcessingError, paper_id
from test_processing import gemini
import test_analysis_validation as fixtures


SENTENCE = ('A synthetic study reports sample-specific associations and explicitly avoids causal '
            'interpretation; its findings apply only to the observed participants.')
REPEATED = SENTENCE + ' ' + SENTENCE  # 307 characters; one complete sentence repeated.


def value(quote, page=2, claim='Synthetic sample-specific associations, not causal effects.'):
    return {'research_objective': {'text': claim, 'evidence': [{'quote': quote, 'page_number': page}]},
        'main_findings': [], 'limitations': [], 'future_research': [], 'gaps': []}


class QuoteRecoveryTests(unittest.TestCase):
    def setUp(self):
        # Even these pure-function tests must never contact a provider.
        for target in ('socket.socket.connect', 'socket.getaddrinfo'):
            guard = patch(target, side_effect=AssertionError('ZERO network permitted'))
            guard.start(); self.addCleanup(guard.stop)
        self.pages = [{'page_number': 2, 'text': 'Preface\n' + REPEATED + '\nEnd', 'start': 100}]

    def test_180_299_and_exact_300_character_quotes_unchanged(self):
        for length in (180, 299, 300):
            with self.subTest(length=length):
                quote = 'S' + 'x' * (length - 2) + '.'
                original = value(quote)
                result, audit = recover_quotes(original, [{'page_number': 2, 'text': quote}])
                self.assertEqual(result, original); self.assertEqual(audit, [])

    def test_307_character_repeated_sentence_safely_shortened_with_provenance(self):
        self.assertEqual(len(REPEATED), 307)
        original = value(REPEATED); before = deepcopy(original)
        result, audit = recover_quotes(original, self.pages)
        self.assertEqual(original, before)
        self.assertEqual(result, value(SENTENCE))
        self.assertEqual(len(audit), 1); row = audit[0]
        self.assertEqual(row['method'], METHOD); self.assertEqual(row['page_number'], 2)
        self.assertEqual(row['original_characters'], 307); self.assertEqual(row['retained_characters'], 153)
        self.assertFalse(row['distinct_content_removed']); self.assertTrue(row['human_review_required'])
        page_text = self.pages[0]['text']
        restored = page_text[row['original_source_start']-100:row['original_source_end']-100]
        self.assertEqual(restored, REPEATED)
        self.assertEqual(row['original_quote_sha256'], hashlib.sha256(restored.encode()).hexdigest())
        self.assertNotIn(SENTENCE, json.dumps(audit))

    def test_307_character_nonredundant_quote_rejected(self):
        quote = SENTENCE + ' ' + SENTENCE[:-1] + '?'
        self.assertEqual(len(quote), 307)
        with self.assertRaises(ValidationFailure):
            recover_quotes(value(quote), [{'page_number': 2, 'text': quote}])

    def test_boundary_whitespace_recovery_preserves_every_word_and_offsets(self):
        quote = '  \n ' + 'S' + 'x'*297 + '.' + ' \n  '
        self.assertEqual(len(quote), 307)
        result, audit = recover_quotes(value(quote), [{'page_number': 2, 'text': 'PRE'+quote+'END'}])
        self.assertEqual(result['research_objective']['evidence'][0]['quote'], quote.strip())
        self.assertEqual(audit[0]['method'], WHITESPACE_METHOD)
        self.assertEqual(audit[0]['original_source_start'], 3)
        self.assertEqual(audit[0]['retained_source_start'], 7)

    def test_qualification_at_end_is_never_removed(self):
        quote = SENTENCE + ' ' + SENTENCE + ' However, the study does not establish causality.'
        with self.assertRaises(ValidationFailure):
            recover_quotes(value(quote), [{'page_number': 2, 'text': quote}])

    def test_original_overlong_quote_must_match_source_not_just_shortened_candidate(self):
        with self.assertRaises(ValidationFailure):
            recover_quotes(value(REPEATED), [{'page_number': 2, 'text': SENTENCE}])

    def test_incorrect_physical_page_is_never_changed(self):
        for quote in (SENTENCE, REPEATED):
            original = value(quote, page=1); before = deepcopy(original)
            with self.assertRaises(ValidationFailure): recover_quotes(original, self.pages)
            self.assertEqual(original, before)

    def test_invented_quote_rejected(self):
        with self.assertRaises(ValidationFailure): recover_quotes(value('Invented supporting evidence.'), self.pages)

    def test_accepted_shortened_quote_still_contains_qualification_and_claim_is_unchanged(self):
        original = value(REPEATED)
        result, _ = recover_quotes(original, self.pages)
        self.assertIn('explicitly avoids causal interpretation', result['research_objective']['evidence'][0]['quote'])
        self.assertEqual(original['research_objective']['text'], result['research_objective']['text'])

    def test_cut_that_would_remove_support_for_claim_rejected(self):
        quote = SENTENCE + ' ' + SENTENCE + ' Our comparison also identifies an omitted variable.'
        original = value(quote, claim='The comparison identifies an omitted variable.')
        with self.assertRaises(ValidationFailure):
            recover_quotes(original, [{'page_number': 2, 'text': quote}])

    def test_whitespace_reconstruction_or_fragment_joining_is_not_recovery(self):
        for pages in ([{'page_number': 2, 'text': REPEATED.replace(' ', '\n')}],
                      [{'page_number': 2, 'text': SENTENCE+' ', 'start': 0},
                       {'page_number': 2, 'text': SENTENCE, 'start': 900}]):
            with self.subTest(pages=len(pages)):
                with self.assertRaises(ValidationFailure): recover_quotes(value(REPEATED), pages)

    def test_other_schema_errors_disable_recovery_and_never_log_content(self):
        original = value(REPEATED); original['research_objective']['text'] = ''
        with self.assertRaises(ValidationFailure) as caught: recover_quotes(original, self.pages)
        self.assertNotIn(SENTENCE, json.dumps(caught.exception.diagnostics))
        self.assertIn('empty_string', [e['category'] for e in caught.exception.diagnostics])

    def test_word_bound_and_recovery_bound_remain_strict(self):
        for quote in (('A '*51+'sentence. ')*2, ('A' * 700 + '. ') * 2):
            with self.subTest(length=len(quote)):
                with self.assertRaises(ValidationFailure):
                    recover_quotes(value(quote), [{'page_number': 2, 'text': quote}])

    def test_failed_later_citation_cannot_leak_partial_corrections(self):
        original = value(REPEATED)
        original['main_findings'] = [{'text': 'SYNTHETIC claim', 'evidence': [{'quote': 'Invented.', 'page_number': 2}]}]
        before = deepcopy(original)
        with self.assertRaises(ValidationFailure): recover_quotes(original, self.pages)
        self.assertEqual(original, before)


class AnalyzerRecoveryTests(unittest.TestCase):
    setUp = fixtures.AnalysisValidationTests.setUp

    def analyzer(self, original):
        self.extraction['pages'] = [{'page_number': 2, 'text': REPEATED}]
        transport = Mock(request=Mock(return_value=gemini(original)))
        return PaperAnalyzer(self.store, transport, self.key, MODEL, request_profile=PROFILE,
                             contract_version=RECOVERY_CONTRACT)

    def test_one_request_recovers_without_retry_and_reuses_audited_checkpoint(self):
        analyzer = self.analyzer(value(REPEATED))
        result = analyzer.analyze(self.paper, self.extraction, approved=True,
                                 free_tier_confirmed=True, submission_authorized=True)
        self.assertEqual(result['status'], 'analyzed'); analyzer.transport.request.assert_called_once()
        self.assertEqual(result['validation_status'], 'human_review_required')
        self.assertEqual(result['literature_verification_status'], 'not_performed')
        self.assertEqual(result['research_objective']['evidence'][0]['quote'], SENTENCE)
        audit = result['quote_recovery_audit'][0]
        self.assertEqual(audit['source_pdf_hash'], self.extraction['content_hash'])
        self.assertEqual(audit['extraction_version'], self.extraction['extraction_version'])
        checkpoint = self.store.get('analysis_segment', paper_id(self.paper))
        self.assertEqual(len(checkpoint['quote_recovery_audit']), 1)
        # Resume from the accepted checkpoint, not a second provider request.
        chunks = segments(self.extraction['pages'])
        _, version, key = analysis_keys(self.paper, self.extraction, chunks, 12000, MODEL, PROFILE,
                                       contract_version=RECOVERY_CONTRACT)
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("DELETE FROM artifacts WHERE kind='analysis' AND paper_id=? AND version=? AND content_hash=?",
                       (paper_id(self.paper), version, key))  # Synthetic temporary store only.
        resumed = analyzer.analyze(self.paper, self.extraction)
        self.assertEqual(resumed['status'], 'analyzed'); self.assertEqual(resumed['quote_recovery_audit'], result['quote_recovery_audit'])
        analyzer.transport.request.assert_called_once()
        again = analyzer.analyze(self.paper, self.extraction)
        self.assertTrue(again['cache_hit']); analyzer.transport.request.assert_called_once()

    def test_unrecoverable_content_has_no_checkpoint_analysis_or_raw_failure_log(self):
        original = value(REPEATED + ' Important qualification.')
        analyzer = self.analyzer(original)
        self.extraction['pages'][0]['text'] = original['research_objective']['evidence'][0]['quote']
        result = analyzer.analyze(self.paper, self.extraction, approved=True,
                                 free_tier_confirmed=True, submission_authorized=True)
        self.assertEqual(result['status'], 'analysis_failed'); analyzer.transport.request.assert_called_once()
        self.assertIsNone(self.store.get('analysis_segment', paper_id(self.paper)))
        self.assertNotIn(SENTENCE, json.dumps(result)); self.assertNotIn('quote_recovery_audit', result)

    def test_prompt_schema_and_keys_are_versioned_without_changing_v2_or_v3(self):
        analyzer = self.analyzer(value(REPEATED)); payload = {'source_fragments': self.extraction['pages']}
        current = analyzer.body(payload)
        self.assertIn('100-180', current['systemInstruction']['parts'][0]['text'])
        self.assertIn('never paraphrase', RECOVERY_INSTRUCTIONS.lower())
        self.assertIn('preferably <=200', BOUNDED_INSTRUCTIONS)
        versions = []; keys = []; bodies = []
        for contract in (LEGACY_CONTRACT, BOUNDED_CONTRACT, RECOVERY_CONTRACT):
            old = PaperAnalyzer(self.store, None, 'synthetic', MODEL, request_profile=PROFILE, contract_version=contract)
            versions.append(analysis_keys(self.paper, self.extraction, segments(self.extraction['pages']),
                12000, MODEL, PROFILE, contract_version=contract)[0])
            keys.append(analysis_keys(self.paper, self.extraction, segments(self.extraction['pages']),
                12000, MODEL, PROFILE, contract_version=contract)[2])
            bodies.append(json.dumps(old.body(payload), sort_keys=True))
        self.assertEqual(len(set(versions)), 3); self.assertEqual(len(set(bodies)), 3)
        self.assertEqual(len(set(keys)), 1)  # Same immutable source; separate version namespace.


class PilotRecoveryTests(unittest.TestCase):
    setUp = fixtures.ControlledPilotValidationTests.setUp
    authority = fixtures.ControlledPilotValidationTests.authority
    selected = fixtures.ControlledPilotValidationTests.selected
    processed = fixtures.ControlledPilotValidationTests.processed

    def test_new_scope_rejects_old_grant_preserving_unused_balance(self):
        self.processed(2); self.pilot.available_only = True; self.pilot.analysis_contract = BOUNDED_CONTRACT
        old = self.authority('analysis'); old_bytes = [p.read_bytes() for p in old]
        old_preview = self.pilot.preview('analysis'); self.pilot.analysis_contract = RECOVERY_CONTRACT
        preview = self.pilot.preview('analysis')
        self.assertNotEqual(preview['scope_key'], old_preview['scope_key'])
        self.assertEqual(preview['request_ceiling'], 2)
        with self.assertRaises(ProcessingError): self.pilot.analyze(*old)
        self.assertEqual([p.read_bytes() for p in old], old_bytes)

    def test_cli_readonly_preview_and_v4_valid_two_paper_offline_batch(self):
        self.processed(2); before = self.store.path.read_bytes()
        with patch('sys.stdout', new_callable=StringIO) as out:
            code = main(['--data-dir', str(self.store.data_dir), 'preview', '--pilot-id', self.pilot.ident,
                         '--stage', 'analysis', '--available-only', '--analysis-contract', RECOVERY_CONTRACT])
        self.assertEqual(code, 0); preview = json.loads(out.getvalue())
        self.assertEqual(preview['inputs']['analysis_contract'], RECOVERY_CONTRACT)
        self.assertEqual(before, self.store.path.read_bytes()); self.assertFalse(preview['approval_created'])
        self.pilot.analysis_contract = RECOVERY_CONTRACT; self.pilot.available_only = True
        auth = self.authority('analysis'); results = self.pilot.analyze(*auth)
        self.assertEqual([r['status'] for r in results], ['analyzed', 'analyzed'])
        self.assertEqual(json.loads(auth[1].read_text())['http_attempts'], 2)
        calls = len(self.fake.calls); self.pilot.analyze(*auth); self.assertEqual(len(self.fake.calls), calls)

    def test_unrecoverable_first_response_not_cached_and_stops_before_second(self):
        self.processed(2); self.pilot.analysis_contract = RECOVERY_CONTRACT; self.pilot.available_only = True
        original = self.fake.__call__
        def bad(request, **kw):
            response = original(request, **kw); data = json.loads(response.read())
            structured = json.loads(data['candidates'][0]['content']['parts'][0]['text'])
            structured['research_objective']['evidence'][0]['quote'] = REPEATED
            return Response(json.dumps(provider(structured)).encode())
        self.pilot.opener = bad; auth = self.authority('analysis')
        results = self.pilot.analyze(*auth)
        self.assertEqual(len(results), 1); self.assertEqual(results[0]['status'], 'analysis_failed')
        self.assertEqual(json.loads(auth[1].read_text())['http_attempts'], 1)
        self.assertEqual(self.store.list_artifacts('analysis_segment'), [])
        self.assertEqual(self.store.list_artifacts('analysis'), [])
        self.assertFalse(any(SENTENCE in json.dumps(r) for r in self.store.list_artifacts('pilot_http_cache')))

    def test_bounded_transport_caches_only_recoverable_output_and_revalidates_offline(self):
        ids = self.processed(2)
        # Synthetic extraction fixtures in an isolated temporary DB only.
        for pid in ids:
            extraction = self.store.get('extraction', pid)
            extraction['pages'][0]['text'] = REPEATED
            self.store.put('extraction', pid, extraction['extraction_version'], extraction['content_hash'], extraction)
        self.pilot.analysis_contract = RECOVERY_CONTRACT; self.pilot.available_only = True
        original = self.fake.__call__
        def redundant(request, **kw):
            original(request, **kw)  # Record the fake HTTP attempt as usual.
            return Response(json.dumps(provider(value(REPEATED, page=1))).encode())
        self.pilot.opener = redundant; auth = self.authority('analysis')
        result = self.pilot.analyze(*auth)
        self.assertEqual([r['status'] for r in result], ['analyzed', 'analyzed'])
        self.assertTrue(all(len(r['quote_recovery_audit']) == 1 for r in result))
        # Force only the accepted analysis/checkpoint layers out of this temporary
        # fixture, then prove the scoped raw cache is source-validated/recovered
        # again without repeating either consumed HTTP request.
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("DELETE FROM artifacts WHERE kind IN ('analysis','analysis_segment')")
        calls = len(self.fake.calls); count = auth[1].read_bytes()
        again = self.pilot.analyze(*auth)
        self.assertEqual([r['status'] for r in again], ['analyzed', 'analyzed'])
        self.assertEqual(len(self.fake.calls), calls); self.assertEqual(auth[1].read_bytes(), count)
        self.assertEqual([r['quote_recovery_audit'] for r in again], [r['quote_recovery_audit'] for r in result])


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(cls) for cls in
        (QuoteRecoveryTests, AnalyzerRecoveryTests, PilotRecoveryTests))
