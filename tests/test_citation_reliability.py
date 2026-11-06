"""V5 deterministic checks and bounded partial review; all provider output mocked."""
from copy import deepcopy
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from analysis import citation_synthesis as v5, exploratory_crosspaper as v4
from analysis.exploratory import build_catalog,ValidationIssue
from analysis.external import read_document
from research.session_execution import prepare_sources,ExecutionRuntime
from research.exploratory import request_body
from research.synthesis_quarantine import signature
from processing.records import ProcessingError
from minimal_fixtures import minimal_fixture
from execution_fixtures import authorize_mock,authorization
from citation_fixtures import response,soil_service


class CitationReliabilityTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.service=minimal_fixture(self.root);self.service.synthesis_contract=v5.VERSION;self.sessions=self.service.sessions
        self.catalog=build_catalog(self.service.store,read_document(self.root/'data/benchmark-papers.json'))
        self.value=response(self.catalog)
        for target in ('socket.socket.connect','research.exploratory.build_opener','processing.acquisition.PublicPDFDownloader.download'):
            guard=patch(target,side_effect=AssertionError('No network allowed'));guard.start();self.addCleanup(guard.stop)

    def record(self,service=None):
        service=service or self.service;s=service.sessions
        record=s.create({'title':'SYNTHETIC V5 review','prompt':'Compare source limitations without claiming academic verification.','specifications':s.index()['defaults'],'notes':'SYNTHETIC persistent note'})
        s.start(record['session_id'],{'revision':1});return s._get(record['session_id'])

    def execute(self,value=None):
        record=self.record();calls,ledger,_=authorize_mock(self.service,record,value=value or self.value)
        before={p:p.read_bytes() for p in (self.root/'data/technical-evaluation/live-budget.json',self.root/'data/v4-evaluation-1/allowance.json')}
        result=self.sessions.execution.execute(record,authorization(self.sessions.detail(record['session_id'])))
        for p,b in before.items():self.assertEqual(p.read_bytes(),b)
        return record,result,calls,ledger

    def alias(self,paper,role):
        m=v5.aliases(self.catalog)
        available=[(a,self.catalog['claims'][c]) for a,c in m['claims'].items() if self.catalog['claims'][c]['paper_id']==m['papers'][paper]]
        return next((a for a,c in available if c['role']==role),next((a for a,c in available if role=='future_research' and c['role']=='gaps'),None))

    def test_valid_claims_attach_all_original_evidence_and_remain_unreviewed(self):
        result=v5.validate_synthesis(self.value,self.catalog);self.assertEqual(len(result['opportunities']),3)
        for o in result['opportunities']:
            self.assertEqual(o['semantic_review'],v5.SEMANTIC_STATUS)
            for e in o['relationship']['supporting_evidence']:self.assertEqual(e,self.catalog['evidence'][e['evidence_id']])

    def test_research_objectives_and_future_work_cannot_support_empirical_findings(self):
        for role in ('research_objective','future_research','limitations','gaps'):
            value=deepcopy(self.value);value['opportunities'][0]['established']['claim_ids']=[self.alias('P1',role)]
            with self.assertRaises(ValidationIssue) as exc:v5.validate_synthesis(value,self.catalog)
            self.assertEqual(exc.exception.category,'claim_role_mismatch')

    def test_legitimate_author_proposals_and_hypotheses_remain_distinct(self):
        value=deepcopy(self.value);s=value['opportunities'][0]['potential_counterevidence'][0]
        s.update(basis='hypothesis',claim_ids=[self.alias('P1','future_research')],text='SYNTHETIC hypothetical counterargument, not an observed result.')
        self.assertEqual(v5.validate_synthesis(value,self.catalog)['opportunities'][0]['potential_counterevidence'][0]['basis'],'hypothesis')
        s['basis']='empirical_finding'
        with self.assertRaises(ValidationIssue):v5.validate_synthesis(value,self.catalog)

    def test_unknown_duplicate_outside_boundary_single_paper_and_empty_references(self):
        changes=[('relationship',['C999']),('relationship',[]),('relationship',[self.value['opportunities'][0]['relationship']['claim_ids'][0]]*2),
                 ('established',[self.alias('P3','main_findings')]),('relationship',[self.alias('P1','main_findings')])]
        for field,refs in changes:
            value=deepcopy(self.value);value['opportunities'][0][field]['claim_ids']=refs
            with self.assertRaises(ValidationIssue):v5.validate_synthesis(value,self.catalog)

    def test_declared_papers_must_match_support_and_cannot_be_padded(self):
        for papers in (['P1','P1'],['P1','P2','P3'],['P1'],['P1','P999']):
            value=deepcopy(self.value);value['opportunities'][0]['supporting_paper_ids']=papers
            with self.assertRaises(ValidationIssue):v5.validate_synthesis(value,self.catalog)

    def test_evidence_ownership_hash_page_and_excluded_claim_integrity(self):
        cid=v5.aliases(self.catalog)['claims'][self.value['opportunities'][0]['established']['claim_ids'][0]]
        for mode in ('owner','hash','page','quarantined','missing'):
            c=deepcopy(self.catalog);claim=c['claims'][cid];e=c['evidence'][claim['evidence_ids'][0]]
            if mode=='owner':e['paper_id']='wrong'
            elif mode=='hash':e['source_content_hash']='0'*64
            elif mode=='page':e['page_number']=0
            elif mode=='quarantined':claim['status']='quarantined'
            else:claim['evidence_ids']=[]
            with self.assertRaises(ValidationIssue):v5.validate_synthesis(self.value,c)

    def test_mechanically_valid_but_unrelated_in_scope_claim_is_not_semantically_verified(self):
        value=deepcopy(self.value)
        value['opportunities'][0]['established']['text']='SYNTHETIC unsupported model robustness interpretation requiring academic review.'
        result=v5.validate_synthesis(value,self.catalog)
        self.assertEqual(result['opportunities'][0]['semantic_review'],v5.SEMANTIC_STATUS)
        self.assertEqual(v5.diagnose(value,self.catalog)['semantic_review'],v5.SEMANTIC_STATUS)

    def test_informative_diagnostics_collect_fields_roles_and_owners(self):
        value=deepcopy(self.value)
        value['opportunities'][0]['established']['claim_ids']=[self.alias('P3','main_findings')]
        value['opportunities'][0]['unanswered'].update(basis='empirical_finding',claim_ids=[self.alias('P1','future_research')])
        d=v5.diagnose(value,self.catalog)
        self.assertTrue(any(x['path'].endswith('.established') and x['category']=='opportunity_paper_scope' for x in d['issues']))
        self.assertTrue(any(x['category']=='claim_role_mismatch' for x in d['issues']))
        self.assertTrue(all('cited_sources' in x for x in d['issues']))
        self.assertNotIn('quote',json.dumps(d));self.assertNotIn(value['opportunities'][0]['question'],json.dumps(d))

    def test_v5_new_requests_have_distinct_keys_while_v4_fingerprints_stay_unchanged(self):
        record=self.record();new=prepare_sources(self.service,record)
        old={**record,'synthesis_contract':v4.VERSION};legacy=prepare_sources(self.service,old)
        self.assertEqual(new['kind'],'v5');self.assertNotEqual(new['request_key'],legacy['request_key'])
        self.assertEqual(prepare_sources(self.service,{k:v for k,v in old.items() if k!='synthesis_contract'})['request_key'],legacy['request_key'])
        text=new['body']['systemInstruction']['parts'][0]['text']
        self.assertIn('ONE structured response',text);self.assertIn('without reasoning traces',text)

    def test_historical_scope_is_not_upgraded_until_user_explicitly_changes_request(self):
        self.service.synthesis_contract=v4.VERSION;record=self.record();old=prepare_sources(self.service,record)['request_key']
        self.service.synthesis_contract=v5.VERSION
        self.assertEqual(prepare_sources(self.service,record)['request_key'],old)
        current=self.sessions._get(record['session_id'])
        self.sessions.update(record['session_id'],{**{k:current[k] for k in ('revision','title','specifications','notes')},'prompt':'SYNTHETIC explicitly changed scope'})
        updated=self.sessions._get(record['session_id']);self.assertEqual(updated['synthesis_contract'],v5.VERSION)
        self.assertNotEqual(prepare_sources(self.service,updated)['request_key'],old)
        updated['synthesis_contract']='unknown-contract'
        with self.assertRaises(ProcessingError):prepare_sources(self.service,updated)

    def test_full_success_uses_one_mock_attempt_and_exports(self):
        record,status,calls,ledger=self.execute();self.assertEqual(status['state'],'ready');self.assertEqual(len(calls),1)
        detail=self.sessions.detail(record['session_id']);self.assertEqual(len(detail['questions']),3)
        self.assertFalse(detail['provenance']['researcher_approved']);self.assertIn('html_url',self.sessions.export(record['session_id'],{}))
        self.assertEqual(json.loads(ledger.read_text())['gemini_attempts'],1)

    def test_v5_legacy_export_fails_before_creating_output_directory(self):
        self.execute()
        result=self.sessions.store.list_artifacts('execution_result')[0]['model_result']
        from reporting.exploratory import export_result
        target=self.root/'unsupported-legacy-export'
        with self.assertRaisesRegex(ProcessingError,'consolidated workflow export'):
            export_result(result,target,excel=True)
        self.assertFalse(target.exists())

    def test_two_valid_questions_are_separate_partial_review_not_success_or_cache(self):
        value=deepcopy(self.value);value['opportunities'][1]['established']['claim_ids']=[self.alias('P3','main_findings')]
        record,status,calls,ledger=self.execute(value)
        self.assertEqual(status['state'],'validation_failed');self.assertEqual(len(calls),1)
        d=self.sessions.detail(record['session_id']);self.assertEqual(len(d['questions']),2)
        self.assertEqual(d['status'],'partial_review');self.assertFalse(d['partial_review']['full_synthesis_validated'])
        self.assertEqual(len(d['partial_review']['needs_correction']),1);self.assertEqual(d['notes'],'SYNTHETIC persistent note')
        self.assertFalse(list((self.sessions.store.data_dir/'execution-cache').glob('*.json')))
        from research.partial_review import load
        packet=load(self.sessions,self.sessions._get(record['session_id']))
        self.assertEqual(packet['model_result']['original_response'],value)
        self.assertEqual(packet['run']['synthesis']['status'],'partial_review_not_validated_synthesis')
        self.assertIn('html_url',self.sessions.export(record['session_id'],{}))
        self.sessions.execution.runtime=ExecutionRuntime()
        self.sessions.start(record['session_id'],{'revision':d['revision']});self.assertEqual(len(calls),1)
        self.assertEqual(len(self.sessions.detail(record['session_id'])['questions']),2)

    def test_entirely_unsupported_and_structural_errors_do_not_become_findings(self):
        value=deepcopy(self.value)
        for o in value['opportunities']:o['relationship']['claim_ids']=['C999']
        value['semantic_relationships'][0]['explanation']['claim_ids']=['C999']
        valid,diag=v5.partial_synthesis(value,self.catalog);self.assertEqual(valid['opportunities'],[])
        value['opportunities'][0]['established']=None
        valid,diag=v5.partial_synthesis(value,self.catalog);self.assertEqual(valid['opportunities'],[])
        value['extra']='SYNTHETIC unknown field'
        valid,diag=v5.partial_synthesis(value,self.catalog);self.assertEqual(valid['semantic_relationships'],[])

    def test_one_schema_invalid_opportunity_does_not_discard_other_valid_ones(self):
        value=deepcopy(self.value);del value['opportunities'][0]['established']
        valid,diag=v5.partial_synthesis(value,self.catalog)
        self.assertEqual(len(valid['opportunities']),2);self.assertFalse(diag['fully_valid_under_current_checks'])

    def test_five_non_vc_saved_analyses_and_partial_sources_use_v5(self):
        service=soil_service(self.root/'soil',5);record=self.record(service)
        record['prompt']='Compare soil moisture sensors and field generalization.'
        record['specifications']['topic']='Soil sensor reliability'
        plan=prepare_sources(service,record);self.assertEqual(plan['kind'],'v5');self.assertEqual(len(plan['catalog']['papers']),5)
        value=response(plan['catalog']);v5.validate_synthesis(value,plan['catalog'])
        c=deepcopy(plan['catalog']);next(iter(c['papers'].values()))['extraction_status']='partial'
        self.assertEqual(len(v5.validate_synthesis(value,c)['opportunities']),3)
        self.assertNotIn('venture capital',v5.INSTRUCTION.lower())
        s=service.sessions;current=s._get(record['session_id'])
        s.update(record['session_id'],{**{k:current[k] for k in ('revision','title','notes')},'prompt':record['prompt'],'specifications':record['specifications']})
        current=s._get(record['session_id']);s.start(record['session_id'],{'revision':current['revision']});current=s._get(record['session_id'])
        calls,ledger,_=authorize_mock(service,current,value=value)
        status=s.execution.execute(current,authorization(s.detail(record['session_id'])))
        self.assertEqual(status['state'],'ready');self.assertEqual(len(calls),1)

    def test_inferred_gap_is_not_relabelled_as_author_proposal(self):
        c=deepcopy(self.catalog);alias=self.value['opportunities'][0]['unanswered']['claim_ids'][0]
        c['claims'][v5.aliases(c)['claims'][alias]]['interpretation']['kind']='inferred'
        with self.assertRaises(ValidationIssue) as exc:v5.validate_synthesis(self.value,c)
        self.assertEqual(exc.exception.category,'inferred_gap_not_author_proposal')

    def test_role_failures_are_preserved_without_promoting_partial_cache(self):
        value=deepcopy(self.value);value['opportunities'][1]['established']['claim_ids']=[self.alias('P1','research_objective')]
        record,status,calls,ledger=self.execute(value);detail=self.sessions.detail(record['session_id'])
        self.assertEqual(len(detail['questions']),2)
        self.assertTrue(any(x['category']=='claim_role_mismatch' for x in detail['partial_review']['diagnosis']['issues']))
        from research.partial_review import load,validate_partial
        packet=load(self.sessions,self.sessions._get(record['session_id']))
        for field,bad in [('cache_promoted',True),('researcher_approved',True),('full_synthesis_validated',True),('source_aliases',{})]:
            altered=deepcopy(packet['model_result']);altered[field]=bad
            with self.assertRaises(ProcessingError):validate_partial(altered)

    def test_partial_report_failure_keeps_passing_questions_for_offline_export_retry(self):
        value=deepcopy(self.value);value['opportunities'][1]['established']['claim_ids']=['C999']
        with patch('research.partial_review.export_run',side_effect=OSError('SYNTHETIC report write failure')):
            record,status,calls,ledger=self.execute(value)
        self.assertEqual(len(self.sessions.detail(record['session_id'])['questions']),2)
        self.assertIn('html_url',self.sessions.export(record['session_id'],{}));self.assertEqual(len(calls),1)

    def test_incompatible_v5_cache_blocks_without_replacement_request(self):
        record,status,calls,ledger=self.execute()
        path=next((self.sessions.store.data_dir/'execution-cache').glob('*.json'))
        cached=json.loads(path.read_text());cached['requestContextSha256']='0'*64;path.write_text(json.dumps(cached))
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(self.sessions.store.path)) as db,db:db.execute("DELETE FROM artifacts WHERE kind='execution_result'")
        other=self.record();d=self.sessions.detail(other['session_id'])
        self.assertEqual(d['questions'],[]);self.assertFalse(d['execution']['can_execute']);self.assertEqual(len(calls),1)

    def test_document_novelty_and_duplicate_portions_cannot_masquerade_as_complete_validation(self):
        value=deepcopy(self.value);value['limitations']=['No prior research exists.']
        with self.assertRaises(ValidationIssue):v5.validate_synthesis(value,self.catalog)
        partial,diag=v5.partial_synthesis(value,self.catalog);self.assertEqual(partial['opportunities'],[])
        value=deepcopy(self.value);value['opportunities'][1]=deepcopy(value['opportunities'][0])
        with self.assertRaises(ValidationIssue):v5.validate_synthesis(value,self.catalog)

    def test_objectives_can_describe_research_context_without_becoming_empirical_support(self):
        value=deepcopy(self.value);statement=value['semantic_relationships'][0]['explanation']
        statement.update(basis='research_objective',claim_ids=[self.alias('P1','research_objective'),self.alias('P2','research_objective')],text='SYNTHETIC comparison of stated research objectives, not findings.')
        self.assertEqual(v5.validate_synthesis(value,self.catalog)['semantic_relationships'][0]['explanation']['basis'],'research_objective')
        value['opportunities'][0]['relationship']=deepcopy(statement)
        with self.assertRaises(ValidationIssue) as exc:v5.validate_synthesis(value,self.catalog)
        self.assertEqual(exc.exception.category,'objective_only_cross_paper_support')

    def test_operational_search_status_is_not_confused_with_field_wide_absence(self):
        value=deepcopy(self.value);value['limitations']=['No literature search was performed.']
        validated=v5.validate_synthesis(value,self.catalog)
        self.assertEqual(validated['limitations'],value['limitations'])
        value['limitations']=['No prior research exists.']
        with self.assertRaises(ValidationIssue):v5.validate_synthesis(value,self.catalog)
