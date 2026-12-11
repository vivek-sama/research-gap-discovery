"""Small, explicitly reviewed linked pilot revisions over the existing cache store."""
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

from analysis.paper import validate_completion
from processing.records import ProcessingError, digest, now, paper_from_dict, paper_id
from research.fulltext import artifacts, same_publication, inspect_identity
from research.fulltext_acquisition import immutable, save_identity
from research.independent_pilot import Pilot, VERSION, MODEL, PROFILE
from research.synthesis_quarantine import signature

UPDATE_VERSION="linked-pilot-update-v1"
SNAPSHOT_VERSION="research-snapshot-v1"


def collection(pilot,additional=()):
    """Strict identity matches only; keep stable saved metadata and original IDs."""
    papers=[paper_from_dict(p) for p in pilot.candidates()];duplicates=[]
    if len(additional)>200:raise ProcessingError("Import at most 200 metadata records at once.")
    for raw in additional:
        paper=paper_from_dict(raw)
        match=next((p for p in papers if same_publication(p,paper)),None)
        if match:
            duplicates.append({"incoming":paper_id(paper),"canonical":paper_id(match)})
            # Additional URLs are proposals; they still need a new source approval.
            for field in ("pdf_urls","source_urls","provenance"):
                for value in getattr(paper,field):
                    if value not in getattr(match,field):getattr(match,field).append(value)
        else:papers.append(paper)
    return papers,duplicates


def propose(pilot,additional=(),*,selected=None,topic=None,segment_chars=None,source_selections=None):
    r=pilot.record();papers,duplicates=collection(pilot,additional)
    selected=sorted(selected if selected is not None else r["selected"])
    if (not 2<=len(selected)<=50 or len(set(selected))!=len(selected)
            or any(pid not in {paper_id(p) for p in papers} for pid in selected)):
        raise ProcessingError("Explicitly review 2–50 unique known paper IDs; the parent selection stays frozen.")
    topic=topic if topic is not None else r["topic"]
    size=segment_chars if segment_chars is not None else r["segment_chars"]
    if not isinstance(topic,str) or not 3<=len(topic.strip())<=300 or type(size) is not int or not 1000<=size<=96000:
        raise ProcessingError("Check the proposed topic and segmentation configuration.")
    plan={"version":UPDATE_VERSION,"parent_pilot_id":pilot.ident,"parent_record_sha256":signature(r),
        "papers":[p.to_dict() for p in papers],"selected":selected,"topic":topic.strip(),"segment_chars":size,
        "model":MODEL,"request_profile":PROFILE,"duplicates":duplicates,
        "added":sorted(set(selected)-set(r["selected"])),"removed":sorted(set(r["selected"])-set(selected)),
        "requires_selection_review":True,"creates_external_authorization":False,"researcher_approved":False}
    if source_selections is not None:
        from research.corrected_sources import proposed_bindings
        plan["source_selections"]=proposed_bindings(pilot,source_selections,selected,size)
        plan["corrected_source_choices"]=deepcopy(source_selections)
    else:
        from research.corrected_sources import bindings, current_bindings
        inherited=bindings(pilot)
    if source_selections is None and inherited:
        plan["source_selections"]={pid:entry for pid,entry in current_bindings(pilot).items() if pid in selected}
        if size!=r["segment_chars"]:
            raise ProcessingError("Explicit corrected-source choices are required when changing the shared segment size.")
    return {**plan,"update_key":signature(plan)}


def snapshot(pilot):
    """Freeze dependencies and export hashes while the original is still intact."""
    r=pilot.record();previous=pilot.available_only;pilot.available_only=True
    try:items=pilot._analysis_plan()
    finally:pilot.available_only=previous
    dependencies=[]
    for item in items:
        a=pilot.store.get("analysis",item["paper_id"],item["analysis_version"],item["input_key"])
        if a:
            p=next(p for p in pilot._papers() if paper_id(p)==item["paper_id"])
            validate_completion(a,item["paper_id"],pilot._extraction(p),MODEL,item["segments"]>1)
        dependencies.append({**item,"analysis_id":a.get("analysis_id") if a else None,"analysis_sha256":signature(a) if a else None})
    reports=pilot.summary()["reports"] or {};files={}
    for kind,value in reports.items():
        if not value:continue
        path=Path(value).resolve()
        if not path.is_file() or not path.is_relative_to(pilot.reports_dir.resolve()):
            raise ProcessingError("Snapshot reports must be existing files in the configured report directory.")
        files[kind]={"path":str(path),"sha256":digest(path.read_bytes())}
    result={"version":SNAPSHOT_VERSION,"pilot_id":pilot.ident,"record":r,"dependencies":dependencies,
        "reports":files,"researcher_approved":False,"literature_verification":"pending"}
    return {**result,"snapshot_key":signature(result)}


