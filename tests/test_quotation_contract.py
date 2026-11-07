"""400-character paper contract; all data and HTTP responses are synthetic."""
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest.mock import Mock, patch

from analysis import citation_synthesis as v5
from analysis.consolidation import make_catalog, materialize_selection
from analysis.evidence import validate_evidence
from analysis.paper import PaperAnalyzer, analysis_keys, segments, validate_completion
from analysis.response_validation import validate_source_quotes
from analysis.review import prepare_review, draft_document, apply_review, artifact_rows
from analysis.schema import (LEGACY_CONTRACT, BOUNDED_CONTRACT, RECOVERY_CONTRACT,
    QUOTATION_CONTRACT, ValidationFailure, validate_response, source_contract)
from analysis.synthesis import source_catalog
from api.service import ResearchService
from discovery.models import Paper
from processing.records import ProcessingError, paper_id
from research.independent_pilot import Pilot, MODEL, PROFILE
from research.pilot_cli import main
from research.pilot_demo import Response, provider
from test_processing import gemini
from test_consolidation import selection
from citation_fixtures import response as synthesis_response
import test_analysis_validation as fixtures


def quote(length):
    return '\u00e9' * (length - 1) + '.'  # Unicode code points, not UTF-8 bytes.


def value(passage, page=1):
    def claim(text):return {'text': text, 'evidence': [{'quote': passage, 'page_number': page}]}
    return {'research_objective': claim('SYNTHETIC research objective.'),
        'main_findings': [claim('SYNTHETIC observed outcome.')],
        'limitations': [claim('SYNTHETIC restricted sample.')],
        'future_research': [claim('SYNTHETIC authors propose further investigation.')], 'gaps': []}


