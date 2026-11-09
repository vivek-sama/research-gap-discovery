"""Synthetic offline prefix replay; no private paper passages or provider calls."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import hashlib,json
from unittest.mock import Mock,patch
import unittest

from analysis import source_spans as spans
from analysis.span_resolution import POLICY,EXACT_MAPPING_POLICY,EXACT_MAPPINGS,STATUS,materialize,replay,_resolve
from analysis.schema import SPAN_CONTRACT,QUOTATION_CONTRACT
from analysis.paper import PaperAnalyzer,analysis_segments,analysis_payload
from analysis.status import usable_analysis
from analysis.synthesis import source_catalog
from analysis.rejected_capture import RejectedResponseStore
from processing.records import ProcessingError,paper_id
from processing.readonly import ReadOnlyStore
from research.independent_pilot import Pilot,MODEL,PROFILE
from research.pilot_demo import Response,provider
from research.span_replay import main,load_preview,save_preview
from test_source_spans import PASSAGE,wire
import test_analysis_validation as fixtures


class ResolutionTests(unittest.TestCase):
    setUp=fixtures.AnalysisValidationTests.setUp

    def setup_registry(self):
        self.extraction.update(content_hash='a'*64,pages=[{'page_number':1,'text':PASSAGE}])
        self.pid=paper_id(self.paper);self.registry=spans.build_registry(self.pid,self.extraction)
        self.sid=next(s for s,r in self.registry['spans'].items() if r['text']==PASSAGE)
        return wire([self.sid[3:]])

    def resolve(self,value,**kwargs):
        return materialize(value,self.registry,self.extraction,kwargs.pop('allowed',self.registry['spans']),
            expected_paper_id=kwargs.pop('expected',self.pid),policy=kwargs.pop('policy',POLICY),**kwargs)

    def capture(self,value=None):
        value=self.setup_registry() if value is None else value
        chunk=analysis_segments(self.paper,self.extraction,48000,SPAN_CONTRACT)[0]
        body=PaperAnalyzer(None,None,'',MODEL,request_profile=PROFILE,contract_version=SPAN_CONTRACT).body(
            analysis_payload(self.paper,self.extraction,chunk,0,1,SPAN_CONTRACT))
        metadata={'paper_id':self.pid,'evidence_contract':SPAN_CONTRACT,'execution_id':'synthetic-execution-1',
            'requested_model':MODEL,'source_pdf_sha256':self.extraction['content_hash'],
            'source_extraction_sha256':spans.digest(self.extraction['pages']),
            'request_body_sha256':spans.digest(body),'matching_policy':'unicode-whitespace-collapse-v1'}
        raw=json.dumps(provider(value),indent=3).encode()+b'\n'
        private=RejectedResponseStore(self.root/'private-diagnostics')
        result=private.save(raw,metadata,ProcessingError('SYNTHETIC validation failure'))
        self.assertEqual(result['status'],'saved')
        path=private.directory/(result['artifact_id']+'.json')
        record,restored=private._read(path);self.assertEqual(restored,raw)
        return record,raw,path

    def run_replay(self,record,raw,**options):
        return replay(record,raw,self.paper,self.extraction,policy=options.pop('policy',POLICY),
            segment_chars=48000,request_profile=PROFILE,expected_execution_id=options.pop('execution','synthetic-execution-1'))

    def test_exact_missing_prefix_is_resolved_uniquely_with_complete_audit(self):
        value=self.setup_registry();original=deepcopy(value)
        canonical,audit=self.resolve(value)
        self.assertEqual(value,original)
        self.assertEqual(canonical['research_objective']['evidence'],[{'quote':PASSAGE,'page_number':1}])
        self.assertEqual(audit['policy'],POLICY);self.assertEqual(len(audit['canonicalizations']),5)
        for row in audit['canonicalizations']:
            self.assertEqual(row['submitted_id'],self.sid[3:]);self.assertEqual(row['canonical_id'],self.sid)
            self.assertEqual(row['span_content_sha256'],spans.text_hash(PASSAGE))
        self.assertEqual(audit['submitted_selection_sha256'],spans.digest(original))

    def test_canonical_identifiers_remain_unchanged(self):
        self.setup_registry();value=wire([self.sid]);canonical,audit=self.resolve(value)
        self.assertEqual(audit['canonicalizations'],[])
        self.assertEqual(audit['submitted_selection_sha256'],audit['resolved_selection_sha256'])
        self.assertEqual(canonical['main_findings'][0]['evidence'][0]['quote'],PASSAGE)

    def test_unknown_or_incorrect_complete_hash_is_rejected(self):
        self.setup_registry()
        for sid in ('0'*24,'sp-'+'0'*24,self.sid[:-1]+('0' if self.sid[-1]!='0' else '1')):
            with self.subTest(sid=sid),self.assertRaises(ProcessingError):self.resolve(wire([sid]))

    def test_ambiguous_lookup_and_tampered_registry_fail_closed(self):
        value=self.setup_registry()
        with self.assertRaises(ProcessingError):_resolve(self.sid[3:],{self.sid:{},self.sid[3:]:{}},'$')
        self.registry['spans'][self.sid[3:]]=deepcopy(self.registry['spans'][self.sid])
        with self.assertRaises(ProcessingError):self.resolve(value)

    def test_modified_partial_whitespace_case_and_arbitrary_prefixes_rejected(self):
        self.setup_registry()
        for sid in (self.sid[3:-1],self.sid.upper(),' '+self.sid[3:],self.sid[3:]+' ',
                'sp-'+self.sid,'SP-'+self.sid[3:],'span-'+self.sid[3:]):
            with self.subTest(sid=sid),self.assertRaises(ProcessingError):self.resolve(wire([sid]))

    def test_stale_text_pdf_and_extraction_version_rejected(self):
        value=self.setup_registry()
        for field,new in [('pages',[{'page_number':1,'text':PASSAGE+' changed'}]),
                ('content_hash','b'*64),('extraction_version','changed-version')]:
            old=deepcopy(self.extraction);self.extraction[field]=new
            with self.subTest(field=field),self.assertRaises(ProcessingError):self.resolve(value)
            self.extraction=old

    def test_cross_paper_references_and_wrong_registry_owner_rejected(self):
        value=self.setup_registry();other='paper-'+'b'*32
        with self.assertRaises(ProcessingError):self.resolve(value,expected=other)
        foreign=spans.build_registry(other,self.extraction)
        with self.assertRaises(ProcessingError):self.resolve(wire([next(iter(foreign['spans']))[3:]]))

    def test_invalid_source_text_hash_offsets_or_page_are_rejected(self):
        value=self.setup_registry();original=deepcopy(self.registry)
        for field,new in [('text','SYNTHETIC fabricated text.'),('span_content_sha256','0'*64),('page_number',2),('end',1)]:
            self.registry=deepcopy(original);self.registry['spans'][self.sid][field]=new
            with self.subTest(field=field),self.assertRaises(ProcessingError):self.resolve(value)

    def test_wrong_segment_scope_and_duplicate_after_canonicalization_rejected(self):
        value=self.setup_registry()
        with self.assertRaises(ProcessingError):self.resolve(value,allowed=[])
        with self.assertRaises(ProcessingError):self.resolve(wire([self.sid,self.sid[3:]]))

    def test_model_page_or_quotation_override_and_other_field_errors_still_rejected(self):
        value=self.setup_registry()
        for field,new in [('page_number',2),('quote','Edited quote'),('text','')]:
            changed=deepcopy(value);changed['research_objective'][field]=new
            with self.subTest(field=field),self.assertRaises(ProcessingError):self.resolve(changed)

    def test_historical_v6_still_rejects_original_before_and_after_replay(self):
        value=self.setup_registry()
        for again in range(2):
            with self.assertRaises(ProcessingError):spans.materialize(value,self.registry,self.extraction,self.registry['spans'])
            if not again:self.resolve(value)

    def test_version_is_explicit_and_not_a_v6_schema_upgrade(self):
        value=self.setup_registry()
        for policy in (None,SPAN_CONTRACT,QUOTATION_CONTRACT,'unknown'):
            with self.subTest(policy=policy),self.assertRaises(ProcessingError):self.resolve(value,policy=policy)
        from analysis.schema import CONTRACTS
        self.assertNotIn(POLICY,CONTRACTS)

    def test_preserved_bytes_replay_passes_without_any_research_or_cache_writes(self):
        record,raw,path=self.capture();before=path.read_bytes();db=self.store.path.read_bytes()
        preview=self.run_replay(record,raw)
        self.assertEqual(path.read_bytes(),before);self.assertEqual(self.store.path.read_bytes(),db)
        self.assertEqual(preview['status'],STATUS);self.assertFalse(preview['trusted']);self.assertFalse(preview['researcher_approved'])
        self.assertTrue(all(c['human_review_required'] for c in preview['analysis']['main_findings']))
        self.assertFalse(usable_analysis(preview));self.assertEqual(source_catalog([preview],self.store)['claims'],{})
        self.assertIsNone(self.store.get('analysis',self.pid));self.assertIsNone(self.store.get('analysis_segment',self.pid))
        self.assertEqual(preview['captured_response_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.run_replay(record,raw)['replay_id'],preview['replay_id'])

    def test_capture_hash_identity_request_and_contract_mismatch_rejected(self):
        record,raw,_=self.capture()
        with self.assertRaises(ProcessingError):self.run_replay(record,raw+b' ')
        with self.assertRaises(ProcessingError):self.run_replay(record,raw,execution='other-execution')
        for field,new in [('source_extraction_sha256','0'*64),('source_pdf_sha256','0'*64),
                ('paper_id','paper-'+'b'*32),('request_body_sha256','0'*64),('evidence_contract',QUOTATION_CONTRACT)]:
            changed=deepcopy(record);changed['metadata'][field]=new
            with self.subTest(field=field),self.assertRaises(ProcessingError):self.run_replay(changed,raw)

    def test_exact_mapping_policy_resolves_approved_single_char_mapping(self):
        self.setup_registry()
        test_val = wire([self.sid])
        test_val['gaps'] = [{'question': 'Q?', 'kind': 'inferred', 'reason_unanswered': 'R', 'evidence_span_ids': ['sp-b8ba05195ee1beed5706c425']}]
        with patch.dict(EXACT_MAPPINGS, {(
            'test-capture-1', self.pid, 1, '$.gaps[0].evidence_span_ids[0]', 'sp-b8ba05195ee1beed5706c425'
        ): {'canonical_id': self.sid, 'captured_response_sha256': '1'*64, 'rule': 'single_character_hex_substitution_unambiguous_registry_match'}}):
            canonical, audit = materialize(test_val, self.registry, self.extraction, allowed_ids=list(self.registry['spans'].keys()),
                expected_paper_id=self.pid, policy=EXACT_MAPPING_POLICY,
                capture_id='test-capture-1',
                response_sha256='1'*64,
                segment_number=1)
            self.assertEqual(len(canonical['gaps'][0]['evidence']), 1)
            self.assertEqual(len(audit['canonicalizations']), 1)
            self.assertEqual(audit['canonicalizations'][0]['canonical_id'], self.sid)

    def test_exact_mapping_policy_rejects_unmapped_unknown_id(self):
        value=self.setup_registry()
        test_val = deepcopy(value)
        test_val['gaps'] = [{'question': 'Q?', 'kind': 'inferred', 'reason_unanswered': 'R', 'evidence_span_ids': ['sp-cccc05195ee1beed5706c425']}]
        from analysis.schema import ValidationFailure
        with self.assertRaises(ValidationFailure):
            materialize(test_val, self.registry, self.extraction, allowed_ids=list(self.registry['spans'].keys()),
                expected_paper_id=self.pid, policy=EXACT_MAPPING_POLICY,
                capture_id='test-capture-1',
                response_sha256='1'*64,
                segment_number=1)

    def test_exact_mapping_policy_rejects_mismatched_response_hash(self):
        value=self.setup_registry()
        test_val = deepcopy(value)
        test_val['gaps'] = [{'question': 'Q?', 'kind': 'inferred', 'reason_unanswered': 'R', 'evidence_span_ids': ['sp-b8ba05195ee1beed5706c425']}]
        from analysis.schema import ValidationFailure
        with patch.dict(EXACT_MAPPINGS, {(
            'test-capture-1', self.pid, 1, '$.gaps[0].evidence_span_ids[0]', 'sp-b8ba05195ee1beed5706c425'
        ): {'canonical_id': self.sid, 'captured_response_sha256': '1'*64, 'rule': 'single_character_hex_substitution_unambiguous_registry_match'}}):
            with self.assertRaises(ValidationFailure):
                materialize(test_val, self.registry, self.extraction, allowed_ids=list(self.registry['spans'].keys()),
                    expected_paper_id=self.pid, policy=EXACT_MAPPING_POLICY,
                    capture_id='test-capture-1',
                    response_sha256='0'*64,
                    segment_number=1)


class ReplayCLITests(unittest.TestCase):
    setUp=fixtures.ControlledPilotValidationTests.setUp
    authority=fixtures.ControlledPilotValidationTests.authority
    selected=fixtures.ControlledPilotValidationTests.selected
    processed=fixtures.ControlledPilotValidationTests.processed

    def captured_failure(self):
        ids=self.processed(2);self.pid=ids[0]
        self.pilot=Pilot(self.store,self.pilot.ident,opener=self.fake,mocked=True,analysis_contract=SPAN_CONTRACT,analysis_paper_id=self.pid)
        def opened(request,**kwargs):
            payload=json.loads(json.loads(request.data)['contents'][0]['parts'][0]['text'])
            value=wire([payload['source_spans'][0]['span_id']]);value['research_objective']['evidence_span_ids'][0]=value['research_objective']['evidence_span_ids'][0][3:]
            return Response(json.dumps(provider(value)).encode())
        self.pilot.opener=opened;self.private=RejectedResponseStore(self.root/'private-diagnostics')
        with patch('analysis.rejected_capture.default_directory',return_value=self.private.directory):
            result=self.pilot.analyze(*self.authority('analysis'),capture_rejected=True)[0]
        self.assertEqual(result['status'],'analysis_failed');self.capture_id=result['diagnostic_capture']['artifact_id']
        self.ro=ReadOnlyStore(self.store.data_dir)
        self.args=['--data-dir',str(self.store.data_dir),'--capture-id',self.capture_id,'--policy',POLICY]

    def test_cli_outputs_only_untrusted_preview_and_preserves_research_and_capture(self):
        self.captured_failure();db=self.store.path.read_bytes();path=self.private.directory/(self.capture_id+'.json');original=path.read_bytes()
        with redirect_stdout(StringIO()) as output:code=main(self.args,diagnostics=self.private)
        self.assertEqual(code,0);summary=json.loads(output.getvalue());self.assertFalse(summary['trusted'])
        self.assertEqual(summary['network_requests'],0);self.assertEqual(summary['canonicalizations'],1)
        from pathlib import Path
        folder=Path(summary['preview_directory']);preview=json.loads((folder/'validation-preview.json').read_text(encoding='utf-8'))
        self.assertFalse(preview['persistence_preflight']['native_v6_storage_authorized'])
        self.assertTrue(preview['persistence_preflight']['original_authority_and_failed_receipt_verified'])
        html=(folder/'review-preview.html').read_text(encoding='utf-8')
        self.assertIn('NOT A TRUSTED ANALYSIS',html);self.assertIn('#page=1',html)
        self.assertEqual(self.store.path.read_bytes(),db);self.assertEqual(path.read_bytes(),original)
        self.assertFalse(usable_analysis(preview));self.assertIsNone(self.store.get('analysis',self.pid))
        with redirect_stdout(StringIO()):self.assertEqual(main(self.args,diagnostics=self.private),2)
        self.assertEqual(self.store.path.read_bytes(),db)

    def test_missing_policy_is_not_implicitly_enabled(self):
        self.captured_failure()
        with patch('sys.stderr',new_callable=StringIO),self.assertRaises(SystemExit):main(self.args[:-2],diagnostics=self.private)

    def test_expired_capture_is_refused_without_cleanup(self):
        self.captured_failure();path=self.private.directory/(self.capture_id+'.json');before=path.read_bytes()
        with patch('research.span_replay.time.time',return_value=10**12),self.assertRaises(ProcessingError):
            load_preview(self.ro,self.capture_id,policy=POLICY,diagnostics=self.private)
        self.assertEqual(path.read_bytes(),before)

    def test_manifest_tampering_traversal_and_missing_receipt_are_rejected(self):
        self.captured_failure()
        with self.assertRaises(ProcessingError):load_preview(self.ro,'../capture',policy=POLICY,diagnostics=self.private)
        with patch.object(self.ro,'events',return_value=[]),self.assertRaises(ProcessingError):
            load_preview(self.ro,self.capture_id,policy=POLICY,diagnostics=self.private)
        path=self.private.directory/(self.capture_id+'.json');record=json.loads(path.read_bytes());record['trusted']=True;path.write_text(json.dumps(record))
        with redirect_stdout(StringIO()):self.assertEqual(main(self.args,diagnostics=self.private),2)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(cls) for cls in (ResolutionTests,ReplayCLITests))
