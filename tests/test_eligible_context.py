"""Boundary/context regressions; no synthetic declaration is a PDF review."""
from copy import deepcopy
from types import SimpleNamespace
import json
import subprocess
import types
import unittest

from analysis import source_spans as spans
from analysis.source_eligibility import text_hash,quote_allowed
from analysis.evidence import validate_evidence
from analysis.response_validation import validate_source_quotes
from analysis.schema import SPAN_CONTRACT,CONTRACTS,ValidationFailure
from analysis.paper import analysis_segments,analysis_payload
from analysis.synthesis import source_catalog
from processing.records import ProcessingError


def fixture(text,exclusions,kind='prose'):
    excluded=[];allowed=[];cursor=0
    for a,b in sorted(exclusions):
        if cursor<a:allowed.append({'start':cursor,'end':a,'text_sha256':text_hash(text[cursor:a]),'kind':kind})
        excluded.append({'start':a,'end':b,'text_sha256':text_hash(text[a:b]),'reason':'Fixture exclusion'})
        cursor=b
    if cursor<len(text):allowed.append({'start':cursor,'end':len(text),'text_sha256':text_hash(text[cursor:]),'kind':kind})
    return {'page_number':1,'text':text,'evidence_eligibility':{'text_sha256':text_hash(text),
        'reviewer':'Synthetic declaration; not a real page review','allowed':allowed,'excluded':excluded}}


