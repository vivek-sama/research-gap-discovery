"""Recovery imports use synthetic captures, existing SQLite and review safeguards."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
from unittest.mock import patch
import unittest

from analysis.recovered import import_capture,load_source,compatible_analysis,VERSION,raw_analysis,import_recovered_segment
from analysis.span_resolution import POLICY
from analysis.schema import SPAN_CONTRACT
from analysis.review import prepare_review,draft_document,apply_review
from analysis.status import latest_analysis,usable_analysis
from analysis.synthesis import source_catalog
from analysis import citation_synthesis as v5
from processing.records import ProcessingError
from api.service import ResearchService
from reporting.segment_review import render_segment_report,render_review_interface
from research.recovered_import import main
from research.independent_pilot import MODEL,PROFILE
from test_span_resolution import ReplayCLITests


class RecoveredImportTests(unittest.TestCase):
    setUp=ReplayCLITests.setUp
    processed=ReplayCLITests.processed
    selected=ReplayCLITests.selected
    authority=ReplayCLITests.authority
    captured_failure=ReplayCLITests.captured_failure

    def configured(self):
        self.captured_failure()
        self.concerns=[{'role':role,'index':0,'message':'SYNTHETIC '+message} for role,message in
            [('main_findings','consensus strength needs review'),('limitations','model versus study limitation'),
             ('gaps','motivation versus remaining unanswered question'),('future_research','suggestion not verified gap')]]
        self.concerns.append({'role':'all','index':None,'message':'SYNTHETIC overlapping evidence is not independent corroboration'})
        self.capture_path=self.private.directory/(self.capture_id+'.json')
        self.capture_before=self.capture_path.read_bytes()
        self.failure_before=deepcopy(self.store.events('analysis',self.pid))

    def imported(self):
        self.configured()
        return self.do_import()

    def do_import(self,**options):
        return import_capture(self.store,self.capture_id,policy=POLICY,concerns=options.pop('concerns',self.concerns),
            authorized_by=options.pop('authorized_by','SYNTHETIC researcher authorized technical import'),diagnostics=self.private,**options)

    def test_import_preserves_analysis_evidence_failure_and_provisional_status(self):
        result=self.imported()
        self.assertEqual(result['status'],'analyzed');self.assertEqual(result['technical_validation_status'],'passed')
        self.assertFalse(result['researcher_approved']);self.assertEqual(result['human_review_status'],'pending')
        self.assertEqual(result['substantive_verification_status'],'pending_researcher_review')
        self.assertTrue(usable_analysis(result));self.assertEqual(latest_analysis(self.store,self.pid)['analysis_id'],result['analysis_id'])
        self.assertEqual(self.capture_path.read_bytes(),self.capture_before)
        self.assertEqual(self.store.events('analysis',self.pid),self.failure_before)
        self.assertIsNone(self.store.get('analysis_segment',self.pid));self.assertIsNone(self.store.get('analysis_reviewed',self.pid))
        for role in ('main_findings','limitations','future_research','gaps'):
            self.assertEqual(len(result[role]),1)
            for c in result[role]:
                self.assertFalse(c['researcher_approved']);self.assertTrue(c['human_review_required'])
                self.assertTrue(all(e['validation_status']=='verified_quote' and e['page_number']==1 for e in c['evidence']))

    def test_lineage_is_complete_and_import_is_idempotent_without_writes(self):
        result=self.imported();db=self.store.path.read_bytes()
        second=self.do_import();self.assertEqual(result,second);self.assertEqual(self.store.path.read_bytes(),db)
        self.assertEqual(result['provenance']['validation_policy'],POLICY)
        self.assertEqual(result['provenance']['capture_artifact_id'],self.capture_id)
        self.assertEqual(result['provenance']['original_validation_status'],'analysis_failed')
        self.assertEqual(len(result['recovery_snapshot']['resolution_audit']['canonicalizations']),1)
        self.assertEqual(len(self.store.events('analysis_recovery_import',result['recovery_import_id'])),1)

    def test_existing_review_and_api_show_all_concerns_and_no_approval(self):
        result=self.imported();bundle=prepare_review(self.store,self.pid)
        self.assertEqual(bundle['status'],'recovered_provisional_analysis');self.assertEqual(len(bundle['claims']),5)
        doc=draft_document(bundle);self.assertTrue(all(i['decision']=='pending' and not i['approved'] for i in doc['items']))
        service=ResearchService(self.store.data_dir,self.root/'reports',synthetic=True,paper_ids=self.pilot.record()['selected'])
        view=service.paper(self.pid)
        self.assertEqual(view['analysis_status'],'analyzed');self.assertEqual(view['review_status'],'awaiting_review')
        self.assertFalse(view['review']['finalized']);self.assertEqual(view['approved_questions'],0)
        for flag in self.concerns:self.assertIn(flag['message'],bundle['warnings'])
        for claim in bundle['claims']:self.assertTrue(claim['validated']['warnings'])
        path=render_segment_report(bundle,self.root/'report.html');html=path.read_text(encoding='utf-8')
        for flag in self.concerns:self.assertIn(flag['message'],html)
        self.assertIn('Original rejected structured response',html)
        self.assertIn(result['provenance']['captured_response_sha256'],html)
        render_review_interface(bundle,doc,self.root/'review.html')

    def test_draft_edit_and_explicit_approval_preserve_concerns_and_lineage(self):
        result=self.imported();bundle=prepare_review(self.store,self.pid);doc=draft_document(bundle)
        finding=next(i for i in doc['items'] if i['role']=='main_findings')
        finding['proposed']['text']='SYNTHETIC researcher draft edit';finding['comment']='SYNTHETIC correction explanation'
        draft=apply_review(self.store,doc)
        self.assertFalse(draft['revision']['approved']);self.assertIsNone(draft['analysis'])
        self.assertTrue(all(i['validated']['warnings'] for i in draft['revision']['items']))
        self.assertEqual(self.store.get('analysis',self.pid)['analysis_id'],result['analysis_id'])
        doc['finalize']=True
        with self.assertRaises(ProcessingError):apply_review(self.store,doc,approve=True)
        doc['reviewer']='SYNTHETIC reviewer';doc['attestations']={k:True for k in doc['attestations']}
        for item in doc['items']:item.update(decision='select',approved=True)
        approved=apply_review(self.store,doc,approve=True)['analysis']
        self.assertEqual(approved['provenance'],result['provenance'])
        self.assertEqual(approved['review_concerns'],self.concerns)
        self.assertIn('SYNTHETIC consensus',str(approved['main_findings'][0]['warnings']))
        self.assertEqual(load_source(self.store,self.pid)['original_rejected_selection'],bundle['original_rejected_selection'])

    def test_recovered_completion_is_reused_only_for_exact_v6_source_plan(self):
        result=self.imported();preview=self.pilot.preview('analysis')
        self.assertTrue(preview['checkpoint_progress'][0]['analysis_completed'])
        self.assertEqual(preview['checkpoint_progress'][0]['remaining_requests_upper_bound'],0)
        with patch('research.independent_pilot.BoundedTransport',side_effect=AssertionError('No requests permitted')):
            cached=self.pilot.analyze('unused-approval','unused-ledger')[0]
        self.assertEqual(cached['analysis_id'],result['analysis_id']);self.assertTrue(cached['cache_hit'])
        item=deepcopy(preview['inputs']['papers'][0]);item['input_key']='changed'
        self.assertIsNone(compatible_analysis(self.store,self.pid,item,model=MODEL,profile=PROFILE))
        self.assertIsNone(compatible_analysis(self.store,self.pid,preview['inputs']['papers'][0],model='gemini-other',profile=PROFILE))

    def test_catalog_loading_keeps_provisional_provenance_without_running_synthesis(self):
        result=self.imported();catalog=source_catalog([result],self.store)
        self.assertTrue(catalog['claims']);self.assertTrue(catalog['evidence'])
        self.assertTrue(all(not c['researcher_approved'] for c in catalog['claims'].values()))
        adapted=v5.from_analyses(catalog,[result],self.store,synthetic=True)
        self.assertEqual(adapted['papers'][self.pid]['provenance']['validation_policy'],POLICY)
        self.assertTrue(any('SYNTHETIC consensus' in str(c['warnings']) for c in adapted['claims'].values()))
        forged=deepcopy(result);forged['main_findings'][0]['text']='SYNTHETIC altered claim'
        with self.assertRaises(ProcessingError):source_catalog([forged],self.store)

    def test_modified_analysis_bundle_and_source_fail_closed(self):
        result=self.imported();source_id=result['source_review_id']
        for field,value in [('researcher_approved',True),('technical_validation_status','approved')]:
            changed=deepcopy(result);changed[field]=value
            self.store.put('analysis',self.pid,VERSION,result['recovery_import_id'],changed)
            with self.assertRaises(ProcessingError):load_source(self.store,self.pid,source_id)
        self.store.put('analysis',self.pid,VERSION,result['recovery_import_id'],result)
        extraction=self.store.get('extraction',self.pid);extraction['pages'][0]['text']+=' SYNTHETIC changed source'
        self.store.put('extraction',self.pid,extraction['extraction_version'],extraction['content_hash'],extraction)
        with self.assertRaises(ProcessingError):prepare_review(self.store,self.pid)

    def test_persisted_review_survives_diagnostic_retention_without_replay(self):
        result=self.imported();self.capture_path.unlink()  # Synthetic capture only.
        self.assertEqual(load_source(self.store,self.pid)['recovery_import_id'],result['recovery_import_id'])
        self.assertEqual(latest_analysis(self.store,self.pid)['analysis_id'],result['analysis_id'])

    def test_bad_flags_missing_authorization_and_corrupted_capture_import_nothing(self):
        self.configured()
        for flags in ([],[{'role':'gaps','index':9,'message':'SYNTHETIC invalid index'}]):
            with self.assertRaises(ProcessingError):self.do_import(concerns=flags)
        with self.assertRaises(ProcessingError):self.do_import(authorized_by='')
        self.assertIsNone(self.store.get('analysis',self.pid))
        data=self.capture_path.read_bytes();self.capture_path.write_bytes(data+b'not JSON')
        with self.assertRaises(ValueError):self.do_import()
        self.assertIsNone(self.store.get('analysis',self.pid))

    def test_cli_requires_explicit_execution_and_imports_without_academic_approval(self):
        self.configured();flags=self.root/'flags.json';flags.write_text(json.dumps(self.concerns))
        args=['--data-dir',str(self.store.data_dir),'--capture-id',self.capture_id,'--policy',POLICY,
            '--concerns-file',str(flags),'--authorized-by','SYNTHETIC authorization']
        with redirect_stdout(StringIO()):self.assertEqual(main(args,diagnostics=self.private),2)
        self.assertIsNone(self.store.get('analysis',self.pid))
        with redirect_stdout(StringIO()) as output:self.assertEqual(main([*args,'--execute'],diagnostics=self.private),0)
        self.assertFalse(json.loads(output.getvalue())['researcher_approved'])

    def test_segment_recovery_rejects_single_segment_papers(self):
        self.configured()
        with self.assertRaises(ProcessingError):
            import_recovered_segment(self.store, self.capture_id, policy=POLICY,
                authorized_by='SYNTHETIC authorization', diagnostics=self.private)


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(RecoveredImportTests)