class QuotationContractTests(unittest.TestCase):
    setUp = fixtures.AnalysisValidationTests.setUp

    def analyzer(self, structured, contract=QUOTATION_CONTRACT, transport=None):
        self.extraction['pages'] = [{'page_number': 1, 'text': quote(400)}]
        return PaperAnalyzer(self.store, transport or Mock(request=Mock(return_value=gemini(structured))),
            self.key, MODEL, request_profile=PROFILE, contract_version=contract)

    def run_analysis(self, analyzer, paper=None):
        return analyzer.analyze(paper or self.paper, self.extraction, approved=True,
            free_tier_confirmed=True, submission_authorized=True)

    def test_299_307_and_400_pass_unchanged_including_source_verification(self):
        for length in (299, 307, 400):
            with self.subTest(length=length):
                structured=value(quote(length)); before=deepcopy(structured)
                validate_source_quotes(structured, [{'page_number':1,'text':quote(400)}],contract_version=QUOTATION_CONTRACT)
                analyzer=self.analyzer(structured)
                result=self.run_analysis(analyzer,Paper(f'SYNTHETIC {length}',2025))
                self.assertEqual(result['status'],'analyzed'); analyzer.transport.request.assert_called_once()
                self.assertEqual(result['main_findings'][0]['evidence'][0]['quote'],quote(length))
                self.assertEqual(result['main_findings'][0]['evidence'][0]['validation_status'],'verified_quote')
                self.assertEqual(structured,before); self.assertNotIn('quote_recovery_audit',result)

    def test_401_fails_format_even_when_present_verbatim(self):
        analyzer=self.analyzer(value(quote(401))); self.extraction['pages'][0]['text']=quote(401)
        result=self.run_analysis(analyzer)
        self.assertEqual(result['status'],'analysis_failed')
        error=result['validation_diagnostics'][0]
        self.assertEqual(error['category'],'max_length');self.assertEqual(error['expected']['max_characters'],400)
        self.assertIsNone(self.store.get('analysis_segment',paper_id(self.paper)))

    def test_50_word_limit_is_independent_of_character_limit(self):
        for words in (50,51):
            structured=value(' '.join(['word']*words))
            if words==50:validate_response(structured,contract_version=QUOTATION_CONTRACT)
            else:
                with self.assertRaises(ValidationFailure) as error:validate_response(structured,contract_version=QUOTATION_CONTRACT)
                self.assertEqual(error.exception.diagnostics[0]['category'],'max_words')
        checked=validate_evidence(value('a '*51)['research_objective']['evidence'],
            [{'page_number':1,'text':'a '*51}],'synthetic','hash',contract_version=QUOTATION_CONTRACT)
        self.assertNotEqual(checked[0]['validation_status'],'verified_quote')

    def test_fabricated_150_character_quote_fails_source_integrity(self):
        analyzer=self.analyzer(value('z'*150));result=self.run_analysis(analyzer)
        self.assertEqual(result['error_category'],'invalid_citations')
        self.assertEqual(result['validation_diagnostics'][0]['category'],'quote_not_found')

    def test_wrong_physical_page_fails_without_renumbering(self):
        analyzer=self.analyzer(value(quote(307),page=2));result=self.run_analysis(analyzer)
        self.assertEqual(result['error_category'],'invalid_citations')
        self.assertEqual(result['validation_diagnostics'][0]['category'],'invalid_page')

    def test_unsupported_claim_with_located_quote_still_requires_human_review(self):
        structured=value(quote(307));structured['main_findings'][0]['text']='The first ever study; no prior research exists.'
        result=self.run_analysis(self.analyzer(structured))
        self.assertEqual(result['status'],'analyzed')
        self.assertEqual(result['validation_status'],'human_review_required')
        self.assertTrue(result['main_findings'][0]['human_review_required'])
        self.assertEqual(result['main_findings'][0]['validation_status'],'unverified')
        self.assertEqual(result['literature_verification_status'],'not_performed')

    def test_historical_v2_v3_v4_remain_300(self):
        for contract in (LEGACY_CONTRACT,BOUNDED_CONTRACT,RECOVERY_CONTRACT):
            with self.subTest(contract=contract):
                validate_response(value(quote(300)),contract_version=contract)
                with self.assertRaises(ValidationFailure):validate_response(value(quote(307)),contract_version=contract)
                self.assertNotEqual(validate_evidence(value(quote(307))['research_objective']['evidence'],
                    [{'page_number':1,'text':quote(400)}],'synthetic','hash',contract_version=contract)[0]['validation_status'],'verified_quote')

    def test_actual_outgoing_wire_has_consistent_400_instructions_schema_and_profile(self):
        captured=[]
        def send(url,*,body,validator,**kw):
            captured.append((url,deepcopy(body)))
            payload=gemini(value(quote(307)));validator(payload);return payload
        result=self.run_analysis(self.analyzer(value(quote(307)),transport=Mock(request=Mock(side_effect=send))))
        self.assertEqual(result['status'],'analyzed');self.assertEqual(len(captured),1)
        url,body=captured[0];self.assertIn(MODEL,url)
        text=body['systemInstruction']['parts'][0]['text']
        self.assertIn('<=400',text);self.assertIn('400 characters AND 50',text);self.assertNotIn('300',text)
        self.assertIn(QUOTATION_CONTRACT,text)
        config=body['generationConfig'];self.assertEqual(config['responseMimeType'],'application/json')
        self.assertEqual(config['maxOutputTokens'],8192)
        self.assertFalse({'temperature','topP','topK','thinkingConfig'} & set(config))
        def check(node):
            for name,child in node.get('properties',{}).items():
                if name=='quote':
                    self.assertIn('400 Unicode characters',child['description']);self.assertIn('50 words',child['description'])
                    self.assertNotIn('300',child['description'])
                check(child)
            if 'items' in node:check(node['items'])
        check(config['responseSchema'])

    def test_consolidation_retains_400_quotes_and_rejects_fabricated_selection(self):
        original=value(quote(400));catalog=make_catalog([original,original],contract_version=QUOTATION_CONTRACT)
        restored,_=materialize_selection(selection(catalog),catalog)
        self.assertEqual(restored,original)
        false=deepcopy(original);false['main_findings'][0]['evidence'][0]['quote']='Fabricated.'
        with self.assertRaises(ProcessingError):materialize_selection(false,catalog)
        with self.assertRaises(ValidationFailure):make_catalog([original])

    def test_multisegment_analysis_and_consolidation_resume_with_400_character_quotes(self):
        def send(url,*,body,validator,**kw):
            payload=json.loads(body['contents'][0]['parts'][0]['text'])
            if 'source_fragments' in payload:
                page=payload['source_fragments'][0]['page_number'];generated=value(quote(400),page=page)
            else:generated=selection(payload['catalog'])
            envelope=gemini(generated);validator(envelope);return envelope
        analyzer=self.analyzer(value(quote(400)),transport=Mock(request=Mock(side_effect=send)))
        analyzer.segment_chars=1000
        self.extraction['pages']=[{'page_number':i,'text':quote(400)+' '*400} for i in (1,2)]
        result=self.run_analysis(analyzer)
        self.assertEqual(result['status'],'analyzed');self.assertEqual(result['segments'],2)
        self.assertEqual(analyzer.transport.request.call_count,3)
        self.assertTrue(all(len(e['quote'])==400 for e in result['main_findings'][0]['evidence']))
        again=analyzer.analyze(self.paper,self.extraction)
        self.assertTrue(again['cache_hit']);self.assertEqual(analyzer.transport.request.call_count,3)

    def test_old_artifacts_unchanged_and_new_cache_revalidated_offline(self):
        old=self.run_analysis(self.analyzer(value(quote(299)),contract=BOUNDED_CONTRACT))
        original=[deepcopy(r) for r in artifact_rows(self.store,'analysis',paper_id(self.paper))]
        analyzer=self.analyzer(value(quote(307)));new=self.run_analysis(analyzer)
        self.assertNotEqual(old['analysis_id'],new['analysis_id'])
        for row in original:self.assertIn(row,artifact_rows(self.store,'analysis',paper_id(self.paper)))
        cached=analyzer.analyze(self.paper,self.extraction)
        self.assertTrue(cached['cache_hit']);analyzer.transport.request.assert_called_once()
        self.assertEqual(validate_completion(cached,paper_id(self.paper),self.extraction,MODEL,True)['analysis_id'],new['analysis_id'])

    def test_400_quotes_reach_v5_with_unchanged_page_hash_and_citation_integrity(self):
        self.extraction['content_hash']='a'*64
        analyses=[]
        for number in (1,2):
            paper=Paper(f'SYNTHETIC independent study {number}',2025)
            analyses.append(self.run_analysis(self.analyzer(value(quote(400))),paper))
            self.store.put('extraction',paper_id(paper),self.extraction['extraction_version'],self.extraction['content_hash'],self.extraction)
        catalog=v5.from_analyses(source_catalog(analyses,self.store),analyses,self.store,synthetic=True)
        self.assertEqual(len(catalog['evidence']),2)
        result=v5.validate_synthesis(synthesis_response(catalog),catalog)
        for opportunity in result['opportunities']:
            for e in opportunity['supporting_evidence']:
                self.assertEqual(len(e['quote']),400);self.assertEqual(e['page_number'],1)
                self.assertEqual(e['source_content_hash'],self.extraction['content_hash'])
        invalid=synthesis_response(catalog);invalid['opportunities'][0]['relationship']['claim_ids']=['C999']
        with self.assertRaises(ProcessingError):v5.validate_synthesis(invalid,catalog)


