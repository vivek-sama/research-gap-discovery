"""Session orchestration over existing source, synthesis, transport and report contracts.

No allowance creation. Normal startup cannot execute provider requests. Mock providers
are server-injected and restricted to explicitly synthetic sources.
"""

from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
import json
import os
import re
import sqlite3

from analysis import exploratory_crosspaper as v4, synthesis as general
from analysis import citation_synthesis as v5
from analysis.exploratory import ValidationIssue, build_catalog, check_schema
from analysis.external import external_source, read_document
from analysis.status import latest_analysis, usable_analysis
from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError
from discovery.pipeline import Options
from discovery.transport import request_cache_key
from extraction.reader import inspect_pdf
from processing.records import ProcessingError, ProcessingStore, digest, now
from research.config import load_environment
from research.exploratory import (MODEL, URL, MAX_REQUEST_BYTES, ExploratoryTransport, ValidatedCache,
    PreviewCaptured, request_body, synthesize)
from research.model_test import FLASH_LITE_PROFILE, failure_category, wire_body
from research.synthesis_quarantine import QuarantineStore, signature
from research.workflow import build_run, export_run

VERSION = "session-research-execution-v1"
TERMINAL = {"ready", "ready_report_failed", "failed", "validation_failed", "stale_sources"}


@dataclass
class ExecutionRuntime:
    enabled: bool = False
    mocked: bool = False
    opener: object = None


class SourceStore:
    """Read source artifacts from their original store; write work to an isolated store."""
    def __init__(self, source, work=None):
        self.source, self.work = source, work
    def get(self, kind, *args, **kwargs):
        if kind in {"synthesis", "verification"}:
            return self.work.get(kind, *args, **kwargs) if self.work else None
        return (self.work.get(kind, *args, **kwargs) if self.work else None) or self.source.get(kind, *args, **kwargs)
    def local_path(self, path):
        return self.source.local_path(path)
    def __getattr__(self, name):
        if self.work is None:
            raise ProcessingError("Source preparation cannot write research artifacts.")
        return getattr(self.work, name)


class ScopedContract:
    """Keep the existing response schema; bind a new user request to the input key."""
    def __init__(self, kind, catalog, context, *, instruction=None, payload=None):
        self.kind, self.context, self.payload = kind, context, payload
        self.cache_context_sha256, self.cache_catalog_sha256 = signature(context), signature(catalog)
        selected = v5 if kind == "v5" else v4 if kind == "v4" else None
        self.VERSION = selected.VERSION if selected else general.SYNTHESIS_VERSION
        self.SCHEMA = selected.SCHEMA if selected else general.SCHEMA
        self.INSTRUCTION = selected.INSTRUCTION if selected else instruction
        self.on_validate = None
    def request_catalog(self, catalog):
        return v5.request_catalog(catalog) if self.kind == "v5" else v4.request_catalog(catalog) if self.kind == "v4" else self.payload
    def validate_synthesis(self, value, catalog):
        if self.on_validate:
            callback, self.on_validate = self.on_validate, None
            callback()
        if self.kind in {"v4", "v5"}:
            result = (v5 if self.kind == "v5" else v4).validate_synthesis(value, catalog)
            values = result["opportunities"]
        else:
            check_schema(value, self.SCHEMA)
            for candidate in value["candidates"]:
                for field in ("claim_ids", "counter_claim_ids", "evidence_ids"):
                    if len(candidate[field]) != len(set(candidate[field])):
                        raise ValidationIssue("duplicate_reference", "$.candidates", "Duplicate citation references are not repaired.")
            values = [general.materialize(c, catalog, semantic=True) for c in value["candidates"]]
            for candidate in values:
                if any(not set(candidate["evidence_ids"]) & set(catalog["claims"][cid]["evidence_ids"])
                       for cid in candidate["claim_ids"] + candidate["counter_claim_ids"]):
                    raise ValidationIssue("evidence_relationship", "$.candidates", "Every selected claim needs its own original supporting evidence.")
            if any(not c["adequately_supported"] for c in values):
                raise ValidationIssue("cross_paper_support", "$.candidates", "Every opportunity needs valid cross-paper evidence.")
            if len({c["candidate_id"] for c in values}) != len(values):
                raise ValidationIssue("duplicate_question", "$.candidates", "Duplicate candidates need review.")
            result = {"candidates": values}
        if len(values) > self.context["specifications"]["question_count"]:
            raise ValidationIssue("response_bounds", "$", "Response exceeds the requested question count.")
        return result
    def diagnose(self, value, catalog):
        if self.kind == "v5":
            return v5.diagnose(value, catalog)
        if self.kind == "v4":
            return v4.diagnose(value, catalog)
        try:
            self.validate_synthesis(value, catalog)
            issues = []
        except ProcessingError:
            issues = [{"category": "invalid_general_synthesis", "path": "$"}]
        return {"issues": issues, "researcher_approved": False, "fully_valid_under_current_checks": not issues}


