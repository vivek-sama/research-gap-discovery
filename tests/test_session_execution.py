"""Real orchestration with disposable synthetic sources and fake HTTP only."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from api.service import APIError, ResearchService
from discovery.models import DiscoveryError
from processing.records import ProcessingError
from research.session_execution import ExecutionRuntime, prepare_sources, MODEL
from minimal_fixtures import minimal_fixture
from execution_fixtures import authorize_mock, authorization
from test_exploratory import provider
from test_model_test import HTTPResponse


class SessionExecutionTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.service=minimal_fixture(self.root);self.sessions=self.service.sessions
        self.body={"title":"SYNTHETIC fresh execution","prompt":"Compare methodological restrictions in these synthetic screening studies.",
            "specifications":self.sessions.index()["defaults"],"notes":"PRIVATE SYNTHETIC NOTES MUST NOT REACH THE PROVIDER"}
        self.originals={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.root/'data').rglob('*')
            if p.is_file() and not p.is_relative_to(self.sessions.store.data_dir)}
        for target in ('socket.socket.connect','processing.acquisition.PublicPDFDownloader.download','research.exploratory.build_opener'):
            guard=patch(target,side_effect=AssertionError('No external network allowed'));guard.start();self.addCleanup(guard.stop)

    def prepared(self,body=None):
        r=self.sessions.create(body or self.body);self.sessions.start(r['session_id'],{'revision':1})
        return self.sessions._get(r['session_id'])

    def run_mock(self,value=None,opener=None):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r,value=value,opener=opener)
        response=self.sessions.execution.execute(r,authorization(self.sessions.detail(r['session_id'])))
        return r,response,calls,ledger,value

    def test_preview_uses_existing_sources_but_never_creates_authority(self):
        r=self.prepared();d=self.sessions.detail(r['session_id']);p=d['execution']
        self.assertEqual(len(p['inventory']),4);self.assertTrue(all(x['external_draft'] for x in p['inventory']))
        self.assertEqual(p['expected_requests'],1);self.assertEqual(p['maximum_permitted_requests'],0)
        self.assertFalse(p['independent_free_tier_confirmed']);self.assertFalse(p['can_execute'])
        self.assertFalse((self.root/'data/research-execution').exists())
        with self.assertRaises(APIError):self.sessions.execution.execute(r,authorization(d))
        self.assertEqual(self.sessions.detail(r['session_id'])['questions'],[])

    def test_valid_one_shot_workflow_saves_provisional_questions_and_reopens(self):
        r,p,calls,ledger,value=self.run_mock()
        self.assertEqual(p['state'],'ready');self.assertEqual(len(calls),1)
        self.assertEqual(p['actual_provider_attempts'],0);self.assertEqual(p['simulated_provider_attempts'],1)
        self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],1)
        self.assertEqual(calls[0]['contents'][0]['parts'][0]['text'].count(self.body['notes']),0)
        payload=json.loads(calls[0]['contents'][0]['parts'][0]['text'])
        self.assertEqual(payload['research_request']['prompt'],self.body['prompt'])
        self.assertEqual(len(payload['research_request']['source_versions']),4)
        self.assertNotIn('temperature',calls[0]['generationConfig'])
        self.assertEqual(calls[0]['generationConfig']['maxOutputTokens'],8192)
        reopened=ResearchService(self.service.data_dir,self.root/'reports',synthetic=True,project_root=self.root).sessions
        d=reopened.detail(r['session_id']);self.assertEqual(len(d['questions']),3)
        self.assertFalse(d['provenance']['researcher_approved']);self.assertTrue(d['provenance']['simulated'])
        self.assertEqual(d['provenance']['literature_verification'],'not_performed')
        self.assertEqual(d['notes'],self.body['notes'])
        for p,h in self.originals.items():self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),h)

    def test_repeat_execution_and_compatible_second_session_do_not_send(self):
        r,p,calls,ledger,value=self.run_mock()
        record=self.sessions._get(r['session_id']);before=ledger.read_bytes()
        self.sessions.execution.execute(record,authorization(self.sessions.detail(r['session_id'])))
        other=self.sessions.create(self.body);self.sessions.start(other['session_id'],{'revision':1})
        self.assertEqual(len(self.sessions.detail(other['session_id'])['questions']),3)
        self.assertEqual(len(calls),1);self.assertEqual(before,ledger.read_bytes())

    def test_changed_prompt_source_selection_and_parameters_have_distinct_keys(self):
        r=self.prepared();key=prepare_sources(self.service,r)['request_key']
        for field,value in [('prompt','A materially different research request'),('question_count',4),('keywords','different focus')]:
            changed=deepcopy(r)
            if field=='prompt':changed[field]=value
            else:changed['specifications'][field]=value
            self.assertNotEqual(prepare_sources(self.service,changed)['request_key'],key)
        changed=deepcopy(r);changed['specifications']['paper_ids']=changed['specifications']['paper_ids'][:2]
        plan=prepare_sources(self.service,changed);self.assertNotIn('request_key',plan);self.assertTrue(plan['blockers'])

    def test_discovery_is_an_honest_plan_and_missing_pdfs_do_not_download(self):
        body=deepcopy(self.body);body['specifications']['paper_mode']='discover'
        r=self.prepared(body);p=self.sessions.detail(r['session_id'])['execution']
        self.assertEqual(p['discovery']['status'],'prepared_not_executed');self.assertFalse(p['can_execute'])
        self.assertIn('manual',p['discovery']['pdf_policy'])
        pid=body['specifications']['paper_ids'][0];acq=self.service.store.get('acquisition',pid)
        self.service.store.local_path(acq['pdf_path']).unlink()
        r=self.prepared();p=self.sessions.detail(r['session_id'])['execution']
        self.assertEqual(p['expected_requests'],0);self.assertTrue(p['blockers'])

    def test_invalid_citations_quarantined_without_cache_or_questions(self):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r)
        value['opportunities'][0]['established']['claim_ids']=['C999']
        p=self.sessions.execution.execute(r,authorization(self.sessions.detail(r['session_id'])))
        self.assertEqual(p['state'],'validation_failed');self.assertTrue(p['quarantine_id'])
        self.assertEqual(p['stage'],'checking_source_evidence')
        self.assertEqual(self.sessions.detail(r['session_id'])['questions'],[])
        files=list((self.sessions.store.data_dir/'q').glob('*.json'))
        self.assertEqual(len(files),1);raw=json.loads(files[0].read_text())
        self.assertEqual(raw['structured_response'],value);self.assertFalse(raw['researcher_approved'])
        self.assertFalse(list((self.sessions.store.data_dir/'execution-cache').glob('*.json')))
        self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],1)

    def test_malformed_json_and_structural_errors_are_bounded_private_failures(self):
        for text in ('not JSON','{"unexpected":true}'):
            body=deepcopy(self.body);body['prompt']+=text;r=self.prepared(body)
            response={'modelVersion':MODEL,'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':text}]}}]}
            opener=Mock(return_value=HTTPResponse(json.dumps(response).encode()))
            authorize_mock(self.service,r,opener=opener)
            p=self.sessions.execution.execute(r,authorization(self.sessions.detail(r['session_id'])))
            self.assertEqual(p['state'],'validation_failed');self.assertTrue(p['quarantine_id']);opener.assert_called_once()

    def test_503_is_consumed_once_and_never_retried(self):
        opener=Mock(side_effect=HTTPError('https://example.invalid',503,'unavailable',{},None))
        r,p,calls,ledger,value=self.run_mock(opener=opener)
        self.assertEqual(p['state'],'failed');opener.assert_called_once()
        self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],1)
        self.sessions.execution.execute(self.sessions._get(r['session_id']),authorization(self.sessions.detail(r['session_id'])))
        opener.assert_called_once()

    def test_authorization_is_strict_and_manifest_cannot_be_client_supplied(self):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r);body=authorization(self.sessions.detail(r['session_id']))
        for field in ('authorize_one_request','authorize_content_sharing','understand_provisional'):
            bad={**body,field:1}
            with self.assertRaises(APIError):self.sessions.execution.execute(r,bad)
        with self.assertRaises(APIError):self.sessions.execution.execute(r,{**body,'budget':99})
        with self.assertRaises(APIError):self.sessions.execution.execute(r,{**body,'reviewer':''})
        self.assertEqual(calls,[]);self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],0)

    def test_manifest_scope_paid_configuration_and_missing_independent_confirmation_block(self):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r);auth=authorization(self.sessions.detail(r['session_id']))
        path=self.root/'data/research-execution/approved-budget.json';original=json.loads(path.read_text())
        for field,bad in [('request_key','0'*64),('source_key','0'*64),('model','gemini-wrong'),('independent_free_tier_verified',False),('paid_usage_enabled',True),('max_http_attempts',2)]:
            path.write_text(json.dumps({**original,field:bad}))
            with self.assertRaises(APIError):self.sessions.execution.execute(r,auth)
        path.write_text(json.dumps(original))
        with patch.dict(os.environ,{'ENABLE_PAID_API':'true'}):
            with self.assertRaises(APIError):self.sessions.execution.execute(r,auth)
        self.service.sessions.execution.runtime.enabled=False
        with self.assertRaises(APIError):self.sessions.execution.execute(r,auth)
        self.assertEqual(calls,[]);self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],0)

    def test_source_versions_rechecked_before_reservation(self):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r);auth=authorization(self.sessions.detail(r['session_id']))
        pid=r['specifications']['paper_ids'][0];a=self.service.store.get('acquisition',pid);path=self.service.store.local_path(a['pdf_path']);path.write_bytes(path.read_bytes()+b'changed')
        with self.assertRaises(APIError):self.sessions.execution.execute(r,auth)
        self.assertEqual(calls,[]);self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],0)

    def test_report_failure_preserves_validated_result_and_exports_can_recover(self):
        with patch('research.session_execution.export_run',side_effect=OSError('Synthetic disk failure')):
            r,p,calls,ledger,value=self.run_mock()
        self.assertEqual(p['state'],'ready_report_failed')
        self.assertEqual(len(self.sessions.detail(r['session_id'])['questions']),3)
        self.assertIn('html_url',self.sessions.export(r['session_id'],{}));self.assertEqual(len(calls),1)

    def test_concurrent_double_click_has_one_request(self):
        started,release=Event(),Event();r=self.prepared();calls,ledger,value=authorize_mock(self.service,r)
        original=self.service.sessions.execution.runtime.opener
        def slow(request,**kw):started.set();release.wait(5);return original(request,**kw)
        self.service.sessions.execution.runtime.opener=slow
        auth=authorization(self.sessions.detail(r['session_id']))
        with ThreadPoolExecutor(2) as pool:
            first=pool.submit(self.sessions.execution.execute,r,auth);self.assertTrue(started.wait(5))
            second=pool.submit(self.sessions.execution.execute,r,auth);self.assertEqual(second.result(5)['state'],'running')
            release.set();self.assertEqual(first.result(10)['state'],'ready')
        self.assertEqual(len(calls),1)

    def test_cached_response_recovery_needs_no_new_budget_or_provider_attempt(self):
        r,p,calls,ledger,value=self.run_mock();before=ledger.read_bytes()
        # Disposable test artifact loss simulates failure after cache save. The
        # provider cache and all immutable receipts remain in place.
        with closing(sqlite3.connect(self.sessions.store.path)) as db,db:db.execute("DELETE FROM artifacts WHERE kind='execution_result'")
        current=self.sessions._get(r['session_id']);current.update(result_reference=None,status='draft')
        self.sessions._write(current,current['revision'])
        self.service.sessions.execution.runtime=ExecutionRuntime()
        current=self.sessions._get(r['session_id']);self.sessions.start(current['session_id'],{'revision':current['revision']})
        self.assertEqual(len(self.sessions.detail(r['session_id'])['questions']),3)
        self.assertEqual(len(calls),1);self.assertEqual(ledger.read_bytes(),before)

    def test_other_saved_papers_use_existing_general_contract(self):
        from processing.records import ProcessingStore
        from research.demo import prepare_demo, FixtureResearchModel
        root=self.root/'general';store=ProcessingStore(root/'data/discovery.sqlite3',root/'data')
        papers,analyses=prepare_demo(store)
        service=ResearchService(store.data_dir,root/'reports',synthetic=True,project_root=root)
        service.synthesis_contract='cross-paper-v1'  # Preserve the historical general-contract test.
        sessions=service.sessions;body=deepcopy(self.body)
        body['specifications']=sessions.index()['defaults'];body['specifications']['paper_ids']=[a['paper_id'] for a in analyses[:3]]
        r=sessions.create(body);sessions.start(r['session_id'],{'revision':1});r=sessions._get(r['session_id'])
        plan=prepare_sources(service,r);self.assertEqual(plan['kind'],'general')
        value=FixtureResearchModel().generate('cross-paper-v1','',plan['catalog'],{})
        calls,ledger,_=authorize_mock(service,r,value=value)
        p=sessions.execution.execute(r,authorization(sessions.detail(r['session_id'])))
        self.assertEqual(p['state'],'ready');self.assertEqual(len(calls),1)
        d=sessions.detail(r['session_id']);self.assertEqual(len(d['questions']),2)
        self.assertTrue(all(q['evidence'] and len(q['papers'])>=2 for q in d['questions']))
        self.assertIn('html_url',sessions.export(r['session_id'],{}))
        for field in ('claim_ids','counter_claim_ids','evidence_ids'):
            bad=deepcopy(value)
            if not bad['candidates'][0][field]:bad['candidates'][0][field]=[bad['candidates'][0]['claim_ids'][0]]
            bad['candidates'][0][field].append(bad['candidates'][0][field][0])
            with self.assertRaises(ProcessingError):plan['contract'].validate_synthesis(bad,plan['catalog'])
        bad=deepcopy(value);bad['candidates'][0]['evidence_ids']=bad['candidates'][0]['evidence_ids'][:1]
        with self.assertRaises(ProcessingError):plan['contract'].validate_synthesis(bad,plan['catalog'])

    def test_notes_saved_during_execution_are_preserved(self):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r)
        original=self.service.sessions.execution.runtime.opener
        def saving(request,**kw):
            current=self.sessions._get(r['session_id'])
            self.sessions.update(r['session_id'],{**{k:current[k] for k in ('revision','title','prompt','specifications')},'notes':'SYNTHETIC concurrent notes'})
            return original(request,**kw)
        self.service.sessions.execution.runtime.opener=saving
        p=self.sessions.execution.execute(r,authorization(self.sessions.detail(r['session_id'])))
        self.assertEqual(p['state'],'ready');self.assertEqual(self.sessions.detail(r['session_id'])['notes'],'SYNTHETIC concurrent notes')

    def test_changed_scope_during_export_cannot_receive_old_results(self):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r)
        def changing(*args,**kw):
            current=self.sessions._get(r['session_id'])
            self.sessions.update(r['session_id'],{**{k:current[k] for k in ('revision','title','notes','specifications')},'prompt':'SYNTHETIC changed scope during export'})
        with patch('research.session_execution.export_run',side_effect=changing):
            p=self.sessions.execution.execute(r,authorization(self.sessions.detail(r['session_id'])))
        self.assertEqual(p['state'],'failed');self.assertEqual(self.sessions.detail(r['session_id'])['questions'],[])
        self.assertEqual(len(self.sessions.store.list_artifacts('execution_result')),1)
        self.assertEqual(len(calls),1)

    def test_incompatible_cache_identity_blocks_without_hidden_provider_replacement(self):
        r,p,calls,ledger,value=self.run_mock()
        path=next((self.sessions.store.data_dir/'execution-cache').glob('*.json'))
        cached=json.loads(path.read_text());cached['requestContextSha256']='0'*64;path.write_text(json.dumps(cached))
        # Remove only the disposable materialized test packet to exercise the
        # response-cache recovery path, not the already validated saved packet.
        with closing(sqlite3.connect(self.sessions.store.path)) as db,db:db.execute("DELETE FROM artifacts WHERE kind='execution_result'")
        other=self.sessions.create(self.body);self.sessions.start(other['session_id'],{'revision':1})
        d=self.sessions.detail(other['session_id']);self.assertEqual(d['questions'],[])
        self.assertTrue(any('cache validation failed' in b for b in d['execution']['blockers']))
        self.assertFalse(d['execution']['can_execute']);self.assertEqual(len(calls),1)

    def test_local_initialization_failure_is_recorded_without_consuming_budget(self):
        r=self.prepared();calls,ledger,value=authorize_mock(self.service,r)
        with patch('research.session_execution.ProcessingStore',side_effect=OSError('SYNTHETIC initialization failed')):
            p=self.sessions.execution.execute(r,authorization(self.sessions.detail(r['session_id'])))
        self.assertEqual(p['state'],'failed');self.assertEqual(p['error_category'],'local_initialization')
        self.assertEqual(calls,[]);self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],0)
