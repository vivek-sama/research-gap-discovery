"""Local sessions integration, real contracts and synthetic research only."""

from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch, Mock

from api.server import LocalServer
from api.service import APIError, ResearchService
from api.sessions import PROMPT, defaults
from minimal_fixtures import minimal_fixture
import test_dashboard_api as dashboard_tests


class ResearchSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = minimal_fixture(self.root)
        self.sessions = self.service.sessions
        self.protected = {p: hashlib.sha256(p.read_bytes()).hexdigest() for folder in ("data", "reports")
            for p in (self.root / folder).rglob('*') if p.is_file() and not p.is_relative_to(self.sessions.store.data_dir)}
        for target in ("discovery.transport.Transport.request", "processing.acquisition.PublicPDFDownloader.download", "research.exploratory.build_opener"):
            guard = patch(target, side_effect=AssertionError("No external research calls")); guard.start(); self.addCleanup(guard.stop)

    def body(self):
        return {"title": "SYNTHETIC new research", "prompt": PROMPT, "specifications": defaults(self.service.metadata()), "notes": ""}

    def test_bootstrap_four_papers_three_questions_without_duplicate_imports(self):
        self.assertEqual(len(self.service.papers()), 4)
        index = self.sessions.index(); self.assertIsNone(index['import_warning'])
        self.assertEqual(len(index['sessions']), 1)
        s = index['sessions'][0]; self.assertEqual(s['title'], 'AI in Venture Capital')
        self.assertEqual(len(self.sessions.detail(s['session_id'])['questions']), 3)
        self.assertEqual(self.sessions.index()['sessions'], index['sessions'])
        with closing(sqlite3.connect(self.sessions.store.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM session_history').fetchone()[0], 1)

    def test_persistence_after_service_restart_and_session_switch(self):
        old = self.sessions.index()['sessions'][0]
        new = self.sessions.create(self.body())
        self.sessions.start(new['session_id'], {'revision': 1})
        reopened = ResearchService(self.service.data_dir, self.root/'reports', synthetic=True, project_root=self.root).sessions
        self.assertEqual(len(reopened.index()['sessions']), 2)
        self.assertEqual(len(reopened.detail(new['session_id'])['questions']), 3)
        self.assertEqual(len(reopened.detail(old['session_id'])['questions']), 3)

    def test_stable_opportunity_ids_keep_leads_and_papers_when_order_changes(self):
        s = self.sessions.index()['sessions'][0]
        qs = self.sessions.detail(s['session_id'])['questions']
        mapping = {q['opportunity_id']: ([p['paper_id'] for p in q['papers']], [l['title'] for l in q['verification_leads']]) for q in qs}
        for q in sorted(qs, key=lambda q: q['question'], reverse=True):
            p, leads = mapping[q['opportunity_id']]
            self.assertEqual(p, q['supporting_paper_ids'])
            self.assertEqual(leads, [l['title'] for l in q['verification_leads']])
            self.assertTrue(all(l['opportunity_id'] == q['opportunity_id'] and 'opportunity_indexes' not in l for l in q['verification_leads']))
        self.assertEqual(qs[0]['verification_leads'][0]['title'], 'SYNTHETIC outside lead A')
        self.assertEqual(qs[1]['verification_leads'], [])
        self.assertEqual(qs[2]['verification_leads'][0]['title'], 'SYNTHETIC outside lead C')

    def test_each_relevant_spec_and_prompt_change_blocks_cached_reuse(self):
        alternatives = [('topic','A different topic'),('keywords','different mechanism'),('year_from',2021),
            ('question_count',5),('paper_mode','discover'),('paper_ids',defaults(self.service.metadata())['paper_ids'][:2])]
        for field,value in alternatives:
            body=self.body();body['specifications'][field]=value
            s=self.sessions.create(body); result=self.sessions.start(s['session_id'],{'revision':1})
            self.assertEqual(result['status'],'requires_authorization')
            self.assertEqual(self.sessions.detail(s['session_id'])['questions'],[])
        body=self.body();body['prompt']='Research a materially different mechanism.'
        s=self.sessions.create(body);self.assertEqual(self.sessions.start(s['session_id'],{'revision':1})['status'],'requires_authorization')

    def test_updates_revisions_preserve_earlier_results_and_conflicts(self):
        s=self.sessions.index()['sessions'][0]
        body={**self.body(),'title':'Renamed SYNTHETIC session','notes':'User notes','revision':1}
        self.sessions.update(s['session_id'],body)
        self.assertEqual(len(self.sessions.detail(s['session_id'])['questions']),3)
        with self.assertRaises(APIError):self.sessions.update(s['session_id'],body)
        body['revision']=2;body['specifications']['topic']='Another topic'
        self.sessions.update(s['session_id'],body)
        self.assertEqual(self.sessions.detail(s['session_id'])['questions'],[])
        with closing(sqlite3.connect(self.sessions.store.path)) as db:
            histories=[json.loads(r[0]) for r in db.execute('SELECT payload FROM session_history WHERE id=? ORDER BY revision',(s['session_id'],))]
        self.assertEqual(len(histories),3)
        self.assertIsNotNone(histories[0]['result_reference'])

    def test_source_change_and_invalid_reference_fail_closed(self):
        s=self.sessions.index()['sessions'][0]
        source=next(iter(self.service.metadata()))
        acquired=self.service.store.get('acquisition',source)
        pdf=self.service.store.local_path(acquired['pdf_path']);pdf.write_bytes(pdf.read_bytes()+b'changed')
        with self.assertRaises(Exception):self.sessions.detail(s['session_id'])
        self.assertIsNotNone(self.sessions.index()['import_warning'])

    def test_modified_report_cannot_import_different_questions_or_audit(self):
        summary=json.loads((self.root/'data/synthesis-review-recovery/recovery-summary.json').read_text())
        path=Path(summary['files']['json']);run=json.loads(path.read_text())
        run['synthesis']['candidates'][0]['question']='SYNTHETIC unsupported replacement'
        path.write_text(json.dumps(run))
        self.assertIsNotNone(self.sessions.index()['import_warning'])
        self.assertEqual(self.sessions.index()['sessions'],[])

    def test_no_automatic_approval_and_complete_exports(self):
        s=self.sessions.index()['sessions'][0]
        detail=self.sessions.detail(s['session_id'])
        self.assertFalse(detail['provenance']['researcher_approved'])
        self.assertEqual(detail['provenance']['literature_verification'],'not_performed')
        export=self.sessions.export(s['session_id'],{})
        export_id=export['html_url'].split('/')[-2]
        html=self.sessions.export_file(s['session_id'],export_id,'html').read_text(encoding='utf-8')
        self.assertIn('Original Gemini wording',html)
        self.assertTrue(self.sessions.export_file(s['session_id'],export_id,'excel').is_file())
        for p,h in self.protected.items():self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),h)

    def test_strict_small_requests_and_workspace_isolation(self):
        for field,value in [('researcher_approved',True),('result_reference',{'path':'../other'}),('model_response',{})]:
            body=self.body();body[field]=value
            with self.assertRaises(APIError):self.sessions.create(body)
        body=self.body();body['specifications']['paper_ids']=['paper-'+'0'*32]
        with self.assertRaises(APIError):self.sessions.create(body)
        body=self.body();body['specifications']['question_count']=True
        with self.assertRaises(APIError):self.sessions.create(body)
        with self.assertRaises(APIError):self.sessions.detail('session-'+'0'*32)

    call = dashboard_tests.DashboardAPITests.call
    def test_http_csrf_routes_and_export_files(self):
        server=LocalServer(self.service,0,self.root/'dist');thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        self.server,self.origin,self.token=server,server.origin,server.csrf_token
        try:
            status,index,_=self.call('/api/research-sessions');self.assertEqual(status,200)
            ident=index['sessions'][0]['session_id']
            self.assertEqual(len(self.call('/api/research-sessions/'+ident)[1]['questions']),3)
            self.assertEqual(self.call('/api/research-sessions',self.body(),headers={'Origin':'https://example.org'})[0],403)
            self.assertEqual(self.call('/api/research-sessions',self.body())[0],201)
            exported=self.call('/api/research-sessions/'+ident+'/export',{})[1]
            self.assertEqual(self.call(exported['html_url'])[0],200)
            self.assertEqual(self.call(exported['excel_url'])[0],200)
            self.assertEqual(self.call('/api/research-sessions/../../.env')[0],404)
        finally:server.shutdown();server.server_close();thread.join()

    def test_default_launcher_selects_benchmark(self):
        from api import __main__ as startup
        # Stop before any filesystem checks/server start and inspect parser defaults.
        import argparse
        parse=argparse.ArgumentParser.parse_args
        observed=[]
        def capture(parser,args=None):
            result=parse(parser,args);observed.append(result.workspace);raise KeyboardInterrupt
        with patch.object(argparse.ArgumentParser,'parse_args',capture):
            with self.assertRaises(KeyboardInterrupt):startup.main([])
        self.assertEqual(observed,['benchmark'])
