"""Private diagnostic retention with exact synthetic HTTP bytes; no live services."""
from copy import deepcopy
from contextlib import closing
import hashlib
import json
import sqlite3
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from analysis.paper import PaperAnalyzer
from analysis.rejected_capture import (CaptureExecution,RejectedResponseStore,MAX_BYTES,MAX_FAILURES,
    RETENTION_SECONDS,credential_free,default_directory)
from analysis.schema import QUOTATION_CONTRACT
from discovery.transport import Transport
from processing.records import ProcessingError,paper_id
from research.independent_pilot import MODEL,PROFILE,Pilot
from research.pilot_cli import main as pilot_main
from research.pilot_demo import Response
import test_analysis_validation as fixtures
from test_processing import response_value


def rejected():
    return {'research_objective':{'text':'SYNTHETIC objective.','evidence':[
        {'quote':'SYNTHETIC unsupported quotation.','page_number':1}]},
        'main_findings':[],'limitations':[],'future_research':[],'gaps':[]}


def envelope(value=None):
    return json.dumps({'candidates':[{'finishReason':'STOP','content':{'parts':[
        {'text':json.dumps(value if value is not None else rejected(),ensure_ascii=False)}]}}]},
        ensure_ascii=False,indent=3).encode()+b'\n\n'


class CaptureStoreTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.clock=[1_800_000_000.0]
        self.store=RejectedResponseStore(self.root/'diagnostics',clock=lambda:self.clock[0])
        self.session=CaptureExecution('synthetic-execution-1',store=self.store)
        self.extraction={'content_hash':'a'*64,'pages':[{'page_number':1,'text':'SYNTHETIC source.'}]}
        self.bound=self.session.bind('paper-'+'b'*32,QUOTATION_CONTRACT,self.extraction,MODEL,'SYNTHETIC_PRIVATE_KEY')
        self.metadata=self.bound.metadata
        self.error=ProcessingError('PRIVATE EXCEPTION CONTENT MUST NOT BE STORED')
        self.error.code='invalid_citations'
        self.error.diagnostics=[{'path':'$.gaps[0].evidence[0].quote','category':'quote_not_found','cited_page_number':1}]
        for target in ('socket.socket.connect','socket.getaddrinfo'):
            guard=patch(target,side_effect=AssertionError('ZERO external access'));guard.start();self.addCleanup(guard.stop)

    def save(self,raw=None):
        return self.store.save(envelope() if raw is None else raw,self.metadata,self.error,secrets=('SYNTHETIC_PRIVATE_KEY',))

    def test_exact_bytes_and_required_metadata_roundtrip_without_acceptance(self):
        raw=envelope();result=self.save(raw);self.assertEqual(result['status'],'saved')
        record,restored=self.store.load(result['artifact_id'])
        self.assertEqual(restored,raw);self.assertEqual(record['response_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertFalse(record['trusted']);self.assertFalse(record['researcher_approved'])
        self.assertEqual(record['metadata'],self.metadata)
        self.assertEqual(record['diagnostics'][0]['path'],'$.gaps[0].evidence[0].quote')
        self.assertEqual(record['metadata']['source_extraction_sha256'],hashlib.sha256(json.dumps(self.extraction['pages'],sort_keys=True,ensure_ascii=False).encode()).hexdigest())
        persisted=(self.store.directory/(result['artifact_id']+'.json')).read_bytes()
        self.assertLessEqual(len(persisted),MAX_BYTES)
        self.assertNotIn(b'PRIVATE EXCEPTION CONTENT',persisted);self.assertNotIn(b'SYNTHETIC_PRIVATE_KEY',persisted)

    def test_limit_is_whole_artifact_and_oversized_response_is_never_truncated(self):
        for raw in (b'x'*(MAX_BYTES+1),b'x'*(MAX_BYTES*4//5)):
            self.assertEqual(self.save(raw)['status'],'size_exceeded')
        self.assertEqual(list(self.root.rglob('failure-*.json')),[])

    def test_sixth_failure_is_refused_without_evicting_unexpired_records(self):
        first=[self.save() for _ in range(MAX_FAILURES)]
        self.assertTrue(all(r['status']=='saved' for r in first))
        snapshot={p.name:p.read_bytes() for p in self.store.directory.glob('failure-*.json')}
        self.assertEqual(self.save()['status'],'capacity_reached')
        self.assertEqual(snapshot,{p.name:p.read_bytes() for p in self.store.directory.glob('failure-*.json')})

    def test_increased_capacity_ceiling_is_twenty_and_refuses_twenty_first(self):
        self.assertEqual(MAX_FAILURES, 20)
        first=[self.save() for _ in range(MAX_FAILURES)]
        self.assertTrue(all(r['status']=='saved' for r in first))
        self.assertEqual(len(list(self.store.directory.glob('failure-*.json'))), 20)
        self.assertEqual(self.save()['status'],'capacity_reached')
        self.assertEqual(len(list(self.store.directory.glob('failure-*.json'))), 20)

    def test_seven_day_expiration_removes_only_owned_expired_artifacts(self):
        first=self.save();foreign=self.store.directory/'unrelated.json';foreign.write_text('preserve')
        self.clock[0]+=RETENTION_SECONDS-1;self.assertEqual(self.store.cleanup(),0)
        self.clock[0]+=1;self.assertEqual(self.store.cleanup(),1)
        self.assertEqual(foreign.read_text(),'preserve')
        with self.assertRaises(ProcessingError):self.store.load(first['artifact_id'])
        self.assertEqual(self.save()['status'],'saved')

    def test_capture_cleans_expired_records_even_if_new_body_exceeds_bound(self):
        first=self.save();self.clock[0]+=RETENTION_SECONDS
        self.assertEqual(self.save(b'x'*(MAX_BYTES+1))['status'],'size_exceeded')
        self.assertFalse((self.store.directory/(first['artifact_id']+'.json')).exists())

    def test_cleanup_of_absent_store_creates_nothing(self):
        self.assertEqual(self.store.cleanup(),0);self.assertFalse(self.store.directory.exists())

    def test_raw_and_escaped_known_credentials_are_excluded(self):
        for value in ('SYNTHETIC_PRIVATE_KEY',''.join('\\u%04x'%ord(c) for c in 'SYNTHETIC_PRIVATE_KEY')):
            self.assertEqual(self.save(('{"text":"'+value+'"}').encode())['status'],'credential_excluded')
            self.assertEqual(self.save(b'\xef\xbb\xbf'+('{"text":"'+value+'"}').encode())['status'],'credential_excluded')
            self.assertEqual(self.save(('{"incomplete":"'+value).encode())['status'],'credential_excluded')
        self.assertEqual(list(self.root.rglob('failure-*.json')),[])

    def test_credentials_split_across_parts_and_authentication_fields_are_excluded(self):
        for raw in (b'{"parts":[{"text":"SYNTHETIC_"},{"text":"PRIVATE_KEY"}]}',
                    b'{"Authorization":"Bearer synthetic-private-token"}',
                    b'{"GEMINI_API_KEY":"other-unknown-credential"}',
                    b'{"service_client_secret":"other-unknown-credential"}',
                    envelope({'api_key':'synthetic-other-key'}),
                    b'{"text":"AIza'+b'X'*35+b'"}'):
            self.assertEqual(self.save(raw)['status'],'credential_excluded')

    def test_metadata_cannot_include_environment_headers_or_unknown_configuration(self):
        metadata={**self.metadata,'environment':{'PRIVATE':'configuration'}}
        result=self.store.save(envelope(),metadata,self.error)
        self.assertEqual(result['status'],'metadata_rejected');self.assertFalse(self.store.directory.exists())

    def test_repository_and_cloud_paths_are_refused(self):
        repo=self.root/'repo';(repo/'.git').mkdir(parents=True)
        for directory in (repo/'diagnostics',self.root/'OneDrive'/'diagnostics'):
            store=RejectedResponseStore(directory)
            self.assertEqual(store.save(envelope(),self.metadata,self.error)['status'],'storage_failed')
            self.assertFalse(directory.exists())

    def test_permission_failure_is_controlled_and_has_no_partial_artifact(self):
        with patch('analysis.rejected_capture.restrict_permissions',side_effect=PermissionError('PRIVATE PATH')):
            self.assertEqual(self.save()['status'],'storage_failed')
        self.assertEqual(list(self.root.rglob('failure-*.json')),[])

    def test_write_failure_removes_partial_file_and_does_not_log_error_contents(self):
        with patch('analysis.rejected_capture.os.fsync',side_effect=OSError('PRIVATE DISK CONTENT')):
            result=self.save()
        self.assertEqual(result,{'status':'storage_failed'})
        self.assertEqual(list(self.root.rglob('failure-*.json')),[])

    def test_exclusive_lock_blocks_concurrent_writer_without_retry(self):
        self.store._root(create=True);lock=self.store.directory/'.capture.lock';lock.write_text('')
        try:self.assertEqual(self.save()['status'],'storage_busy')
        finally:lock.unlink()

    def test_tampering_path_traversal_and_unknown_files_are_not_trusted(self):
        result=self.save();path=self.store.directory/(result['artifact_id']+'.json')
        record=json.loads(path.read_bytes());record['trusted']=True;path.write_text(json.dumps(record))
        with self.assertRaises(ProcessingError):self.store.load(result['artifact_id'])
        with self.assertRaises(ProcessingError):self.store.load('../research')
        self.clock[0]+=RETENTION_SECONDS;self.assertEqual(self.store.cleanup(),0)
        self.assertTrue(path.exists())  # Corrupt/foreign files are never automatically deleted.

    def test_callback_runs_at_most_once_for_bound_execution(self):
        self.bound(envelope(),self.error);self.bound(envelope(),self.error)
        self.assertEqual(self.bound.result['status'],'saved')
        self.assertEqual(len(list(self.store.directory.glob('failure-*.json'))),1)

    def test_generic_validation_error_records_root_path_without_exception_contents(self):
        self.error.diagnostics=[];result=self.save()
        record,_=self.store.load(result['artifact_id'])
        self.assertEqual(record['diagnostics'],[{'path':'$','category':'response_validation'}])
        self.assertNotIn('PRIVATE EXCEPTION CONTENT',json.dumps(record))

    def test_default_location_is_not_in_workspace_or_onedrive(self):
        directory=default_directory()
        self.assertNotIn('onedrive',str(directory).lower())
        self.assertFalse(directory.is_relative_to(Path(__file__).resolve().parents[1]))


class CaptureIntegrationTests(unittest.TestCase):
    setUp=fixtures.AnalysisValidationTests.setUp

    def setup_transport(self,raw=None):
        self.extraction['content_hash']='a'*64
        self.private_store=RejectedResponseStore(self.root/'private-diagnostics')
        self.capture=CaptureExecution('synthetic-execution-1',store=self.private_store)
        self.opener=Mock(side_effect=lambda *a,**kw:Response(envelope() if raw is None else raw))
        self.transport=Transport(self.store,live=True,opener=self.opener,max_attempts=3,sleep=lambda _:None)
        self.analyzer=PaperAnalyzer(self.store,self.transport,self.key,MODEL,request_profile=PROFILE,
            contract_version=QUOTATION_CONTRACT)

    def analyze(self,enabled=True,paper=None):
        options={'diagnostic_capture':self.capture} if enabled else {}
        return self.analyzer.analyze(paper or self.paper,self.extraction,approved=True,
            free_tier_confirmed=True,submission_authorized=True,**options)

    def test_disabled_capture_preserves_original_validation_outcome_and_creates_no_directory(self):
        self.setup_transport();result=self.analyze(False)
        self.assertEqual(result['error_category'],'invalid_citations');self.assertNotIn('diagnostic_capture',result)
        self.assertFalse(self.private_store.directory.exists());self.assertEqual(self.opener.call_count,1)

    def test_opt_in_captures_exact_body_but_never_caches_or_accepts_it(self):
        raw=envelope();self.setup_transport(raw);result=self.analyze()
        self.assertEqual(result['status'],'analysis_failed');self.assertEqual(result['error_category'],'invalid_citations')
        self.assertEqual(result['diagnostic_capture']['status'],'saved')
        record,restored=self.private_store.load(result['diagnostic_capture']['artifact_id'])
        self.assertEqual(restored,raw);self.assertEqual(record['metadata']['paper_id'],paper_id(self.paper))
        self.assertEqual(self.opener.call_count,1);self.assertEqual(self.transport.requests,1)
        self.assertIsNone(self.store.get('analysis',paper_id(self.paper)))
        self.assertIsNone(self.store.get('analysis_segment',paper_id(self.paper)))
        with closing(sqlite3.connect(self.store.path)) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM cache').fetchone()[0],0)

    def test_storage_exception_does_not_replace_failure_or_trigger_transport_retries(self):
        self.setup_transport()
        with patch.object(self.private_store,'save',side_effect=OSError('PRIVATE FAILURE')):result=self.analyze()
        self.assertEqual(result['error_category'],'invalid_citations')
        self.assertEqual(result['diagnostic_capture']['status'],'storage_failed');self.assertEqual(self.opener.call_count,1)
        self.assertNotIn('PRIVATE FAILURE',json.dumps(result))

    def test_opt_in_does_not_persist_to_next_analyzer_invocation(self):
        self.setup_transport();self.analyze()
        from discovery.models import Paper
        result=self.analyze(False,paper=Paper('SYNTHETIC different paper',2025))
        self.assertNotIn('diagnostic_capture',result)
        self.assertEqual(len(list(self.private_store.directory.glob('failure-*.json'))),1)
        self.assertIsNone(self.analyzer._rejected_capture)

    def test_credential_echo_is_not_written_even_when_capture_enabled(self):
        self.setup_transport(envelope({'research_objective':self.key}));result=self.analyze()
        self.assertEqual(result['diagnostic_capture']['status'],'credential_excluded')
        self.assertNotIn(self.key,json.dumps(result));self.assertFalse(self.private_store.directory.exists())

    def test_invalid_json_outer_response_is_saved_exactly_and_remains_invalid(self):
        raw=b'{ "invalid Gemini response": \n';self.setup_transport(raw);result=self.analyze()
        self.assertEqual(result['error_category'],'invalid_json')
        record,restored=self.private_store.load(result['diagnostic_capture']['artifact_id'])
        self.assertEqual(restored,raw);self.assertEqual(record['diagnostics'],[{'path':'$','category':'invalid_json'}])
        self.assertEqual(self.opener.call_count,1)

    def test_invalid_cached_object_is_not_reconstructed_or_re_requested(self):
        self.setup_transport()
        self.transport.store.cached=Mock(return_value=json.loads(envelope()))
        result=self.analyze()
        self.assertEqual(result['status'],'analysis_failed')
        self.assertEqual(result['diagnostic_capture']['status'],'not_captured')
        self.assertFalse(self.private_store.directory.exists());self.opener.assert_not_called()

    def test_no_original_byte_hook_means_no_fabricated_capture(self):
        self.setup_transport();self.analyzer.transport=Mock(request=Mock(return_value=json.loads(envelope())))
        result=self.analyze()
        self.assertEqual(result['diagnostic_capture']['status'],'not_captured')
        self.assertFalse(self.private_store.directory.exists())

    def test_successful_analysis_is_not_captured(self):
        self.setup_transport(envelope(response_value()));result=self.analyze()
        self.assertEqual(result['status'],'analyzed');self.assertNotIn('diagnostic_capture',result)
        self.assertFalse(self.private_store.directory.exists());self.assertIsNone(self.analyzer._rejected_capture)

    def test_callback_failure_cannot_trigger_default_transport_retries(self):
        self.setup_transport()
        callback=Mock(side_effect=PermissionError('PRIVATE STORAGE ERROR'))
        def reject(_):raise ProcessingError('Original validation failure')
        with self.assertRaisesRegex(ProcessingError,'Original validation failure'):
            self.transport.request(f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent',
                body={},validator=reject,rejected_response=callback)
        self.assertEqual(self.opener.call_count,1);callback.assert_called_once()

    def test_http_authentication_headers_are_not_part_of_the_artifact(self):
        self.setup_transport();raw=envelope()
        def opened(*args,**kw):
            response=Response(raw);response.headers={'Authorization':'Bearer NEVER_STORE_HEADER_SECRET'};return response
        self.opener.side_effect=opened;result=self.analyze()
        record,restored=self.private_store.load(result['diagnostic_capture']['artifact_id'])
        self.assertEqual(restored,raw);self.assertNotIn('NEVER_STORE_HEADER_SECRET',json.dumps(record))


class PilotCaptureTests(unittest.TestCase):
    setUp=fixtures.ControlledPilotValidationTests.setUp
    authority=fixtures.ControlledPilotValidationTests.authority
    selected=fixtures.ControlledPilotValidationTests.selected
    processed=fixtures.ControlledPilotValidationTests.processed

    def test_native_single_paper_capture_is_bound_to_approval_and_does_not_cache_failure(self):
        ids=self.processed(2);raw=envelope();original=self.fake.__call__
        def opened(request,**kw):original(request,**kw);return Response(raw)
        self.pilot=Pilot(self.store,self.pilot.ident,opener=opened,mocked=True,
                         analysis_contract=QUOTATION_CONTRACT,analysis_paper_id=ids[0])
        auth=self.authority('analysis');approval=json.loads(auth[0].read_text())
        private=RejectedResponseStore(self.root/'private-diagnostics');real=CaptureExecution
        with patch('analysis.rejected_capture.CaptureExecution',side_effect=lambda eid:real(eid,store=private)):
            result=self.pilot.analyze(*auth,capture_rejected=True)[0]
        self.assertEqual(result['status'],'analysis_failed');self.assertEqual(result['error_category'],'invalid_citations')
        record,restored=private.load(result['diagnostic_capture']['artifact_id'])
        self.assertEqual(restored,raw);self.assertEqual(record['metadata']['execution_id'],approval['approval_id'])
        self.assertEqual(record['metadata']['paper_id'],ids[0])
        expected=self.pilot.preview('analysis')['inputs']['papers'][0]['segment_request_sha256'][0]
        self.assertEqual(record['metadata']['request_body_sha256'],expected)
        self.assertEqual(json.loads(auth[1].read_text())['http_attempts'],1)
        self.assertIsNone(self.store.get('analysis',ids[0]));self.assertIsNone(self.store.get('analysis',ids[1]))
        with closing(sqlite3.connect(self.store.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM artifacts WHERE kind='pilot_http_cache' AND content_hash=?",(approval['scope_key'],)).fetchone()[0],0)

    def test_cli_requires_explicit_flag_and_forwards_it_only_for_that_invocation(self):
        self.processed(2)
        with patch('research.pilot_cli.Pilot') as cls,patch('sys.stdout',new_callable=StringIO):
            cls.return_value.summary.return_value={'synthetic':True}
            command=['--data-dir',str(self.store.data_dir),'analyze','--pilot-id',self.pilot.ident,
                '--approval','synthetic-approval.json','--ledger','synthetic-allowance.json','--execute']
            self.assertEqual(pilot_main(command+['--capture-rejected-response']),0)
            self.assertTrue(cls.return_value.analyze.call_args.kwargs['capture_rejected'])
            self.assertEqual(pilot_main(command),0)
            self.assertNotIn('capture_rejected',cls.return_value.analyze.call_args.kwargs)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(cls) for cls in (CaptureStoreTests,CaptureIntegrationTests,PilotCaptureTests))