def apply_update(pilot,plan,*,reviewer,confirm_selection=False,**options):
    if (not confirm_selection or not isinstance(reviewer,str) or not reviewer.strip()
            or not isinstance(plan,dict) or plan.get("version")!=UPDATE_VERSION
            or plan.get("parent_pilot_id")!=pilot.ident or plan.get("parent_record_sha256")!=signature(pilot.record())
            or plan.get("update_key")!=signature({k:v for k,v in plan.items() if k!="update_key"})):
        raise ProcessingError("Review the exact unchanged update proposal and explicitly confirm the selection with a reviewer name.")
    # Reconstruct from original records; an edited model/contract or identity is
    # never smuggled through a user-authored JSON proposal.
    expected=propose(pilot,plan["papers"],selected=plan["selected"],topic=plan["topic"],segment_chars=plan["segment_chars"],
                     source_selections=plan.get("corrected_source_choices"))
    if (plan.get("model")!=MODEL or plan.get("request_profile")!=PROFILE
            or plan.get("added")!=expected["added"] or plan.get("removed")!=expected["removed"]
            or plan.get("papers")!=expected["papers"]
            or plan.get("source_selections")!=expected.get("source_selections")):
        raise ProcessingError("Update contents differ from the reviewed canonical collection.")
    existing=pilot.store.get("pilot_revision",plan["update_key"],UPDATE_VERSION,plan["update_key"])
    if existing:return Pilot(pilot.store,existing["child_pilot_id"],reports_dir=pilot.reports_dir,**options)
    if plan.get("source_selections"):
        from research.corrected_sources import publish
        source_pilot=Pilot(pilot.store,pilot.ident,reports_dir=pilot.reports_dir,analysis_contract="individual-paper-v6")
        frozen=snapshot(source_pilot)
        publish(source_pilot,plan["source_selections"])
    else:frozen=snapshot(pilot)
    immutable(pilot.store,"research_snapshot",pilot.ident,SNAPSHOT_VERSION,frozen["snapshot_key"],frozen)
    r=deepcopy(pilot.record());ident="pilot-"+uuid4().hex
    r.update(pilot_id=ident,topic=plan["topic"],segment_chars=plan["segment_chars"],selected=plan["selected"],
        analysis_target=len(plan["selected"]),selection_reason="Linked selection explicitly reviewed by "+reviewer.strip(),
        parent_pilot_id=pilot.ident,parent_snapshot_key=frozen["snapshot_key"],update_key=plan["update_key"],created_at=now(),
        pdf_permissions={},identities={k:v for k,v in r["identities"].items() if k in plan["selected"]})
    if plan.get("source_selections"):r["source_selections"]=deepcopy(plan["source_selections"])
    for name in ("session_id","continuation"):r.pop(name,None)
    discovery={**r["stages"]["discovery"].get("output",{}),"papers":plan["papers"]}
    r["stages"]={"plan":{"status":"completed","at":now()},"queries":r["stages"]["queries"],
        "discovery":{"status":"completed_imported_revision","output":discovery,"at":now()},
        "selection":{"status":"completed","at":now(),"output":plan["selected"]}}
    pilot.store.put("independent_pilot",ident,VERSION,ident,r)
    immutable(pilot.store,"pilot_revision",plan["update_key"],UPDATE_VERSION,plan["update_key"],
        {"child_pilot_id":ident,"parent_pilot_id":pilot.ident,"parent_snapshot_key":frozen["snapshot_key"],
         "plan":plan,"selection_reviewer":reviewer.strip(),"reviewed_at":now(),"academic_approval":False})
    return Pilot(pilot.store,ident,reports_dir=pilot.reports_dir,**options)


