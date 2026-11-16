"""Evidence-region guards; synthetic declarations are never real PDF reviews."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from analysis.evidence import validate_evidence, validate_claim
from analysis.response_validation import validate_source_quotes
from analysis.schema import SPAN_CONTRACT, ValidationFailure
from analysis.source_eligibility import text_hash, validate_pages, quote_allowed
from analysis.source_spans import build_registry, span_chunks, materialize
from analysis.synthesis import source_catalog
from processing.records import ProcessingError


def region(text, quote, kind='prose'):
    start=text.index(quote)
    return {'start':start,'end':start+len(quote),'text_sha256':text_hash(quote),'kind':kind}


def response(quote, number=1):
    return {'research_objective':{'text':'Synthetic claim.',
        'evidence':[{'quote':quote,'page_number':number}]},
        'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}


class EligibilityTests(unittest.TestCase):
    def setUp(self):
        text='Future research should test external factors.\n\nC \u00bc 0 \u03bb\n\nREFERENCES\nArroyo, J. Example title.'
        self.pages=[{'page_number':1,'text':text,'evidence_eligibility':{
            'text_sha256':text_hash(text),'reviewer':'SYNTHETIC test declaration',
            'allowed':[region(text,'Future research should test external factors.')],
            'excluded':[{'start':text.index('C \u00bc'),'end':len(text),
                         'text_sha256':text_hash(text[text.index('C \u00bc'):]),
                         'reason':'Synthetic damaged mathematics and references'}]}}]
        self.extraction={'pages':self.pages,'content_hash':'a'*64,'extraction_version':'fixture-corrected',
                         'evidence_eligibility_required':True}
        self.pid='paper-'+'b'*32

    def status(self,quote,pages=None):
        return validate_evidence([{'page_number':1,'quote':quote}],
            self.pages if pages is None else pages,self.pid,'a'*64,contract_version=SPAN_CONTRACT)[0]['validation_status']

    def test_corrupted_math_is_not_verified(self):
        self.assertEqual(self.status('C \u00bc 0 \u03bb'),'source_region_ineligible')
        claim=validate_claim({'text':'Synthetic finding.','evidence':[{'page_number':1,'quote':'C \u00bc 0 \u03bb'}]},
                             self.pages,self.pid,'a'*64,contract_version=SPAN_CONTRACT)
        self.assertEqual(claim['validation_status'],'unverified')
        self.assertEqual(claim['warnings'],['Supporting passage is outside intact reviewed prose/table ranges.'])

    def test_reference_fragment_is_not_verified(self):
        self.assertEqual(self.status('Arroyo, J. Example title.'),'source_region_ineligible')

    def test_valid_prose_on_mixed_page_is_preserved(self):
        self.assertEqual(self.status('Future research should test external factors.'),'verified_quote')

    def test_clean_table_row_is_preserved(self):
        text='Model\tTraditional\tMetaCost\nRandom Forest\t71.6%\t0%'
        self.pages[0].update(text=text,evidence_eligibility={'text_sha256':text_hash(text),
            'reviewer':'SYNTHETIC table check','allowed':[region(text,text,'results_table')]})
        self.assertEqual(self.status(text),'verified_quote')

    def test_unknown_and_formula_classifications_are_refused(self):
        self.pages[0]['evidence_eligibility']['allowed'][0]['kind']='equation'
        with self.assertRaises(ProcessingError):validate_pages(self.pages)
        self.assertEqual(self.status('Future research'),'source_region_ineligible')

    def test_missing_corrected_policy_is_not_legacy(self):
        del self.pages[0]['evidence_eligibility']
        with self.assertRaises(ProcessingError):build_registry(self.pid,self.extraction)

    def test_missing_page_policy_is_not_silently_accepted(self):
        self.pages.append({'page_number':2,'text':'Unclassified material.'})
        with self.assertRaises(ProcessingError):validate_pages(self.pages)
        self.assertEqual(self.status('Future research'),'source_region_ineligible')

    def test_stale_page_and_region_hashes_fail_closed(self):
        for target in (self.pages[0]['evidence_eligibility'],
                       self.pages[0]['evidence_eligibility']['allowed'][0]):
            original=target['text_sha256'];target['text_sha256']='0'*64
            with self.assertRaises(ProcessingError):validate_pages(self.pages)
            self.assertEqual(self.status('Future research'),'source_region_ineligible')
            target['text_sha256']=original

    def test_overlapping_regions_fail_closed(self):
        self.pages[0]['evidence_eligibility']['allowed'].append(
            deepcopy(self.pages[0]['evidence_eligibility']['allowed'][0]))
        with self.assertRaises(ProcessingError):validate_pages(self.pages)

    def test_ambiguous_quote_does_not_select_a_favorable_occurrence(self):
        page=self.pages[0];page['text']+='\nFuture research should test external factors.'
        page['evidence_eligibility']['text_sha256']=text_hash(page['text'])
        self.assertEqual(self.status('Future research should test external factors.'),'source_region_ineligible')
        registry=build_registry(self.pid,self.extraction)
        self.assertFalse(any(s['evidence_eligible'] for s in registry['spans'].values()))

    def test_quote_cannot_cross_reviewed_region(self):
        self.assertEqual(self.status('factors.\n\nC \u00bc 0 \u03bb'),'source_region_ineligible')

    def test_registry_preserves_text_but_only_selects_allowed_spans(self):
        registry=build_registry(self.pid,self.extraction)
        self.assertTrue(any('Arroyo' in s['text'] for s in registry['spans'].values()))
        chunks=span_chunks(registry,[[{'page_number':1,'start':0,'end':len(self.pages[0]['text'])}]])
        self.assertTrue(chunks)
        self.assertTrue(all('Arroyo' not in s['text'] and '\u00bc' not in s['text'] for c in chunks for s in c))
        self.assertTrue(registry['coverage'][0]['all_nonwhitespace_covered'])

    def test_even_explicit_allowed_ids_cannot_override_ineligible_span(self):
        registry=build_registry(self.pid,self.extraction)
        bad=next(k for k,s in registry['spans'].items() if '\u00bc' in s['text'])
        value=response('unused');value['research_objective'].pop('evidence')
        value['research_objective']['evidence_span_ids']=[bad]
        with self.assertRaises(ValidationFailure):materialize(value,registry,self.extraction,set(registry['spans']))

    def test_no_eligible_evidence_does_not_produce_a_zero_request_plan(self):
        self.pages[0]['evidence_eligibility']['allowed']=[]
        registry=build_registry(self.pid,self.extraction)
        with self.assertRaises(ProcessingError):span_chunks(registry,[[{
            'page_number':1,'start':0,'end':len(self.pages[0]['text'])}]])

    def test_final_quote_validation_blocks_consolidation_bypass(self):
        with self.assertRaises(ValidationFailure):validate_source_quotes(
            response('C \u00bc 0 \u03bb'),self.pages,contract_version=SPAN_CONTRACT)
        validate_source_quotes(response('Future research should test external factors.'),
                               self.pages,contract_version=SPAN_CONTRACT)

    def test_catalog_rechecks_policy_and_does_not_rewrite_history(self):
        claim={'text':'Synthetic finding.','validation_status':'quote_locations_verified',
               'evidence':[{'quote':'C \u00bc 0 \u03bb','page_number':1,'validation_status':'verified_quote'},
                           {'quote':'Future research should test external factors.','page_number':1}]}
        analysis={'paper_id':self.pid,'status':'analyzed','paper':{'title':'Synthetic source'},
                  'content_hash':'a'*64,'analysis_scope':'full_text','main_findings':[claim]}
        before=deepcopy((analysis,self.extraction))
        store=SimpleNamespace(get=lambda *a,**k:self.extraction)
        catalog=source_catalog([analysis],store)
        self.assertEqual(len(catalog['evidence']),1)
        self.assertEqual(next(iter(catalog['claims'].values()))['source_validation_status'],'unverified')
        self.assertEqual((analysis,self.extraction),before)
        del self.pages[0]['evidence_eligibility']
        self.assertFalse(source_catalog([analysis],store)['evidence'])

    def test_legacy_location_status_and_registry_are_unchanged(self):
        pages=[{'page_number':1,'text':'C \u00bc 0 \u03bb'}]
        self.assertEqual(self.status('C \u00bc 0 \u03bb',pages),'verified_quote')
        extraction={k:v for k,v in self.extraction.items() if k!='evidence_eligibility_required'}
        extraction['pages']=pages
        self.assertTrue(all('evidence_eligible' not in s for s in build_registry(self.pid,extraction)['spans'].values()))

    def test_location_is_not_semantic_or_researcher_approval(self):
        claim=validate_claim({'text':'Unrelated interpretation.',
            'evidence':[{'quote':'Future research should test external factors.','page_number':1}]},
            self.pages,self.pid,'a'*64,contract_version=SPAN_CONTRACT)
        self.assertTrue(claim['human_review_required'])
        self.assertEqual(claim['evidentiary_relevance'],'pending_researcher_review')

    def test_whitespace_matching_retains_original_offsets(self):
        self.assertTrue(quote_allowed(self.pages,1,'Future\nresearch should test external factors.'))