class EligibleContextTests(unittest.TestCase):
    def setUp(self):
        self.pid='paper-'+'a'*32
        self.paper=SimpleNamespace(title='Synthetic test paper')
        text='Faithful author prose before. BAD in round BAD More faithful author prose after.'
        starts=[text.index('BAD'),text.rindex('BAD')]
        self.page=fixture(text,[(a,a+3) for a in starts])
        self.extraction={'pages':[self.page],'content_hash':'b'*64,'extraction_version':'synthetic-context',
                         'analysis_scope':'full_text','evidence_eligibility_required':True}

    def render(self):
        registry=spans.build_registry(self.pid,self.extraction)
        raw=[[{'page_number':p['page_number'],'start':0,'end':len(p['text'])} for p in self.extraction['pages']]]
        chunks=spans.span_chunks(registry,raw)
        payload=spans.request_payload(self.paper,self.extraction,chunks[0],0,len(chunks),registry)
        return registry,chunks,payload

    def test_legacy_renderers_cannot_send_eligibility_bearing_sources(self):
        for contract in CONTRACTS:
            if contract==SPAN_CONTRACT:continue
            with self.subTest(contract=contract):
                with self.assertRaises(ProcessingError):
                    analysis_segments(self.paper,self.extraction,42000,contract)
                with self.assertRaises(ProcessingError):
                    analysis_payload(self.paper,self.extraction,[self.page],0,1,contract)

    def test_before_between_after_and_exact_offsets(self):
        registry,chunks,payload=self.render()
        for item in payload['source_spans']:
            self.assertEqual(item['text'],self.page['text'][item['start']:item['end']])
        context=payload['non_quotable_context']
        self.assertTrue(any(c['text']=='in round' for c in context))
        self.assertTrue(all('span_id' not in c for c in context))
        self.assertEqual([r['start'] for r in chunks[0]],sorted(r['start'] for r in chunks[0]))
        self.assertTrue(any('before' in s['text'] for s in payload['source_spans']))
        self.assertTrue(any('after' in s['text'] for s in payload['source_spans']))

    def test_every_eligible_character_reaches_request_and_excluded_characters_never_selected(self):
        registry,chunks,payload=self.render()
        actual=set()
        for item in payload['source_spans']+payload['non_quotable_context']:
            if item.get('context_kind')=='excluded_region':continue
            actual.update(i for i in range(item['start'],item['end']) if not self.page['text'][i].isspace())
        expected={i for r in self.page['evidence_eligibility']['allowed']
                  for i in range(r['start'],r['end']) if not self.page['text'][i].isspace()}
        self.assertEqual(actual,expected)
        for item in payload['source_spans']:
            for r in self.page['evidence_eligibility']['excluded']:
                self.assertFalse(item['start']<r['end'] and r['start']<item['end'])
        self.assertTrue(registry['coverage'][0]['all_eligible_nonwhitespace_covered'])

    def test_no_excluded_text_or_untrusted_reason_leaks(self):
        self.page['evidence_eligibility']['excluded'][0]['reason']='BAD SECRET source notation'
        _,_,payload=self.render()
        serialized=json.dumps(payload)
        self.assertNotIn('BAD',serialized);self.assertNotIn('SECRET',serialized)
        self.assertIn('[excluded: source region]',serialized)

    def test_absent_visual_content_has_only_a_neutral_nonquotable_marker(self):
        self.page['evidence_eligibility']['omitted_visual_regions']=[{'offset':0,'category':'algorithm',
            'reason':'Do not serialize this untrusted description'}]
        _,_,payload=self.render()
        marker=next(r for r in payload['non_quotable_context'] if r['context_kind']=='excluded_visual')
        self.assertEqual(marker['text'],'[excluded: algorithm]')
        self.assertEqual(marker['start'],marker['end'])
        self.assertNotIn('span_id',marker)
        self.assertNotIn('untrusted description',json.dumps(payload))

    def test_reference_only_tail_does_not_create_an_empty_analysis_request(self):
        last=fixture('REFERENCES only; no author evidence.',[(0,36)])
        last['page_number']=2;self.extraction['pages'].append(last)
        registry=spans.build_registry(self.pid,self.extraction)
        raw=[[{'page_number':p['page_number'],'start':0,'end':len(p['text'])}]
             for p in self.extraction['pages']]
        chunks=spans.span_chunks(registry,raw)
        self.assertEqual(len(chunks),1)
        self.assertTrue(any(r['page_number']==2 and 'span_id' not in r for r in chunks[0]))

    def test_tiny_fragment_and_gap_cannot_be_evidence(self):
        registry,chunks,payload=self.render()
        for quote in ('in round','[excluded: source region]'):
            self.assertFalse(quote_allowed([self.page],1,quote))
            result=validate_evidence([{'page_number':1,'quote':quote}],[self.page],self.pid,'b'*64,
                                     contract_version=SPAN_CONTRACT)
            self.assertNotEqual(result[0]['validation_status'],'verified_quote')
            value={'research_objective':{'text':'Synthetic claim.','evidence':[{'quote':quote,'page_number':1}]},
                   'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}
            with self.assertRaises(ValidationFailure):validate_source_quotes(value,[self.page],contract_version=SPAN_CONTRACT)

    def test_catalog_cannot_promote_context_to_support(self):
        analysis={'paper_id':self.pid,'paper':{'title':'Synthetic source'},'status':'analyzed',
          'content_hash':'b'*64,'analysis_scope':'full_text','main_findings':[{'text':'Synthetic interpretation.',
          'validation_status':'quote_locations_verified','evidence':[{'page_number':1,'quote':'in round',
          'validation_status':'verified_quote'}]}]}
        original=deepcopy(analysis)
        catalog=source_catalog([analysis],SimpleNamespace(get=lambda *a,**k:self.extraction))
        self.assertFalse(catalog['evidence'])
        self.assertEqual(next(iter(catalog['claims'].values()))['source_validation_status'],'unverified')
        self.assertEqual(analysis,original)

    def test_context_cannot_be_promoted_by_id_or_changed_text(self):
        registry,chunks,payload=self.render()
        changed=deepcopy(chunks[0]);context=next(r for r in changed if 'span_id' not in r)
        context['text']='Injected excluded source text'
        with self.assertRaises(ProcessingError):spans.request_payload(self.paper,self.extraction,changed,0,1,registry)
        value={'research_objective':{'text':'Synthetic claim.','evidence_span_ids':['invented-context']},
               'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}
        with self.assertRaises(ValidationFailure):spans.materialize(value,registry,self.extraction,registry['spans'])

    def test_missing_context_registry_cannot_fall_back_to_legacy_rendering(self):
        registry,chunks,_=self.render()
        registry.pop('request_items')
        with self.assertRaises(ProcessingError):
            spans.request_payload(self.paper,self.extraction,chunks[0],0,1,registry)

    def test_legacy_renderer_still_refuses_a_record_without_a_span_id(self):
        e=deepcopy(self.extraction);e.pop('evidence_eligibility_required')
        e['pages']=[{'page_number':1,'text':self.page['text']}]
        registry=spans.build_registry(self.pid,e)
        with self.assertRaises(KeyError):
            spans.request_payload(self.paper,e,[{'page_number':1,'text':'unregistered'}],0,1,registry)

    def test_verified_table_and_mixed_page_future_work_survive(self):
        text='Model\tTraditional\tMetaCost\nRandom Forest\t71.6%\t0%\nGradient Boosting\t58.1%\t60%'
        self.page=fixture(text,[],kind='results_table');self.extraction['pages']=[self.page]
        _,_,payload=self.render()
        self.assertTrue(payload['source_spans'])
        self.assertTrue(quote_allowed([self.page],1,'Random Forest\t71.6%\t0%'))
        text='Future research should consider external factors.\n\nREFERENCES\nArroyo, J. Cited title.'
        self.page=fixture(text,[(text.index('REFERENCES'),len(text))]);self.extraction['pages']=[self.page]
        _,_,payload=self.render()
        self.assertTrue(quote_allowed([self.page],1,'Future research should consider external factors.'))
        self.assertNotIn('Arroyo',json.dumps(payload))

    def test_extractor_line_blanks_do_not_turn_sentence_endings_into_unquotable_context(self):
        text=('Future research could extend the analysis of\n\ncost-sensitive machine learning to startup '
              'ecosystems in different\n\nregions of the world.')
        self.page=fixture(text,[]);self.extraction['pages']=[self.page]
        _,_,payload=self.render()
        self.assertTrue(quote_allowed([self.page],1,' '.join(text.split())))
        self.assertTrue(any('regions of the world.' in s['text'] for s in payload['source_spans']))

    def test_p1_physical_page_four_original_failure(self):
        paragraph=('The output of the model is an allocation matrix, denoted\nas A \u2208RN\u00d7M, where each element aij\n'
          '\u2208[0, 1]\nindicates the proportion of the total funding assigned\nto company cj in round ti, '
          'subject to the constraint of\nP\n\nij aij = 1.\n\n')
        text=' '*883+paragraph
        page=fixture(text,[(943,951),(971,982),(1049,1051),(1061,1063),(1094,1108)])
        page['page_number']=4
        pages=[fixture('Synthetic preceding page.',[(0,25)]) for _ in range(3)]+[page]
        for i,p in enumerate(pages,1):p['page_number']=i
        self.extraction['pages']=pages
        registry,chunks,payload=self.render()
        quote='indicates the proportion of the total funding assigned'
        self.assertTrue(any(quote in s['text'] and s['page_number']==4 for s in payload['source_spans']))
        self.assertTrue(quote_allowed(pages,4,quote))
        self.assertTrue(all(s['start']>=883 for s in payload['source_spans']))
        self.assertNotIn('ij aij',json.dumps(payload))
        self.assertTrue(registry['coverage'][3]['all_eligible_nonwhitespace_covered'])
        expected={i for r in page['evidence_eligibility']['allowed'] for i in range(r['start'],r['end'])
                  if not text[i].isspace()}
        actual={i for r in payload['source_spans']+payload['non_quotable_context']
                if r['page_number']==4 and r.get('context_kind') not in ('excluded_region','excluded_visual')
                for i in range(r['start'],r['end']) if not text[i].isspace()}
        self.assertEqual(actual,expected)

    def test_legacy_registry_chunks_and_payload_match_baseline_byte_for_byte(self):
        source=subprocess.check_output(['git','show','7767f10:src/analysis/source_spans.py'],text=True,encoding='utf8')
        baseline=types.ModuleType('analysis._baseline_context_test');baseline.__package__='analysis'
        exec(compile(source,'baseline-source-spans','exec'),baseline.__dict__)
        e=deepcopy(self.extraction);e.pop('evidence_eligibility_required')
        e['pages']=[{'page_number':1,'text':self.page['text']}]
        before=baseline.build_registry(self.pid,e);after=spans.build_registry(self.pid,e)
        self.assertEqual(json.dumps(before),json.dumps(after))
        raw=[[{'page_number':1,'start':0,'end':len(self.page['text'])}]]
        first=baseline.span_chunks(before,raw);second=spans.span_chunks(after,raw)
        self.assertEqual(json.dumps(first),json.dumps(second))
        self.assertEqual(json.dumps(baseline.request_payload(self.paper,e,first[0],0,1,before)),
                         json.dumps(spans.request_payload(self.paper,e,second[0],0,1,after)))
