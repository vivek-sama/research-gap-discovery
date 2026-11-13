"""Offline recovery integration. Synthetic PDFs and injected HTTP only."""
from copy import deepcopy
from io import BytesIO, StringIO
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from pypdf import PdfWriter

from analysis.paper import analysis_keys,segments
from discovery.models import Paper
from processing.records import ProcessingError,ProcessingStore,digest,paper_id,paper_from_dict
from processing.readonly import ReadOnlyStore
from research.demo import synthetic_pdf
from research.fulltext import SourceResolver,make_plan,inspect_identity,attempted_urls,expected_identity,same_publication,read_plan
from research.fulltext_acquisition import recovery,process_local,save_identity,resume
from research.incremental import propose,apply_update,history,export_snapshot,import_revision
from research.independent_pilot import Pilot,MODEL,PROFILE
from research.pilot_demo import FakeProviders,SENTENCES,TOPIC,mark_synthetic_candidates
from research.pilot_cli import main
from research.synthesis_quarantine import signature
from test_independent_pilot import IndependentPilotTests


def document(paper,*,doi=None,authors=None,tail=""):
    return synthetic_pdf(paper.title+" "+" ".join(authors if authors is not None else paper.authors)+
        " "+str(paper.year)+" doi: "+(doi if doi is not None else paper.doi or "")+
        " Abstract SYNTHETIC SOFTWARE TEST. "+" ".join(SENTENCES)+tail)