class SinglePaperContractTests(unittest.TestCase):
    setUp=fixtures.ControlledPilotValidationTests.setUp
    authority=fixtures.ControlledPilotValidationTests.authority
    selected=fixtures.ControlledPilotValidationTests.selected
    processed=fixtures.ControlledPilotValidationTests.processed

    def configured(self):
        ids=self.processed(2)
        for pid in ids:
            extraction=self.store.get('extraction',pid);extraction['pages'][0]['text']=quote(400)
            self.store.put('extraction',pid,extraction['extraction_version'],extraction['content_hash'],extraction)
        self.pilot=Pilot(self.store,self.pilot.ident,opener=self.fake,mocked=True,
                         analysis_contract=QUOTATION_CONTRACT,analysis_paper_id=ids[0])
        return ids

    def test_single_paper_preview_cli_preserves_selection_and_has_one_request_ceiling(self):
        ids=self.configured();before=self.store.path.read_bytes()
        with patch('sys.stdout',new_callable=StringIO) as out:
            status=main(['--data-dir',str(self.store.data_dir),'preview','--pilot-id',self.pilot.ident,
                '--stage','analysis','--analysis-contract',QUOTATION_CONTRACT,'--analysis-paper-id',ids[0]])
        self.assertEqual(status,0);preview=json.loads(out.getvalue())
        self.assertEqual(preview['request_ceiling'],1)
        self.assertEqual([p['paper_id'] for p in preview['inputs']['papers']],[ids[0]])
        self.assertEqual(preview['inputs']['selected'],self.pilot.record()['selected'])
        self.assertEqual(set(preview['inputs']['selected']),set(ids))
        self.assertEqual(before,self.store.path.read_bytes())
        with self.assertRaises(ProcessingError):self.pilot.preview('synthesis')
        with self.assertRaises(ProcessingError):Pilot(self.store,self.pilot.ident,analysis_contract=QUOTATION_CONTRACT,analysis_paper_id='unselected')

    def test_single_paper_persistence_review_and_api_accept_400_without_approving(self):
        ids=self.configured();original=self.fake.__call__
        def opened(request,**kw):
            original(request,**kw);return Response(json.dumps(provider(value(quote(400)))).encode())
        self.pilot.opener=opened;auth=self.authority('analysis');results=self.pilot.analyze(*auth)
        self.assertEqual(len(results),1);self.assertEqual(results[0]['status'],'analyzed')
        self.assertEqual(json.loads(auth[1].read_text())['http_attempts'],1)
        self.assertIsNone(self.store.get('analysis',ids[1]))
        receipts=deepcopy(self.store.list_artifacts('pilot_request'));ledger=auth[1].read_bytes()
        calls=len(self.fake.calls);again=self.pilot.analyze(*auth)
        self.assertTrue(again[0]['cache_hit']);self.assertEqual(len(self.fake.calls),calls)
        self.assertEqual(self.store.list_artifacts('pilot_request'),receipts);self.assertEqual(auth[1].read_bytes(),ledger)
        bundle=prepare_review(self.store,ids[0],segment_chars=48000)
        self.assertEqual(source_contract(bundle),QUOTATION_CONTRACT)
        doc=draft_document(bundle);saved=apply_review(self.store,doc)
        self.assertEqual(saved['status'],'draft_saved');self.assertFalse(saved['revision']['approved'])
        service=ResearchService(self.store.data_dir,self.root/'reports',synthetic=True,segment_chars=48000)
        self.assertEqual(service.evidence(ids[0],{'evidence':[{'quote':quote(400),'page_number':1}]})['evidence'][0]['validation_status'],'verified_quote')
        self.assertIsNotNone(service.page(ids[0],1,quote(400))['highlight'])
        # Explicit synthetic approval still requires the existing attestations.
        doc['finalize']=True
        with self.assertRaises(ProcessingError):apply_review(self.store,doc,approve=True)
        doc['reviewer']='SYNTHETIC reviewer';doc['attestations']={k:True for k in doc['attestations']}
        for item in doc['items']:item.update(decision='select',approved=True)
        approved=apply_review(self.store,doc,approve=True)['analysis']
        self.assertEqual(source_contract(approved),QUOTATION_CONTRACT)
        self.assertTrue(source_catalog([approved],self.store)['evidence'])

    def test_old_approval_cannot_authorize_new_single_paper_scope(self):
        ids=self.processed(2);self.pilot.analysis_contract=RECOVERY_CONTRACT;self.pilot.available_only=True
        old=self.authority('analysis');before=[p.read_bytes() for p in old]
        new=Pilot(self.store,self.pilot.ident,opener=self.fake,mocked=True,
                  analysis_contract=QUOTATION_CONTRACT,analysis_paper_id=ids[0])
        with self.assertRaises(ProcessingError):new.analyze(*old)
        self.assertEqual([p.read_bytes() for p in old],before)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(cls) for cls in
        (QuotationContractTests,SinglePaperContractTests))
