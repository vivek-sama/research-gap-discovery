"""Independent orchestration: synthetic papers, fake HTTP, no external services."""
from contextlib import closing
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4
from zipfile import ZipFile

from pypdf import PdfReader, PdfWriter

from analysis.paper import PaperAnalyzer, analysis_keys, segments
from analysis.review import prepare_review
from processing.records import ProcessingError, ProcessingStore, digest, paper_id, paper_from_dict
from research.demo import synthetic_pdf
from research.independent_pilot import Pilot, PROFILE, MODEL
from research.pilot_control import Authority, BoundedTransport, Gate
from research.pilot_demo import (TOPIC, SENTENCES, FakeProviders, synthetic_approval,
    mark_synthetic_candidates, run_demo)
from research.pilot_cli import main


class IndependentPilotTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.store=ProcessingStore(self.root/'data/discovery.sqlite3',self.root/'data')
        self.fake=FakeProviders()
        for target in ('socket.socket.connect','socket.getaddrinfo'):
            guard=patch(target,side_effect=AssertionError('ZERO network permitted'));guard.start();self.addCleanup(guard.stop)
        env=patch.dict(os.environ,{'ENABLE_PAID_API':'false','FREE_TIER_CONFIRMED':'true','GEMINI_API_KEY':'synthetic-provider-key'})
        env.start();self.addCleanup(env.stop)
        self.pilot=Pilot.create(self.store,TOPIC,queries=['soil moisture sensor reliability field plots'],
            synthetic=True,opener=self.fake,mocked=True,extraction_engine='pypdf',reports_dir=self.root/'reports')

    def authority(self,stage,pilot=None,**kw):
        return synthetic_approval(pilot or self.pilot,stage,self.root,**kw)

    def selected(self,count=2):
        self.pilot.discover(*self.authority('discovery'));mark_synthetic_candidates(self.pilot)
        ids=[paper_id(paper_from_dict(p)) for p in self.pilot.candidates()][:count]
        self.pilot.select(ids,'SYNTHETIC independently discovered soil field studies.')
        return ids

    def processed(self,count=2,*,blank=False,long=False):
        ids=self.selected(count)
        for index,pid in enumerate(ids):
            content=synthetic_pdf('SYNTHETIC DOCUMENT. '+(' '.join(SENTENCES)+' ')*(10 if long and index==0 else 1))
            if blank and index==0:
                writer=PdfWriter();writer.append(PdfReader(BytesIO(content)));writer.add_blank_page(width=612,height=792)
                output=BytesIO();writer.write(output);content=output.getvalue()
            path=self.root/(pid+'.pdf');path.write_bytes(content)
            self.pilot.import_pdf(pid,path,confirm_identity=True,confirm_permitted=True)
        self.pilot.extract();return ids

    def analyzed(self,count=2):
        self.processed(count);self.pilot.analyze(*self.authority('analysis'))

    def test_complete_new_non_vc_five_paper_workflow_and_restart_exports(self):
        self.analyzed(5);approval,ledger=self.authority('synthesis')
        status=self.pilot.synthesize(approval,ledger);self.assertEqual(status['state'],'ready')
        files=self.pilot.report();self.assertTrue(all(Path(p).is_file() for p in files.values()))
        run=json.loads(Path(files['json']).read_text());self.assertEqual(len(run['analyses']),5)
        self.assertEqual(len(run['synthesis']['candidates']),3);self.assertTrue(run['synthetic'])
        # A new pilot uses the current contract, and the report names the rules that judged it.
        self.assertEqual(run['method_versions']['synthesis'],'source-aware-synthesis-v5.1')
        self.assertEqual(run['method_versions']['synthesis_validation_rules'],'source-aware-synthesis-v5.1-rules')
        self.assertIn('Independent discovery and selection methodology',Path(files['html']).read_text(encoding='utf-8'))
        with ZipFile(files['excel']) as z:self.assertIn('Independent pilot',z.read('xl/workbook.xml').decode())
        before=len(self.fake.calls);reopened=Pilot(self.store,self.pilot.ident,reports_dir=self.root/'reports')
        self.assertEqual(reopened.report(),files)
        self.assertEqual(len(reopened._service().sessions.detail(reopened.record()['session_id'])['questions']),3)
        reopened.synthesize(approval,ledger)
        self.assertEqual(len(self.fake.calls),before);self.assertEqual(json.loads(ledger.read_text())['http_attempts'],1)
        self.assertFalse(reopened.summary()['researcher_approved'])

    def test_read_only_previews_create_no_allowances_or_requests(self):
        before=list(self.root.rglob('*allowance*'));snapshot=self.store.path.read_bytes()
        p=self.pilot.preview('discovery');self.assertEqual(p['request_ceiling'],4)
        self.assertEqual(self.store.path.read_bytes(),snapshot);self.assertEqual(before,list(self.root.rglob('*allowance*')))
        self.assertEqual(self.fake.calls,[]);self.assertFalse(p['approval_created'])

    def test_single_continuation_command_pauses_at_each_gate_and_reuses_completed_work(self):
        initial=self.pilot.advance();self.assertEqual(initial['continuation']['stage'],'discovery')
        files={'discovery':self.authority('discovery')}
        result=self.pilot.advance(files,execute=True);self.assertEqual(result['continuation']['stage'],'selection')
        mark_synthetic_candidates(self.pilot)
        ids=[paper_id(paper_from_dict(p)) for p in self.pilot.candidates()][:4]
        self.pilot.select(ids,'SYNTHETIC selected independent papers.')
        self.assertIn('manual_import',self.pilot.advance()['continuation']['status'])
        for pid in ids:
            path=self.root/(pid+'.pdf');path.write_bytes(synthetic_pdf('SYNTHETIC. '+' '.join(SENTENCES)))
            self.pilot.import_pdf(pid,path,confirm_identity=True,confirm_permitted=True)
        self.assertEqual(self.pilot.advance()['continuation']['stage'],'analysis')
        files['analysis']=self.authority('analysis')
        self.assertEqual(self.pilot.advance(files,execute=True)['continuation']['stage'],'synthesis')
        files['synthesis']=self.authority('synthesis')
        self.assertEqual(self.pilot.advance(files,execute=True)['continuation']['status'],'completed_provisional_review_pending')
        before=len(self.fake.calls);reopened=Pilot(self.store,self.pilot.ident,reports_dir=self.root/'reports')
        self.assertEqual(reopened.advance()['continuation']['status'],'completed_provisional_review_pending')
        self.assertEqual(len(self.fake.calls),before)

    def test_query_plan_is_separate_authorization_and_manual_queries_use_zero_model_calls(self):
        self.pilot.queries('absent','absent');self.assertEqual(self.fake.calls,[])
        generated=Pilot.create(self.store,'SYNTHETIC '+TOPIC,synthetic=True,opener=self.fake,mocked=True)
        files=self.authority('queries',generated);queries=generated.queries(*files)
        self.assertEqual(len(queries),4);self.assertEqual(len(self.fake.calls),1)
        self.assertNotIn('temperature',self.fake.calls[0]['body']['generationConfig'])
        generated.queries(*files);self.assertEqual(len(self.fake.calls),1)

    def test_scope_model_free_tier_sharing_and_paid_guards(self):
        approval,ledger=self.authority('discovery');original=json.loads(approval.read_text())
        for field,value in [('scope_key','changed'),('stage','analysis'),('retries',1),('model_fallback',True),
                ('max_http_attempts',True),('paid_usage_enabled',True),('mocked',False),('execution_approved',False)]:
            approval.write_text(json.dumps({**original,field:value}))
            with self.assertRaises(ProcessingError):self.pilot.discover(approval,ledger)
        approval.write_text(json.dumps(original))
        with patch.dict(os.environ,{'ENABLE_PAID_API':'true'}):
            with self.assertRaises(ProcessingError):self.pilot.discover(approval,ledger)
        self.assertEqual(self.fake.calls,[]);self.assertEqual(json.loads(ledger.read_text())['http_attempts'],0)

    def test_model_stage_requires_exact_model_sharing_and_account_confirmations(self):
        self.processed();approval,ledger=self.authority('analysis');original=json.loads(approval.read_text());before=len(self.fake.calls)
        for field,value in [('model','gemini-other'),('source_sharing_authorized',False),('independent_free_tier_verified',False),('billing_disabled_verified',False)]:
            approval.write_text(json.dumps({**original,field:value}))
            with self.assertRaises(ProcessingError):self.pilot.analyze(approval,ledger)
        self.assertEqual(len(self.fake.calls),before);self.assertEqual(json.loads(ledger.read_text())['http_attempts'],0)

    def test_approval_snapshot_cannot_be_modified_under_same_identity(self):
        approval,ledger=self.authority('discovery');preview=self.pilot.preview('discovery')
        gate=Gate(self.store,Authority(preview,approval,ledger,mocked=True),lambda:self.pilot.preview('discovery'))
        value=json.loads(approval.read_text());value['approved_by']='Different synthetic reviewer';approval.write_text(json.dumps(value))
        with self.assertRaises(ProcessingError):gate.reserve({'request':'synthetic'})
        with self.assertRaises(ProcessingError):Gate(self.store,Authority(preview,approval,ledger,mocked=True),lambda:preview)
        self.assertEqual(json.loads(ledger.read_text())['http_attempts'],0)

    def test_reset_stage_ledger_cannot_extend_an_existing_authorization(self):
        approval,ledger=self.authority('discovery');preview=self.pilot.preview('discovery')
        gate=Gate(self.store,Authority(preview,approval,ledger,mocked=True),lambda:preview)
        gate.reserve({'request':'first synthetic request'})
        changed=json.loads(ledger.read_text());changed['http_attempts']=0;ledger.write_text(json.dumps(changed))
        with self.assertRaises(ProcessingError):gate.reserve({'request':'different synthetic request'})
        self.assertEqual(len(self.store.list_artifacts('pilot_request')),1)

    def test_source_changes_after_analysis_preview_prevent_any_new_request(self):
        ids=self.processed();files=self.authority('analysis');before=len(self.fake.calls)
        acquired=self.store.get('acquisition',ids[0]);self.store.local_path(acquired['pdf_path']).write_bytes(b'changed original')
        with self.assertRaises(ProcessingError):self.pilot.analyze(*files)
        self.assertEqual(len(self.fake.calls),before);self.assertEqual(json.loads(files[1].read_text())['http_attempts'],0)

    def test_historical_or_wrong_identity_ledger_cannot_be_reused(self):
        approval,ledger=self.authority('discovery');ledger.write_text(json.dumps({'gemini_attempts':18}))
        with self.assertRaises(ProcessingError):self.pilot.discover(approval,ledger)
        self.assertEqual(self.fake.calls,[])

    def test_provider_failure_preserves_success_and_resumes_without_research_replay(self):
        self.fake.fail_semantic=True;files=self.authority('discovery');result=self.pilot.discover(*files)
        self.assertEqual(result['status'],'partial');self.assertEqual(len(result['papers']),5)
        before=len(self.fake.calls);ledger=files[1].read_bytes()
        reopened=Pilot(self.store,self.pilot.ident,opener=self.fake,mocked=True)
        self.assertEqual(reopened.discover(*files),result);self.assertEqual(len(self.fake.calls),before)
        self.assertEqual(files[1].read_bytes(),ledger)
        reopened.select([paper_id(paper_from_dict(p)) for p in result['papers'][:4]],'SYNTHETIC independent accessible studies.')

    def test_hard_ceiling_and_each_http_attempt_reserved_before_fake_transmission(self):
        approval,ledger=self.authority('discovery');a=json.loads(approval.read_text());a['max_http_attempts']=2
        approval.write_text(json.dumps(a));l=json.loads(ledger.read_text());l['max_http_attempts']=2;ledger.write_text(json.dumps(l))
        original=self.fake
        observed=[]
        def respond(request,**kw):
            observed.append(json.loads(ledger.read_text())['http_attempts']);return original(request,**kw)
        self.pilot.opener=respond;result=self.pilot.discover(approval,ledger)
        self.assertEqual(observed,[1,2]);self.assertEqual(len(self.fake.calls),2)
        self.assertEqual(result['status'],'partial');self.assertEqual(json.loads(ledger.read_text())['http_attempts'],2)

    def test_single_authorization_cannot_repeat_failed_or_interrupted_request(self):
        approval,ledger=self.authority('discovery');gate=Gate(self.store,Authority(self.pilot.preview('discovery'),approval,ledger,mocked=True),lambda:self.pilot.preview('discovery'))
        gate.reserve({'request':'synthetic failed request'})
        with self.assertRaises(ProcessingError):gate.reserve({'request':'synthetic failed request'})
        self.assertEqual(json.loads(ledger.read_text())['http_attempts'],1)
        self.assertEqual(len(self.store.list_artifacts('pilot_request')),1)

    def test_exact_wire_query_and_unknown_host_are_blocked(self):
        approval,ledger=self.authority('discovery');gate=Gate(self.store,Authority(self.pilot.preview('discovery'),approval,ledger,mocked=True),lambda:self.pilot.preview('discovery'))
        def deny(*a):raise ProcessingError('Scope mismatch')
        t=BoundedTransport(self.store,gate,deny,opener=self.fake)
        with self.assertRaises(ProcessingError):t.request('https://api.openalex.org/works',params={'search':'unapproved'})
        self.assertEqual(json.loads(ledger.read_text())['http_attempts'],0)

    def test_one_hop_expansion_and_source_year_filtering(self):
        r=self.pilot.record();r['expansion_seeds']=1;self.pilot._save(r)
        result=self.pilot.discover(*self.authority('discovery'))
        self.assertEqual(result['bounds']['expansion_rounds'],1);self.assertEqual(result['bounds']['expanded_seeds'],1)
        self.assertTrue(all(p['year']>=2020 for p in result['papers']))
        self.assertLessEqual(len(self.fake.calls),8)

    def test_acquisition_requires_exact_permission_and_postdownload_identity_confirmation(self):
        ids=self.selected();pid=ids[0];url=next(p for p in self.pilot.candidates() if paper_id(paper_from_dict(p))==pid)['pdf_urls'][0]
        with self.assertRaises(ProcessingError):self.pilot.permit_pdf(pid,url,confirm_identity=True)
        self.pilot.permit_pdf(pid,url,confirm_identity=True,confirm_permitted=True)
        content=synthetic_pdf('SYNTHETIC. '+' '.join(SENTENCES));attempts=[]
        class Connection:
            def __init__(self,*a):pass
            def request(self,*a,**kw):attempts.append(1)
            def getresponse(self):
                response=BytesIO(content);response.status=200
                response.getheader=lambda n:{'Content-Type':'application/pdf','Content-Length':str(len(content))}.get(n)
                return response
            def close(self):pass
        self.pilot.downloader_options={'resolver':lambda *a,**kw:[(None,None,None,None,('8.8.8.8',443))],'connection':Connection}
        approval,ledger=self.authority('pdfs');self.pilot.acquire(approval,ledger)
        self.assertEqual(len(attempts),1);self.assertNotIn(pid,self.pilot.record()['identities'])
        a=self.store.get('acquisition',pid)
        self.pilot.confirm_pdf(pid,a['content_hash'],confirm_identity=True,confirm_permitted=True)
        self.assertIn(pid,self.pilot.record()['identities'])
        before=ledger.read_bytes();self.pilot.acquire(approval,ledger);self.assertEqual(ledger.read_bytes(),before)

    def test_pdf_unavailable_preserves_metadata_and_manual_import_recovers(self):
        ids=self.selected();pid=ids[0];candidate=self.pilot.candidates()[0]
        self.pilot.permit_pdf(pid,candidate['pdf_urls'][0],confirm_identity=True,confirm_permitted=True)
        attempts=[]
        class Connection:
            def __init__(self,*a):pass
            def request(self,*a,**kw):attempts.append(1)
            def getresponse(self):
                response=BytesIO();response.status=404;response.getheader=lambda n:None;return response
            def close(self):pass
        self.pilot.downloader_options={'resolver':lambda *a,**kw:[(None,None,None,None,('8.8.8.8',443))],'connection':Connection}
        files=self.authority('pdfs');self.pilot.acquire(*files);self.pilot.acquire(*files)
        self.assertEqual(len(attempts),1);self.assertEqual(len(self.pilot.candidates()),5)
        path=self.root/'manual.pdf';path.write_bytes(synthetic_pdf('SYNTHETIC. '+' '.join(SENTENCES)))
        self.assertEqual(self.pilot.import_pdf(pid,path,confirm_identity=True,confirm_permitted=True)['status'],'manually_imported')

    def test_existing_pdf_bytes_are_never_overwritten_or_swapped(self):
        ids=self.processed();a=self.store.get('acquisition',ids[0]);pdf=self.store.local_path(a['pdf_path']);original=pdf.read_bytes()
        other=self.root/'other.pdf';other.write_bytes(synthetic_pdf('SYNTHETIC different source.'))
        with self.assertRaises(ProcessingError):self.pilot.import_pdf(ids[0],other,confirm_identity=True,confirm_permitted=True)
        pdf.write_bytes(b'changed-original-do-not-overwrite')
        source=self.root/'original.pdf';source.write_bytes(original)
        result=self.pilot.import_pdf(ids[0],source,confirm_identity=True,confirm_permitted=True)
        self.assertEqual(result['status'],'invalid_pdf');self.assertEqual(pdf.read_bytes(),b'changed-original-do-not-overwrite')

    def test_partial_extraction_requires_runtime_and_recorded_sharing_approval(self):
        self.processed(blank=True);files=self.authority('analysis')
        calls=len(self.fake.calls)
        with self.assertRaises(ProcessingError):self.pilot.analyze(*files)
        with self.assertRaises(ProcessingError):self.pilot.analyze(*files,allow_partial=True)
        self.assertEqual(len(self.fake.calls),calls)
        result=self.pilot.analyze(*self.authority('analysis',partial=True),allow_partial=True)
        self.assertTrue(all(a['status']=='analyzed' for a in result));self.assertIn('partial_pdf_text',[a['analysis_scope'] for a in result])

    def test_local_segment_counts_profile_keys_and_guided_review_are_compatible(self):
        self.processed();plan=self.pilot.preview('analysis');self.assertEqual(plan['request_ceiling'],2)
        results=self.pilot.analyze(*self.authority('analysis'));paper=self.pilot._papers()[0];e=self.pilot._extraction(paper)
        old=analysis_keys(paper,e,segments(e['pages']),48000,MODEL)
        new=analysis_keys(paper,e,segments(e['pages']),48000,MODEL,PROFILE)
        self.assertEqual(old[2],new[2]);self.assertNotEqual(old[0],new[0])
        bundle=prepare_review(self.store,paper_id(paper),segment_chars=48000)
        self.assertTrue(bundle['claims']);self.assertEqual(len(bundle['original_segments']),1)
        calls=len(self.fake.calls);self.pilot.analyze(None,None);self.assertEqual(len(self.fake.calls),calls)

    def test_interrupted_multisegment_analysis_resumes_checkpoints_only_with_new_authorization(self):
        r=self.pilot.record();r['segment_chars']=1000;self.pilot._save(r)
        self.processed(long=True);plan=self.pilot.preview('analysis');self.assertGreater(plan['request_ceiling'],2)
        self.fake.interrupt_segment=2;files=self.authority('analysis')
        with self.assertRaises(KeyboardInterrupt):self.pilot.analyze(*files)
        self.assertTrue(self.store.list_artifacts('analysis_segment'))
        first=[r for r in self.store.list_artifacts('analysis_segment')]
        self.fake.interrupt_segment=None;calls=len(self.fake.calls)
        # The interrupted request already reserved an attempt; same authority cannot repeat it.
        self.pilot.analyze(*files);self.assertEqual(len(self.fake.calls),calls)
        restarted=Pilot(self.store,self.pilot.ident,opener=self.fake,mocked=True,extraction_engine='pypdf')
        result=restarted.analyze(*self.authority('analysis',restarted))
        self.assertTrue(all(a['status']=='analyzed' for a in result))
        for checkpoint in first:
            from analysis.review import artifact_rows
            self.assertIn(checkpoint,[r['record'] for r in artifact_rows(self.store,'analysis_segment',checkpoint['paper_id'])])
        self.assertTrue(all('temperature' not in c['body']['generationConfig'] for c in self.fake.calls if c['body']))

    def test_unknown_analysis_model_and_missing_source_evidence_cannot_fallback(self):
        with self.assertRaises(ProcessingError):PaperAnalyzer(self.store,None,'synthetic', 'gemini-other',request_profile=PROFILE)
        self.selected()
        with self.assertRaises(ProcessingError):self.pilot.preview('analysis')
        with self.assertRaises(ProcessingError):self.pilot.preview('synthesis')

    def test_invalid_synthesis_preserves_two_valid_directions_and_report_recovery_offline(self):
        self.analyzed();self.fake.invalid_synthesis=True;files=self.authority('synthesis')
        result=self.pilot.synthesize(*files);self.assertEqual(result['state'],'validation_failed')
        sid=self.pilot.record()['session_id'];detail=self.pilot._service().sessions.detail(sid)
        self.assertEqual(len(detail['questions']),2);self.assertEqual(len(detail['partial_review']['needs_correction']),1)
        before=len(self.fake.calls)
        with patch('research.independent_pilot.export_run',side_effect=OSError('SYNTHETIC report failure')):
            with self.assertRaises(OSError):self.pilot.report()
        self.assertEqual(self.pilot.summary()['stages']['reports']['status'],'failed')
        reopened=Pilot(self.store,self.pilot.ident,reports_dir=self.root/'reports')
        exported=reopened.report();self.assertIn('Partial citation review',Path(exported['html']).read_text(encoding='utf-8'))
        self.assertEqual(len(self.fake.calls),before);self.assertEqual(json.loads(files[1].read_text())['http_attempts'],1)
        self.assertFalse(json.loads(Path(exported['json']).read_text())['exploratory_result']['full_synthesis_validated'])

    def test_report_failure_does_not_repeat_successful_analysis_or_synthesis(self):
        self.analyzed();self.pilot.synthesize(*self.authority('synthesis'));calls=len(self.fake.calls)
        with patch('research.independent_pilot.export_run',side_effect=OSError('SYNTHETIC output unavailable')):
            with self.assertRaises(OSError):self.pilot.report()
        original_run=self.pilot.record()['stages']['reports']['output']['run']['run_id']
        files=self.pilot.report();self.assertEqual(json.loads(Path(files['json']).read_text())['run_id'],original_run)
        self.assertEqual(len(self.fake.calls),calls)

    def test_interruption_after_validated_synthesis_cache_recovers_without_another_request(self):
        self.analyzed();files=self.authority('synthesis')
        with patch('research.session_execution.SessionExecution._finish',side_effect=KeyboardInterrupt('SYNTHETIC process interruption')):
            with self.assertRaises(KeyboardInterrupt):self.pilot.synthesize(*files)
        before=len(self.fake.calls);reopened=Pilot(self.store,self.pilot.ident,reports_dir=self.root/'reports')
        result=reopened.advance()
        self.assertEqual(result['continuation']['status'],'completed_provisional_review_pending')
        self.assertEqual(len(self.fake.calls),before);self.assertEqual(json.loads(files[1].read_text())['http_attempts'],1)

    def test_partial_review_cannot_exceed_three_requested_pilot_directions(self):
        self.analyzed()
        from research.pilot_demo import synthesis_response
        def oversized(catalog):
            result=synthesis_response(catalog)
            result['opportunities']=[{**deepcopy(result['opportunities'][0]),'question':f'SYNTHETIC extra question {i}?'} for i in range(5)]
            result['opportunities'][4]['established']['claim_ids']=['C999']
            return result
        with patch('research.pilot_demo.synthesis_response',side_effect=oversized):
            result=self.pilot.synthesize(*self.authority('synthesis'))
        self.assertEqual(result['state'],'validation_failed')
        sessions=self.pilot._service().sessions;detail=sessions.detail(self.pilot.record()['session_id'])
        self.assertEqual(detail['questions'],[]);self.assertIsNone(sessions._get(detail['session_id'])['result_reference'])

    def test_credential_echo_is_not_cached_and_is_not_retried(self):
        self.processed();files=self.authority('analysis');calls=[]
        from research.pilot_demo import Response,provider
        def echo(request,**kw):
            calls.append(1);return Response(json.dumps(provider({'leak':'synthetic-provider-key'})).encode())
        self.pilot.opener=echo;result=self.pilot.analyze(*files)
        self.assertEqual(result[0]['status'],'analysis_failed');self.assertEqual(len(calls),1)
        self.pilot.analyze(*files);self.assertEqual(len(calls),1)

    def test_pdf_redirects_are_bounded_by_same_durable_stage_allowance(self):
        ids=self.selected();pid=ids[0];url=self.pilot.candidates()[0]['pdf_urls'][0]
        self.pilot.permit_pdf(pid,url,confirm_identity=True,confirm_permitted=True);approval,ledger=self.authority('pdfs')
        a=json.loads(approval.read_text());a['max_http_attempts']=1;approval.write_text(json.dumps(a))
        l=json.loads(ledger.read_text());l['max_http_attempts']=1;ledger.write_text(json.dumps(l))
        calls=[]
        class Connection:
            def __init__(self,*a):pass
            def request(self,*a,**kw):calls.append(1)
            def getresponse(self):
                response=BytesIO();response.status=302;response.getheader=lambda name:'https://example.org/next.pdf';return response
            def close(self):pass
        self.pilot.downloader_options={'resolver':lambda *a,**kw:[(None,None,None,None,('8.8.8.8',443))],'connection':Connection}
        self.pilot.acquire(approval,ledger)
        self.assertEqual(calls,[1]);self.assertEqual(json.loads(ledger.read_text())['http_attempts'],1)
        self.assertEqual(self.pilot.summary()['reserved_attempts'],len([c for c in self.fake.calls])+1)

    def test_cli_requires_execute_flag_and_does_not_print_secrets(self):
        files=self.authority('discovery')
        from io import StringIO
        with patch('sys.stderr',new_callable=StringIO) as output:
            code=main(['--data-dir',str(self.store.data_dir),'discover','--pilot-id',self.pilot.ident,'--approval',str(files[0]),'--ledger',str(files[1])])
        self.assertEqual(code,2);self.assertNotIn('synthetic-provider-key',output.getvalue());self.assertEqual(self.fake.calls,[])

    def test_offline_demo_never_touches_existing_store_or_real_allowances(self):
        before=self.store.path.read_bytes();summary=run_demo(self.root/'offline')
        self.assertEqual(summary['real_external_requests'],0);self.assertEqual(summary['restart_persistence'],'passed')
        self.assertEqual(self.store.path.read_bytes(),before);self.assertEqual(len(summary['selected']),5)

    def test_failure_demonstration_produces_auditable_recovery_summary(self):
        result=run_demo(self.root/'failure-demo',failures=True)
        self.assertTrue(all(result['recovery_checks'].values()));self.assertEqual(result['reviewable_directions'],2)
        self.assertEqual(result['stages']['synthesis']['status'],'partial_review')
        self.assertEqual(result['real_external_requests'],0)

    def test_exclusive_pilot_lock_prevents_concurrent_or_implicit_stale_recovery(self):
        with self.pilot.locked():
            with self.assertRaises(ProcessingError):
                with self.pilot.locked():pass

    def test_corrupted_scoped_cache_blocks_replacement_and_preserves_receipts(self):
        files=self.authority('discovery');self.pilot.discover(*files)
        with closing(sqlite3.connect(self.store.path)) as db,db:
            db.execute("DELETE FROM artifacts WHERE kind='pilot_discovery_operation'")
            row=db.execute("SELECT rowid,payload FROM artifacts WHERE kind='pilot_http_cache' LIMIT 1").fetchone()
            value=json.loads(row[1]);value['response_sha256']='bad';db.execute("UPDATE artifacts SET payload=? WHERE rowid=?",(json.dumps(value),row[0]))
        r=self.pilot.record();r['stages']['discovery']['status']='running';self.pilot._save(r);before=len(self.fake.calls)
        with self.assertRaises(ProcessingError):self.pilot.discover(*files)
        self.assertEqual(len(self.fake.calls),before)