class RecoveryTests(unittest.TestCase):
    setUp=IndependentPilotTests.setUp
    authority=IndependentPilotTests.authority
    selected=IndependentPilotTests.selected
    processed=IndependentPilotTests.processed
    analyzed=IndependentPilotTests.analyzed

    def sources(self,*,extra=()):
        plan=make_plan(self.pilot,extra)
        self.pilot.source_plan=plan
        return plan

    def extra(self,paper,url="https://university.example.edu/paper.pdf"):
        return {"paper_id":paper_id(paper),"url":url,"source_type":"institutional_repository",
            "reference_url":"https://university.example.edu/record/1","reason":"SYNTHETIC institutional deposit", "provider":"synthetic_university"}

    def http(self,routes):
        calls=[]
        class Connection:
            def __init__(self,host,*a):self.host=host
            def request(self,method,path,**kw):
                calls.append("https://"+self.host+path);self.target=calls[-1]
            def getresponse(self):
                row=routes[self.target]
                if isinstance(row,BaseException):raise row
                status,body,headers=row
                class Response(BytesIO):
                    def getheader(self,name):return headers.get(name)
                response=Response(body);response.status=status;return response
            def close(self):pass
        self.pilot.downloader_options={"connection":Connection,"resolver":lambda *a,**kw:[(None,None,None,None,("8.8.8.8",443))]}
        return calls

    def test_publisher_pdf_verified_and_cached_without_second_download(self):
        started=time.perf_counter()
        self.selected();papers=self.pilot._papers();plan=self.sources()
        calls=self.http({p.pdf_urls[0]:(200,document(p),{"Content-Type":"application/pdf"}) for p in papers})
        auth=self.authority("pdfs");out=self.pilot.acquire(*auth)
        self.assertEqual([r["status"] for r in out],["verified"]*2)
        self.assertEqual(len(calls),2);self.assertEqual(json.loads(auth[1].read_text())["http_attempts"],2)
        self.pilot.acquire(*auth);self.assertEqual(len(calls),2)
        results=process_local(self.pilot);self.assertEqual(len(results),2)
        self.assertTrue(all(r["status"]=="extracted" for r in results))
        self.assertTrue(all(r["cache_hit"] for r in process_local(self.pilot)))
        self.assertEqual(self.pilot.preview("pdfs")["inputs"]["source_plan"],plan)
        self.metrics={"scenario":"mocked_valid_pdfs","eligible_papers":2,"acquired":2,"http_requests":len(calls),
            "duplicate_downloads_avoided":2,"manual_identity_interventions":0,"seconds":time.perf_counter()-started}

    def test_broken_publisher_falls_back_to_distinct_approved_institution(self):
        self.selected();papers=self.pilot._papers();first=papers[0];extra=self.extra(first)
        plan=self.sources(extra=[extra])
        # Exercise actual fallback order, not a test-only downloader retry.
        plan["sources"].sort(key=lambda s:s["url"]==extra["url"])
        calls=self.http({first.pdf_urls[0]:(404,b"",{}),extra["url"]:(200,document(first),{"Content-Type":"application/pdf"}),
            papers[1].pdf_urls[0]:(200,document(papers[1]),{"Content-Type":"application/pdf"})})
        out=self.pilot.acquire(*self.authority("pdfs"))
        self.assertEqual([a["status"] for a in out[0]["attempts"]],["pdf_unavailable","verified"])
        self.assertEqual(out[0]["attempts"][0]["http_status"],404)
        self.assertEqual(len(calls),3);self.assertTrue(all(r["status"]=="verified" for r in out))
        self.metrics={"scenario":"mocked_broken_publisher","fallback_needed":1,"fallback_success":1,"http_requests":3}

    def test_identity_conflicts_quarantined_not_accepted_and_fallback_continues(self):
        self.selected();papers=self.pilot._papers();extra=self.extra(papers[0]);plan=self.sources(extra=[extra])
        plan["sources"].sort(key=lambda s:s["url"]==extra["url"])
        calls=self.http({papers[0].pdf_urls[0]:(200,document(papers[0],doi="10.9999/incorrect"),{"Content-Type":"application/pdf"}),
            extra["url"]:(200,document(papers[0]),{"Content-Type":"application/pdf"}),
            papers[1].pdf_urls[0]:(200,document(papers[1],authors=["Wrong person"]),{"Content-Type":"application/pdf"})})
        out=self.pilot.acquire(*self.authority("pdfs"))
        self.assertEqual(out[0]["attempts"][0]["status"],"conflicting_identity")
        self.assertEqual(out[1]["attempts"][0]["status"],"conflicting_identity")
        self.assertIsNone(self.store.get("acquisition",paper_id(papers[1])))
        self.assertEqual(len(list((self.store.data_dir/'pdf-identity-review').glob('*.pdf'))),2)
        self.assertEqual(len(calls),3)

    def test_ambiguous_identity_requires_review_and_version_is_not_substituted(self):
        paper=Paper("SYNTHETIC study",2024,authors=["Ada Example"],doi="10.9999/example")
        no_doi=document(paper,doi="")
        self.assertEqual(inspect_identity(no_doi,paper)["status"],"researcher_identity_review_required")
        content=synthetic_pdf("SYNTHETIC study Ada Example 2024 10.9999/example Preprint Abstract text")
        self.assertTrue(inspect_identity(content,paper,expected_version="publishedVersion")["version_conflict"])
        report=inspect_identity(document(paper),paper);self.assertEqual(report["physical_pages"],1)
        self.assertEqual(report["content_hash"],digest(document(paper)))
        self.assertTrue(report["year_present"])

    def test_failures_are_sanitized_and_independent_papers_continue(self):
        for status,body,headers,expected in [(403,b"",{},"access_restricted"),(429,b"",{},"access_restricted"),
                (503,b"",{},"download_failed"),(200,b"<html>private challenge</html>",{"Content-Type":"text/html"},"invalid_pdf"),
                (200,b"broken",{"Content-Type":"application/pdf"},"invalid_pdf")]:
            with self.subTest(status=status,expected=expected):
                # Separate fixture for every scenario; never reset an attempted URL.
                pilot=Pilot.create(self.store,TOPIC,queries=["synthetic soil"],synthetic=True,mocked=True,opener=self.fake)
                r=pilot.record();r["stages"]["discovery"]={"status":"completed","output":{"papers":[
                    Paper("SYNTHETIC paper "+str(status)+str(i)+str(len(self.fake.calls)),2024,authors=["Ada Example"],
                        doi=f"10.9999/{pilot.ident[-8:]}-{i}",pdf_urls=[f"https://host{i}-{pilot.ident[-8:]}.example.edu/paper.pdf"]).to_dict() for i in range(2)]}}
                pilot._save(r);ids=[paper_id(paper_from_dict(p)) for p in pilot.candidates()];pilot.select(ids,"SYNTHETIC")
                old=self.pilot;self.pilot=pilot;papers=pilot._papers();self.sources()
                calls=self.http({papers[0].pdf_urls[0]:(status,body,headers),papers[1].pdf_urls[0]:(200,document(papers[1]),{"Content-Type":"application/pdf"})})
                out=pilot.acquire(*self.authority("pdfs"));self.assertEqual(out[0]["attempts"][0]["status"],expected)
                self.assertEqual(out[1]["status"],"verified");self.assertEqual(len(calls),2)
                self.assertNotIn("private challenge",json.dumps(out));self.pilot=old

    def test_redirects_are_bounded_reserved_and_not_replayed_across_approvals(self):
        self.selected();papers=self.pilot._papers();plan=self.sources();root=papers[0].pdf_urls[0]
        redirect="https://repository.example.edu/final.pdf"
        calls=self.http({root:(302,b"",{"Location":redirect}),redirect:(200,document(papers[0]),{"Content-Type":"application/pdf"}),
            papers[1].pdf_urls[0]:(302,b"",{})})
        auth=self.authority("pdfs");self.pilot.acquire(*auth);self.assertEqual(len(calls),3)
        self.assertIn(redirect,attempted_urls(self.store));self.pilot.acquire(*self.authority("pdfs"));self.assertEqual(len(calls),3)
        self.assertEqual(len(self.store.events("pilot_request_outcome",self.store.list_artifacts("pilot_request")[0]["receipt_id"]))>=2,True)

    def test_interruption_preserves_intent_and_restart_uses_only_unattempted_source(self):
        self.selected();papers=self.pilot._papers();extra=self.extra(papers[0]);plan=self.sources(extra=[extra])
        plan["sources"].sort(key=lambda s:s["url"]==extra["url"])
        root=papers[0].pdf_urls[0]
        calls=self.http({root:KeyboardInterrupt(),extra["url"]:(200,document(papers[0]),{"Content-Type":"application/pdf"}),
            papers[1].pdf_urls[0]:(200,document(papers[1]),{"Content-Type":"application/pdf"})})
        auth=self.authority("pdfs")
        with self.assertRaises(KeyboardInterrupt):self.pilot.acquire(*auth)
        self.assertEqual(json.loads(auth[1].read_text())["http_attempts"],1)
        self.pilot=Pilot(self.store,self.pilot.ident,mocked=True,opener=self.fake,source_plan=deepcopy(plan),downloader_options=self.pilot.downloader_options)
        out=self.pilot.acquire(*auth)
        self.assertEqual(calls.count(root),1);self.assertTrue(all(r["status"]=="verified" for r in out))
        self.assertEqual(json.loads(auth[1].read_text())["http_attempts"],3)

    def test_exhausted_allowance_timeout_tls_and_encrypted_pdf(self):
        self.selected();papers=self.pilot._papers();self.sources()
        calls=self.http({papers[0].pdf_urls[0]:TimeoutError(),papers[1].pdf_urls[0]:OSError("secret TLS diagnostics")})
        auth=self.authority("pdfs");out=self.pilot.acquire(*auth)
        self.assertEqual(out[0]["attempts"][0]["status"],"timeout")
        self.assertEqual(out[1]["attempts"][0]["status"],"download_failed")
        self.assertNotIn("secret",json.dumps(out))
        writer=PdfWriter();writer.add_blank_page(width=612,height=792);writer.encrypt("password");buf=BytesIO();writer.write(buf)
        from processing.acquisition import DownloadError
        with self.assertRaises(DownloadError):inspect_identity(buf.getvalue(),papers[0])
        self.assertEqual(len(calls),2)

    def test_exhaustion_stops_before_http(self):
        self.selected();papers=self.pilot._papers();self.sources();calls=self.http({})
        auth=self.authority("pdfs");state=json.loads(auth[1].read_text());state["http_attempts"]=state["max_http_attempts"];auth[1].write_text(json.dumps(state))
        out=self.pilot.acquire(*auth);self.assertEqual(calls,[])
        self.assertTrue(all(r["status"]!="verified" for r in out));self.assertIsNone(self.store.get("acquisition",paper_id(papers[0])))

    def test_legacy_receipts_detected_and_original_permissions_unchanged(self):
        self.selected();paper=self.pilot._papers()[0];self.pilot.permit_pdf(paper_id(paper),paper.pdf_urls[0],confirm_identity=True,confirm_permitted=True)
        before=self.pilot.record()["pdf_permissions"]
        self.http({paper.pdf_urls[0]:(404,b"",{})});self.pilot.acquire(*self.authority("pdfs"))
        self.assertIn(paper.pdf_urls[0],attempted_urls(self.store));old=self.pilot.preview("pdfs")
        plan=self.sources(extra=[self.extra(paper)])
        self.assertNotIn(paper.pdf_urls[0],[s["url"] for s in plan["sources"]])
        self.assertNotEqual(old["scope_key"],self.pilot.preview("pdfs")["scope_key"])
        self.assertEqual(self.pilot.record()["pdf_permissions"],before)

    def test_changed_source_scope_cannot_use_old_approval_and_unsafe_sources_rejected(self):
        self.selected();self.sources();auth=self.authority("pdfs");before=self.store.path.read_bytes()
        self.pilot.source_plan["max_redirects"]=2
        with self.assertRaises(ProcessingError):self.pilot.acquire(*auth)
        self.assertEqual(before,self.store.path.read_bytes())
        for url in ("http://example.org/a.pdf","https://127.0.0.1/a.pdf","https://papers.ssrn.com/a.pdf","https://example.org/a?token=secret"):
            self.pilot.source_plan["sources"][0]["url"]=url
            with self.assertRaises(ProcessingError):read_plan(self.pilot)

    def test_cached_metadata_resolver_offline_and_landing_pages_not_downloaded(self):
        self.selected();paper=self.pilot._papers()[0]
        raw=self.fake.metadata()[0];paper=paper_from_dict(self.pilot.candidates()[0])
        # Use the actual matching raw record, not an unrelated metadata cache hit.
        raw=next(r for r in self.fake.metadata() if r["doi"].endswith(paper.doi))
        raw["locations"]=[{"pdf_url":"https://repository.example.edu/accepted.pdf","version":"acceptedVersion","is_oa":True,"source":{"type":"repository","display_name":"SYNTHETIC university"}}]
        self.store.cache("synthetic-metadata",{"results":[raw]})
        resolved=SourceResolver(self.store).resolve(paper)
        row=next(s for s in resolved["sources"] if s["url"].endswith("accepted.pdf"))
        self.assertEqual(row["source_type"],"institutional_repository");self.assertEqual(row["publication_version"],"acceptedVersion")
        self.assertFalse(row["previously_attempted"]);self.assertIsNone(row["approved_scope_key"])
        self.assertEqual(len(self.fake.calls),4)
        self.store.cache("bad",{"results":None,"data":None});SourceResolver(self.store).resolve(paper)

    def test_available_subset_analysis_continues_without_reducing_synthesis_selection(self):
        ids=self.selected(3)
        for pid in ids[:2]:
            path=self.root/(pid+".pdf");path.write_bytes(synthetic_pdf("SYNTHETIC. "+" ".join(SENTENCES)))
            self.pilot.import_pdf(pid,path,confirm_identity=True,confirm_permitted=True)
        process_local(self.pilot)
        with self.assertRaises(ProcessingError):self.pilot.preview("analysis")
        before=self.store.path.read_bytes();status=recovery(self.pilot)
        self.assertEqual(self.store.path.read_bytes(),before);self.assertEqual(status["synthesis_blocked_by_missing_sources"],[ids[2]])
        self.pilot.available_only=True;preview=self.pilot.preview("analysis");self.assertEqual(len(preview["inputs"]["papers"]),2)
        self.pilot.analyze(*self.authority("analysis"));self.assertEqual(len(self.store.list_artifacts("analysis")),2)
        self.assertEqual(self.pilot.record()["selected"],sorted(ids))
        self.pilot.available_only=False
        with self.assertRaises(ProcessingError):self.pilot.preview("synthesis")

    def test_available_batch_failure_preserves_other_independent_analysis(self):
        self.processed(3);self.pilot.available_only=True
        original=self.fake.__call__;count=[0]
        def failing(request,**kw):
            if request.data:
                count[0]+=1
                if count[0]==1:
                    from urllib.error import HTTPError
                    raise HTTPError(request.full_url,503,"SYNTHETIC",{},None)
            return original(request,**kw)
        self.pilot.opener=failing;original_auth=self.authority("analysis");results=self.pilot.analyze(*original_auth)
        self.assertEqual(len(results),3);self.assertEqual(sum(r["status"]=="analyzed" for r in results),2)
        attempts=count[0];self.pilot.analyze(*original_auth);self.assertEqual(count[0],attempts)
        auth=self.authority("analysis");self.pilot.analyze(*auth)
        # Failed old request cannot be replayed with its old approval; a NEW
        # explicit analysis approval may authorize it, unlike PDF URL replay.
        self.assertEqual(sum(r["status"]=="analyzed" for r in self.store.list_artifacts("analysis")),3)

    def test_recovery_resumes_local_work_and_pauses_at_missing_grants(self):
        self.processed(3);before=len(self.fake.calls)
        result=resume(self.pilot,{})
        self.assertEqual(len(self.fake.calls),before)
        self.pilot.available_only=True;auth=self.authority('analysis');self.pilot.available_only=False
        result=resume(self.pilot,{'analysis':auth})
        self.assertTrue(all(p['analysis']['analysis_completed'] for p in result['papers']))
        self.assertEqual(len(self.fake.calls)-before,3)
        self.assertIsNone(self.pilot.record().get('session_id'))
        saved=len(self.fake.calls);resume(self.pilot,{'analysis':auth});self.assertEqual(len(self.fake.calls),saved)

    def test_restricted_host_not_evaded_but_distinct_approved_repository_works(self):
        self.selected();paper=self.pilot._papers()[0]
        same=self.extra(paper,'https://example.org/different-route.pdf');other=self.extra(paper)
        plan=self.sources(extra=[same,other]);plan['sources'].sort(key=lambda s:(s['url']!=paper.pdf_urls[0],s['url']==other['url']))
        calls=self.http({paper.pdf_urls[0]:(403,b'',{}),other['url']:(200,document(paper),{'Content-Type':'application/pdf'})})
        out=self.pilot.acquire(*self.authority('pdfs'))
        self.assertEqual(out[0]['status'],'verified');self.assertNotIn(same['url'],calls)
        self.assertEqual(len(calls),2)

    def test_unsafe_redirect_and_redirect_loop_stop_without_second_http(self):
        self.selected();papers=self.pilot._papers();self.sources()
        calls=self.http({papers[0].pdf_urls[0]:(302,b'',{'Location':'https://127.0.0.1/private'}),
            papers[1].pdf_urls[0]:(302,b'',{'Location':papers[1].pdf_urls[0]})})
        out=self.pilot.acquire(*self.authority('pdfs'));self.assertEqual(len(calls),2)
        self.assertTrue(all(r['status']!='verified' for r in out))

    def test_unknown_duplicate_and_wrong_identity_plans_rejected(self):
        self.selected();plan=self.sources();original=deepcopy(plan)
        for mutate in (lambda p:p['sources'].append(deepcopy(p['sources'][0])),
                lambda p:p['sources'][0].update(paper_id='paper-unknown'),
                lambda p:p['sources'][0].update(doi='10.9999/wrong'),lambda p:p.update(selected=p['selected'][::-1])):
            plan=deepcopy(original);mutate(plan);self.pilot.source_plan=plan
            with self.assertRaises(ProcessingError):read_plan(self.pilot)

    def test_semantic_metadata_locations_and_expired_cache(self):
        self.selected();paper=self.pilot._papers()[0]
        raw={'paperId':'synthetic-extra-id','title':paper.title,'year':paper.year,'authors':[{'name':a} for a in paper.authors],
            'externalIds':{'DOI':paper.doi},'openAccessPdf':{'url':'https://repository.example.edu/semantic.pdf','status':'GREEN'}}
        self.store.cache('synthetic-semantic',{'data':[raw]})
        self.store.cache('expired',{'data':[{**raw,'openAccessPdf':{'url':'https://expired.example.edu/a.pdf'}}]},ttl=-1)
        sources=SourceResolver(self.store).resolve(paper)['sources'];urls=[s['url'] for s in sources]
        self.assertIn('https://repository.example.edu/semantic.pdf',urls);self.assertNotIn('https://expired.example.edu/a.pdf',urls)

    def test_unconfirmed_intact_local_copy_requires_identity_without_download(self):
        self.selected();papers=self.pilot._papers()
        from processing.acquisition import Acquirer
        for p in papers:Acquirer(self.store)._save(p,document(p,doi=''),'manually_imported')
        self.sources();calls=self.http({});out=self.pilot.acquire(*self.authority('pdfs'))
        self.assertEqual(calls,[]);self.assertTrue(all(r['status']=='researcher_identity_review_required' for r in out))
        self.assertEqual(process_local(self.pilot),[])

    def test_readonly_cli_previews_and_recovery_do_not_mutate_database(self):
        self.selected();before=self.store.path.read_bytes();common=["--data-dir",str(self.store.data_dir)]
        with patch('sys.stdout',new_callable=StringIO) as out:
            self.assertEqual(main([*common,"sources","--pilot-id",self.pilot.ident,"--output",str(self.root/'plan.json')]),0)
            self.assertEqual(main([*common,"preview","--pilot-id",self.pilot.ident,"--stage","pdfs","--source-plan",str(self.root/'plan.json')]),0)
            self.assertEqual(main([*common,"recover","--pilot-id",self.pilot.ident]),0)
        self.assertEqual(self.store.path.read_bytes(),before);self.assertEqual(len(list(self.root.rglob('*allowance*'))),1)


