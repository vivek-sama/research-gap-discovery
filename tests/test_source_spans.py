"""Synthetic v6 source spans; never imports private paper quotations or responses."""
from contextlib import closing
from copy import deepcopy
from io import StringIO
import json
import sqlite3
import unittest
from unittest.mock import Mock,patch

from analysis import source_spans as spans
from analysis.paper import PaperAnalyzer,analysis_segments,analysis_keys,validate_checkpoint,validate_completion
from analysis.response_validation import validate_source_quotes
from analysis.schema import SPAN_CONTRACT,QUOTATION_CONTRACT,ValidationFailure
from processing.records import ProcessingError,paper_id
from research.independent_pilot import MODEL,PROFILE,Pilot
from research.pilot_cli import main as pilot_main
from research.pilot_demo import Response,provider
from test_processing import gemini,response_value
from test_consolidation import selection
from analysis.review import prepare_review,draft_document,apply_review,artifact_rows
from analysis.schema import source_contract
from analysis.synthesis import source_catalog
from analysis import citation_synthesis as v5
from analysis.rejected_capture import CaptureExecution,RejectedResponseStore
from discovery.transport import Transport
from discovery.models import DiscoveryError,Paper
from api.service import ResearchService
from reporting.segment_review import render_segment_report
from research.workflow import build_run,export_run
from citation_fixtures import response as synthesis_response
import test_analysis_validation as fixtures

PASSAGE=('The synthetic study reports associations in one sample and does not establish causality. '
    'Future research should examine how context, professional judgment, and responsible use affect interpretation, '
    'preserving these qualifications rather than presenting exploratory findings as established general conclusions.')


def wire(ids):
    claim=lambda text:{'text':text,'evidence_span_ids':list(ids)}
    return {'research_objective':claim('SYNTHETIC objective.'),'main_findings':[claim('SYNTHETIC finding.')],
        'limitations':[claim('SYNTHETIC limitation.')],'future_research':[claim('SYNTHETIC proposal.')],
        'gaps':[{'question':'SYNTHETIC how might context matter?','kind':'inferred',
                 'reason_unanswered':'The supplied paper leaves this inference uncertain.','evidence_span_ids':list(ids)}]}


