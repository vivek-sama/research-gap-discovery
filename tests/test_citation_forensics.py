"""Offline citation diagnostics: preserve uncertainty, never repair evidence."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import Mock

from analysis.paper import PaperAnalyzer,segments
from analysis.response_validation import validate_source_quotes
from analysis.schema import (LEGACY_CONTRACT,BOUNDED_CONTRACT,RECOVERY_CONTRACT,
    QUOTATION_CONTRACT,ValidationFailure)
from research.independent_pilot import MODEL,PROFILE
from processing.records import paper_id
from test_processing import gemini
import test_analysis_validation as fixtures


def analysis(quote,page=1):
    return {'research_objective':{'text':'SYNTHETIC study objective.',
        'evidence':[{'quote':quote,'page_number':page}]},
        'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}


class CitationForensicTests(unittest.TestCase):
    setUp=fixtures.AnalysisValidationTests.setUp

    def rejection(self,value,pages,contract=QUOTATION_CONTRACT):
        with self.assertRaises(ValidationFailure) as caught:
            validate_source_quotes(value,pages,contract_version=contract)
        self.assertEqual(caught.exception.code,'invalid_citations')
        return caught.exception.diagnostics[0]

    def test_future_v5_mismatch_records_page_and_hashes_without_quote_contents(self):
        quotation='SYNTHETIC rejected quotation with distinct wording.'
        page_text='SYNTHETIC original source wording.'
        value=analysis(quotation,2);before=deepcopy(value)
        diagnostic=self.rejection(value,[{'page_number':2,'text':page_text}])
        self.assertEqual(diagnostic['cited_page_number'],2)
        self.assertEqual(diagnostic['quote_sha256'],hashlib.sha256(quotation.encode()).hexdigest())
        self.assertEqual(diagnostic['supplied_page_text_sha256'],hashlib.sha256(page_text.encode()).hexdigest())
        self.assertEqual(diagnostic['supplied_page_characters'],len(page_text))
        self.assertEqual(diagnostic['matching_policy'],'unicode-whitespace-collapse-v1')
        self.assertNotIn(quotation,json.dumps(diagnostic));self.assertNotIn(page_text,json.dumps(diagnostic))
        self.assertEqual(value,before)

    def test_original_and_normalized_hashes_have_distinct_meanings(self):
        quote='SYNTHETIC  rejected\nquote.'
        diagnostic=self.rejection(analysis(quote),[{'page_number':1,'text':'Different source text.'}])
        self.assertNotEqual(diagnostic['quote_sha256'],diagnostic['normalized_quote_sha256'])
        self.assertEqual(diagnostic['normalized_quote_sha256'],hashlib.sha256('SYNTHETIC rejected quote.'.encode()).hexdigest())

    def test_legacy_failure_diagnostics_remain_unchanged(self):
        quote='SYNTHETIC unlocated.'
        expected={'path':'$.research_objective.evidence[0].quote','category':'quote_not_found',
            'expected':{'source':'exact passage on stated physical PDF page'},'actual_type':'string','character_count':len(quote)}
        for contract in (LEGACY_CONTRACT,BOUNDED_CONTRACT,RECOVERY_CONTRACT):
            with self.subTest(contract=contract):
                self.assertEqual(self.rejection(analysis(quote),[{'page_number':1,'text':'SYNTHETIC actual.'}],contract),expected)

    def test_existing_unicode_whitespace_normalization_preserves_wording(self):
        source='SYNTHETIC\n\nmeasured\tresponse\u00a0in\u2003one sample.'
        value=analysis('SYNTHETIC measured response in one sample.');before=deepcopy(value)
        result=validate_source_quotes(value,[{'page_number':1,'text':source}],contract_version=QUOTATION_CONTRACT)
        self.assertEqual(result,before)

    def test_punctuation_unicode_ligature_and_paraphrase_differences_stay_rejected(self):
        cases=[('SYNTHETIC investor\u2019s result.','SYNTHETIC investor\'s result.'),
            ('SYNTHETIC caf\u00e9.','SYNTHETIC cafe\u0301.'),
            ('SYNTHETIC \ufb01nancial evidence.','SYNTHETIC financial evidence.'),
            ('SYNTHETIC association only.','SYNTHETIC causal effect.')]
        for source,quote in cases:
            with self.subTest(source=source):
                self.assertEqual(self.rejection(analysis(quote),[{'page_number':1,'text':source}])['category'],'quote_not_found')

    def test_quote_on_other_page_is_not_automatically_reassigned(self):
        quote='SYNTHETIC future research should use independent data.'
        pages=[{'page_number':1,'text':'SYNTHETIC background.'},{'page_number':2,'text':quote}]
        value=analysis(quote,1)
        self.assertEqual(self.rejection(value,pages)['cited_page_number'],1)
        self.assertEqual(value['research_objective']['evidence'][0]['page_number'],1)
        validate_source_quotes(analysis(quote,2),pages,contract_version=QUOTATION_CONTRACT)

    def test_printed_labels_never_replace_physical_page_indices(self):
        quote='SYNTHETIC physical second page.'
        pages=[{'page_number':1,'printed_label':'101','text':'SYNTHETIC first page.'},
               {'page_number':2,'printed_label':'102','text':quote}]
        self.assertEqual(self.rejection(analysis(quote,102),pages)['category'],'invalid_page')
        validate_source_quotes(analysis(quote,2),pages,contract_version=QUOTATION_CONTRACT)

    def test_unsupplied_passage_is_not_assumed_to_be_in_model_context(self):
        fragment={'page_number':1,'start':100,'end':120,'text':'SYNTHETIC fragment.'}
        self.assertEqual(self.rejection(analysis('SYNTHETIC omitted passage.'),[fragment])['category'],'quote_not_found')
        analyzer=PaperAnalyzer(self.store,None,self.key,MODEL,request_profile=PROFILE,contract_version=QUOTATION_CONTRACT)
        body=analyzer.body({'source_fragments':[fragment]})
        supplied=json.loads(body['contents'][0]['parts'][0]['text'])['source_fragments']
        self.assertEqual(supplied,[fragment])

    def test_full_segmentation_and_outgoing_context_preserve_every_physical_page(self):
        pages=[{'page_number':n,'text':f'SYNTHETIC page {n}.\nExact source text.'} for n in range(1,9)]
        chunks=segments(pages,size=48000);self.assertEqual(len(chunks),1)
        analyzer=PaperAnalyzer(self.store,None,self.key,MODEL,request_profile=PROFILE,contract_version=QUOTATION_CONTRACT)
        body=analyzer.body({'source_fragments':chunks[0]})
        supplied=json.loads(body['contents'][0]['parts'][0]['text'])['source_fragments']
        self.assertEqual([p['page_number'] for p in supplied],list(range(1,9)))
        self.assertEqual([p['text'] for p in supplied],[p['text'] for p in pages])
        self.assertTrue(all(p['start']==0 and p['end']==len(p['text']) for p in supplied))

    def test_failure_metadata_persists_without_rejected_quote_or_accepted_analysis(self):
        private_quote='SYNTHETIC PRIVATE REJECTED WORDING.'
        transport=Mock(request=Mock(return_value=gemini(analysis(private_quote))))
        analyzer=PaperAnalyzer(self.store,transport,self.key,MODEL,request_profile=PROFILE,contract_version=QUOTATION_CONTRACT)
        result=analyzer.analyze(self.paper,self.extraction,approved=True,free_tier_confirmed=True,submission_authorized=True)
        self.assertEqual(result['status'],'analysis_failed');transport.request.assert_called_once()
        self.assertNotIn(private_quote,json.dumps(result));self.assertNotIn(self.key,json.dumps(result))
        self.assertEqual(result['validation_diagnostics'][0]['cited_page_number'],1)
        self.assertIsNone(self.store.get('analysis',paper_id(self.paper)))
        self.assertIsNone(self.store.get('analysis_segment',paper_id(self.paper)))

    def test_unpaired_unicode_in_rejected_text_cannot_break_safe_diagnostics(self):
        diagnostic=self.rejection(analysis('SYNTHETIC \ud800 unmatched.'),[{'page_number':1,'text':'SYNTHETIC source.'}])
        self.assertEqual(len(diagnostic['quote_sha256']),64)
        self.assertNotIn('unmatched',json.dumps(diagnostic))


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(CitationForensicTests)