class IncrementalTests(RecoveryTests):
    # Inheritance is for shared synthetic setup/helpers; the loader below keeps
    # recovery assertions in one class, avoiding duplicate execution.
    def test_incremental_ten_candidates_five_then_eight_reuses_and_exports_both_versions(self):
        original=self.fake.metadata
        def ten():
            rows=original()
            for i in range(5,10):
                row=deepcopy(rows[0]);row.update(id=f"https://openalex.org/W{100+i}",display_name=f"SYNTHETIC soil moisture sensor reliability field plots study {i}",doi=f"https://doi.org/10.9999/synthetic-soil-{i}")
                row["primary_location"]["pdf_url"]=f"https://example.org/synthetic-{i}.pdf";rows.append(row)
            return rows
        self.fake.metadata=ten
        ids=self.processed(5);self.assertEqual(len(self.pilot.candidates()),10)
        self.pilot.analyze(*self.authority("analysis"));self.pilot.synthesize(*self.authority("synthesis"));old_files=self.pilot.report()
        old_hashes={k:digest(Path(v).read_bytes()) for k,v in old_files.items()};parent=deepcopy(self.pilot.record())
        parent_inputs=self.pilot.preview("analysis");old_call_count=len(self.fake.calls)
        additional=[]
        for i in range(10,13):
            p=paper_from_dict(self.pilot.candidates()[0]);p.title=f"SYNTHETIC soil field plots added study {i}";p.doi=f"10.9999/new-soil-{i}";p.source_ids={};p.pdf_urls=[];additional.append(p.to_dict())
        new_ids=[paper_id(paper_from_dict(p)) for p in additional]
        plan=propose(self.pilot,additional,selected=ids+new_ids)
        with self.assertRaises(ProcessingError):apply_update(self.pilot,plan,reviewer="Ada")
        child=apply_update(self.pilot,plan,reviewer="Ada",confirm_selection=True,mocked=True,opener=self.fake,extraction_engine="pypdf")
        self.assertEqual(self.pilot.record(),parent);self.assertNotEqual(child.ident,self.pilot.ident)
        self.assertEqual(len(child.record()["selected"]),8)
        for pid in new_ids:
            path=self.root/(pid+".pdf");path.write_bytes(synthetic_pdf("SYNTHETIC new independent paper. "+" ".join(SENTENCES)))
            child.import_pdf(pid,path,confirm_identity=True,confirm_permitted=True)
        child.extract();before=len(self.fake.calls);auth=self.authority("analysis",child)
        analyses=child.analyze(*auth);self.assertEqual(len(analyses),8)
        self.assertEqual(len(self.fake.calls)-before,3);self.assertEqual(json.loads(auth[1].read_text())["http_attempts"],3)
        self.assertEqual(sum(a["cache_hit"] for a in analyses),5)
        self.assertNotEqual(child.preview("synthesis")["scope_key"],self.pilot.preview("synthesis")["scope_key"])
        result=child.synthesize(*self.authority("synthesis",child));self.assertEqual(result["state"],"ready")
        new_files=child.report();self.assertEqual(len(json.loads(Path(new_files["json"]).read_text())["analyses"]),8)
        reopened=Pilot(self.store,child.ident,reports_dir=self.root/'reports');info=history(reopened)
        self.assertEqual(len(info["current"]["changes"]["analyses_reused"]),5)
        self.assertEqual(info["current"]["changes"]["model_requests_avoided"],5)
        self.assertEqual(len(info["current"]["changes"]["analyses_newly_generated"]),3)
        self.assertEqual({k:digest(Path(v).read_bytes()) for k,v in old_files.items()},old_hashes)
        snapshot_key=child.record()["parent_snapshot_key"]
        self.assertEqual(export_snapshot(self.pilot,snapshot_key),old_files)
        for paths in (old_files,new_files):
            self.assertIn("provisional",Path(paths["html"]).read_text(encoding='utf-8').lower())
            with ZipFile(paths["excel"]) as z:self.assertIn('xl/workbook.xml',z.namelist())
        before=len(self.fake.calls);child.analyze(*auth);child.synthesize('missing','missing');child.report()
        self.assertEqual(len(self.fake.calls),before)
        self.assertEqual(self.pilot.preview("analysis"),parent_inputs)
        # Measured evidence, not a real-world acquisition performance claim.
        self.metrics={"synthetic_unchanged_paper_requests_avoided":5,"new_paper_requests":3,
            "new_synthesis_requests":1,"additional_discovery_or_pdf_requests":0}

    def test_doi_dedup_and_distinct_similar_publications(self):
        self.selected();p=self.pilot._papers()[0]
        duplicate=deepcopy(p);duplicate.doi="https://doi.org/"+p.doi;duplicate.title="A differently formatted title"
        other=deepcopy(p);other.doi="10.9999/distinct";other.source_ids={}
        plan=propose(self.pilot,[duplicate.to_dict(),other.to_dict()])
        self.assertEqual(len(plan["duplicates"]),1);self.assertEqual(len(plan["papers"]),6)
        self.assertFalse(same_publication(p,other))

    def test_update_plan_tampering_and_parent_change_rejected(self):
        self.processed();plan=propose(self.pilot)
        for field,value in (("selected",[]),("model","another-model"),("request_profile",None)):
            edited={**plan,field:value};edited["update_key"]=signature({k:v for k,v in edited.items() if k!="update_key"})
            with self.assertRaises(ProcessingError):apply_update(self.pilot,edited,reviewer="Ada",confirm_selection=True)
        r=self.pilot.record();r["selection_reason"]="changed";self.pilot._save(r)
        with self.assertRaises(ProcessingError):apply_update(self.pilot,plan,reviewer="Ada",confirm_selection=True)

    def test_revised_pdf_invalidates_only_its_analysis_and_preserves_parent_export(self):
        self.analyzed();self.pilot.synthesize(*self.authority('synthesis'));files=self.pilot.report()
        parent_before=self.pilot.preview('analysis')['inputs']['papers'];parent_record=self.pilot.record()
        child=apply_update(self.pilot,propose(self.pilot),reviewer='Ada',confirm_selection=True,mocked=True,opener=self.fake,extraction_engine='pypdf')
        paper=child._papers()[0];path=self.root/'revised.pdf';path.write_bytes(document(paper,tail=' SYNTHETIC revised version additional text.'))
        import_revision(child,paper_id(paper),path,confirm_revision=True);process_local(child)
        after=child.preview('analysis')['inputs']['papers']
        self.assertNotEqual(after[0]['content_hash'],parent_before[0]['content_hash'])
        self.assertEqual(after[1]['input_key'],parent_before[1]['input_key'])
        progress=child.preview('analysis')['checkpoint_progress'];self.assertFalse(progress[0]['analysis_completed']);self.assertTrue(progress[1]['analysis_completed'])
        before=len(self.fake.calls);child.analyze(*self.authority('analysis',child));self.assertEqual(len(self.fake.calls)-before,1)
        self.assertEqual(self.pilot.record(),parent_record)
        self.assertEqual(export_snapshot(self.pilot,child.record()['parent_snapshot_key']),files)
        self.assertEqual(history(child)['current']['changes']['revised'],[paper_id(paper)])

    def test_config_invalidation_and_missing_sources_never_fabricate_analyses(self):
        self.analyzed();before=self.pilot.preview('analysis')['inputs']['papers']
        child=apply_update(self.pilot,propose(self.pilot,segment_chars=24000),reviewer='Ada',confirm_selection=True,mocked=True,opener=self.fake)
        after=child.preview('analysis');self.assertTrue(all(not p['analysis_completed'] for p in after['checkpoint_progress']))
        for p,item in zip(child._papers(),before):
            e=child._extraction(p);chunks=segments(e['pages'],size=48000)
            version,_,key=analysis_keys(p,e,chunks,48000,'gemini-different',None)
            self.assertNotEqual(version,item['segment_version'])
            self.assertIsNone(self.store.get('analysis',paper_id(p),version,key))
        self.assertEqual(len(self.store.list_artifacts('analysis')),2)

    def test_source_snapshot_integrity_and_restart_apply_idempotency(self):
        self.processed();plan=propose(self.pilot)
        child=apply_update(self.pilot,plan,reviewer='Ada',confirm_selection=True,mocked=True,opener=self.fake)
        reopened=Pilot(self.store,self.pilot.ident)
        same=apply_update(reopened,plan,reviewer='Ada',confirm_selection=True,mocked=True,opener=self.fake)
        self.assertEqual(child.ident,same.ident)
        self.assertEqual(self.pilot.record().get('parent_pilot_id'),None)
        self.assertFalse(history(child)['current']['researcher_approved'])


def load_tests(loader,tests,pattern):
    # The base class supplies setup/helpers; run its recovery assertions once.
    suite=unittest.TestSuite()
    for cls in (RecoveryTests,IncrementalTests):
        for name in sorted(cls.__dict__):
            if name.startswith('test_'):suite.addTest(cls(name))
    return suite
