"""Privacy-conscious v3 paper validation. All providers, sources and keys synthetic."""
from copy import deepcopy
from io import BytesIO,StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from analysis.paper import PaperAnalyzer,AnalysisFailure,analysis_keys,segments
from analysis.schema import (ANALYSIS_SCHEMA,BOUNDED_CONTRACT,LEGACY_CONTRACT,
    BOUNDED_INSTRUCTIONS,ValidationFailure,bounded_schema,validate_response)
from analysis.response_validation import parse_json
from processing.records import ProcessingStore,paper_id,ProcessingError
from discovery.models import Paper
from discovery.models import DiscoveryError
from research.independent_pilot import Pilot,MODEL,PROFILE
from research.pilot_demo import Response,provider
from research.pilot_cli import main
from test_processing import response_value,gemini,PAGES
from test_independent_pilot import IndependentPilotTests


class AnalysisValidationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.store=ProcessingStore(self.root/'data/discovery.sqlite3',self.root/'data')
        self.paper=Paper('SYNTHETIC academic analysis validation',2025,authors=['Synthetic Author'])
        self.extraction={'status':'extracted','pages':deepcopy(PAGES),'content_hash':'synthetic-hash',
            'extraction_version':'synthetic-extraction','analysis_scope':'full_pdf_text'}
        for target in ('socket.socket.connect','socket.getaddrinfo'):
            block=patch(target,side_effect=AssertionError('ZERO external access'));block.start();self.addCleanup(block.stop)
        env=patch.dict(os.environ,{'ENABLE_PAID_API':'false'});env.start();self.addCleanup(env.stop)
        self.key='SYNTHETIC_SECRET_NOT_A_CREDENTIAL'

    def run_value(self,value=None,*,raw=None,finish='STOP',contract=BOUNDED_CONTRACT):
        payload=gemini(response_value() if value is None else value,raw=raw,finish=finish)
        analyzer=PaperAnalyzer(self.store,Mock(request=Mock(return_value=payload)),self.key,MODEL,
            request_profile=PROFILE,contract_version=contract)
        result=analyzer.analyze(self.paper,self.extraction,approved=True,free_tier_confirmed=True,submission_authorized=True)
        return result,analyzer

    def rejected(self,value,path,category,**counts):
        result,analyzer=self.run_value(value)
        self.assertEqual(result['status'],'analysis_failed');self.assertIsNone(self.store.get('analysis',paper_id(self.paper)))
        self.assertIsNone(self.store.get('analysis_segment',paper_id(self.paper)))
        item=next(d for d in result['validation_diagnostics'] if d['path']==path and d['category']==category)
        for key,val in counts.items():self.assertEqual(item[key],val)
        self.assertEqual(result['validation_context'],{'requested_model':MODEL,'request_profile':PROFILE,
            'analysis_contract':BOUNDED_CONTRACT,'provider_finish_reason':'STOP'})
        self.assertNotIn(self.key,json.dumps(result))
        return result,item

    def test_valid_response_has_source_checked_checkpoint_and_offline_reuse(self):
        result,analyzer=self.run_value()
        self.assertEqual(result['status'],'analyzed');self.assertEqual(result['prompt_version'],BOUNDED_CONTRACT)
        self.assertTrue(all(e['validation_status']=='verified_quote' for c in result['gaps'] for e in c['evidence']))
        again=analyzer.analyze(self.paper,self.extraction)
        self.assertTrue(again['cache_hit']);analyzer.transport.request.assert_called_once()

    def test_empty_objective(self):
        value=response_value();value['research_objective']['text']=' '
        self.rejected(value,'$.research_objective.text','empty_string',character_count=1,actual_type='string')

    def test_empty_claim(self):
        value=response_value();value['main_findings'][0]['text']=''
        self.rejected(value,'$.main_findings[0].text','empty_string',character_count=0)

    def test_empty_optional_arrays_and_uncertainty_are_allowed(self):
        value={'research_objective':{'text':'Not established from the supplied paper text.','evidence':[]},
            'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}
        result,_=self.run_value(value)
        self.assertEqual(result['status'],'analyzed');self.assertEqual(result['gaps'],[])
        self.assertEqual(result['research_objective']['validation_status'],'unverified')
        self.assertTrue(result['research_objective']['human_review_required'])

    def test_overlong_finding(self):
        value=response_value();value['main_findings'][0]['text']='PRIVATE_ANALYSIS_CONTENT_'*100
        result,diagnostic=self.rejected(value,'$.main_findings[0].text','max_length',character_count=2500)
        self.assertEqual(diagnostic['expected']['max_characters'],2000)
        self.assertNotIn('PRIVATE_ANALYSIS_CONTENT_',json.dumps(result))

    def test_overlong_quote(self):
        value=response_value();value['limitations'][0]['evidence'][0]['quote']='x'*301
        _,diagnostic=self.rejected(value,'$.limitations[0].evidence[0].quote','max_length',character_count=301)
        self.assertEqual(diagnostic['expected']['max_characters'],300)

    def test_quote_word_bound_is_not_relaxed(self):
        value=response_value();value['main_findings'][0]['evidence'][0]['quote']='a '*51
        self.rejected(value,'$.main_findings[0].evidence[0].quote','max_words',word_count=51)

    def test_wrong_field_type(self):
        value=response_value();value['gaps'][0]['reason_unanswered']={'private':'contents'}
        result,_=self.rejected(value,'$.gaps[0].reason_unanswered','wrong_type',actual_type='object',item_count=1)
        self.assertNotIn('contents',json.dumps(result))

    def test_missing_field(self):
        value=response_value();del value['research_objective']['text']
        self.rejected(value,'$.research_objective.text','missing_field',actual_type='missing')

    def test_unexpected_key_contents_are_not_logged(self):
        value=response_value();value['PRIVATE_CONTENT_IN_UNKNOWN_KEY']='PRIVATE_VALUE'
        result,_=self.rejected(value,'$','unexpected_field',unexpected_field_count=1)
        self.assertNotIn('PRIVATE_CONTENT_IN_UNKNOWN_KEY',json.dumps(result));self.assertNotIn('PRIVATE_VALUE',json.dumps(result))

    def test_nonpositive_or_boolean_page_rejected(self):
        for page,category in [(0,'minimum'),(True,'wrong_type'),('2','wrong_type')]:
            with self.subTest(page_type=type(page)):
                value=response_value();value['gaps'][0]['evidence'][0]['page_number']=page
                self.rejected(value,'$.gaps[0].evidence[0].page_number',category)

    def test_malformed_evidence_array(self):
        value=response_value();value['research_objective']['evidence']={'quote':'private'}
        self.rejected(value,'$.research_objective.evidence','wrong_type',actual_type='object')

    def test_invalid_gap_classification(self):
        value=response_value();value['gaps'][0]['kind']='author_said_so'
        self.rejected(value,'$.gaps[0].kind','invalid_enum',actual_type='string')

    def test_duplicate_json_keys_have_exact_path(self):
        raw='{"research_objective":{"text":"private one","text":"private two","evidence":[]},"main_findings":[],"limitations":[],"future_research":[],"gaps":[]}'
        result,_=self.run_value(raw=raw)
        self.assertEqual(result['validation_diagnostics'][0]['path'],'$.research_objective.text')
        self.assertEqual(result['validation_diagnostics'][0]['category'],'duplicate_key')
        self.assertNotIn('private one',json.dumps(result));self.assertNotIn('private two',json.dumps(result))

    def test_valid_json_but_semantic_enum_failure(self):
        value=response_value();value['gaps'][0]['kind']='EXPLICIT'
        result,_=self.run_value(raw=json.dumps(value))
        self.assertEqual(result['error_category'],'response_validation')
        self.assertEqual(result['validation_diagnostics'][0]['category'],'invalid_enum')

    def test_missing_support_does_not_invent_findings(self):
        value=response_value();value['main_findings']=[];value['gaps'][0]['evidence']=[]
        result,_=self.run_value(value)
        self.assertEqual(result['status'],'analyzed');self.assertEqual(result['main_findings'],[])
        self.assertEqual(result['gaps'][0]['evidence'],[]);self.assertEqual(result['gaps'][0]['validation_status'],'unverified')

    def test_valid_structure_but_false_quote_is_not_saved(self):
        value=response_value();value['gaps'][0]['evidence'][0]['quote']='PRIVATE fabricated passage not in the original PDF.'
        result,_=self.rejected(value,'$.gaps[0].evidence[0].quote','quote_not_found')
        self.assertEqual(result['error_category'],'invalid_citations')
        self.assertNotIn('PRIVATE fabricated',json.dumps(result))

    def test_out_of_range_physical_page_is_not_saved(self):
        value=response_value();value['gaps'][0]['evidence'][0]['page_number']=99
        self.rejected(value,'$.gaps[0].evidence[0].page_number','invalid_page')

    def test_multiple_failures_and_array_bounds_are_reported(self):
        value=response_value();value['research_objective']['text']='';value['gaps'][0]['reason_unanswered']=None
        value['main_findings']*=9;value['gaps']*=4
        result,_=self.run_value(value);paths={d['path'] for d in result['validation_diagnostics']}
        self.assertTrue({'$.research_objective.text','$.gaps[0].reason_unanswered','$.main_findings','$.gaps'}<=paths)
        self.assertLessEqual(len(result['validation_diagnostics']),64)

    def test_malformed_json_and_truncated_provider_finish_are_precise(self):
        bad,_=self.run_value(raw='{secret response')
        self.assertEqual(bad['validation_diagnostics'][0]['category'],'invalid_json')
        self.assertNotIn('secret response',json.dumps(bad))
        truncated,_=self.run_value(finish='MAX_TOKENS')
        self.assertEqual(truncated['validation_context']['provider_finish_reason'],'MAX_TOKENS')
        self.assertEqual(truncated['validation_diagnostics'][0]['path'],'$.candidates[0].finishReason')

    def test_credential_echo_and_untrusted_finish_reason_are_not_logged(self):
        value=response_value();value['research_objective']['text']=self.key
        result,_=self.run_value(value);self.assertEqual(result['validation_diagnostics'][0]['category'],'credential_echo')
        self.assertNotIn(self.key,json.dumps(result))
        result,_=self.run_value(finish='PRIVATE_UNKNOWN_REASON')
        self.assertEqual(result['validation_context']['provider_finish_reason'],'unrecognized')
        self.assertNotIn('PRIVATE_UNKNOWN_REASON',json.dumps(result))

    def test_schema_uses_only_supported_fields_and_matching_bounds(self):
        schema=bounded_schema([2,3]);p=schema['properties']
        self.assertEqual(p['main_findings']['maxItems'],8);self.assertEqual(p['gaps']['maxItems'],3)
        for claim in [p['research_objective'],p['main_findings']['items'],p['gaps']['items']]:
            evidence=claim['properties']['evidence'];self.assertEqual(evidence['maxItems'],3)
            number=evidence['items']['properties']['page_number'];self.assertEqual((number['minimum'],number['maximum']),(2,3))
        allowed={'type','description','properties','required','items','maxItems','enum','minimum','maximum'}
        def check(node):
            self.assertTrue(set(node)<=allowed)
            for n in node.get('properties',{}).values():check(n)
            if 'items' in node:check(node['items'])
        check(schema)
        self.assertNotIn('maxItems',ANALYSIS_SCHEMA['properties']['gaps'])
        self.assertIn('NONEMPTY',BOUNDED_INSTRUCTIONS);self.assertIn('empty',BOUNDED_INSTRUCTIONS.lower())

    def test_legacy_checkpoint_namespace_reuse_and_v3_invalidation(self):
        legacy,analyzer=self.run_value(contract=LEGACY_CONTRACT)
        again=analyzer.analyze(self.paper,self.extraction);self.assertTrue(again['cache_hit'])
        chunks=segments(self.extraction['pages'])
        old=analysis_keys(self.paper,self.extraction,chunks,12000,MODEL,PROFILE)
        new=analysis_keys(self.paper,self.extraction,chunks,12000,MODEL,PROFILE,contract_version=BOUNDED_CONTRACT)
        self.assertEqual(old[2],new[2]);self.assertNotEqual(old[0],new[0])
        self.assertIsNone(self.store.get('analysis',paper_id(self.paper),new[1],new[2]))
        current,_=self.run_value();self.assertEqual(current['prompt_version'],BOUNDED_CONTRACT)

    def test_v3_partial_checkpoints_resume_only_missing_segments(self):
        extraction={**self.extraction,'pages':[{'page_number':1,'text':PAGES[0]['text']*8},PAGES[1]]}
        def reply(url,*,body,**kwargs):
            data=json.loads(body['contents'][0]['parts'][0]['text'])
            if 'source_fragments' in data:
                f=data['source_fragments'][0]
                value={'research_objective':{'text':'SYNTHETIC research objective.','evidence':[{'quote':f['text'][:60],'page_number':f['page_number']}]},
                    'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}
            else:
                from test_consolidation import selection
                value=selection(data['catalog'])
            return gemini(value)
        calls=[0]
        def interrupted(*a,**kw):
            calls[0]+=1
            if calls[0]==2:raise DiscoveryError('SYNTHETIC quota failure',code='rate_limit')
            return reply(*a,**kw)
        first=PaperAnalyzer(self.store,Mock(request=Mock(side_effect=interrupted)),self.key,MODEL,
            segment_chars=1000,request_profile=PROFILE,contract_version=BOUNDED_CONTRACT)
        failed=first.analyze(self.paper,extraction,approved=True,free_tier_confirmed=True,submission_authorized=True)
        self.assertEqual(failed['status'],'analysis_failed');self.assertEqual(len(self.store.list_artifacts('analysis_segment')),1)
        checkpoint=deepcopy(self.store.list_artifacts('analysis_segment')[0])
        second=PaperAnalyzer(self.store,Mock(request=Mock(side_effect=reply)),self.key,MODEL,
            segment_chars=1000,request_profile=PROFILE,contract_version=BOUNDED_CONTRACT)
        complete=second.analyze(self.paper,extraction,approved=True,free_tier_confirmed=True,submission_authorized=True)
        self.assertEqual(complete['status'],'analyzed')
        self.assertEqual(second.transport.request.call_count,len(segments(extraction['pages'],size=1000)))
        from analysis.review import artifact_rows
        self.assertIn(checkpoint,[r['record'] for r in artifact_rows(self.store,'analysis_segment',paper_id(self.paper))])


class ControlledPilotValidationTests(unittest.TestCase):
    setUp=IndependentPilotTests.setUp
    authority=IndependentPilotTests.authority
    selected=IndependentPilotTests.selected
    processed=IndependentPilotTests.processed

    def test_cli_v3_preview_is_read_only_and_keeps_selection(self):
        self.processed(2);selection=deepcopy(self.pilot.record()['selected']);before=self.store.path.read_bytes()
        with patch('sys.stdout',new_callable=StringIO) as output:
            code=main(['--data-dir',str(self.store.data_dir),'preview','--pilot-id',self.pilot.ident,
                '--stage','analysis','--available-only','--analysis-contract',BOUNDED_CONTRACT])
        self.assertEqual(code,0);preview=json.loads(output.getvalue())
        self.assertEqual(preview['inputs']['analysis_contract'],BOUNDED_CONTRACT)
        self.assertEqual(preview['request_ceiling'],2);self.assertEqual(preview['inputs']['selected'],selection)
        self.assertEqual(before,self.store.path.read_bytes());self.assertFalse(preview['approval_created'])

    def test_old_grant_cannot_authorize_new_contract_and_first_failure_stops_batch(self):
        self.processed(2);old=self.authority('analysis')
        self.pilot.analysis_contract=BOUNDED_CONTRACT;self.pilot.available_only=True
        before=len(self.fake.calls)
        with self.assertRaises(ProcessingError):self.pilot.analyze(*old)
        self.assertEqual(len(self.fake.calls),before)
        original=self.fake.__call__
        def oversized(request,**kw):
            response=original(request,**kw);data=json.loads(response.read())
            value=json.loads(data['candidates'][0]['content']['parts'][0]['text'])
            value['research_objective']['text']='SECRET_RESULT_'*200
            return Response(json.dumps(provider(value)).encode())
        cached_before=deepcopy(self.store.list_artifacts('pilot_http_cache'))
        self.pilot.opener=oversized;auth=self.authority('analysis');results=self.pilot.analyze(*auth)
        self.assertEqual(len(results),1);self.assertEqual(results[0]['status'],'analysis_failed')
        self.assertEqual(json.loads(auth[1].read_text())['http_attempts'],1)
        self.assertEqual(results[0]['validation_diagnostics'][0]['path'],'$.research_objective.text')
        self.assertEqual(self.store.list_artifacts('analysis'),[]);self.assertEqual(self.store.list_artifacts('analysis_segment'),[])
        # No invalid provider body enters the persistent scoped response cache.
        self.assertEqual(self.store.list_artifacts('pilot_http_cache'),cached_before)
        self.assertNotIn('SECRET_RESULT_',json.dumps(self.store.events('analysis',results[0]['paper_id'])))
        attempts=len(self.fake.calls);self.pilot.analyze(*auth);self.assertEqual(len(self.fake.calls),attempts)

    def test_valid_batch_validates_both_papers_and_reuses_v3_checkpoints(self):
        ids=self.processed(2);self.pilot.analysis_contract=BOUNDED_CONTRACT;self.pilot.available_only=True
        selection=deepcopy(self.pilot.record()['selected']);auth=self.authority('analysis');results=self.pilot.analyze(*auth)
        self.assertEqual(len(results),2);self.assertTrue(all(r['status']=='analyzed' for r in results))
        self.assertEqual(json.loads(auth[1].read_text())['http_attempts'],2)
        calls=len(self.fake.calls);again=self.pilot.analyze(*auth)
        self.assertTrue(all(r['cache_hit'] for r in again));self.assertEqual(len(self.fake.calls),calls)
        self.assertEqual(self.pilot.record()['selected'],selection)
        for item in self.pilot._analysis_plan():self.assertTrue(item['segment_version'].startswith(BOUNDED_CONTRACT+':'))

    def test_invalid_quote_not_in_http_cache_or_checkpoint(self):
        self.processed(2);self.pilot.analysis_contract=BOUNDED_CONTRACT;self.pilot.available_only=True
        original=self.fake.__call__
        def wrong_quote(request,**kw):
            response=original(request,**kw);data=json.loads(response.read());value=json.loads(data['candidates'][0]['content']['parts'][0]['text'])
            value['research_objective']['evidence'][0]['quote']='SYNTHETIC invented source quote.'
            return Response(json.dumps(provider(value)).encode())
        self.pilot.opener=wrong_quote;auth=self.authority('analysis');result=self.pilot.analyze(*auth)[0]
        self.assertEqual(result['error_category'],'invalid_citations')
        self.assertEqual(self.store.list_artifacts('analysis'),[]);self.assertEqual(self.store.list_artifacts('analysis_segment'),[])
        self.assertFalse(any('SYNTHETIC invented source quote.' in json.dumps(r) for r in self.store.list_artifacts('pilot_http_cache')))


def load_tests(loader,tests,pattern):
    suite=unittest.TestSuite()
    for cls in (AnalysisValidationTests,ControlledPilotValidationTests):suite.addTests(loader.loadTestsFromTestCase(cls))
    return suite
