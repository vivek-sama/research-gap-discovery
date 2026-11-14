"""Resumable, backend-only independent-paper workflow using existing engines."""
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from analysis import citation_synthesis as v5
from analysis.consolidation import (CONSOLIDATION_VERSION, CONSOLIDATION_OUTPUT_TOKENS,
    INSTRUCTION as CONSOLIDATION_INSTRUCTION, SELECTION_SCHEMA, make_catalog)
from analysis.paper import PaperAnalyzer, analysis_keys, analysis_segments, analysis_payload, validate_checkpoint, validate_completion
from analysis.schema import LEGACY_CONTRACT, LONG_QUOTE_CONTRACTS, SPAN_CONTRACT, STRICT_CONTRACTS, CONTRACTS
from api.service import ResearchService
from discovery.clients import OpenAlex, SemanticScholar
from discovery.models import DiscoveryError, deduplicate
from discovery.pipeline import Options, discover, expansion_eligible
from discovery.queries import GeminiQueries, ManualQueries
from discovery.ranking import LEGACY_FROZEN_PILOT, rank
from discovery.transport import request_cache_key
from extraction.reader import Extractor, inspect_pdf
from processing.acquisition import Acquirer, PublicPDFDownloader, DownloadError
from processing.records import ProcessingError, digest, now, paper_id, paper_from_dict
from research.evidence_stages import EvidenceStages, normalize_options
from research.pilot_control import (VERSION as CONTROL_VERSION, MODEL, MODEL_STAGES, Authority, BoundedTransport,
    Gate, OperationSource)
from research.exploratory import ValidatedCache, URL
from research.session_execution import ExecutionRuntime, SessionExecution, prepare_sources
from research.synthesis_quarantine import signature
from research.workflow import build_run, export_run

VERSION = "independent-pilot-v1"
PROFILE = "flash-lite-minimal-v1"
# The one run whose saved results depend on the historical lexical rules. Named by
# identity, so another run on the same topic cannot inherit them.
FROZEN_LEGACY_PILOTS = frozenset({"pilot-d5a6472d7ce14dd28f66a8659dda08af"})
STAGES = ("plan", "queries", "discovery", "selection", "pdfs", "extraction", "analysis", "synthesis", "reports")


class PilotAcquirer(Acquirer):
    def _save(self, paper, content, status, **source):
        checksum=digest(content);path=self.store.local_path("pdfs/"+checksum+".pdf")
        old=self.store.get("acquisition",paper_id(paper))
        if (old and old.get("content_hash")!=checksum) or (path.exists() and digest(path.read_bytes())!=checksum):
            raise DownloadError("invalid_pdf","Existing source bytes or version differ; this pilot will not overwrite them.")
        return super()._save(paper,content,status,**source)


class Capture(BaseException):
    def __init__(self, url, params, body):
        self.wire = {"url":url,"params":params or {},"body":body}


class PreviewTransport:
    def request(self, url, *, params=None, headers=None, body=None, **kw):
        raise Capture(url,params,body)


def query_request(topic, keywords):
    try:
        GeminiQueries(PreviewTransport(),"preview-not-a-key",MODEL,free_tier_confirmed=True).generate(topic,keywords)
    except Capture as captured:
        return captured.wire


