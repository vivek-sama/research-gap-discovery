"""Session-scoped offline recovery, immutable originals and honest exports."""
from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from analysis import exploratory_crosspaper as v4
from api.service import ResearchService
from processing.records import ProcessingError
from research.session_recovery import original, recover, load
from research.synthesis_quarantine import signature
from research.synthesis_recovery import make_result
from minimal_fixtures import minimal_fixture
from session_recovery_fixtures import failed_session


class SessionRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name); self.service = minimal_fixture(self.root); self.sessions = self.service.sessions
        self.record, self.plan, self.ledger, self.calls = failed_session(self.service)
        self.sid = self.record['session_id']; self.key = self.plan['request_key']
        self.qpath = self.sessions.store.data_dir/'q'/f'{self.key}.json'
        self.qbytes = self.qpath.read_bytes()
        self.job = self.sessions.execution._job(self.record['execution_id'],self.sid)
        self.history = self.rows('SELECT revision,payload FROM session_history WHERE id=?',(self.sid,))
        self.ledgers = {p:p.read_bytes() for p in (self.ledger,self.root/'data/technical-evaluation/live-budget.json',self.root/'data/v4-evaluation-1/allowance.json')}
        self.sources = {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.root/'data').rglob('*') if p.is_file() and not p.is_relative_to(self.sessions.store.data_dir)}
        for target in ('socket.socket.connect','discovery.transport.Transport.request','research.exploratory.build_opener','discovery.budget.AttemptLedger.consume'):
            guard=patch(target,side_effect=AssertionError('Offline recovery cannot send or reserve requests'));guard.start();self.addCleanup(guard.stop)

    def rows(self,query,args=()):
        with closing(sqlite3.connect(self.sessions.store.path)) as db:return db.execute(query,args).fetchall()

    def recovering(self):return recover(self.sessions,self.sid,self.key,self.plan)

    def test_recovery_opens_in_same_session_and_preserves_original_failed_execution(self):
        result=self.recovering();detail=self.sessions.detail(self.sid)
        self.assertEqual(len(detail['questions']),3);self.assertEqual(detail['notes'],self.record['notes'])
        self.assertEqual(detail['recovery']['changes'],self.plan['changes']);self.assertEqual(detail['provenance']['original_input_key'],self.key)
        self.assertFalse(detail['provenance']['researcher_approved']);self.assertEqual(detail['provenance']['literature_verification'],'not_performed')
        self.assertEqual(detail['execution']['state'],'validation_failed');self.assertEqual(detail['execution']['remaining_permitted_requests'],0)
        self.assertEqual(detail['execution']['simulated_provider_attempts'],1)
        self.assertEqual(self.sessions.execution._job(self.record['execution_id'],self.sid),self.job)
        self.assertEqual(self.rows('SELECT revision,payload FROM session_history WHERE id=? ORDER BY revision',(self.sid,))[:-1],self.history)
        self.assertEqual(self.qbytes,self.qpath.read_bytes())
        for p,raw in self.ledgers.items():self.assertEqual(raw,p.read_bytes())
        for p,h in self.sources.items():self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),h)
        self.assertEqual(result['additional_provider_attempts'],0);self.assertEqual(len(self.calls),1)
        self.assertFalse(list((self.sessions.store.data_dir/'execution-cache').glob('*.json')))
        self.assertEqual(len(self.rows('SELECT id FROM research_sessions WHERE id=?',(self.sid,))),1)

    def test_wrong_quarantine_scope_and_plan_fingerprints_are_rejected(self):
        old = next((self.root/'data/synthesis-v4/quarantine').glob('*.json')).stem
        with self.assertRaises(ProcessingError):recover(self.sessions,self.sid,old,self.plan)
        for field in ('session_id','execution_id','request_key','source_key','source_catalog_sha256','original_response_sha256'):
            plan=deepcopy(self.plan);plan[field]='wrong'
            with self.assertRaises(ProcessingError):recover(self.sessions,self.sid,self.key,plan)

    def test_source_and_quarantine_integrity_rechecked(self):
        raw=json.loads(self.qbytes);raw['structured_response']['opportunities'][0]['question']+=' tampered'
        self.qpath.write_text(json.dumps(raw))
        with self.assertRaises(ProcessingError):self.recovering()
        self.qpath.write_bytes(self.qbytes)
        pid=self.record['specifications']['paper_ids'][0]
        a=self.service.store.get('acquisition',pid);p=self.service.store.local_path(a['pdf_path']);p.write_bytes(p.read_bytes()+b'changed')
        with self.assertRaises(ProcessingError):self.recovering()

    def test_unknown_duplicate_single_paper_and_irrelevant_outside_scope_citations_stay_invalid(self):
        job,prepared,value,binding=original(self.sessions,self.record,self.key)
        valid=self.plan['changes'][0]['replacement']['claim_ids']
        decoded=make_result(value,self.plan)['synthesis']['opportunities'][0]['supporting_paper_ids']
        aliases=v4.aliases(prepared['catalog'])['claims']
        outside=next(a for a,c in aliases.items() if prepared['catalog']['claims'][c]['paper_id'] not in decoded)
        for refs in (['C999'],[valid[0],valid[0]],[outside]):
            plan=deepcopy(self.plan);plan['changes'][0]['replacement']['claim_ids']=refs
            with self.assertRaises(ProcessingError):recover(self.sessions,self.sid,self.key,plan)
        plan=deepcopy(self.plan);statement=value['structured_response']['opportunities'][0]['relationship']
        plan['changes'].append({'path':'$.opportunities[0].relationship','original':statement,
            'replacement':{**statement,'claim_ids':[statement['claim_ids'][0]]},'rationale':'SYNTHETIC invalid one-paper relationship'})
        with self.assertRaises(ProcessingError):recover(self.sessions,self.sid,self.key,plan)

    def test_alias_mapping_and_original_evidence_remain_exact(self):
        self.recovering();packet=load(self.sessions,self.sessions._get(self.sid));result=packet['model_result'];catalog=result['source_catalog']
        self.assertEqual(result['source_aliases'],v4.aliases(catalog));self.assertNotIn('model_response',result)
        self.assertEqual(result['execution_mode'],'offline_correction');self.assertFalse(result['cache_promoted'])
        for o in result['synthesis']['opportunities']:
            for s in [o[k] for k in ('relationship','established','unanswered')]+o['potential_counterevidence']:
                self.assertNotIn('C999',s['claim_ids'])
                for e in s['supporting_evidence']:self.assertEqual(e,catalog['evidence'][e['evidence_id']])

    def test_rationale_required_and_changed_audit_or_approval_cannot_load(self):
        plan=deepcopy(self.plan);plan['changes'][0]['rationale']=''
        with self.assertRaises(ProcessingError):recover(self.sessions,self.sid,self.key,plan)
        self.recovering();record=self.sessions._get(self.sid);packet=load(self.sessions,record)
        for path in ('rationale','approval','original'):
            bad=deepcopy(packet)
            if path=='rationale':bad['model_result']['correction_record']['changes'][0]['rationale']='changed'
            elif path=='approval':bad['model_result']['researcher_approved']=True
            else:bad['model_result']['correction_record']['original_response']['limitations']=[]
            self.sessions.store.put('session_recovery',record['result_reference']['derived_id'],'session-quarantine-recovery-v1',self.key,bad)
            altered={**record,'result_reference':{**record['result_reference'],'sha256':signature(bad)}}
            with self.assertRaises(ProcessingError):load(self.sessions,altered)

    def test_reopen_notes_start_reuse_and_idempotent_recovery(self):
        first=self.recovering();record=self.sessions._get(self.sid)
        self.assertEqual(self.recovering(),first);self.assertEqual(self.sessions._get(self.sid)['revision'],record['revision'])
        body={k:record[k] for k in ('revision','title','prompt','specifications','notes')};body['notes']='SYNTHETIC notes after recovery'
        self.sessions.update(self.sid,body)
        other=ResearchService(self.service.data_dir,self.root/'reports',synthetic=True,project_root=self.root).sessions
        detail=other.detail(self.sid);self.assertEqual(len(detail['questions']),3);self.assertEqual(detail['notes'],body['notes'])
        other.start(self.sid,{'revision':detail['revision']});self.assertEqual(len(other.detail(self.sid)['questions']),3)
        self.assertEqual(self.job,other.execution._job(self.record['execution_id'],self.sid))

    def test_html_excel_json_and_direct_session_exports_retain_complete_audit(self):
        result=self.recovering();files=result['files']
        html=Path(files['html']).read_text(encoding='utf-8');run=json.loads(Path(files['json']).read_text(encoding='utf-8'))
        self.assertIn('Original Gemini wording',html);self.assertIn(self.plan['changes'][0]['rationale'],html)
        self.assertEqual(run['correction_review']['changes'],self.plan['changes'])
        self.assertEqual(run['api_usage']['real_http_requests'],0)
        with ZipFile(files['excel']) as z:
            self.assertIn('Correction history',z.read('xl/workbook.xml').decode())
        self.assertIn('html_url',self.sessions.export(self.sid,{}))
