"""Corrected-source engineering uses isolated synthetic PDFs and blocked sockets."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pymupdf

from analysis.paper import PaperAnalyzer
from analysis.schema import SPAN_CONTRACT
from analysis.source_eligibility import text_hash
from api.service import ResearchService
from discovery.models import Paper
from extraction.reader import Extractor, pdf_engine
from processing.records import ProcessingError, ProcessingStore, digest, paper_id
from research.corrected_sources import stage, bind_session
from research.demo import synthetic_pdf
from research.incremental import propose, apply_update
from research.independent_pilot import Pilot, MODEL, PROFILE
from research.pilot_cli import main
from research.pilot_demo import provider
from research.session_execution import prepare_sources
from research.synthesis_quarantine import signature
from analysis import citation_synthesis as v5


class FixtureTransport:
    def request(self, url, *, body, validator, **kwargs):
        payload=json.loads(body["contents"][0]["parts"][0]["text"])
        sid=payload["source_spans"][0]["span_id"]
        def claim(text):return {"text":text,"evidence_span_ids":[sid]}
        value={"research_objective":claim("SYNTHETIC objective."),
               "main_findings":[claim("SYNTHETIC source finding.")],
               "limitations":[claim("SYNTHETIC sample limitation.")],
               "future_research":[claim("SYNTHETIC further research proposal.")],"gaps":[]}
        response=provider(value)
        validator(response)
        return response


class CorrectedSourceTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        for name in ("socket.socket.connect","socket.socket.connect_ex","socket.getaddrinfo"):
            guard=patch(name,side_effect=AssertionError("No network in corrected-source tests"))
            guard.start();self.addCleanup(guard.stop)
        self.store=ProcessingStore(self.root/"data/discovery.sqlite3",self.root/"data")
        self.pilot=Pilot.create(self.store,"SYNTHETIC soil sensor comparison",queries=["soil sensors"],
                                synthetic=True,analysis_contract=SPAN_CONTRACT,reports_dir=self.root/"reports")
        self.papers=[Paper(f"SYNTHETIC source {i}",2025,["Fixture Author"],
                           publication_status=["synthetic_fixture"]) for i in range(2)]
        self.papers.sort(key=paper_id)
        r=self.pilot.record();r["selected"]=[paper_id(p) for p in self.papers]
        r["stages"]["discovery"]={"status":"completed","output":{"papers":[p.to_dict() for p in self.papers]}}
        self.pilot._save(r)
        for p in self.papers:
            path=self.root/(paper_id(p)+".pdf")
            path.write_bytes(synthetic_pdf("SYNTHETIC SOFTWARE TEST. Soil sensor findings were limited. Future research is needed."))
            self.pilot.import_pdf(paper_id(p),path,confirm_identity=True,confirm_permitted=True)
            e=Extractor(self.store,engine="pypdf").extract(p,self.store.get("acquisition",paper_id(p)))
            self.analyze(p,e)
        self.paper=self.papers[0];self.pid=paper_id(self.paper)
        self.original=self.pilot._extraction(self.paper)
        self.original_analysis=self.store.get("analysis",self.pid)
        self.original_record=self.pilot.record()
        self.original_preview=self.pilot.preview("analysis")
        self.original_plan=self.plan(self.pilot)
        content=self.store.local_path(self.store.get("acquisition",self.pid)["pdf_path"]).read_bytes()
        pages,_=Extractor(None)._pymupdf(pymupdf,content)
        self.allow_fixture_pages(pages)
        self.candidate={**deepcopy(self.original),"extraction_version":"fixture-corrected-column-text",
                        "engine":"pymupdf","engine_version":pymupdf.VersionBind,"pages":pages}
        with pymupdf.open(stream=content,filetype="pdf") as pdf:
            path=self.root/"checked-page.png";pdf[0].get_pixmap(dpi=155).save(path)
        self.review={"reviewer":"SYNTHETIC fixture image review; not a real approval",
                     "pdf_sha256":self.original["content_hash"],"extraction_sha256":signature(pages),
                     "pages":[{"page_number":1,"checked":True,"dpi":155,"image_path":str(path),
                               "image_sha256":digest(path.read_bytes())}]}

    def analyze(self,paper,extraction,size=48000):
        result=PaperAnalyzer(self.store,FixtureTransport(),"synthetic-key",MODEL,segment_chars=size,
                             request_profile=PROFILE,contract_version=SPAN_CONTRACT).analyze(
                                 paper,extraction,approved=True,free_tier_confirmed=True,submission_authorized=True)
        self.assertEqual(result["status"],"analyzed",result.get("errors"))
        return result

    def allow_fixture_pages(self,pages):
        for page in pages:
            text=page['text']
            page['evidence_eligibility']={'text_sha256':text_hash(text),
                'reviewer':'SYNTHETIC fixture declaration; not a real page check',
                'allowed':[{'start':0,'end':len(text),'text_sha256':text_hash(text),'kind':'prose'}]}

    def plan(self,pilot):
        return prepare_sources(pilot._service(),{**pilot._session_fields(),"synthesis_contract":v5.VERSION})

    def choices(self):
        return {self.pid:{"extraction_version":self.candidate["extraction_version"],"segment_chars":42000}}

    def child(self):
        stage(self.pilot,self.candidate,self.review)
        plan=propose(self.pilot,source_selections=self.choices())
        return apply_update(self.pilot,plan,reviewer="Synthetic selection fixture",confirm_selection=True,
                            analysis_contract=SPAN_CONTRACT)

    def test_staging_is_not_global_extraction_selection(self):
        stage(self.pilot,self.candidate,self.review)
        self.assertIsNone(self.store.get("extraction",self.pid,self.candidate["extraction_version"]))
        self.assertEqual(self.pilot.preview("analysis"),self.original_preview)
        self.assertEqual(self.plan(self.pilot)["request_key"],self.original_plan["request_key"])

    def test_corrected_version_and_per_paper_configuration_are_selected(self):
        child=self.child();preview=child.preview("analysis")
        changed,unchanged=preview["inputs"]["papers"]
        self.assertEqual(changed["extraction_version"],self.candidate["extraction_version"])
        self.assertEqual(changed["segment_chars"],42000)
        self.assertEqual(unchanged["segment_chars"],48000)
        self.assertEqual(unchanged["input_key"],self.original_preview["inputs"]["papers"][1]["input_key"])

    def test_corrected_source_invalidates_only_its_completed_analysis(self):
        child=self.child();preview=child.preview("analysis")
        self.assertFalse(preview["checkpoint_progress"][0]["analysis_completed"])
        self.assertTrue(preview["checkpoint_progress"][1]["analysis_completed"])
        self.assertNotEqual(preview["inputs"]["papers"][0]["input_key"],
                            self.original_preview["inputs"]["papers"][0]["input_key"])
        self.assertNotEqual(preview["inputs"]["papers"][0]["segment_request_sha256"],
                            self.original_preview["inputs"]["papers"][0]["segment_request_sha256"])
        self.assertEqual(preview["request_ceiling"],1)

    def test_unchanged_completion_is_reused_before_entering_the_analyzer(self):
        child=self.child();preview=child.preview("analysis")
        gate=SimpleNamespace(authority=SimpleNamespace(preview=preview),receipts=[],finish=lambda *a,**k:None)
        original=PaperAnalyzer.analyze;entered=[]
        def guarded(analyzer,paper,*args,**kwargs):
            self.assertEqual(paper_id(paper),self.pid)
            entered.append(paper_id(paper))
            return original(analyzer,paper,*args,**kwargs)
        with patch.object(child,"_gate",return_value=gate), \
                patch("research.independent_pilot.BoundedTransport",return_value=FixtureTransport()), \
                patch.object(PaperAnalyzer,"analyze",guarded), \
                patch.dict(os.environ,{"GEMINI_API_KEY":"synthetic-fixture-only"}):
            result=child.analyze("unused-fixture","unused-fixture")
        self.assertEqual(entered,[self.pid])
        self.assertTrue(all(a["status"]=="analyzed" for a in result))
        self.assertEqual(child.preview("analysis")["request_ceiling"],0)

    def test_new_source_cannot_synthesize_using_old_interpretations(self):
        child=self.child();plan=self.plan(child)
        self.assertTrue(plan["blockers"])
        with self.assertRaises(ProcessingError):child.preview("synthesis")

    def test_original_pilot_and_source_identities_survive_new_completion(self):
        child=self.child()
        self.analyze(self.paper,child._extraction(self.paper),42000)
        self.assertEqual(self.pilot.record(),self.original_record)
        self.assertEqual(self.pilot.preview("analysis"),self.original_preview)
        self.assertEqual(self.plan(self.pilot)["request_key"],self.original_plan["request_key"])
        old=self.store.get("extraction",self.pid,self.original["extraction_version"],self.original["content_hash"])
        self.assertEqual(old,self.original)
        self.assertEqual(self.store.get("analysis",self.pid,self.original_preview["inputs"]["papers"][0]["analysis_version"],
                                        self.original_preview["inputs"]["papers"][0]["input_key"]),self.original_analysis)

    def test_new_completion_changes_synthesis_identity_and_keeps_other_paper(self):
        child=self.child();new=self.analyze(self.paper,child._extraction(self.paper),42000)
        plan=self.plan(child)
        self.assertFalse(plan["blockers"])
        self.assertNotEqual(plan["request_key"],self.original_plan["request_key"])
        self.assertNotEqual(plan["source_key"],self.original_plan["source_key"])
        self.assertIn(new["analysis_id"],{a["analysis_id"] for a in plan["analyses"]})
        self.assertEqual(plan["analyses"][1]["analysis_id"],self.original_plan["analyses"][1]["analysis_id"])
        self.assertEqual(child.preview("synthesis")["request_ceiling"],1)

    def test_missing_partial_unchecked_or_low_resolution_review_is_refused(self):
        for change in ({"pages":[]},{"reviewer":""},{"extraction_sha256":"0"*64}):
            with self.subTest(change=change),self.assertRaises(ProcessingError):
                stage(self.pilot,self.candidate,{**self.review,**change})
        for change in ({"checked":False},{"dpi":149},{"page_number":True},{"image_sha256":"0"*64}):
            review=deepcopy(self.review);review["pages"][0].update(change)
            with self.subTest(change=change),self.assertRaises(ProcessingError):stage(self.pilot,self.candidate,review)
        self.assertEqual(self.store.list_artifacts("corrected_source"),[])

    def test_an_unstaged_version_cannot_be_selected(self):
        with self.assertRaises(ProcessingError):propose(self.pilot,source_selections=self.choices())

    def test_existing_extraction_version_cannot_be_overwritten(self):
        e={**self.candidate,"extraction_version":self.original["extraction_version"]}
        with self.assertRaises(ProcessingError):stage(self.pilot,e,self.review)
        self.assertEqual(self.pilot._extraction(self.paper),self.original)

    def test_wrong_pdf_or_missing_physical_pages_is_refused(self):
        for change in ({"content_hash":"0"*64},{"pages":[]},{"status":"partial"},{"paper_id":paper_id(self.papers[1])}):
            with self.subTest(change=list(change)),self.assertRaises(ProcessingError):
                stage(self.pilot,{**self.candidate,**change},self.review)

    def test_changed_review_image_blocks_selection(self):
        source=stage(self.pilot,self.candidate,self.review)
        image=self.store.local_path(source["page_review"]["pages"][0]["image_path"])
        image.write_bytes(b"changed")
        with self.assertRaises(ProcessingError):propose(self.pilot,source_selections=self.choices())

    def test_changed_published_text_blocks_reuse(self):
        child=self.child();e=child._extraction(self.paper);e["pages"][0]["text"]+=" Forged text."
        self.store.put("extraction",self.pid,e["extraction_version"],e["content_hash"],e)
        with self.assertRaises(ProcessingError):child.preview("analysis")
        self.assertEqual(self.pilot.preview("analysis"),self.original_preview)

    def test_rehashed_update_cannot_substitute_unreviewed_source(self):
        stage(self.pilot,self.candidate,self.review);plan=propose(self.pilot,source_selections=self.choices())
        plan["source_selections"][self.pid]["extraction_version"]="unreviewed"
        plan["update_key"]=signature({k:v for k,v in plan.items() if k!="update_key"})
        with self.assertRaises(ProcessingError):apply_update(self.pilot,plan,reviewer="fixture",confirm_selection=True)
        self.assertEqual(self.pilot.record(),self.original_record)

    def test_apply_update_is_idempotent(self):
        stage(self.pilot,self.candidate,self.review);plan=propose(self.pilot,source_selections=self.choices())
        a=apply_update(self.pilot,plan,reviewer="fixture",confirm_selection=True,analysis_contract=SPAN_CONTRACT)
        b=apply_update(self.pilot,plan,reviewer="fixture",confirm_selection=True,analysis_contract=SPAN_CONTRACT)
        self.assertEqual(a.ident,b.ident)

    def test_session_source_binding_survives_a_new_api_service(self):
        service=self.pilot._service();session=service.sessions.create(self.pilot._session_fields())
        r=self.pilot.record();r["session_id"]=session["session_id"];self.pilot._save(r)
        original=prepare_sources(service,session)
        child=self.child();self.analyze(self.paper,child._extraction(self.paper),42000)
        api=ResearchService(self.store.data_dir,self.root/"reports",synthetic=True,paper_ids=r["selected"])
        current=prepare_sources(api,session)
        self.assertEqual(current["request_key"],original["request_key"])
        session2=child._service().sessions.create(child._session_fields());bind_session(child,session2["session_id"])
        self.assertNotEqual(prepare_sources(api,session2)["request_key"],original["request_key"])

    def test_cli_stages_plans_applies_and_previews_without_authorizations(self):
        e=self.root/"corrected.json";review=self.root/"images.json";choices=self.root/"choices.json";plan=self.root/"plan.json"
        e.write_text(json.dumps(self.candidate));review.write_text(json.dumps(self.review));choices.write_text(json.dumps(self.choices()))
        common=["--data-dir",str(self.store.data_dir),"--reports-dir",str(self.root/"reports")]
        def run(args):
            stream=StringIO()
            with redirect_stdout(stream):self.assertEqual(main(common+args),0)
            return json.loads(stream.getvalue())
        run(["stage-corrected-source","--pilot-id",self.pilot.ident,"--file",str(e),"--page-review",str(review)])
        run(["update-plan","--pilot-id",self.pilot.ident,"--source-selections",str(choices),"--output",str(plan)])
        child=run(["apply-update","--pilot-id",self.pilot.ident,"--plan",str(plan),"--reviewer","fixture","--confirm-selection"])
        preview=run(["preview","--pilot-id",child["pilot_id"],"--stage","analysis","--analysis-contract",SPAN_CONTRACT])
        self.assertEqual(preview["inputs"]["papers"][0]["extraction_version"],self.candidate["extraction_version"])
        self.assertFalse(preview["approval_created"])
        self.assertEqual(list(self.root.rglob("*allowance*")),[])

    def test_new_ingestion_prefers_pymupdf_without_changing_fallback_contract(self):
        self.assertEqual(pdf_engine("auto")[0],"pymupdf")
        self.assertEqual(pdf_engine("pypdf")[0],"pypdf")

    def test_corrected_pilot_requires_explicit_v6(self):
        child=self.child()
        with self.assertRaises(ProcessingError):Pilot(self.store,child.ident).preview("analysis")

    def test_later_plain_revision_inherits_frozen_parent_sources(self):
        child=self.child();self.analyze(self.paper,child._extraction(self.paper),42000)
        plain=apply_update(self.pilot,propose(self.pilot),reviewer="fixture",confirm_selection=True,
                           analysis_contract=SPAN_CONTRACT)
        self.assertEqual(plain._extraction(self.paper),self.original)
        self.assertTrue(all(p["analysis_completed"] for p in plain.preview("analysis")["checkpoint_progress"]))

    def test_unrelated_pilot_cannot_silently_pick_up_corrected_completion(self):
        child=self.child();self.analyze(self.paper,child._extraction(self.paper),42000)
        other=Pilot.create(self.store,"SYNTHETIC other workspace",queries=["soil sensors"],synthetic=True,
                            analysis_contract=SPAN_CONTRACT)
        r=other.record();original=self.pilot.record()
        r.update(selected=original["selected"],identities=original["identities"],
                 stages=deepcopy(original["stages"]))
        other._save(r)
        with self.assertRaises(ProcessingError):other.preview("analysis")

    def test_corrected_version_and_eligibility_invalidate_registry_and_request(self):
        self.candidate["pages"]=deepcopy(self.original["pages"])
        self.allow_fixture_pages(self.candidate['pages'])
        self.review["extraction_sha256"]=signature(self.candidate["pages"])
        child=self.child();before=self.original_preview["inputs"]["papers"][0]
        after=child.preview("analysis")["inputs"]["papers"][0]
        self.assertEqual(before["content_hash"],after["content_hash"])
        self.assertNotEqual(before["analysis_version"],after["analysis_version"])
        self.assertNotEqual(before["segment_request_sha256"],after["segment_request_sha256"])

    def test_staging_requires_explicit_eligibility_even_without_candidate_markers(self):
        self.candidate['pages'][0].pop('evidence_eligibility')
        self.review['extraction_sha256']=signature(self.candidate['pages'])
        with self.assertRaises(ProcessingError):stage(self.pilot,self.candidate,self.review)
        self.assertEqual(self.store.list_artifacts('corrected_source'),[])

    def test_precise_review_flags_cannot_be_overridden_by_allowed_prose(self):
        self.review['unreliable_regions']=[{'physical_page':1,'start_offset':0,'end_offset':3,
            'must_not_support_verified_claims':True}]
        with self.assertRaisesRegex(ProcessingError,'explicit excluded range'):
            stage(self.pilot,self.candidate,self.review)
        self.assertEqual(self.store.list_artifacts('corrected_source'),[])

    def test_declared_resolution_does_not_substitute_for_image_dimensions(self):
        self.review["pages"][0]["dpi"]=300
        with self.assertRaises(ProcessingError):stage(self.pilot,self.candidate,self.review)

    def test_source_selection_is_not_allowed_for_an_unselected_paper(self):
        stage(self.pilot,self.candidate,self.review)
        choices={"paper-"+"f"*32:self.choices()[self.pid]}
        with self.assertRaises(ProcessingError):propose(self.pilot,source_selections=choices)
