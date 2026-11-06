"""Synthetic-only mocked end-to-end acceptance example, with no provider access."""
from contextlib import ExitStack
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from uuid import uuid4

from pypdf import PdfReader, PdfWriter

from analysis.consolidation import FIELDS
from processing.records import ProcessingStore, paper_id, paper_from_dict
from research.demo import synthetic_pdf
from research.independent_pilot import Pilot
from research.pilot_control import VERSION

TOPIC="Soil moisture sensor reliability across independent field plots"
SENTENCES=["Soil moisture sensors detected a laboratory response.","Field sampling was limited.",
    "Future research should test independent soil plots."]


def provider(value):
    return {"modelVersion":"gemini-offline-simulation","candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(value)}]}}]}


class Response(BytesIO):
    status=200
    def getcode(self):return self.status
    def __enter__(self):return self
    def __exit__(self,*a):self.close()


class FakeProviders:
    def __init__(self, *, fail_semantic=False, invalid_synthesis=False, interrupt_segment=None):
        self.calls=[];self.fail_semantic=fail_semantic;self.invalid_synthesis=invalid_synthesis
        self.interrupt_segment=interrupt_segment

    def metadata(self):
        return [{"id":f"https://openalex.org/W{100+i}","display_name":f"SYNTHETIC soil moisture sensor reliability field plots study {i}",
            "publication_year":2025,"doi":f"https://doi.org/10.9999/synthetic-soil-{i}","type":"preprint",
            "authorships":[{"author":{"display_name":"Synthetic author"}}],
            "abstract_inverted_index":{w:[j] for j,w in enumerate(TOPIC.split())},
            "primary_location":{"source":{"display_name":"SYNTHETIC SSRN index"},"pdf_url":f"https://example.org/synthetic-{i}.pdf"},
            "referenced_works":["https://openalex.org/W100"]} for i in range(5)]

    def __call__(self,request,**kw):
        host=urlsplit(request.full_url).hostname
        body=json.loads(request.data) if request.data else None
        self.calls.append({"host":host,"body":body})
        if host=="api.semanticscholar.org":
            if self.fail_semantic:raise HTTPError(request.full_url,503,"synthetic failure",{},None)
            return Response(json.dumps({"data":[]}).encode())
        if host=="api.openalex.org":
            rows=[{"id":"https://openalex.org/S123","display_name":"SSRN"}] if urlsplit(request.full_url).path=="/sources" else self.metadata()
            return Response(json.dumps({"results":rows}).encode())
        assert host=="generativelanguage.googleapis.com"
        schema=body["generationConfig"]["responseSchema"]
        if schema["type"]=="ARRAY":value=["soil moisture sensor reliability","field plots soil sensor validation","soil sensors sampling limitations","SSRN soil moisture sensors"]
        else:
            payload=json.loads(body["contents"][0]["parts"][0]["text"])
            if "source_fragments" in payload:
                if payload["segment"]==self.interrupt_segment:raise KeyboardInterrupt("SYNTHETIC interrupted analysis")
                def claim(text):
                    evidence=[{"quote":text,"page_number":f["page_number"]} for f in payload["source_fragments"] if text in f["text"]]
                    return {"text":text,"evidence":evidence[:1]}
                value={"research_objective":claim(SENTENCES[0]),"main_findings":[claim(SENTENCES[0])],
                    "limitations":[claim(SENTENCES[1])],"future_research":[claim(SENTENCES[2])],
                    "gaps":[{"question":"How do soil moisture sensors generalize to independent plots?","kind":"explicit",
                        "reason_unanswered":"Only laboratory sampling was used.","evidence":claim(SENTENCES[2])["evidence"]}]}
            elif "catalog" in payload:
                catalog=payload["catalog"]
                grouped={role:[cid for cid,c in catalog["claims"].items() if c["role"]==role and c["evidence_ids"]] for role in FIELDS.values()}
                value={name:grouped[role][0] if name=="research_objective_id" else grouped[role][:1] for name,role in FIELDS.items()}
                value["selection_notes"]="SYNTHETIC semantic selection; not academic research."
            else:
                # Decode the existing compact request, without fabricating source IDs.
                catalog=payload.get("source_catalog",payload)
                if "claims" not in catalog:
                    catalog=next(v for v in payload.values() if isinstance(v,dict) and "claims" in v)
                value=synthesis_response(catalog)
                if self.invalid_synthesis:value["opportunities"][2]["established"]["claim_ids"]=["C999"]
        return Response(json.dumps(provider(value)).encode())


def synthesis_response(catalog):
    papers=list(catalog["papers"])[:2]
    def selected(role):
        return [next(cid for cid,c in catalog["claims"].items() if c["paper_id"]==pid and c["role"]==role) for pid in papers]
    findings,future=selected("main_findings"),selected("future_research")
    def cited(text,ids,basis):return {"text":"SYNTHETIC "+text,"claim_ids":ids,"basis":basis}
    o={"question":"SYNTHETIC how do soil sensor outcomes generalize?","supporting_paper_ids":papers,
        "relationship":cited("proposed cross-study comparison",findings,"hypothesis"),
        "established":cited("source laboratory observations",findings,"empirical_finding"),
        "unanswered":cited("proposed field validation",future,"author_proposal"),
        "potential_counterevidence":[],"counterevidence_limitations":"SYNTHETIC no independent literature verification.",
        "methodology":"SYNTHETIC independent field experiment.","data_requirements":"SYNTHETIC plot measurements; access unverified.",
        "feasibility":"unknown","feasibility_reason":"SYNTHETIC recruitment unverified.",
        "uncertainty":"SYNTHETIC academic interpretation not reviewed.","verification_searches":[]}
    return {"semantic_relationships":[],"opportunities":[{**deepcopy(o),"question":f"SYNTHETIC soil sensor research direction {i}?"} for i in range(3)],"limitations":["SYNTHETIC software test only; literature verification not performed."]}


def synthetic_approval(pilot, stage, root, *, partial=False):
    """Only this explicitly synthetic demonstration creates MOCK authority files."""
    if not pilot.record()["synthetic"] or not pilot.mocked:raise AssertionError("Never create live budgets.")
    preview=pilot.preview(stage);ident="pilot-approval-"+uuid4().hex
    folder=Path(root)/"mock-approvals"/ident;folder.mkdir(parents=True,exist_ok=False)
    a={"version":VERSION,"approval_id":ident,"pilot_id":pilot.ident,"stage":stage,"scope_key":preview["scope_key"],
        "max_http_attempts":preview["request_ceiling"],"retries":0,"model_fallback":False,"paid_usage_enabled":False,
        "execution_approved":True,"synthetic":True,"mocked":True,"approved_by":"SYNTHETIC mock authority",
        "approved_at":"SYNTHETIC software test only","model":"gemini-3.5-flash-lite","source_sharing_authorized":True,
        "independent_free_tier_verified":True,"billing_disabled_verified":True,"partial_text_authorized":partial}
    approval=folder/"approval.json";ledger=folder/"allowance.json"
    approval.write_text(json.dumps(a),encoding="utf-8")
    ledger.write_text(json.dumps({"identity":ident,"scope_key":preview["scope_key"],"stage":stage,
        "http_attempts":0,"max_http_attempts":preview["request_ceiling"]}),encoding="utf-8")
    return approval,ledger


def mark_synthetic_candidates(pilot):
    # Mock academic metadata is explicitly labeled in provider publication types.
    r=pilot.record();result=r["stages"]["discovery"]["output"]
    for paper in result["papers"]:paper["publication_status"].append("synthetic_fixture")
    pilot._save(r)


def run_demo(output_root, *, failures=False):
    folder=Path(output_root)/("demo-"+uuid4().hex[:12]);folder.mkdir(parents=True,exist_ok=False)
    with ExitStack() as stack:
        for target in ("socket.socket.connect","socket.getaddrinfo"):
            stack.enter_context(patch(target,side_effect=AssertionError("No network in the offline demo")))
        fake=FakeProviders(fail_semantic=True)
        store=ProcessingStore(folder/"data/discovery.sqlite3",folder/"data")
        pilot=Pilot.create(store,TOPIC,synthetic=True,opener=fake,mocked=True,extraction_engine="pypdf",reports_dir=folder/"reports",segment_chars=1000 if failures else 48000)
        pilot.queries(*synthetic_approval(pilot,"queries",folder))
        pilot.discover(*synthetic_approval(pilot,"discovery",folder));mark_synthetic_candidates(pilot)
        ids=[paper_id(paper_from_dict(p)) for p in pilot.candidates()]
        pilot.select(ids,"SYNTHETIC five independently discovered soil sensor studies; software demonstration only.")
        proof={"discovery_provider_failure_preserved":pilot.record()["stages"]["discovery"]["status"]=="partial" and len(ids)==5}
        if failures:
            pid=ids[0];url=pilot.candidates()[0]["pdf_urls"][0]
            pilot.permit_pdf(pid,url,confirm_identity=True,confirm_permitted=True)
            class MissingPDF:
                def __init__(self,*args):pass
                def request(self,*args,**kwargs):pass
                def getresponse(self):
                    response=Response(b"");response.status=404;response.getheader=lambda name:None;return response
                def close(self):pass
            pilot.downloader_options={"resolver":lambda *args,**kwargs:[(None,None,None,None,("8.8.8.8",443))],"connection":MissingPDF}
            unavailable=pilot.acquire(*synthetic_approval(pilot,"pdfs",folder))
            proof["unavailable_pdf_metadata_preserved"]=unavailable[0]["status"]=="pdf_unavailable" and len(pilot.candidates())==5
        for index,pid in enumerate(ids):
            content=synthetic_pdf("SYNTHETIC SOFTWARE TEST ONLY. "+(" ".join(SENTENCES)+" ")*(10 if failures and index==0 else 1))
            if failures and index==0:
                writer=PdfWriter();writer.append(PdfReader(BytesIO(content)));writer.add_blank_page(width=612,height=792)
                buffer=BytesIO();writer.write(buffer);content=buffer.getvalue()
            path=folder/(pid+".pdf");path.write_bytes(content)
            pilot.import_pdf(pid,path,confirm_identity=True,confirm_permitted=True)
        extractions=pilot.extract()
        if failures:
            proof["manual_import_recovered_all_pdfs"]=len(pilot.record()["identities"])==5
            proof["partial_extraction_identified"]=any(e["status"]=="partial" for e in extractions)
            fake.interrupt_segment=2;first=synthetic_approval(pilot,"analysis",folder,partial=True)
            try:pilot.analyze(*first,allow_partial=True)
            except KeyboardInterrupt:pass
            else:raise AssertionError("Expected synthetic analysis interruption")
            before=len(fake.calls);fake.interrupt_segment=None
            pilot.analyze(*first,allow_partial=True)
            proof["same_authorization_replay_blocked"]=len(fake.calls)==before
            from analysis.review import artifact_rows
            saved=[row for pid in pilot.record()["selected"] for row in artifact_rows(store,"analysis_segment",pid)]
            pilot=Pilot(ProcessingStore(store.path,store.data_dir),pilot.ident,reports_dir=folder/"reports",opener=fake,mocked=True,extraction_engine="pypdf")
            analyzed=pilot.analyze(*synthetic_approval(pilot,"analysis",folder,partial=True),allow_partial=True)
            proof["analysis_resumed_with_separate_mock_authorization"]=len(analyzed)==5 and all(a["status"]=="analyzed" for a in analyzed)
            proof["original_segment_checkpoint_preserved"]=all(row in artifact_rows(store,"analysis_segment",row["record"]["paper_id"]) for row in saved)
            fake.invalid_synthesis=True
        else:pilot.analyze(*synthetic_approval(pilot,"analysis",folder))
        status=pilot.synthesize(*synthetic_approval(pilot,"synthesis",folder))
        if failures:
            proof["invalid_synthesis_preserved"]=status["state"]=="validation_failed"
            try:
                with patch("research.independent_pilot.export_run",side_effect=OSError("SYNTHETIC report failure")):pilot.report()
            except OSError:pass
            else:raise AssertionError("Expected synthetic report failure")
            proof["failed_report_snapshot_preserved"]=pilot.record()["stages"]["reports"]["status"]=="failed"
        pilot.report()
        # Reopen all stores and validate saved session/results offline.
        reopened=Pilot(ProcessingStore(store.path,store.data_dir),pilot.ident,reports_dir=folder/"reports")
        questions=len(reopened._service().sessions.detail(reopened.record()["session_id"])["questions"])
        assert questions==(2 if failures else 3)
        if failures:proof["passing_partial_directions_retained"]=questions==2
        assert all(proof.values())
        summary={**reopened.summary(),"provider_calls_are_mocked":True,"real_external_requests":0,
            "restart_persistence":"passed","directory":str(folder),"reviewable_directions":questions,"recovery_checks":proof}
        (folder/"execution-summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
        return summary