class Pilot(EvidenceStages):
    """Checkpoints are artifacts/events in the existing processing SQLite database."""
    def __init__(self, store, ident, *, reports_dir=None, opener=None, mocked=False,
                 downloader_options=None, extraction_engine="auto", source_plan=None, available_only=False,
                 analysis_contract=LEGACY_CONTRACT, analysis_paper_id=None):
        if not re.fullmatch(r"pilot-[a-f0-9]{32}",ident or ""):
            raise ProcessingError("Use a saved pilot ID.")
        self.store, self.ident = store, ident
        self.reports_dir = Path(reports_dir or store.data_dir/"pilot-reports")
        self.opener, self.mocked = opener, mocked
        self.downloader_options, self.extraction_engine = downloader_options or {}, extraction_engine
        self.source_plan, self.available_only = source_plan, available_only
        if analysis_contract not in CONTRACTS:raise ProcessingError("Unsupported paper-analysis contract.")
        self.analysis_contract=analysis_contract
        self.analysis_paper_id=analysis_paper_id
        if analysis_paper_id is not None and (analysis_contract not in LONG_QUOTE_CONTRACTS
                or analysis_paper_id not in self.record()['selected']):
            raise ProcessingError("Single-paper analysis requires the new quotation contract and an already selected paper.")
        if mocked and not self.record()["synthetic"]:
            raise ProcessingError("Mock execution is restricted to synthetic pilot records.")

    @classmethod
    def create(cls, store, topic, *, queries=(), keywords=(), start_year=2020, end_year=None,
               candidate_limit=20, analysis_target=5, expansion_seeds=0, segment_chars=48000,
               min_relevance=0.6, synthetic=False, evidence_options=None, **kwargs):
        end_year = end_year or datetime.now(timezone.utc).year
        Options(start_year,end_year,candidate_limit,expansion_seeds,min_relevance)
        if (not isinstance(topic,str) or not 3 <= len(topic.strip()) <= 300
                or type(analysis_target) is not int or not 2 <= analysis_target <= 5
                or type(segment_chars) is not int or not 1000 <= segment_chars <= 96000
                or not isinstance(keywords,(list,tuple)) or len(keywords)>20
                or any(not isinstance(k,str) or not 1 <= len(k.strip()) <= 200 for k in keywords)):
            raise ProcessingError("Check topic, keywords, analysis target (2–5) and segment size.")
        queries = ManualQueries(queries).generate() if queries else []
        ident = "pilot-"+uuid4().hex
        record = {"pilot_id":ident,"version":VERSION,"topic":topic.strip(),"keywords":list(keywords),
            "year_from":start_year,"year_to":end_year,"candidate_limit":candidate_limit,
            "analysis_target":analysis_target,"expansion_seeds":expansion_seeds,"min_relevance":min_relevance,
            "segment_chars":segment_chars,"model":MODEL,"request_profile":PROFILE,"synthetic":bool(synthetic),
            "queries":queries,"selected":[],"selection_reason":None,"pdf_permissions":{},"identities":{},
            "created_at":now(),"stages":{"plan":{"status":"completed","at":now()},
                "queries":{"status":"completed_manual" if queries else "requires_approval","output":queries}}}
        if evidence_options:record["evidence_options"]=normalize_options(evidence_options)
        store.put("independent_pilot",ident,VERSION,ident,record)
        return cls(store,ident,**kwargs)

    def record(self):
        value = self.store.get("independent_pilot",self.ident,VERSION,self.ident)
        if not value or value.get("version") != VERSION:
            raise ProcessingError("Pilot not found in this processing database.")
        return value

    def _save(self, record):
        self.store.event("independent_pilot",self.ident,record)
        return self.store.put("independent_pilot",self.ident,VERSION,self.ident,record)

    def _legacy_policy(self):
        return LEGACY_FROZEN_PILOT if self.ident in FROZEN_LEGACY_PILOTS else None

    def _stage(self, name, status, *, scope=None, output=None, error=None):
        r=self.record();r["stages"][name]={"status":status,"scope_key":scope,"output":output,"error":error,"at":now()}
        self._save(r)

    @contextmanager
    def locked(self):
        folder=self.store.data_dir/"pilots"/self.ident;folder.mkdir(parents=True,exist_ok=True)
        path=folder/"execution.lock"
        try:
            with path.open("x",encoding="utf-8") as f:f.write(json.dumps({"pid":os.getpid(),"at":now()}))
        except FileExistsError:
            raise ProcessingError("Pilot is locked. Inspect the recorded process before manually removing a stale execution.lock; receipts and allowances must never be removed.") from None
        try:yield
        finally:path.unlink()

    def candidates(self):
        if self.evidence_options().get("relevance"):
            output=self._relevance_output()
            return [*output["papers"],*output["needs_relevance_review"]] if output else []
        return self._retrieved()

    def _papers(self):
        values={paper_id(paper_from_dict(p)):paper_from_dict(p) for p in self.candidates()}
        r=self.record()
        if not r["selected"] or any(pid not in values for pid in r["selected"]):
            raise ProcessingError("Review discovery candidates and explicitly select papers first.")
        return [values[pid] for pid in r["selected"]]

    def _extraction(self, paper):
        pid=paper_id(paper);r=self.record();a=self.store.get("acquisition",pid)
        from research.fulltext import verified_identity
        if not a or (r["identities"].get(pid) != a.get("content_hash") and not verified_identity(self.store,paper,a.get("content_hash"))):
            raise ProcessingError("Each selected PDF requires confirmation of source identity and permission.")
        path=self.store.local_path(a["pdf_path"])
        if digest(path.read_bytes()) != a["content_hash"]:
            raise ProcessingError("The original acquired PDF changed; it will not be overwritten.")
        from research.corrected_sources import selected_extraction
        selected=selected_extraction(self,paper)
        if selected is not None:
            if selected["content_hash"]!=a["content_hash"]:
                raise ProcessingError("The selected corrected source belongs to another PDF version.")
            return selected
        from analysis.status import latest_analysis
        la=latest_analysis(self.store,pid)
        v=la.get("extraction_version") if (la and la.get("extraction_version")) else None
        if v and self.store.get("corrected_source",pid,v,a["content_hash"]):
            raise ProcessingError("A corrected source requires an explicit linked-pilot source selection.")
        e=self.store.get("extraction",pid,version=v,content_hash=a["content_hash"])
        if not e or e["content_hash"] != a["content_hash"] or [p["page_number"] for p in e["pages"]] != list(range(1,inspect_pdf(path.read_bytes())[0]+1)):
            raise ProcessingError("Extract this exact PDF and preserve all physical pages before analysis.")
        return e

    def _segment_chars(self, paper):
        from research.corrected_sources import bindings
        return bindings(self).get(paper_id(paper),{}).get("segment_chars",self.record()["segment_chars"])

    def _analysis_plan(self):
        r=self.record();result=[]
        if r.get("source_selections") and self.analysis_contract!=SPAN_CONTRACT:
            raise ProcessingError("Corrected-source pilots require the explicit individual-paper-v6 contract.")
        if r.get("model")!=MODEL or r.get("request_profile")!=PROFILE:
            raise ProcessingError("This pilot's model configuration is unsupported; incompatible caches cannot be reused.")
        for paper in self._papers():
            if self.analysis_paper_id is not None and paper_id(paper)!=self.analysis_paper_id:continue
            try:e=self._extraction(paper)
            except (ProcessingError,OSError):
                if self.available_only:continue
                raise
            size=self._segment_chars(paper)
            chunks=analysis_segments(paper,e,size,self.analysis_contract)
            version,final,key=analysis_keys(paper,e,chunks,size,MODEL,PROFILE,contract_version=self.analysis_contract)
            analyzer=PaperAnalyzer(self.store,None,"preview",MODEL,segment_chars=size,request_profile=PROFILE,contract_version=self.analysis_contract)
            bodies=[analyzer.body(analysis_payload(paper,e,chunk,i,len(chunks),self.analysis_contract)) for i,chunk in enumerate(chunks)]
            sizes=[len(json.dumps(b).encode()) for b in bodies]
            if any(size>180_000 for size in sizes):raise ProcessingError("Analysis request exceeds its byte bound; select smaller explicit segments before authorizing, without truncating text.")
            result.append({"paper_id":paper_id(paper),"content_hash":e["content_hash"],"extraction_version":e["extraction_version"],
                "extraction_sha256":signature(e["pages"]),"physical_pages":len(e["pages"]),"extraction_status":e["status"],
                "segments":len(chunks),"consolidation_requests":int(len(chunks)>1),"segment_version":version,
                "analysis_version":final,"input_key":key,"segment_request_sha256":[signature(b) for b in bodies]})
            result[-1]["segment_request_bytes"]=sizes
            if r.get("source_selections"):
                result[-1]["segment_chars"]=size
        if self.analysis_paper_id is not None and not result:
            raise ProcessingError("The selected analysis paper has no verified complete extraction.")
        return result

    def _completed_analysis(self,item,paper):
        from research.corrected_sources import bindings, pinned_analysis
        if bindings(self).get(item["paper_id"],{}).get("analysis_reference"):
            return pinned_analysis(self,item,paper)
        value=self.store.get('analysis',item['paper_id'],item['analysis_version'],item['input_key'])
        if value:
            return validate_completion(value,item['paper_id'],self._extraction(paper),MODEL,
                item['segments']>1 or self.analysis_contract in STRICT_CONTRACTS,expected_contract=self.analysis_contract)
        if self.analysis_contract==SPAN_CONTRACT:
            from analysis.recovered import compatible_analysis
            return compatible_analysis(self.store,item['paper_id'],item,model=MODEL,profile=PROFILE)
        return None

    def _service(self):
        r=self.record()
        service=ResearchService(self.store.data_dir,self.reports_dir,synthetic=r["synthetic"],
            label="Independent pilot",segment_chars=r["segment_chars"],paper_ids=r["selected"])
        from research.corrected_sources import bindings
        if bindings(self):service.pilot_source_id=self.ident
        return service

    def _session_fields(self):
        r=self.record()
        return {"title":r["topic"][:160],"prompt":r["topic"],"notes":"",
            "specifications":{"topic":r["topic"],"keywords":", ".join(r["keywords"]),"year_from":r["year_from"],
                "year_to":r["year_to"],"question_count":3,"paper_ids":r["selected"],"paper_mode":"saved"}}

    def preview(self, stage):
        r=self.record()
        if stage=="queries":
            inputs={"topic":r["topic"],"keywords":r["keywords"],"model":MODEL,"wire":query_request(r["topic"],r["keywords"])}
            ceiling=1 if not r["queries"] else 0
        elif stage=="discovery":
            if not r["queries"]:raise ProcessingError("Supply manual queries or authorize query planning first.")
            inputs={k:r[k] for k in ("topic","keywords","queries","year_from","year_to","candidate_limit","expansion_seeds","min_relevance")}
            inputs.update(providers=["openalex","semantic_scholar"],ssrn_indexed=True,expansion_rounds=int(r["expansion_seeds"]>0),
                failure_policy="preserve_and_continue_independent_operations",provider_limit=r["candidate_limit"])
            ceiling=3*len(r["queries"])+1+4*r["expansion_seeds"]
        elif stage=="pdfs":
            self._papers()
            if self.source_plan is not None:
                from research.fulltext import read_plan
                inputs={"source_plan":read_plan(self)}
                ceiling=(1+inputs["source_plan"]["max_redirects"])*len(inputs["source_plan"]["sources"])
            else:
                inputs={"permissions":deepcopy(r["pdf_permissions"]),"selected":r["selected"],"max_redirects":3,
                    "policy":"one_permitted_url_per_paper_no_fallback; public_https_only; SSRN_manual_only"}
                ceiling=4*len(inputs["permissions"])
        elif stage=="analysis":
            inputs={"papers":self._analysis_plan(),"model":MODEL,"request_profile":PROFILE,
                "segment_chars":r["segment_chars"],"partial_text_requires_explicit_permission":True}
            if self.analysis_contract in STRICT_CONTRACTS:
                inputs.update(analysis_contract=self.analysis_contract,failure_policy="stop_before_next_paper_after_validation_or_provider_failure")
            if self.analysis_paper_id is not None:
                inputs.update(batch_version="single-paper-analysis-v1",selected=r['selected'],
                    analysis_paper_id=self.analysis_paper_id,
                    excluded_from_this_stage=[pid for pid in r['selected'] if pid!=self.analysis_paper_id])
            elif self.available_only:
                inputs.update(batch_version="available-paper-analysis-v1",selected=r["selected"],
                    missing=[pid for pid in r["selected"] if pid not in {p["paper_id"] for p in inputs["papers"]}])
            ceiling=sum(p["segments"]+p["consolidation_requests"] for p in inputs["papers"])
        elif stage=="synthesis":
            if self.available_only or self.analysis_paper_id is not None:
                raise ProcessingError("Synthesis always requires the entire frozen selection; reopen without --available-only.")
            analysis_plan=self._analysis_plan()
            plan=prepare_sources(self._service(),{**self._session_fields(),"synthesis_contract":v5.VERSION})
            if plan["blockers"] or plan.get("kind")!="v5" or not plan.get("analyses"):
                raise ProcessingError("New compatible individual-paper analyses are required; external benchmark drafts are not substituted.")
            # Never silently use an older/default analysis configuration.
            for item in analysis_plan:
                a=self._completed_analysis(item,next(p for p in self._papers() if paper_id(p)==item['paper_id']))
                if not a or a.get("analysis_id") not in {x.get("analysis_id") for x in plan["analyses"]}:
                    raise ProcessingError("Selected synthesis analyses do not match this pilot's exact profile and source scope.")
            inputs={"request_key":plan["request_key"],"source_key":plan["source_key"],"request_bytes":plan["request_bytes"],
                "contract":v5.VERSION,"model":MODEL,"question_count":3,"selected":r["selected"]}
            ceiling=1
        elif stage in self.EVIDENCE_STAGES:
            inputs,ceiling=self._evidence_preview(stage)
        else:raise ProcessingError("Preview one of queries, discovery, pdfs, analysis or synthesis.")
        preview={"version":CONTROL_VERSION,"pilot_id":self.ident,"stage":stage,"synthetic":r["synthetic"],"inputs":inputs,
            "scope_key":signature([VERSION,self.ident,stage,inputs]),"request_ceiling":ceiling,
            "retries":0,"model_fallback":False,"paid_usage_enabled":False,"approval_created":False}
        if stage=="analysis":
            progress=[]
            papers={paper_id(p):p for p in self._papers()}
            for item in inputs["papers"]:
                paper=papers[item["paper_id"]]
                size=self._segment_chars(paper)
                e=self._extraction(paper);chunks=analysis_segments(paper,e,size,self.analysis_contract);saved=[]
                for i,chunk in enumerate(chunks):
                    checkpoint=self.store.get("analysis_segment",item["paper_id"],item["segment_version"],_chunk_key(item["input_key"],i,chunk))
                    if checkpoint:
                        validate_checkpoint(checkpoint,item["paper_id"],e,chunks,i,size,contract_version=self.analysis_contract);saved.append(i+1)
                completed=self._completed_analysis(item,paper)
                progress.append({"paper_id":item["paper_id"],"completed_segments":saved,
                    "missing_segments":[i+1 for i in range(len(chunks)) if i+1 not in saved],"analysis_completed":bool(completed),
                    "remaining_requests_upper_bound":0 if completed else len(chunks)-len(saved)+item["consolidation_requests"]})
            preview["checkpoint_progress"]=progress  # Informational; does not change the approved source scope.
            if r.get("source_selections"):
                preview["request_ceiling"]=sum(p["remaining_requests_upper_bound"] for p in progress)
        return preview

    def _gate(self, stage, approval, ledger):
        authority=Authority(self.preview(stage),approval,ledger,mocked=self.mocked)
        if not self.mocked and stage in MODEL_STAGES:
            if not os.getenv("GEMINI_API_KEY") or os.getenv("FREE_TIER_CONFIRMED","false").lower()!="true":
                raise ProcessingError("Private provider configuration is not ready. No request was made.")
        return Gate(self.store,authority,lambda:self.preview(stage))

    def queries(self, approval, ledger):
        if self.record()["queries"]:return self.record()["queries"]
        gate=self._gate("queries",approval,ledger);wire=gate.authority.preview["inputs"]["wire"]
        def policy(url,params,body):
            if {"url":url,"params":params or {},"body":body}!=wire:raise ProcessingError("Query scope mismatch.")
        key="synthetic-provider-key" if self.mocked else os.environ["GEMINI_API_KEY"]
        def validate(payload):
            class Replay:
                def request(self,*a,**kw):return payload
            GeminiQueries(Replay(),key,MODEL,free_tier_confirmed=True).generate(self.record()["topic"],self.record()["keywords"])
        transport=BoundedTransport(self.store,gate,policy,opener=self.opener,validator=validate)
        self._stage("queries","running",scope=gate.authority.preview["scope_key"])
        try:
            r=self.record();queries=GeminiQueries(transport,key,MODEL,free_tier_confirmed=True).generate(r["topic"],r["keywords"])
            r=self.record();r["queries"]=queries;self._save(r)
            self._stage("queries","completed",scope=gate.authority.preview["scope_key"],output=queries)
            return queries
        except (ProcessingError,DiscoveryError) as exc:
            self._stage("queries","failed",scope=gate.authority.preview["scope_key"],error={"category":getattr(exc,"code","local_validation"),"http_status":getattr(exc,"http_status",None),"message":"Query planning failed; inspect private receipts. No automatic retry."})
            raise

    def discover(self, approval, ledger):
        old=self.record()["stages"].get("discovery",{})
        if old.get("status") in {"completed","partial"}:return old["output"]
        gate=self._gate("discovery",approval,ledger);r=self.record();scope=gate.authority.preview["scope_key"]
        sources=[]
        for cls,keyname in ((OpenAlex,"OPENALEX_API_KEY"),(SemanticScholar,"SEMANTIC_SCHOLAR_API_KEY")):
            # Reconstruct the exact request using the same documented adapter in
            # an offline capture. Dynamic SSRN IDs come only from its lookup;
            # one-hop seeds come only from this plan's ranked initial responses.
            transport=BoundedTransport(self.store,gate,lambda *a:None,opener=self.opener,
                validator=lambda p,c=cls: _metadata_shape(p,c))
            transport.operation=None
            source=cls(transport,os.getenv(keyname,"") if not self.mocked else "",start_year=r["year_from"],end_year=r["year_to"],limit=r["candidate_limit"])
            def policy(url,params,body,s=source,t=transport):
                if not t.operation:raise ProcessingError("Discovery request is outside a planned source operation.")
                name,args=t.operation
                if name in {"search","search_ssrn"} and args[0] not in r["queries"]:raise ProcessingError("Unapproved discovery query.")
                if name=="related" and (not r["expansion_seeds"] or args[1] not in {"references","citations"} or paper_id(args[0]) not in self._seed_ids(scope)):
                    raise ProcessingError("Expansion is outside the original one-hop seed snapshot.")
                capture=type(s)(PreviewTransport(),start_year=s.start_year,end_year=s.end_year,limit=s.limit)
                if hasattr(s,"ssrn_source_ids"):capture.ssrn_source_ids=s.ssrn_source_ids
                try:getattr(capture,name)(*args)
                except Capture as expected:
                    if expected.wire!={"url":url,"params":params or {},"body":body}:raise ProcessingError("Discovery wire scope mismatch.")
                else:raise ProcessingError("No external request belongs to this source operation.")
            transport.policy=policy;sources.append(OperationSource(source,r,self.store,scope))
        self._stage("discovery","running",scope=scope)
        try:
            result=discover(r["topic"],r["keywords"],ManualQueries(r["queries"]),sources,self.store,
                Options(r["year_from"],r["year_to"],r["candidate_limit"],r["expansion_seeds"],r["min_relevance"],
                    retrieval_only=bool(self.evidence_options().get("relevance")),legacy_policy=self._legacy_policy()))
        except (ProcessingError,DiscoveryError,OSError,KeyboardInterrupt) as exc:
            self._stage("discovery","interrupted" if isinstance(exc,KeyboardInterrupt) else "failed",scope=scope,
                error={"category":getattr(exc,"code","local_or_interrupted"),"message":"Successful operation checkpoints and request receipts remain preserved. No automatic retry."})
            raise
        if r["stages"]["queries"]["status"]=="completed":
            result["query_generation"]={"provider":"gemini","model":MODEL,"prompt_version":GeminiQueries.prompt_version,"synthetic":r["synthetic"]}
            self.store.update_run(result)
        self._stage("discovery","completed" if result["status"]=="complete_within_bounds" else "partial" if result["papers"] else "failed",scope=scope,output=result)
        return result

    def _seed_ids(self, scope):
        with closing(sqlite3.connect(self.store.path)) as db:
            rows=db.execute("SELECT payload FROM artifacts WHERE kind='pilot_discovery_operation' AND version=? AND content_hash=?",(CONTROL_VERSION,scope)).fetchall()
        papers=[]
        for row in rows:
            value=json.loads(row[0])
            if value.get("output_sha256")!=signature([value["papers"],value["log"]]):raise ProcessingError("Discovery seed operation changed; expansion stopped.")
            if any(e.get("kind") in {"search","ssrn_search"} for e in value["log"]):papers.extend(paper_from_dict(p) for p in value["papers"])
        r=self.record();eligible=[p for p in papers if type(p.year) is int and r["year_from"]<=p.year<=r["year_to"]]
        ranked=rank(deduplicate(eligible),r["topic"],r["keywords"],legacy_policy=self._legacy_policy())
        return {paper_id(p) for p in [p for p in ranked if expansion_eligible(p,r["min_relevance"])][:r["expansion_seeds"]]}

    def select(self, ids, reason):
        if self.evidence_options().get("relevance") and not self._relevance_output():
            raise ProcessingError("This pilot requires its relevance stage before researcher selection.")
        r=self.record();available={paper_id(paper_from_dict(p)) for p in self.candidates()}
        if (not isinstance(reason,str) or not reason.strip() or not 2<=len(ids)<=r["analysis_target"]
                or len(set(ids))!=len(ids) or not set(ids)<=available):
            raise ProcessingError("Select 2–5 discovered papers within the configured target, with an explicit selection reason.")
        if r["selected"] and r["selected"]!=sorted(ids):raise ProcessingError("Selection is frozen for this pilot. Prepare a new pilot to change scope; prior work stays intact.")
        r.update(selected=sorted(ids),selection_reason=reason);self._save(r)
        self._stage("selection","completed",output={"paper_ids":r["selected"],"reason":reason})

    def permit_pdf(self, pid, url, *, confirm_identity=False, confirm_permitted=False):
        paper=next((p for p in self._papers() if paper_id(p)==pid),None)
        if not paper or url not in paper.pdf_urls or not confirm_identity or not confirm_permitted:
            raise ProcessingError("Confirm source identity and public download permission for an exact provider-reported PDF URL.")
        from urllib.parse import urlsplit
        host=urlsplit(url).hostname or ""
        if urlsplit(url).scheme!="https" or host=="ssrn.com" or host.endswith(".ssrn.com"):
            raise ProcessingError("This source requires authorized manual PDF import.")
        r=self.record()
        if pid in r["pdf_permissions"] and r["pdf_permissions"][pid]["url"]!=url:
            raise ProcessingError("A permitted URL already exists; create a new pilot rather than silently replacing source scope.")
        r["pdf_permissions"][pid]={"url":url,"source_identity_confirmed":True,"public_access_confirmed":True}
        self._save(r)

    def import_pdf(self, pid, path, *, confirm_identity=False, confirm_permitted=False):
        paper=next((p for p in self._papers() if paper_id(p)==pid),None)
        if not paper or not confirm_identity or not confirm_permitted:raise ProcessingError("Confirm permitted local PDF and source identity.")
        old=self.store.get("acquisition",pid)
        if old and old.get("content_hash")!=digest(Path(path).read_bytes()):raise ProcessingError("An existing source version differs; it will not be replaced by this pilot.")
        result=PilotAcquirer(self.store).import_pdf(paper,path)
        if result.get("content_hash"):
            r=self.record();r["identities"][pid]=result["content_hash"];self._save(r)
        self._stage("pdfs","completed" if len(self.record()["identities"])==len(self.record()["selected"]) else "partial",output=result)
        return result

    def confirm_pdf(self,pid,checksum,*,confirm_identity=False,confirm_permitted=False):
        if pid not in self.record()["selected"] or not confirm_identity or not confirm_permitted:
            raise ProcessingError("Inspect the acquired PDF and explicitly confirm source identity and permission.")
        a=self.store.get("acquisition",pid)
        if not a or a.get("content_hash")!=checksum or digest(self.store.local_path(a["pdf_path"]).read_bytes())!=checksum:
            raise ProcessingError("Confirm the exact stored PDF SHA-256 after source inspection.")
        r=self.record();r["identities"][pid]=checksum;self._save(r)
        self._stage("pdfs","completed" if len(r["identities"])==len(r["selected"]) else "partial",output={"paper_id":pid,"content_hash":checksum,"identity_confirmed":True})

    def acquire(self, approval, ledger):
        if self.source_plan is not None:
            from research.fulltext_acquisition import acquire
            return acquire(self,approval,ledger)
        gate=self._gate("pdfs",approval,ledger);r=self.record();scope=gate.authority.preview["scope_key"];results=[]
        self._stage("pdfs","running",scope=scope)
        for paper in self._papers():
            pid=paper_id(paper);permission=r["pdf_permissions"].get(pid)
            if not permission:continue
            hops=[]
            def reserve(url):
                gate.reserve({"paper_id":pid,"permitted_root":permission["url"],"url":url,"hop":len(hops),"redirect_chain":hops[:]})
                hops.append(url)
            downloader=PublicPDFDownloader(max_requests=4,max_redirects=3,before_request=reserve,**self.downloader_options)
            selected=deepcopy(paper);selected.pdf_urls=[permission["url"]]
            try:
                result=PilotAcquirer(self.store,downloader).acquire(selected,approved=True)
                if hops:gate.finish(result["status"])
                results.append(result)
                # A public URL establishes access, not publication identity.
                # confirm-pdf must acknowledge the actual downloaded bytes.
            except (ProcessingError,DiscoveryError):
                results.append({"paper_id":pid,"status":"requires_approval_or_access","error":"Acquisition stopped; inspect immutable receipts or use manual import."})
        self._stage("pdfs","completed" if len(self.record()["identities"])==len(r["selected"]) else "partial",scope=scope,output=results)
        return results

    def extract(self):
        results=[]
        for paper in self._papers():
            a=self.store.get("acquisition",paper_id(paper)) or {"status":"pdf_unavailable"}
            results.append(Extractor(self.store,engine=self.extraction_engine).extract(paper,a))
        self._stage("extraction","completed" if all(e["status"]=="extracted" for e in results) else "partial",output=results)
        return results

    def analyze(self, approval, ledger, *, allow_partial=False, capture_rejected=False):
        if type(capture_rejected) is not bool:raise ProcessingError("Diagnostic capture requires an explicit boolean opt-in.")
        preview=self.preview("analysis")
        papers={paper_id(p):p for p in self._papers()}
        if any(p["extraction_status"]!="extracted" for p in preview["inputs"]["papers"]) and not allow_partial:
            raise ProcessingError("Partial extraction requires explicit --allow-partial; no request was sent.")
        cached=[]
        for item in preview["inputs"]["papers"]:
            p=papers[item["paper_id"]]
            a=self._completed_analysis(item,p)
            if a:cached.append({**a,'cache_hit':True})
        if len(cached)==len(preview["inputs"]["papers"]):return cached
        gate=self._gate("analysis",approval,ledger);scope=preview["scope_key"];results=[];r=self.record()
        capture=None
        if capture_rejected:
            from analysis.rejected_capture import CaptureExecution
            capture=CaptureExecution(gate.authority.approval['approval_id'])
        key="synthetic-provider-key" if self.mocked else os.environ["GEMINI_API_KEY"]
        self._stage("analysis","running",scope=scope)
        for item in preview["inputs"]["papers"]:
            paper=papers[item["paper_id"]]
            if r.get("source_selections"):
                completed=self._completed_analysis(item,paper)
                if completed:
                    results.append({**completed,"cache_hit":True})
                    continue
            size=self._segment_chars(paper)
            e=self._extraction(paper);chunks=analysis_segments(paper,e,size,self.analysis_contract)
            def policy(url,params,body,p=paper,i=item,ex=e,ch=chunks,segment_size=size):
                if url!=f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent" or params:raise ProcessingError("Analysis model/URL differs from approval.")
                if signature(body) in i["segment_request_sha256"]:return
                responses=[]
                for j,chunk in enumerate(ch):
                    checkpoint=self.store.get("analysis_segment",i["paper_id"],i["segment_version"],_chunk_key(i["input_key"],j,chunk))
                    if not checkpoint:raise ProcessingError("Consolidation requires all original segment checkpoints.")
                    responses.append(validate_checkpoint(checkpoint,i["paper_id"],ex,ch,j,segment_size,contract_version=self.analysis_contract))
                expected=PaperAnalyzer(self.store,None,key,MODEL,request_profile=PROFILE,contract_version=self.analysis_contract).body(
                    {"paper_title":p.title,"catalog":make_catalog(responses,contract_version=self.analysis_contract)},SELECTION_SCHEMA,
                    CONSOLIDATION_INSTRUCTION+"\nConsolidation version: "+CONSOLIDATION_VERSION,CONSOLIDATION_OUTPUT_TOKENS)
                if len(ch)<2 or body!=expected:raise ProcessingError("Analysis request is outside the approved source segments and exact checkpoint consolidation.")
            transport=BoundedTransport(self.store,gate,policy,opener=self.opener)
            try:
                a=PaperAnalyzer(self.store,transport,key,MODEL,segment_chars=size,request_profile=PROFILE,contract_version=self.analysis_contract).analyze(
                    paper,e,approved=True,free_tier_confirmed=True,submission_authorized=True,allow_partial=allow_partial,
                    **({"diagnostic_capture":capture} if capture is not None else {}))
            except KeyboardInterrupt:
                self._stage("analysis","interrupted",scope=scope,output=results,error="Interrupted. Inspect checkpoints and immutable request receipts before separately authorizing continuation.")
                raise
            results.append(a)
            # Available-paper batches continue independent papers; receipts still
            # prevent replay of any failed/uncertain request on restart.
            if a["status"]!="analyzed" and (not self.available_only or self.analysis_contract in STRICT_CONTRACTS):break
        complete=len(results)==len(r["selected"]) and all(a["status"]=="analyzed" for a in results)
        self._stage("analysis","completed" if complete else "partial",scope=scope,output=results,
            error=None if complete else {"category":results[-1].get("error_category"),"http_status":results[-1].get("http_status"),"failure_stage":results[-1].get("failure_stage"),"message":"Analysis incomplete; checkpoints preserved. No automatic retry."})
        return results

    def synthesize(self, approval, ledger):
        self.preview("synthesis")  # Recheck the exact source/profile, including on offline reuse.
        if self._recover_saved_synthesis():
            sessions=self._service().sessions;current=sessions._get(self.record()["session_id"])
            return sessions.execution.public(current["execution_id"],current["session_id"])
        gate=self._gate("synthesis",approval,ledger);service=self._service();sessions=service.sessions
        r=self.record();sid=r.get("session_id")
        if not sid:
            session=sessions.create(self._session_fields());sid=session["session_id"]
            from research.corrected_sources import bind_session
            bind_session(self,sid)
            r=self.record();r["session_id"]=sid;self._save(r)
        current=sessions._get(sid)
        if not current.get("execution_id"):sessions.start(sid,{"revision":current["revision"]})
        # Reuse the existing one-shot V5 execution, quarantine, partial review,
        # session persistence and report materialization. Only budget lookup differs.
        class PilotExecution(SessionExecution):
            def budget(self, plan, session_id):
                try:
                    a=gate.authority.check()
                    expected=gate.authority.preview["inputs"]
                    if plan.get("request_key")!=expected["request_key"] or plan.get("source_key")!=expected["source_key"]:return None,None
                    class Ledger:
                        def consume(self, counter):
                            if counter!="gemini_attempts":raise ProcessingError("Unsupported synthesis counter.")
                            gate.reserve({"request_key":plan["request_key"],"source_key":plan["source_key"],"model":MODEL})
                    if gate.authority.ledger.snapshot()["http_attempts"]>=a["max_http_attempts"]:return None,None
                    return a,Ledger()
                except (ProcessingError,DiscoveryError):return None,None
        service.execution_runtime=ExecutionRuntime(enabled=True,mocked=self.mocked,opener=self.opener)
        sessions._execution=PilotExecution(sessions)
        current=sessions._get(sid);job=sessions.execution._job(current["execution_id"],sid)
        self._stage("synthesis","running",scope=gate.authority.preview["scope_key"])
        try:
            status=sessions.execution.execute(current,{"execution_id":job["execution_id"],"request_key":job["request_key"],
                "reviewer":gate.authority.approval["approved_by"],"authorize_one_request":True,"authorize_content_sharing":True,"understand_provisional":True})
        except KeyboardInterrupt:
            self._stage("synthesis","interrupted",scope=gate.authority.preview["scope_key"],error="Interrupted; only an existing validated cache can complete offline. The original receipt remains spent.")
            raise
        if gate.receipts:gate.finish(status["state"])
        self._stage("synthesis","completed" if status["state"] in {"ready","ready_report_failed"} else "partial_review" if (sessions._get(sid).get("result_reference") or {}).get("origin")=="partial_review" else "failed",
            scope=gate.authority.preview["scope_key"],output=status)
        return status

    def _recover_saved_synthesis(self):
        """Use existing compatible-result/cache recovery, never a new request."""
        sid=self.record().get("session_id")
        if not sid:return False
        sessions=self._service().sessions;current=sessions._get(sid)
        if current.get("result_reference"):
            sessions.detail(sid);return True
        if not current.get("execution_id"):return False
        plan=prepare_sources(sessions.service,current);job=sessions.execution._job(current["execution_id"],sid)
        if job["state"]=="running":
            directory=sessions.store.data_dir/"execution-cache"
            if not directory.is_dir():return False
            cache=ValidatedCache(directory,plan["catalog"],contract=plan["contract"])
            if cache.cached(request_cache_key(URL,body=plan["body"])) is None:return False
            # CLI mutation is serialized. A trusted, fully checked cache is the
            # only basis for completing an interrupted execution offline.
            sessions.execution._stage(job,"recovering_validated_cache_offline",state="interrupted_cache_recovery")
        match=sessions.execution.compatible(current)
        if not match:return False
        reference,key=match
        current=sessions._get(sid)
        sessions._write({**current,"result_reference":reference,"compatible_key":key,"status":"saved_provisional",
            "message":"Restored compatible saved V5 research offline. No new provider request was made."},current["revision"])
        status=sessions.execution.public(current["execution_id"],sid)
        self._stage("synthesis","completed",scope=self.preview("synthesis")["scope_key"],output=status)
        return True

    def report(self):
        r=self.record();sid=r.get("session_id")
        if not sid:raise ProcessingError("A saved full or partial V5 synthesis is required before reporting.")
        sessions=self._service().sessions;record=sessions._get(sid)
        if (record.get("result_reference") or {}).get("origin")=="partial_review":
            from research.partial_review import load
            packet=load(sessions,record)
        else:packet=sessions.execution.result(record)
        source=prepare_sources(sessions.service,record)
        discovery=self._discovery_output()
        scope=signature([packet["model_result"]["input_key"],discovery,r["selected"],r["selection_reason"],*self._report_scope_extras()])
        previous=r["stages"].get("reports",{})
        if previous.get("status")=="completed" and previous.get("scope_key")==scope:return previous["output"]
        directory=self.reports_dir/self.ident.removeprefix("pilot-")[:16]/scope[:16]
        run=previous.get("output",{}).get("run") if previous.get("scope_key")==scope and isinstance(previous.get("output"),dict) else None
        if not run:
            challenges=self._challenge_results()
            run=build_run(r["topic"],self.store,source["analyses"],discovery=discovery,
                exploratory_catalog=source["catalog"],exploratory_result=packet["model_result"],synthetic=r["synthetic"],max_verify=0,
                precomputed_verification=challenges,statement_support=self._support_report(),confirmed_identities=r["identities"],
                execution_provenance={"source_material":"new_individual_paper_analyses","synthesis":"partial_review_not_validated_synthesis" if packet["model_result"]["execution_mode"]=="partial_review" else "saved_V5",
                    "verification":("mocked" if r["synthetic"] else "challenge_stage") if challenges else "not_run"})
            from analysis.review import prepare_review
            run["segment_reviews"]=[prepare_review(self.store,item["paper_id"],segment_chars=item.get("segment_chars",r["segment_chars"]),source_version=item["segment_version"]) for item in self._analysis_plan()]
            run.update(pilot={"pilot_id":self.ident,"selected":r["selected"],"selection_reason":r["selection_reason"],"stages":r["stages"],"model":MODEL,"request_profile":PROFILE})
            run["execution_notice"]=("SYNTHETIC OFFLINE SOFTWARE DEMONSTRATION. " if r["synthetic"] else "")+("Independent pilot: provisional V5 research; bounded literature challenge results are model-assessed and academic interpretation remains pending." if challenges else "Independent pilot: provisional V5 research; academic interpretation and literature verification remain pending.")
            if packet["model_result"]["execution_mode"]=="partial_review":
                run["partial_review"]=packet["run"]["partial_review"]
            self.store.update_run(run)
        self._stage("reports","running",scope=scope,output={"run":run})
        try:
            files=export_run(run,directory,excel=True,academic=True)
            canonical=directory/"research-result.json";self.store.export(run,canonical);files["json"]=str(canonical)
        except (OSError,ProcessingError,ValueError):
            self._stage("reports","failed",scope=scope,output={"run":run},error="Report writing failed; saved research can be exported again offline.")
            raise
        self._stage("reports","completed",scope=scope,output=files)
        return files

    def advance(self, approvals=None, *, execute=False, allow_partial=False):
        """One continuation entry point; pause at human selection/access/approval gates."""
        approvals=approvals or {}
        def wait(stage,status,preview=None):
            r=self.record();r["continuation"]={"stage":stage,"status":status,"preview":preview};self._save(r)
            return self.summary()
        def permitted(stage):
            return execute and stage in approvals and all(Path(p).is_file() for p in approvals[stage])
        if not self.record()["queries"]:
            if not permitted("queries"):return wait("queries","requires_approval",self.preview("queries"))
            self.queries(*approvals["queries"])
        if not self._retrieved():
            if not permitted("discovery"):return wait("discovery","requires_approval",self.preview("discovery"))
            self.discover(*approvals["discovery"])
            if not self._retrieved():return wait("discovery","failed_preserved_results_and_receipts")
        if self.evidence_options().get("relevance") and self.relevance_state()!="current":
            if not self.record()["selected"]:
                if not permitted("relevance"):return wait("relevance","requires_approval",self.preview("relevance"))
                self.assess_relevance(*approvals["relevance"])
                if self.record()["stages"]["relevance"]["status"]!="completed":
                    return wait("relevance","incomplete_unjudged_papers_remain_in_researcher_review")
        if not self.record()["selected"]:return wait("selection","requires_researcher_selection")
        missing=[p for p in self._papers() if paper_id(p) not in self.record()["identities"]]
        if missing:
            downloadable=[p for p in missing if paper_id(p) in self.record()["pdf_permissions"] and not self.store.get("acquisition",paper_id(p))]
            if downloadable:
                if not permitted("pdfs"):return wait("pdfs","requires_approval",self.preview("pdfs"))
                self.acquire(*approvals["pdfs"])
            if any(paper_id(p) not in self.record()["identities"] for p in self._papers()):
                return wait("pdfs","requires_manual_import_or_downloaded_source_confirmation")
        if any(not self.store.get("extraction",paper_id(p),content_hash=self.record()["identities"][paper_id(p)]) for p in self._papers()):
            self.extract()
        preview=self.preview("analysis")
        if any(not p["analysis_completed"] for p in preview["checkpoint_progress"]):
            if not permitted("analysis"):return wait("analysis","requires_approval",preview)
            results=self.analyze(*approvals["analysis"],allow_partial=allow_partial)
            if len(results)!=len(self.record()["selected"]) or any(a["status"]!="analyzed" for a in results):
                return wait("analysis","incomplete_checkpoints_preserved_separate_continuation_required",self.preview("analysis"))
        r=self.record();has_result=self._recover_saved_synthesis()
        if not has_result:
            if not permitted("synthesis"):return wait("synthesis","requires_approval",self.preview("synthesis"))
            self.synthesize(*approvals["synthesis"])
            r=self.record()
            if not r.get("session_id") or not self._service().sessions._get(r["session_id"]).get("result_reference"):
                return wait("synthesis","failed_original_preserved_no_automatic_repair")
        paused=self._advance_evidence(wait,permitted,approvals)
        if paused is not None:return paused
        self.report()
        return wait("reports","completed_provisional_review_pending")

    def summary(self):
        r=self.record()
        with closing(sqlite3.connect(self.store.path)) as db:
            rows=db.execute("SELECT payload FROM artifacts WHERE kind='pilot_request'").fetchall()
        receipts=[json.loads(row[0]) for row in rows if json.loads(row[0]).get("pilot_id")==self.ident]
        reserved=[];blocked=0;uncertain=0
        for receipt in receipts:
            outcomes=self.store.events("pilot_request_outcome",receipt["receipt_id"])
            if any(e.get("outcome")=="allowance_reserved" for e in outcomes):reserved.append(receipt)
            elif any(e.get("outcome")=="allowance_blocked" for e in outcomes):blocked+=1
            else:uncertain+=1
        return {"pilot_id":self.ident,"topic":r["topic"],"synthetic":r["synthetic"],"selected":r["selected"],
            "stages":{s:{k:v for k,v in r["stages"].get(s,{"status":"not_started"}).items() if k!="output"} for s in STAGES},
            **self._evidence_summary(),
            "receipt_count":len(receipts),"reserved_attempts":len(reserved),"blocked_allowance_intents":blocked,
            "uncertain_reservations_requiring_inspection":uncertain,
            "real_attempt_reservations":sum(not x["simulated"] for x in reserved),
            "simulated_attempt_reservations":sum(x["simulated"] for x in reserved),"session_id":r.get("session_id"),
            "continuation":r.get("continuation"),
            "reports":r["stages"].get("reports",{}).get("output") if r["stages"].get("reports",{}).get("status")=="completed" else None,
            "researcher_approved":False,"literature_verification":"bounded_challenge_recorded_provisional" if self._challenge_results() else "not_performed"}


def _chunk_key(key,index,chunk):
    from processing.records import stable_id
    return stable_id(key,index,chunk)


def _metadata_shape(payload, cls):
    if not isinstance(payload.get("results" if cls is OpenAlex else "data"),list):
        raise DiscoveryError("Metadata response structure is invalid; it was not cached.")