def prepare_sources(service, session):
    from api.service import APIError
    if session.get("synthesis_contract") not in {None,v4.VERSION,v5.VERSION,v5.ORIGINAL_VERSION,general.SYNTHESIS_VERSION}:
        raise ProcessingError("Unsupported saved synthesis contract; no contract fallback is allowed.")
    context = {"execution_contract": VERSION, "prompt": session["prompt"].strip(),
        "specifications": deepcopy(session["specifications"])}
    specs = context["specifications"]
    inventory, analyses, missing = [], [], []
    metadata = service.metadata()
    from research.corrected_sources import resolved_sources
    selected_sources = resolved_sources(service, session)
    for pid in specs["paper_ids"]:
        if pid not in metadata:
            raise ProcessingError("A selected paper is outside this workspace.")
        paper = metadata[pid]
        row = {"paper_id": pid, "title": paper["title"], "status": "not_ready"}
        try:
            if type(paper.get("year")) is not int or not specs["year_from"] <= paper["year"] <= specs["year_to"]:
                raise ProcessingError("A selected paper is outside the requested publication years.")
            acquisition, path = service._pdf(pid)
            bound = selected_sources.get(pid)
            extraction = bound[0] if bound else service.store.get("extraction", pid, content_hash=acquisition["content_hash"])
            count, encrypted = inspect_pdf(path.read_bytes())
            if (not extraction or encrypted or extraction.get("status") not in {"extracted", "partial"}
                    or [p.get("page_number") for p in extraction.get("pages", [])] != list(range(1, count + 1))):
                raise ProcessingError("Saved extraction is missing or its physical page mapping is incomplete.")
            analysis = bound[1] if bound else latest_analysis(service.store, pid)
            external = None if bound else external_source(service.store, pid)
            usable = usable_analysis(analysis) and analysis["content_hash"] == acquisition["content_hash"]
            if usable:
                analyses.append(analysis)
            row.update(status="interpretation_available" if external or usable else "analysis_required",
                pdf_sha256=acquisition["content_hash"], extraction_sha256=signature(extraction),
                extraction_status=extraction["status"], external_draft=bool(external),
                analysis_sha256=signature(analysis) if usable else None)
            if row["status"] == "analysis_required":
                missing.append("Some papers need separately authorized individual-paper analysis.")
        except (ProcessingError, APIError, OSError) as exc:
            row["reason"] = str(exc)
            missing.append("Source PDF, extraction, publication range or identity checks failed; inspect the selected papers.")
        inventory.append(row)
    context["source_versions"] = [{k: row.get(k) for k in ("paper_id", "pdf_sha256", "extraction_sha256", "analysis_sha256")} for row in inventory]
    if session.get("synthesis_contract") == v5.ORIGINAL_VERSION:
        # Read only: no request is built, so nothing can be authorized, reused or relabelled under v5.1.
        return {"context": context, "inventory": inventory, "blockers": [
            "This session was created under source-aware-synthesis-v5, whose instruction and rules have since changed. "
            "It stays readable; a new synthesis request is built only under " + v5.VERSION + " in a new session."]}
    if specs["paper_mode"] == "discover":
        try:
            options = Options(start_year=specs["year_from"], end_year=specs["year_to"], max_papers=5, expansion_seeds=1)
            discovery = {"status": "prepared_not_executed", "engine": "discovery.pipeline.discover", "options": options.__dict__,
                "providers": ["Gemini query planning", "OpenAlex", "Semantic Scholar"],
                "required_authorizations": ["Query-generation request budget", "Bounded metadata-search budget", "Separate permission for any permitted PDF acquisition"],
                "pdf_policy": "No restricted downloads. Use existing processing import-pdf commands for authorized manual PDFs; inaccessible papers remain metadata/abstract-only."}
        except ValueError:
            discovery = {"status": "invalid_year_range", "reason": "Discovery cannot search future publication years."}
        return {"context": context, "inventory": inventory, "blockers": [*missing, "Additional discovery needs a separately approved query/metadata plan; no searches were run."], "discovery": discovery}
    if missing:
        return {"context": context, "inventory": inventory, "blockers": sorted(set(missing))}
    kind, catalog, instruction, payload = None, None, None, None
    use_v5 = session.get("synthesis_contract") == v5.VERSION
    if use_v5:
        context["synthesis_contract"] = v5.VERSION
    if use_v5 and len(analyses) == len(inventory) and len(analyses) >= 2:
        catalog = v5.from_analyses(general.source_catalog(analyses, service.store), analyses, service.store, synthetic=service.synthetic)
        kind = "v5"
    elif len(inventory) == 4 and all(p.get("external_draft") for p in inventory):
        catalog = build_catalog(service.store, {"papers": [metadata[p] for p in specs["paper_ids"]]})
        kind = "v5" if use_v5 else "v4"
    elif len(analyses) == len(inventory) and len(analyses) >= 2:
        catalog = general.source_catalog(analyses, service.store)
        captured = {}
        class Capture:
            model = MODEL
            def generate(self, version, text, data, schema):
                captured.update(instruction=text, payload=data)
                raise PreviewCaptured()
        try:
            general.synthesize(analyses, SourceStore(service.store), model=Capture(), topic=json.dumps(context, sort_keys=True))
        except PreviewCaptured:
            pass
        instruction, payload = captured["instruction"], captured["payload"]
        catalog["synthetic"] = service.synthetic
        kind = "general"
    else:
        return {"context": context, "inventory": inventory, "blockers": ["V4 requires exactly four validated external drafts. Other selections need at least two complete, usable analyses for the existing general synthesis contract."]}
    contract = ScopedContract(kind, catalog, context, instruction=instruction, payload=payload)
    body = request_body(catalog, contract=contract, request_context=context)
    wire = wire_body(body, FLASH_LITE_PROFILE)
    encoded = json.dumps(wire).encode()
    if len(encoded) > MAX_REQUEST_BYTES:
        raise ProcessingError("Selected sources exceed the bounded request size; evidence was not truncated.")
    return {"context": context, "inventory": inventory, "blockers": [], "kind": kind, "catalog": catalog,
        "analyses": analyses, "contract": contract, "body": wire, "request_key": digest(encoded),
        "source_key": signature({"catalog": catalog, "inventory": inventory}), "request_bytes": len(encoded)}


