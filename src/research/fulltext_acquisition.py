"""Bounded alternative-source execution; the source plan is a proposal, not a grant."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from discovery.models import DiscoveryError
from processing.acquisition import DownloadError, PublicPDFDownloader
from processing.records import ProcessingError, digest, now, paper_id
from research.fulltext import (IDENTITY_VERSION, PLAN_VERSION, SourceResolver, artifacts,
    attempted_urls, inspect_identity, read_plan, public_url_shape, url_identity)
from research.synthesis_quarantine import signature


def immutable(store, kind, ident, version, key, record):
    """INSERT only. A restart may read identical contents but never replace history."""
    payload={"schema_version":1,**record,"paper_id":ident}
    with closing(sqlite3.connect(store.path)) as db,db:
        old=db.execute("SELECT payload FROM artifacts WHERE kind=? AND paper_id=? AND version=? AND content_hash=?",
            (kind,ident,version,key)).fetchone()
        if old:
            if json.loads(old[0])!=payload:raise ProcessingError("Immutable recovery record differs; historical contents were preserved.")
        else:db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?)",(kind,ident,version,key,now(),json.dumps(payload)))
    return payload


def save_identity(store,paper,report):
    return immutable(store,"pdf_identity",paper_id(paper),IDENTITY_VERSION,report["content_hash"],
        {**report,"report_sha256":signature(report)})


def acquire(pilot,approval,ledger):
    from research.independent_pilot import PilotAcquirer
    plan=read_plan(pilot);gate=pilot._gate("pdfs",approval,ledger)
    scope=gate.authority.preview["scope_key"]
    immutable(pilot.store,"pdf_source_plan",pilot.ident,PLAN_VERSION,scope,{"plan":plan,"scope_key":scope})
    pilot._stage("pdfs","running",scope=scope)
    results=[];denied_hosts=set()
    for outcome in artifacts(pilot.store,"pdf_source_outcome"):
        if outcome.get("http_status") in {401,403,429,451} or outcome.get("status")=="access_restricted":
            denied_hosts.update(outcome.get("hosts",[]))
    for paper in pilot._papers():
        pid=paper_id(paper)
        local=SourceResolver(pilot.store,confirmed=pilot.record()["identities"]).resolve(paper)["local"]
        if local and local["identity_verified"]:
            results.append({"paper_id":pid,"status":"verified","cache_hit":True,"http_attempts":0});continue
        # Intact local bytes are inspected instead of downloading another copy.
        if local and local["intact"]:
            report=inspect_identity(pilot.store.local_path(local["path"]).read_bytes(),paper)
            save_identity(pilot.store,paper,report)
            if report["status"]=="verified":
                r=pilot.record();r["identities"][pid]=report["content_hash"];pilot._save(r)
            results.append({"paper_id":pid,"status":report["status"],"cache_hit":True,"http_attempts":0});continue
        sources=[s for s in plan["sources"] if s["paper_id"]==pid]
        attempts=[]
        for source in sources:
            root=source["url"];hops=[];before=len(gate.receipts)
            if url_identity(root) in attempted_urls(pilot.store):
                attempts.append({"url":root,"status":"previous_attempt_not_replayed"});continue
            if urlsplit(root).hostname in denied_hosts:
                attempts.append({"url":root,"status":"host_access_review_required"});continue
            def reserve(url):
                public_url_shape(url)
                gate.authority.check()
                if gate.authority.ledger.snapshot()["http_attempts"]>=gate.authority.approval["max_http_attempts"]:
                    raise ProcessingError("Approved source allowance is exhausted; no URL was transmitted.")
                if url_identity(url) in attempted_urls(pilot.store):
                    raise DownloadError("previous_attempt_not_replayed","A previous URL intent exists; even uncertain requests are never replayed.")
                if urlsplit(url).hostname in denied_hosts:
                    raise DownloadError("access_restricted","Previously restricted host requires access review.")
                # An atomic URL intent prevents reuse under a different approval
                # or a redirect. A crash before ledger reservation is conservative.
                key=signature(url_identity(url))
                if pilot.store.get("pdf_url_intent",key):raise ProcessingError("URL already reserved.")
                # Unlike idempotent history reads, URL insertion must be exclusive.
                row={"url":url,"root":root,"pilot_id":pilot.ident,"source_paper_id":pid,
                    "scope_key":scope,"at":now(),"state":"intent_no_replay"}
                with closing(sqlite3.connect(pilot.store.path)) as db,db:
                    try:db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?)",("pdf_url_intent",key,PLAN_VERSION,key,now(),json.dumps(row)))
                    except sqlite3.IntegrityError:raise ProcessingError("URL already reserved; no replay.") from None
                gate.reserve({"source_plan_version":PLAN_VERSION,"paper_id":pid,"permitted_root":root,
                    "url":url,"hop":len(hops),"redirect_chain":hops[:]})
                hops.append(url)
            downloader=PublicPDFDownloader(max_redirects=plan["max_redirects"],max_requests=1+plan["max_redirects"],
                before_request=reserve,**pilot.downloader_options)
            item={"url":root,"hosts":[],"status":"interrupted_or_uncertain","http_status":None}
            try:
                content,final=downloader.download(root)
                report=inspect_identity(content,paper,expected_version=source.get("publication_version"))
                item.update(status=report["status"],http_status=200,content_hash=report["content_hash"],identity=report)
                if report["status"]=="verified":
                    PilotAcquirer(pilot.store)._save(paper,content,"downloaded",source_url=final,
                        source_plan_scope=scope,identity_status="deterministically_verified")
                    save_identity(pilot.store,paper,report)
                    r=pilot.record();r["identities"][pid]=report["content_hash"];pilot._save(r)
                else:
                    # Not an acquisition or evidence record. Retain original bytes
                    # privately for explicit source inspection, never auto-promote.
                    path=pilot.store.local_path("pdf-identity-review/"+digest(content)+".pdf")
                    path.parent.mkdir(parents=True,exist_ok=True)
                    if path.exists() and digest(path.read_bytes())!=digest(content):raise ProcessingError("Private source bytes changed.")
                    if not path.exists():path.write_bytes(content)
                    item["private_review_path"]=str(path.relative_to(pilot.store.data_dir))
            except DownloadError as exc:
                item.update(status=exc.status,http_status=exc.http_status)
            except (ProcessingError,DiscoveryError):
                item["status"]="authorization_or_integrity_blocked"
            finally:
                item.update(hosts=sorted({urlsplit(u).hostname for u in hops}),http_attempts=len(gate.receipts)-before)
                if item["http_status"] in {401,403,429,451} or item["status"]=="access_restricted":
                    denied_hosts.update(item["hosts"])
                # Unique outcome per immutable root intent; no replacement.
                if item["http_attempts"]:
                    gate.finish(item["status"],http_status=item["http_status"])
                    immutable(pilot.store,"pdf_source_outcome",signature([scope,root]),PLAN_VERSION,scope,item)
                attempts.append(item)
            if item["status"]=="verified":break
        results.append({"paper_id":pid,"status":"verified" if any(a["status"]=="verified" for a in attempts) else "source_access_review_required",
            "attempts":attempts,"http_attempts":sum(a.get("http_attempts",0) for a in attempts)})
    complete=all(SourceResolver(pilot.store,confirmed=pilot.record()["identities"]).resolve(p)["local"]
        and SourceResolver(pilot.store,confirmed=pilot.record()["identities"]).resolve(p)["local"]["identity_verified"] for p in pilot._papers())
    pilot._stage("pdfs","completed" if complete else "partial",scope=scope,output=results)
    return results


def recovery(pilot):
    """Read-only inspection; missing evidence never creates analysis placeholders."""
    previous=pilot.available_only;pilot.available_only=True
    try:preview=pilot.preview("analysis")
    finally:pilot.available_only=previous
    rows=[];resolver=SourceResolver(pilot.store,confirmed=pilot.record()["identities"])
    for paper in pilot._papers():
        pid=paper_id(paper);resolved=resolver.resolve(paper)
        progress=next((p for p in preview["checkpoint_progress"] if p["paper_id"]==pid),None)
        rows.append({"paper_id":pid,"local":resolved["local"],"analysis":progress,
            "unattempted_pdf_sources":[s for s in resolved["sources"] if s["link_type"]=="pdf" and not s["previously_attempted"]],
            "next_action":"analysis_complete" if progress and progress["analysis_completed"] else "separate_analysis_approval" if progress
                else "extract_verified_local_pdf" if resolved["local"] and resolved["local"]["identity_verified"] else "source_access_or_identity_review"})
    return {"pilot_id":pilot.ident,"papers":rows,"available_analysis_preview":preview,
        "synthesis_requires_all_selected":True,"synthesis_blocked_by_missing_sources":preview["inputs"]["missing"],
        "receipts":pilot.summary(),"external_calls":0,"authorization_created":False}


def process_local(pilot):
    """Resume verified local extraction only; no network and no model transport."""
    from extraction.reader import Extractor
    output=[]
    for paper in pilot._papers():
        a=pilot.store.get("acquisition",paper_id(paper))
        local=SourceResolver(pilot.store,confirmed=pilot.record()["identities"]).resolve(paper)["local"]
        if local and local["identity_verified"]:
            output.append(Extractor(pilot.store,engine=pilot.extraction_engine).extract(paper,a))
    return output


def resume(pilot,approvals,*,allow_partial=False):
    """Continue ready work using only existing separately reviewed stage files.

    A missing grant pauses that stage. Partial paper batches never authorize a
    reduced synthesis, and no grant or allowance is constructed here.
    """
    def approved(stage):return stage in approvals and all(Path(p).is_file() for p in approvals[stage])
    if pilot.source_plan is not None and approved("pdfs"):pilot.acquire(*approvals["pdfs"])
    process_local(pilot)
    previous=pilot.available_only
    try:
        pilot.available_only=True
        preview=pilot.preview("analysis")
        if preview["inputs"]["papers"] and any(not p["analysis_completed"] for p in preview["checkpoint_progress"]) and approved("analysis"):
            pilot.analyze(*approvals["analysis"],allow_partial=allow_partial)
        progress=pilot.preview("analysis")
        complete=not progress["inputs"]["missing"] and all(p["analysis_completed"] for p in progress["checkpoint_progress"])
        pilot.available_only=False
        if complete:
            if pilot._recover_saved_synthesis():pilot.report()
            elif approved("synthesis"):
                pilot.synthesize(*approvals["synthesis"])
                if pilot.record()["stages"]["synthesis"]["status"] in {"completed","partial_review"}:pilot.report()
    finally:pilot.available_only=previous
    return recovery(pilot)