class RegistryTests(unittest.TestCase):
    setUp=fixtures.AnalysisValidationTests.setUp

    def registry(self,text=PASSAGE):
        self.extraction['content_hash']='a'*64
        self.extraction['pages']=[{'page_number':1,'text':text}]
        return spans.build_registry(paper_id(self.paper),self.extraction)

    def test_synthetic_310_character_passage_is_exact_including_qualifications(self):
        self.assertEqual((len(PASSAGE),len(PASSAGE.split())),(310,38))
        registry=self.registry();sid=next(s for s,r in registry['spans'].items() if r['text']==PASSAGE)
        original=wire([sid]);before=deepcopy(original)
        value,audit=spans.materialize(original,registry,self.extraction,registry['spans'])
        self.assertEqual(value['main_findings'][0]['evidence'],[{'quote':PASSAGE,'page_number':1}])
        self.assertEqual(original,before);self.assertNotIn('...',value['main_findings'][0]['evidence'][0]['quote'])
        self.assertEqual(audit['selections'][0]['start'],0)
        self.assertEqual(audit['selections'][0]['end'],310)

    def test_cross_page_sentence_is_never_one_span_or_single_evidence_entry(self):
        self.registry();self.extraction['pages']=[{'page_number':1,'text':'SYNTHETIC predictive methods include gradient'},
            {'page_number':2,'text':'boosting and require further study.'}]
        registry=spans.build_registry(paper_id(self.paper),self.extraction)
        ids=[next(s for s,r in registry['spans'].items() if r['page_number']==n) for n in (1,2)]
        result,_=spans.materialize(wire(ids),registry,self.extraction,ids)
        self.assertEqual([e['page_number'] for e in result['main_findings'][0]['evidence']],[1,2])
        self.assertEqual(len(result['main_findings'][0]['evidence']),2)
        historical={'research_objective':{'text':'SYNTHETIC objective','evidence':[{
            'quote':self.extraction['pages'][0]['text']+' '+self.extraction['pages'][1]['text'],'page_number':1}]},
            'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}
        with self.assertRaises(ValidationFailure):validate_source_quotes(historical,self.extraction['pages'],contract_version=QUOTATION_CONTRACT)
        self.assertTrue(all(r['text'] in self.extraction['pages'][r['page_number']-1]['text'] for r in registry['spans'].values()))

    def test_generation_is_deterministic_and_identifiers_are_unique(self):
        registry=self.registry();self.assertEqual(registry,spans.build_registry(paper_id(self.paper),deepcopy(self.extraction)))
        self.assertEqual(len(registry['spans']),len(set(registry['spans'])))
        self.assertTrue(all(s.startswith('sp-') and len(s)==27 for s in registry['spans']))

    def test_span_offsets_hashes_and_unicode_whitespace_are_verbatim(self):
        text='  SYNTHETIC caf\u00e9\u00a0evidence\r\nwith qualifications.\n\nSecond\tparagraph\u2014remain cautious. '
        registry=self.registry(text)
        for row in registry['spans'].values():
            self.assertEqual(row['text'],text[row['start']:row['end']])
            self.assertEqual(row['span_content_sha256'],spans.text_hash(row['text']))
            self.assertEqual(row['source_extraction_sha256'],spans.digest(self.extraction['pages']))
        self.assertTrue(all(r['all_nonwhitespace_covered'] for r in registry['coverage']))

    def test_long_paragraphs_cover_every_word_without_arbitrary_character_slices(self):
        text=' '.join(f'word{i}' for i in range(400))+'; '+PASSAGE
        registry=self.registry(text)
        for r in registry['spans'].values():
            self.assertLessEqual(len(r['text']),400);self.assertLessEqual(len(r['text'].split()),50)
            self.assertTrue(r['start']==0 or text[r['start']-1].isspace() or text[r['start']-1] in ';\u2014.!?')
        covered=set()
        for row in registry['spans'].values():covered.update(range(row['start'],row['end']))
        self.assertTrue(all(i in covered for i,c in enumerate(text) if not c.isspace()))
        self.assertLessEqual(sum(len(r['text']) for r in registry['spans'].values()),3*len(text))

    def test_unrepresentable_word_and_missing_source_text_fail_closed(self):
        for text in ('x'*401,'','\n\t '):
            with self.subTest(length=len(text)),self.assertRaises(ProcessingError):self.registry(text)

    def test_incorrect_physical_page_map_is_rejected(self):
        self.registry();self.extraction['pages'][0]['page_number']=2
        with self.assertRaises(ProcessingError):spans.build_registry(paper_id(self.paper),self.extraction)

    def test_invalid_span_id_is_rejected_without_substitution(self):
        registry=self.registry()
        with self.assertRaises(ValidationFailure) as exc:spans.materialize(wire(['sp-'+'0'*24]),registry,self.extraction,registry['spans'])
        self.assertEqual(exc.exception.diagnostics[0]['category'],'invalid_span_id')

    def test_duplicate_reference_and_wrong_segment_scope_are_rejected(self):
        registry=self.registry();ids=list(registry['spans'])
        with self.assertRaises(ValidationFailure):spans.materialize(wire([ids[0],ids[0]]),registry,self.extraction,ids)
        with self.assertRaises(ValidationFailure):spans.materialize(wire([ids[0]]),registry,self.extraction,ids[1:])

    def test_stale_extraction_and_changed_registry_text_offsets_or_pages_are_rejected(self):
        original=self.registry();sid=next(iter(original['spans']))
        changed=deepcopy(self.extraction);changed['pages'][0]['text']+=' New evidence.'
        with self.assertRaises(ProcessingError):spans.materialize(wire([sid]),original,changed,original['spans'])
        for name,value in [('text','Forged.'),('start',1),('page_number',2),('source_extraction_sha256','0'*64)]:
            registry=deepcopy(original);registry['spans'][sid][name]=value
            with self.subTest(field=name),self.assertRaises(ProcessingError):spans.materialize(wire([sid]),registry,self.extraction,registry['spans'])

    def test_same_text_new_pdf_or_other_paper_has_different_span_ids(self):
        first=self.registry();self.extraction['content_hash']='b'*64
        second=spans.build_registry(paper_id(self.paper),self.extraction)
        self.assertFalse(set(first['spans'])&set(second['spans']))
        third=spans.build_registry('paper-'+'c'*32,self.extraction)
        self.assertFalse(set(second['spans'])&set(third['spans']))

    def test_model_cannot_override_quotes_pages_or_supply_missing_span_field(self):
        registry=self.registry();sid=next(iter(registry['spans']))
        for change in ({'quote':'Edited ... quotation'},{'page_number':2},{'evidence':[]}):
            value=wire([sid]);value['main_findings'][0].update(change)
            with self.assertRaises(ValidationFailure):spans.materialize(value,registry,self.extraction,registry['spans'])
        value=wire([sid]);del value['main_findings'][0]['evidence_span_ids']
        with self.assertRaises(ValidationFailure):spans.materialize(value,registry,self.extraction,registry['spans'])

    def test_adjacent_windows_stay_on_one_page_and_within_limits(self):
        registry=self.registry('First complete sentence. Second complete sentence.\n\nSeparate paragraph.')
        self.assertTrue(any(r['boundary']=='adjacent_units_same_paragraph' for r in registry['spans'].values()))
        self.assertFalse(any('Separate paragraph.' in r['text'] and 'Second' in r['text'] for r in registry['spans'].values()))

    def test_segment_boundaries_do_not_cut_or_omit_any_span(self):
        self.registry((PASSAGE+' ')*12)
        chunks=analysis_segments(self.paper,self.extraction,1000,SPAN_CONTRACT)
        self.assertGreater(len(chunks),1)
        selected=[f['span_id'] for chunk in chunks for f in chunk]
        registry=spans.build_registry(paper_id(self.paper),self.extraction)
        self.assertEqual(set(selected),set(registry['spans']));self.assertEqual(len(selected),len(set(selected)))
        for chunk in chunks:
            for f in chunk:self.assertEqual(f['text'],self.extraction['pages'][0]['text'][f['start']:f['end']])


class AnalyzerSpanTests(unittest.TestCase):
    setUp=fixtures.AnalysisValidationTests.setUp

    def run_v6(self,*,change=None,size=12000,interrupted=False):
        self.extraction.update(content_hash='a'*64,pages=[{'page_number':1,'text':PASSAGE}])
        bodies=[]
        def reply(url,*,body,validator,**kwargs):
            bodies.append(deepcopy(body));payload=json.loads(body['contents'][0]['parts'][0]['text'])
            value=wire([payload['source_spans'][0]['span_id']]) if 'source_spans' in payload else selection(payload['catalog'])
            if change:change(value)
            result=gemini(value);validator(result);return result
        transport=Mock(request=Mock(side_effect=reply))
        analyzer=PaperAnalyzer(self.store,transport,self.key,MODEL,request_profile=PROFILE,contract_version=SPAN_CONTRACT,segment_chars=size)
        result=analyzer.analyze(self.paper,self.extraction,approved=True,free_tier_confirmed=True,submission_authorized=True)
        return result,analyzer,bodies

    def test_v6_wire_schema_ids_only_and_downstream_quotes_are_authentic(self):
        result,analyzer,bodies=self.run_v6()
        self.assertEqual(result['status'],'analyzed');self.assertFalse(result['researcher_approved'])
        self.assertEqual(result['substantive_verification_status'],'pending_researcher_review')
        body=bodies[0];payload=json.loads(body['contents'][0]['parts'][0]['text'])
        self.assertIn('source_spans',payload);self.assertNotIn('source_fragments',payload)
        serialized=json.dumps(body['generationConfig']['responseSchema'])
        self.assertIn('evidence_span_ids',serialized);self.assertNotIn('"quote"',serialized);self.assertNotIn('"page_number"',serialized)
        for claim in result['main_findings']:
            self.assertEqual(claim['source_authenticity'],'quote_locations_verified')
            self.assertEqual(claim['evidentiary_relevance'],'pending_researcher_review')
            self.assertTrue(claim['human_review_required'])
            self.assertTrue(all(e['quote'] in PASSAGE for e in claim['evidence']))

    def test_irrelevant_authentic_selection_does_not_become_substantively_accepted(self):
        def unsupported(value):value['main_findings'][0]['text']='SYNTHETIC investment profit is guaranteed by an unrelated measurement.'
        result,_,_=self.run_v6(change=unsupported)
        self.assertFalse(result['researcher_approved'])
        self.assertEqual(result['main_findings'][0]['evidentiary_relevance'],'pending_researcher_review')
        self.assertIsNone(self.store.get('analysis_reviewed',paper_id(self.paper)))

    def test_missing_evidence_and_inferred_gap_remain_explicitly_unreviewed(self):
        def missing(value):value['gaps'][0]['evidence_span_ids']=[]
        result,_,_=self.run_v6(change=missing)
        self.assertEqual(result['gaps'][0]['kind'],'inferred')
        self.assertEqual(result['gaps'][0]['attribution'],'AI_inference_not_attributed_to_authors')
        self.assertEqual(result['gaps'][0]['validation_status'],'unverified')
        self.assertTrue(result['gaps'][0]['human_review_required'])

    def test_unknown_span_failure_saves_no_accepted_analysis_or_checkpoint(self):
        def invalid(value):value['main_findings'][0]['evidence_span_ids']=['sp-'+'f'*24]
        result,_,_=self.run_v6(change=invalid)
        self.assertEqual(result['status'],'analysis_failed');self.assertEqual(result['error_category'],'invalid_citations')
        self.assertIsNone(self.store.get('analysis',paper_id(self.paper)))
        self.assertIsNone(self.store.get('analysis_segment',paper_id(self.paper)))

    def test_cache_replay_is_offline_and_tampered_selection_is_not_reused(self):
        result,analyzer,_=self.run_v6();self.assertEqual(result['status'],'analyzed')
        again=analyzer.analyze(self.paper,self.extraction);self.assertTrue(again['cache_hit']);analyzer.transport.request.assert_called_once()
        chunks=analysis_segments(self.paper,self.extraction,12000,SPAN_CONTRACT)
        _,version,key=analysis_keys(self.paper,self.extraction,chunks,12000,MODEL,PROFILE,contract_version=SPAN_CONTRACT)
        changed=deepcopy(result);changed['source_span_audit']['segments'][0]['selection_response']['main_findings'][0]['evidence_span_ids']=['sp-'+'0'*24]
        self.store.put('analysis',paper_id(self.paper),version,key,changed)
        failed=analyzer.analyze(self.paper,self.extraction)
        self.assertEqual(failed['status'],'analysis_failed');self.assertEqual(failed['error_category'],'cache_validation')
        analyzer.transport.request.assert_called_once()

    def test_checkpoint_reconstruction_rejects_changed_materialized_quote(self):
        result,_,_=self.run_v6();self.assertEqual(result['status'],'analyzed')
        checkpoint=deepcopy(self.store.get('analysis_segment',paper_id(self.paper)))
        checkpoint['response']['main_findings'][0]['evidence'][0]['quote']='Fabricated.'
        chunks=analysis_segments(self.paper,self.extraction,12000,SPAN_CONTRACT)
        with self.assertRaises(ProcessingError):validate_checkpoint(checkpoint,paper_id(self.paper),self.extraction,chunks,0,12000,contract_version=SPAN_CONTRACT)

    def test_v5_and_v6_cache_namespaces_and_input_keys_are_isolated(self):
        result,analyzer,_=self.run_v6();chunks=analysis_segments(self.paper,self.extraction,12000,SPAN_CONTRACT)
        v6=analysis_keys(self.paper,self.extraction,chunks,12000,MODEL,PROFILE,contract_version=SPAN_CONTRACT)
        v5=analysis_keys(self.paper,self.extraction,chunks,12000,MODEL,PROFILE,contract_version=QUOTATION_CONTRACT)
        self.assertNotEqual(v5,v6);self.assertNotEqual(v5[2],v6[2])
        self.assertIsNone(self.store.get('analysis',paper_id(self.paper),v5[1],v5[2]))
        with self.assertRaises(ProcessingError):validate_completion({**result,'prompt_version':QUOTATION_CONTRACT},paper_id(self.paper),self.extraction,MODEL,True,expected_contract=SPAN_CONTRACT)

    def test_cache_cannot_remove_substantive_review_safeguards(self):
        result,_,_=self.run_v6();changed=deepcopy(result)
        changed['main_findings'][0].update(human_review_required=False,evidentiary_relevance='verified')
        with self.assertRaises(ProcessingError):validate_completion(changed,paper_id(self.paper),self.extraction,MODEL,True)
        changed['source_analysis_contract']=QUOTATION_CONTRACT
        with self.assertRaises(ProcessingError):validate_completion(changed,paper_id(self.paper),self.extraction,MODEL,True)

    def test_multi_segment_resume_consolidation_and_offline_cache_replay(self):
        self.extraction.update(content_hash='a'*64,pages=[{'page_number':1,'text':(PASSAGE+' ')*12}])
        calls=[]
        def reply(url,*,body,validator,**kwargs):
            payload=json.loads(body['contents'][0]['parts'][0]['text']);calls.append(payload)
            if len(calls)==2:raise DiscoveryError('SYNTHETIC interruption',code='rate_limit')
            if 'source_spans' in payload:
                value=wire([payload['source_spans'][0]['span_id']])
                for role in ('main_findings','limitations','future_research'):
                    value[role][0]['text']+=f" Segment {payload['segment']}."
                value['research_objective']['text']+=f" Segment {payload['segment']}."
                value['gaps'][0]['question']+=f" Segment {payload['segment']}?"
            else:value=selection(payload['catalog'])
            result=gemini(value);validator(result);return result
        transport=Mock(request=Mock(side_effect=reply))
        analyzer=PaperAnalyzer(self.store,transport,self.key,MODEL,request_profile=PROFILE,contract_version=SPAN_CONTRACT,segment_chars=1000)
        options=dict(approved=True,free_tier_confirmed=True,submission_authorized=True)
        self.assertEqual(analyzer.analyze(self.paper,self.extraction,**options)['status'],'analysis_failed')
        checkpoint=deepcopy(self.store.list_artifacts('analysis_segment')[0])
        result=analyzer.analyze(self.paper,self.extraction,**options)
        self.assertEqual(result['status'],'analyzed',result.get('errors'))
        self.assertEqual(result['consolidation']['format'],'source_id_selection')
        self.assertEqual(result['segments'],len(analysis_segments(self.paper,self.extraction,1000,SPAN_CONTRACT)))
        self.assertIn(checkpoint,[r['record'] for r in artifact_rows(self.store,'analysis_segment',paper_id(self.paper))])
        count=transport.request.call_count
        self.assertTrue(analyzer.analyze(self.paper,self.extraction)['cache_hit'])
        self.assertEqual(transport.request.call_count,count)

    def test_v6_invalid_selection_diagnostic_capture_keeps_exact_http_bytes_untrusted(self):
        self.extraction.update(content_hash='a'*64,pages=[{'page_number':1,'text':PASSAGE}])
        raw=json.dumps(provider(wire(['sp-'+'0'*24])),indent=2).encode()+b'\n'
        opener=Mock(return_value=Response(raw))
        transport=Transport(self.store,live=True,opener=opener,max_attempts=1,sleep=lambda _:None)
        analyzer=PaperAnalyzer(self.store,transport,self.key,MODEL,request_profile=PROFILE,contract_version=SPAN_CONTRACT)
        private=RejectedResponseStore(self.root/'private-diagnostics')
        capture=CaptureExecution('synthetic-v6-failure',store=private)
        result=analyzer.analyze(self.paper,self.extraction,approved=True,free_tier_confirmed=True,
            submission_authorized=True,diagnostic_capture=capture)
        self.assertEqual(result['status'],'analysis_failed');self.assertEqual(result['error_category'],'invalid_citations')
        self.assertEqual(result['diagnostic_capture']['status'],'saved')
        record,restored=private.load(result['diagnostic_capture']['artifact_id'])
        self.assertEqual(restored,raw);self.assertFalse(record['trusted'])
        self.assertEqual(record['metadata']['evidence_contract'],SPAN_CONTRACT)
        self.assertEqual(record['diagnostics'][0]['path'],'$.research_objective.evidence_span_ids[0]')
        self.assertEqual(opener.call_count,1);self.assertEqual(transport.requests,1)
        self.assertIsNone(self.store.get('analysis',paper_id(self.paper)))
        self.assertIsNone(self.store.get('analysis_segment',paper_id(self.paper)))
        with closing(sqlite3.connect(self.store.path)) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM cache').fetchone()[0],0)

    def test_v6_sources_flow_into_unchanged_v5_citation_validator_and_reports(self):
        analyses=[]
        for number in (1,2):
            self.paper=Paper(f'SYNTHETIC source-span independent study {number}',2025)
            result,_,_=self.run_v6();analyses.append(result)
            self.store.put('extraction',paper_id(self.paper),self.extraction['extraction_version'],self.extraction['content_hash'],self.extraction)
        catalog=v5.from_analyses(source_catalog(analyses,self.store),analyses,self.store,synthetic=True)
        result=v5.validate_synthesis(synthesis_response(catalog),catalog)
        self.assertTrue(all(len(o['supporting_paper_ids'])>=2 for o in result['opportunities']))
        bad=synthesis_response(catalog);bad['opportunities'][0]['relationship']['claim_ids']=['C999']
        with self.assertRaises(ProcessingError):v5.validate_synthesis(bad,catalog)
        # Local exact grouping and exports only: no model or verification sources.
        run=build_run('SYNTHETIC v6 report',self.store,analyses,synthetic=True,max_verify=0)
        paths=export_run(run,self.root/'reports',excel=True)
        from pathlib import Path
        self.assertIn('SYNTHETIC',Path(paths['html']).read_text(encoding='utf-8'))
        from zipfile import ZipFile
        with ZipFile(paths['excel']) as workbook:self.assertIn('xl/workbook.xml',workbook.namelist())
        self.assertTrue(all(not a['researcher_approved'] for a in run['analyses']))


class PilotSpanTests(unittest.TestCase):
    setUp=fixtures.ControlledPilotValidationTests.setUp
    authority=fixtures.ControlledPilotValidationTests.authority
    selected=fixtures.ControlledPilotValidationTests.selected
    processed=fixtures.ControlledPilotValidationTests.processed

    def configure(self):
        ids=self.processed(2)
        for pid in ids:
            extraction=self.store.get('extraction',pid)
            extraction['pages'][0]['text']=PASSAGE
            self.store.put('extraction',pid,extraction['extraction_version'],extraction['content_hash'],extraction)
        self.pilot=Pilot(self.store,self.pilot.ident,opener=self.fake,mocked=True,
            analysis_contract=SPAN_CONTRACT,analysis_paper_id=ids[0])
        return ids

    def test_read_only_single_paper_preview_cli_and_old_authorization_isolation(self):
        ids=self.processed(2);old=self.authority('analysis');old_bytes=[p.read_bytes() for p in old]
        self.pilot=Pilot(self.store,self.pilot.ident,opener=self.fake,mocked=True,
            analysis_contract=SPAN_CONTRACT,analysis_paper_id=ids[0])
        before=self.store.path.read_bytes()
        with patch('sys.stdout',new_callable=StringIO) as output:
            code=pilot_main(['--data-dir',str(self.store.data_dir),'preview','--pilot-id',self.pilot.ident,
                '--stage','analysis','--analysis-contract',SPAN_CONTRACT,'--analysis-paper-id',ids[0]])
        self.assertEqual(code,0);preview=json.loads(output.getvalue())
        self.assertEqual(preview['request_ceiling'],1);self.assertFalse(preview['approval_created'])
        self.assertEqual(preview['inputs']['selected'],self.pilot.record()['selected'])
        self.assertEqual(before,self.store.path.read_bytes())
        with self.assertRaises(ProcessingError):self.pilot.analyze(*old)
        self.assertEqual([p.read_bytes() for p in old],old_bytes)

    def test_review_api_draft_approval_and_report_preserve_canonical_evidence(self):
        ids=self.configure()
        def opened(request,**kwargs):
            payload=json.loads(json.loads(request.data)['contents'][0]['parts'][0]['text'])
            sid=next(s['span_id'] for s in payload['source_spans'] if s['text']==PASSAGE)
            return Response(json.dumps(provider(wire([sid]))).encode())
        self.pilot.opener=opened;auth=self.authority('analysis')
        result=self.pilot.analyze(*auth)[0]
        self.assertEqual(result['status'],'analyzed',result.get('errors'))
        self.assertIsNone(self.store.get('analysis',ids[1]))
        bundle=prepare_review(self.store,ids[0],segment_chars=48000)
        self.assertEqual(source_contract(bundle),SPAN_CONTRACT)
        self.assertTrue(bundle['original_segments'][0]['span_selection_response'])
        doc=draft_document(bundle);saved=apply_review(self.store,doc)
        self.assertFalse(saved['revision']['approved'])
        self.assertIsNone(self.store.get('analysis_reviewed',ids[0]))
        service=ResearchService(self.store.data_dir,self.root/'reports',synthetic=True,segment_chars=48000)
        self.assertEqual(service.evidence(ids[0],{'evidence':[{'quote':PASSAGE,'page_number':1}]})['evidence'][0]['validation_status'],'verified_quote')
        self.assertIsNotNone(service.page(ids[0],1,PASSAGE)['highlight'])
        report=render_segment_report(bundle,self.root/'review.html')
        self.assertIn('provisional',report.read_text(encoding='utf-8').lower())
        doc['finalize']=True
        with self.assertRaises(ProcessingError):apply_review(self.store,doc,approve=True)
        doc['reviewer']='SYNTHETIC reviewer';doc['attestations']={k:True for k in doc['attestations']}
        for item in doc['items']:item.update(decision='select',approved=True)
        approved=apply_review(self.store,doc,approve=True)['analysis']
        self.assertEqual(source_contract(approved),SPAN_CONTRACT)
        self.assertEqual(approved['main_findings'][0]['evidentiary_relevance'],'researcher_attested_support_not_independently_verified')
        self.assertTrue(source_catalog([approved],self.store)['evidence'])
        self.assertEqual(self.store.get('analysis',ids[0])['source_span_audit'],result['source_span_audit'])


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(cls) for cls in (RegistryTests,AnalyzerSpanTests,PilotSpanTests))