class SessionExecution:
    def __init__(self, sessions):
        self.sessions, self.service = sessions, sessions.service
        self.store = sessions.store
        self.runtime = getattr(self.service, "execution_runtime", None) or ExecutionRuntime()
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS research_executions (id TEXT PRIMARY KEY, session_id TEXT, state TEXT, payload TEXT)")

    def _job(self, ident, session_id):
        with closing(sqlite3.connect(self.store.path)) as db:
            row = db.execute("SELECT payload,state FROM research_executions WHERE id=? AND session_id=?", (ident, session_id)).fetchone()
        if not row:
            raise ProcessingError("Execution is unavailable in this session.")
        return {**json.loads(row[0]), "state": row[1]}

    def _save(self, job, **changes):
        job.update(changes, updated_at=now())
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("UPDATE research_executions SET state=?,payload=? WHERE id=?", (job["state"], json.dumps(job), job["execution_id"]))
        return job

    def _stage(self, job, stage, **changes):
        job["stages"].append({"stage": stage, "at": now()})
        return self._save(job, stage=stage, **changes)

    def _directory(self, ident):
        # Keep Windows/OneDrive paths short; the identifier is generated by this
        # module, never a browser-supplied filesystem path.
        return self.store.data_dir / "exec" / ident.removeprefix("execution-")

    def budget(self, plan, session_id):
        path = self.service.project_root / "data/research-execution/approved-budget.json"
        try:
            a = read_document(path)
            ident = a["approval_id"]
            if (not re.fullmatch(r"approval-[a-f0-9]{32}", ident) or a["session_id"] != session_id
                    or a["source_id"] != self.service.source_id or a["request_key"] != plan["request_key"]
                    or a["source_key"] != plan["source_key"] or a["model"] != MODEL
                    or type(a["max_http_attempts"]) is not int or a["max_http_attempts"] != 1 or type(a["retries"]) is not int or a["retries"] != 0
                    or any(a.get(k) is not True for k in ("live_pilot_approved", "sharing_authorized", "independent_free_tier_verified", "billing_disabled_verified"))
                    or a.get("paid_usage_enabled") is not False or not a.get("approved_by") or not a.get("approved_at")):
                raise ProcessingError("Recorded approval scope mismatch.")
            ledger = AttemptLedger(path.parent / "budgets" / ident / "allowance.json", {"gemini_attempts": 1})
            snapshot = ledger.snapshot()
            if snapshot.get("identity") != ident or snapshot.get("request_key") != plan["request_key"] or snapshot["gemini_attempts"] != 0:
                raise ProcessingError("Recorded allowance is spent or incompatible.")
            return a, ledger
        except (ProcessingError, DiscoveryError, OSError, ValueError, KeyError, TypeError):
            return None, None

    def prepare(self, record):
        try:
            plan = prepare_sources(self.service, record)
        except (ProcessingError, OSError, ValueError, KeyError, TypeError):
            plan = {"context": {"prompt": record["prompt"], "specifications": record["specifications"]}, "inventory": [],
                "blockers": ["Source identity or evidence validation failed. Existing research was preserved."]}
        ident = "execution-" + signature([record["session_id"], plan.get("request_key"), plan["context"], plan["inventory"]])[:32]
        job = {"execution_id": ident, "session_id": record["session_id"], "state": "prepared", "stage": "reviewing_selected_papers",
            "created_at": now(), "updated_at": now(), "stages": [{"stage": "preparing_research", "at": now()}, {"stage": "reviewing_selected_papers", "at": now()}],
            "context": plan["context"], "inventory": plan["inventory"], "request_key": plan.get("request_key"), "source_key": plan.get("source_key"),
            "source_snapshot": plan.get("catalog"), "kind": plan.get("kind"), "request_bytes": plan.get("request_bytes"),
            "blockers": plan["blockers"], "discovery": plan.get("discovery"), "authorization": "not_granted",
            "actual_provider_attempts": 0, "simulated_provider_attempts": 0, "validation": "not_run", "completed_at": None}
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("INSERT OR IGNORE INTO research_executions VALUES (?,?,?,?)", (ident, record["session_id"], job["state"], json.dumps(job)))
        return self.public(ident, record["session_id"])

    def public(self, ident, session_id):
        job = self._job(ident, session_id)
        approval, ledger = self.budget(job, session_id) if job["request_key"] else (None, None)
        blockers = list(job["blockers"])
        if not approval:
            blockers.append("No separate approved request budget is recorded. Existing 18/18 and 1/1 allowances cannot be reused.")
        if not self.runtime.enabled:
            blockers.append("Live execution is disabled at server startup.")
        if os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}:
            blockers.append("Paid API usage must remain disabled.")
        if self.runtime.enabled and not self.runtime.mocked and (not os.getenv("GEMINI_API_KEY") or os.getenv("FREE_TIER_CONFIRMED", "false").lower() != "true"):
            blockers.append("Private credentials and the local free-tier configuration are not ready.")
        previously_authorized = isinstance(job["authorization"], dict)
        if job["state"] in {"ready", "ready_report_failed"}:
            blockers = []
        return {k: deepcopy(job[k]) for k in ("execution_id", "state", "stage", "stages", "inventory", "request_key", "source_key", "request_bytes",
            "discovery", "authorization", "actual_provider_attempts", "simulated_provider_attempts", "validation", "completed_at") } | {
            "provider": "Google Gemini", "model": MODEL, "expected_requests": 1 if job["request_key"] else 0,
            "maximum_permitted_requests": 1 if approval or previously_authorized else 0, "independent_free_tier_confirmed": bool(approval) or previously_authorized,
            "remaining_permitted_requests": 1 if approval else 0,
            "can_execute": not blockers and job["state"] == "prepared", "blockers": blockers,
            "simulated": bool(job.get("simulated") or self.runtime.mocked), "error_category": job.get("error_category"), "quarantine_id": job.get("quarantine_id"),
            "quarantine_status": (job.get("diagnostics") or {}).get("quarantine_status")}

    def execute(self, record, body):
        from api.service import APIError, strict_keys
        strict_keys(body, {"execution_id", "request_key", "reviewer", "authorize_one_request", "authorize_content_sharing", "understand_provisional"})
        if (any(body[k] is not True for k in ("authorize_one_request", "authorize_content_sharing", "understand_provisional"))
                or not isinstance(body["reviewer"], str) or not 1 <= len(body["reviewer"].strip()) <= 160):
            raise APIError("A named reviewer must explicitly authorize one request and source-content sharing; academic approval remains separate.")
        ident = body["execution_id"]
        job = self._job(ident, record["session_id"])
        if body["request_key"] != job["request_key"] or record.get("execution_id") != ident:
            raise APIError("Execution preview no longer matches this session.", 409)
        if job["state"] in TERMINAL or job["state"] == "running":
            return self.public(ident, record["session_id"])
        if os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}:
            raise APIError("Paid API usage must remain disabled. No request was sent.", 403)
        try:
            plan = prepare_sources(self.service, record)
        except (ProcessingError, OSError, ValueError, KeyError, TypeError):
            raise APIError("Source or request preparation failed. No request was sent.", 409) from None
        if plan.get("request_key") != job["request_key"] or plan.get("source_key") != job["source_key"]:
            raise APIError("Sources or specifications changed after preview; prepare again before authorizing.", 409)
        approval, ledger = self.budget(plan, record["session_id"])
        if (not self.runtime.enabled or not approval or plan["blockers"] or job["blockers"] or (self.runtime.mocked and not plan["catalog"]["synthetic"])
                or os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}):
            raise APIError("Execution is blocked by server authorization, source checks or the separately recorded budget. No provider request was sent.", 403)
        if not self.runtime.mocked:
            load_environment(self.service.project_root / ".env")
            if not os.getenv("GEMINI_API_KEY") or os.getenv("FREE_TIER_CONFIRMED", "false").lower() != "true" or os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}:
                raise APIError("Private credentials, disabled billing and independent free-tier confirmation are required.", 403)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            if not db.execute("UPDATE research_executions SET state='running' WHERE id=? AND state='prepared'", (ident,)).rowcount:
                return self.public(ident, record["session_id"])
        self._stage(job, "analyzing_research_gaps", state="running", simulated=self.runtime.mocked, authorization={"reviewer": body["reviewer"], "at": now(),
            "approval_id": approval["approval_id"], "recorded_approval": deepcopy(approval), "research_findings_approved": False})
        directory = self._directory(ident)
        api_key = "synthetic-offline-provider" if self.runtime.mocked else os.environ["GEMINI_API_KEY"]
        def recheck():
            current = self.sessions._get(record["session_id"])
            check = prepare_sources(self.service, current)
            if check.get("source_key") != plan["source_key"] or not self.budget(check, record["session_id"])[0]:
                raise ProcessingError("Request scope or approval changed before transmission.")
            return check["request_key"]
        transport = None
        try:
            work = ProcessingStore(directory / "work.sqlite3", directory)
            cache = ValidatedCache(self.store.data_dir / "execution-cache", plan["catalog"], contract=plan["contract"])
            cache.api_key = api_key
            transport = ExploratoryTransport(cache, plan["catalog"], api_key, directory / "attempt.json", ledger=ledger,
                live=True, recheck=recheck, opener=self.runtime.opener, contract=plan["contract"], request_context=plan["context"], capture_invalid=True)
            transport.quarantine = QuarantineStore(self.store.data_dir / "q", plan["catalog"], plan["contract"], plan["request_key"], api_key)
            plan["contract"].on_validate = lambda: self._stage(job, "checking_source_evidence")
            original_open = transport.http_opener
            def opening(request, **kwargs):
                self._save(job, actual_provider_attempts=0 if self.runtime.mocked else 1, simulated_provider_attempts=1 if self.runtime.mocked else 0)
                return original_open(request, **kwargs)
            transport.http_opener = opening
            model_result = synthesize(plan["catalog"], transport, execution_mode="mocked" if self.runtime.mocked else "live")
            self._save(job, validation="passed_local_citation_checks_only")
            self._finish(job, record, plan, model_result, directory, work)
        except (ProcessingError, DiscoveryError, OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            category = (transport.diagnostics.get("validation_error_category") or failure_category(exc, transport)) if transport else "local_initialization"
            self._save(job, state="validation_failed" if isinstance(exc, ValidationIssue) else "failed", validation="failed" if isinstance(exc, ValidationIssue) else job["validation"],
                error_category=category, quarantine_id=transport.diagnostics.get("quarantine_id") if transport else None,
                diagnostics=deepcopy(transport.diagnostics) if transport else None, completed_at=now())
            if plan["kind"] == "v5" and job.get("quarantine_id"):
                from research.partial_review import preserve
                try:
                    preserve(self, job, record, plan)
                except (ProcessingError, OSError, sqlite3.Error, ValueError, KeyError, TypeError):
                    self._save(job, partial_review_error="Private partial review could not be materialized; original quarantine remains available.")
        return self.public(ident, record["session_id"])

    def result(self, record):
        ref = record["result_reference"]
        packet = self.store.get("execution_result", ref["execution_id"], VERSION)
        plan = prepare_sources(self.service, record)
        if (not packet or signature(packet) != ref["sha256"] or plan.get("request_key") != packet["request_key"]
                or plan.get("source_key") != packet["source_key"] or packet["request_context"] != plan["context"]):
            raise ProcessingError("Saved execution no longer matches its immutable result, request or source versions.")
        validated = plan["contract"].validate_synthesis(packet["model_result"]["model_response"], plan["catalog"])
        if validated != packet["model_result"]["synthesis"]:
            raise ProcessingError("Saved synthesis attachments changed.")
        return packet

    def compatible(self, record):
        plan = prepare_sources(self.service, record)
        if not plan.get("request_key"):
            return None
        for packet in self.store.list_artifacts("execution_result"):
            if packet["request_key"] == plan["request_key"] and packet["source_key"] == plan["source_key"]:
                ref = {"origin": "execution", "execution_id": packet["paper_id"], "sha256": signature(packet)}
                self.result({**record, "result_reference": ref})
                return ref, plan["request_key"]
        cache = ValidatedCache(self.store.data_dir / "execution-cache", plan["catalog"], contract=plan["contract"])
        if cache.cached(request_cache_key(URL, body=plan["body"])) is not None:
            public = self.prepare(record)
            job = self._job(public["execution_id"], record["session_id"])
            if job["state"] == "running":
                return None
            directory = self._directory(job["execution_id"])
            work = ProcessingStore(directory / "work.sqlite3", directory)
            transport = ExploratoryTransport(cache, plan["catalog"], "offline-cache-only", directory / "unused-cache-recovery-receipt.json",
                contract=plan["contract"], request_context=plan["context"])
            result = synthesize(plan["catalog"], transport, execution_mode="cached")
            self._stage(job, "checking_source_evidence", validation="passed_local_citation_checks_only")
            ref = self._finish(job, record, plan, result, directory, work, attach=False)
            return ref, plan["request_key"]
        return None

    def _finish(self, job, record, plan, model_result, directory, work, *, attach=True):
        ident = job["execution_id"]
        simulated = model_result["synthetic"] or model_result["execution_mode"] == "mocked"
        if plan["kind"] in {"v4", "v5"}:
            selected = v5 if plan["kind"] == "v5" else v4
            model_result.update(source_aliases=selected.aliases(plan["catalog"]), citation_attachment=selected.CITATION_ORIGIN,
                paper_comparison_assembly=selected.PAPER_ORIGIN)
            run = build_run(record["specifications"]["topic"], work, plan["analyses"] if plan["kind"] == "v5" else [], exploratory_catalog=plan["catalog"], exploratory_result=model_result,
                external_reviews=[r for pid in plan["catalog"]["papers"] if (r := external_source(self.service.store, pid))], synthetic=self.service.synthetic,
                verification_approved=False, max_verify=0, execution_provenance={"source_material": "synthetic_fixture" if self.service.synthetic else "saved_individual_paper_analyses" if plan["kind"] == "v5" and plan["analyses"] else "external_ChatGPT_drafts",
                    "synthesis": "mocked" if simulated else "cached" if model_result["cache_hit"] else "live_session_synthesis", "verification": "not_run"})
        else:
            class Replay:
                model = MODEL
                def generate(self, *args, **kwargs):
                    return deepcopy(model_result["model_response"])
            run = build_run(json.dumps(plan["context"], sort_keys=True), SourceStore(self.service.store, work), plan["analyses"],
                model=Replay(), max_verify=0, verification_approved=False, synthetic=self.service.synthetic)
            if run["synthesis"]["candidates"] != plan["contract"].validate_synthesis(model_result["model_response"], plan["catalog"])["candidates"]:
                raise ProcessingError("Source materialization changed; no local fallback is accepted as new research.")
            run.update(topic=record["specifications"]["topic"], contains_simulated_results=simulated,
                execution_notice="SIMULATED provider output for software testing only." if simulated else "AI-assisted synthesis; researcher review and literature verification pending.")
        run.update(session_request=plan["context"], session_execution_id=ident)
        check = prepare_sources(self.service, self.sessions._get(record["session_id"]))
        if check.get("request_key") != plan["request_key"] or check.get("source_key") != plan["source_key"]:
            raise ProcessingError("Sources or specifications changed during execution; validated response remains cached for its original scope.")
        packet = self.store.put("execution_result", ident, VERSION, plan["request_key"],
            {"model_result": model_result, "run": run, "request_context": plan["context"], "kind": plan["kind"], "request_key": plan["request_key"], "source_key": plan["source_key"]})
        reference = {"origin": "execution", "execution_id": ident, "sha256": signature(packet)}
        self._save(job, result_reference=reference)
        report_error = False
        try:
            export_run(run, directory / "report", excel=True, academic=True)
        except (ProcessingError, OSError, ValueError, KeyError, TypeError):
            report_error = True
        self._stage(job, "research_ready", state="ready_report_failed" if report_error else "ready", completed_at=now(), report_error=report_error, simulated=simulated)
        current = self.sessions._get(record["session_id"])
        if attach:
            check = prepare_sources(self.service, current)
            if (current.get("execution_id") != ident or check.get("request_key") != plan["request_key"]
                    or check.get("source_key") != plan["source_key"]):
                raise ProcessingError("Session changed while reports were written; validated results remain saved for their original scope.")
            self.sessions._write({**current, "result_reference": reference, "compatible_key": plan["request_key"], "status": "saved_provisional",
            "message": "SIMULATED offline research demonstration; no real provider call." if self.runtime.mocked else "New source-validated exploratory questions saved; academic review and literature verification remain pending."}, current["revision"])
        return reference