def import_revision(pilot,pid,path,*,confirm_revision=False):
    """Explicitly replace a source version in a child only; old artifacts stay keyed."""
    if not confirm_revision or not pilot.record().get("parent_snapshot_key"):
        raise ProcessingError("A revised PDF requires an explicitly reviewed linked child and --confirm-revision.")
    paper=next((p for p in pilot._papers() if paper_id(p)==pid),None)
    if not paper:raise ProcessingError("Revised PDF is outside this child's selection.")
    path=Path(path)
    if not path.is_file() or path.stat().st_size>30*1024*1024:raise ProcessingError("Choose a bounded local PDF.")
    content=path.read_bytes();report=inspect_identity(content,paper)
    if report["status"]!="verified":raise ProcessingError("Revised PDF identity requires researcher inspection; no acquisition was changed.")
    from processing.acquisition import Acquirer
    Acquirer(pilot.store)._save(paper,content,"manually_imported",import_name=path.name,revision_pilot_id=pilot.ident)
    save_identity(pilot.store,paper,report)
    r=pilot.record();r["identities"][pid]=report["content_hash"];pilot._save(r)
    return report


def history(pilot):
    rows=[r for r in artifacts(pilot.store,"research_snapshot") if r.get("pilot_id")==pilot.ident]
    current=snapshot(pilot)
    parent=pilot.record().get("parent_pilot_id")
    if parent:
        frozen=pilot.store.get("research_snapshot",parent,SNAPSHOT_VERSION,pilot.record()["parent_snapshot_key"])
        prior={r["paper_id"]:r for r in frozen["dependencies"]};new=current["dependencies"]
        reused=[r["paper_id"] for r in new if r.get("analysis_id") and prior.get(r["paper_id"],{}).get("analysis_id")==r["analysis_id"]
            and prior[r["paper_id"]].get("analysis_sha256")==r["analysis_sha256"]]
        generated=[r["paper_id"] for r in new if r.get("analysis_id") and r["paper_id"] not in reused]
        revised=[r["paper_id"] for r in new if r["paper_id"] in prior and r["content_hash"]!=prior[r["paper_id"]]["content_hash"]]
        def questions(s):
            f=s.get("reports",{}).get("json")
            if not f:return None
            path=Path(f["path"])
            if digest(path.read_bytes())!=f["sha256"]:raise ProcessingError("Historical report changed.")
            return [c["question"] for c in json.loads(path.read_text(encoding="utf-8"))["synthesis"]["candidates"]]
        current["changes"]={"added":sorted(set(current["record"]["selected"])-set(frozen["record"]["selected"])),
            "removed":sorted(set(frozen["record"]["selected"])-set(current["record"]["selected"])),"revised":revised,
            "analyses_reused":reused,"analyses_newly_generated":generated,
            "model_requests_avoided":sum(r["segments"]+r["consolidation_requests"] for r in new if r["paper_id"] in reused),
            "source_evidence_changed":bool(revised or generated or set(current["record"]["selected"])!=set(frozen["record"]["selected"])),
            "questions_changed":None if questions(current) is None or questions(frozen) is None else questions(current)!=questions(frozen)}
        rows.insert(0,frozen)
    return {"snapshots":rows,"current":current,"external_calls":0}


def export_snapshot(pilot,key):
    """Return original validated exports without reinterpreting newer source bytes."""
    row=pilot.store.get("research_snapshot",pilot.ident,SNAPSHOT_VERSION,key)
    if not row or row.get("snapshot_key")!=signature({k:v for k,v in row.items() if k not in {"schema_version","paper_id","snapshot_key"}}):
        raise ProcessingError("Historical snapshot is absent or changed.")
    files={}
    for kind,value in row["reports"].items():
        path=Path(value["path"])
        if not path.is_relative_to(pilot.reports_dir.resolve()) or digest(path.read_bytes())!=value["sha256"]:
            raise ProcessingError("Original snapshot report is missing or changed; nothing was overwritten.")
        files[kind]=str(path)
    return files
