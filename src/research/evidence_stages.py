"""Optional, separately authorized evidence stages for the independent pilot.

Every stage here is opt-in per pilot. A pilot record without "evidence_options"
behaves exactly as before. Each stage has an exact offline preview bound to a
researcher-supplied approval and allowance, and uses the existing receipts,
scoped response cache and one-attempt transport.
"""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
import sqlite3
from urllib.parse import urlsplit

from discovery.clients import OpenAlex, SemanticScholar
from discovery.models import DiscoveryError
from discovery.pipeline import RETRIEVAL_LIMIT
from discovery.relevance import RelevanceAssessor, partition
from processing.acquisition import DownloadError, PublicPDFDownloader
from processing.records import ProcessingError, digest, now, paper_from_dict, paper_id
from research.model import JSONModel
from research.pilot_control import MODEL, BoundedTransport, OperationSource
from research.synthesis_quarantine import signature
from research.fulltext_acquisition import immutable
from verification import challenge as chal
from verification import support as sup

RELEVANCE_BATCH = 15
SEARCH_RESULT_LIMIT = 10
MODEL_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
FINISHED = {"completed", "partial"}


def normalize_options(value):
    """Validate researcher-chosen stage settings. Nothing here grants any request."""
    value = dict(value or {})
    allowed = {"relevance", "constraints", "verification", "support", "fulltext_followup", "date_constraint", "max_candidates", "max_queries", "max_studies", "max_followups"}
    if set(value) - allowed:
        raise ProcessingError("Unknown evidence-stage option.")
    if any(not isinstance(value.get(k, False), bool) for k in ("relevance", "verification", "support", "fulltext_followup")):
        raise ProcessingError("Evidence stages are enabled with explicit true/false values.")
    bounds = {"max_candidates": (1, 5, 3), "max_queries": (3, 9, 6), "max_studies": (1, 12, 8), "max_followups": (1, 5, 3)}
    numbers = {}
    for name, (low, high, default) in bounds.items():
        number = value.get(name, default)
        if type(number) is not int or not low <= number <= high:
            raise ProcessingError(f"{name} must be an integer from {low} to {high}.")
        numbers[name] = number
    constraints = value.get("constraints", [])
    if (not isinstance(constraints, (list, tuple)) or len(constraints) > 10
            or any(not isinstance(c, str) or not 1 <= len(c.strip()) <= 300 for c in constraints)):
        raise ProcessingError("Provide at most ten research constraints of up to 300 characters.")
    return {"relevance": value.get("relevance", False), "constraints": [c.strip() for c in constraints],
            "verification": value.get("verification", False), "support": value.get("support", False), "fulltext_followup": value.get("fulltext_followup", False),
            "date_constraint": chal.normalize_dates(value.get("date_constraint")), **numbers}


class _Named:
    """Lets offline planning record which model an exact request is for."""
    model = MODEL


class EvidenceStages:
    """Mixed into Pilot; uses its record, stage, gate and preview machinery."""

    EVIDENCE_STAGES = ("relevance", "verification_queries", "verification_search", "verification_assessment", "verification_fulltext", "support_check")

    def evidence_options(self):
        return self.record().get("evidence_options") or {}

    def configure_evidence(self, **options):
        """Explicit opt-in for a pilot; it authorizes no request by itself."""
        record = self.record()
        merged = normalize_options({**(record.get("evidence_options") or {}), **options})
        previous = record.get("evidence_options") or {}
        if record["selected"] and (merged["relevance"], merged["constraints"]) != (previous.get("relevance", False), previous.get("constraints", [])) and (merged["relevance"] or previous.get("relevance")):
            raise ProcessingError("Relevance settings must precede researcher selection; this selection is frozen. Prepare a new pilot to change them.")
        record["evidence_options"] = merged
        self._save(record)
        return merged

    def _wire(self, call):
        from research.independent_pilot import Capture, PreviewTransport
        args, options = call
        try:
            JSONModel(PreviewTransport(), "preview-not-a-key", MODEL, approved=True, sharing_authorized=True,
                      free_tier_confirmed=True, minimal_profile=True).generate(*args, **options)
        except Capture as captured:
            return captured.wire
        raise ProcessingError("Stage request could not be previewed.")

    def _exact_requests(self, calls):
        bodies = [self._wire(call)["body"] for call in calls]
        return {"request_sha256": [signature(b) for b in bodies],
                "request_bytes": [len(json.dumps(b).encode()) for b in bodies]}

    def _run_model_stage(self, stage, approval, ledger, runner):
        """Only the exact previewed request bodies may leave this process."""
        gate = self._gate(stage, approval, ledger)
        preview = gate.authority.preview
        allowed = set(preview["inputs"]["request_sha256"])
        scope = preview["scope_key"]

        def policy(url, params, body):
            if url != MODEL_URL or params or signature(body) not in allowed:
                raise ProcessingError("Stage request differs from its exact approved preview.")
        transport = BoundedTransport(self.store, gate, policy, opener=self.opener)
        key = "synthetic-provider-key" if self.mocked else os.environ["GEMINI_API_KEY"]
        model = JSONModel(transport, key, MODEL, approved=True, sharing_authorized=True, free_tier_confirmed=True, minimal_profile=True)
        self._stage(stage, "running", scope=scope)
        try:
            status, output, error = runner(model)
        except KeyboardInterrupt:
            self._stage(stage, "interrupted", scope=scope, error="Interrupted. Receipts and scoped responses remain; continuing needs separate authorization.")
            raise
        except (ProcessingError, DiscoveryError):
            self._stage(stage, "failed", scope=scope, error="Stage stopped; receipts preserved and no automatic retry occurs.")
            raise
        self._stage(stage, status, scope=scope, output=output, error=error)
        if stage == "relevance":
            # The stage slot holds only the current answer. Every result stays auditable here.
            immutable(self.store, "relevance_assessment_run", self.ident, "relevance-run-history-v1", signature([scope, output]), {"scope_key": scope, "status": status, "completed_at": now(), "output": output})
        return output

    def _stage_current(self, stage):
        """True only when a finished stage was produced from exactly today's inputs."""
        record = self.record()
        value = record["stages"].get(stage, {})
        if value.get("status") not in FINISHED or not isinstance(value.get("output"), (dict, list)):
            return False
        if stage == "relevance":
            # Candidate lookups are frequent; rebuild the preview only when its inputs change.
            basis = signature([record["topic"], record["keywords"], record["min_relevance"], record.get("evidence_options"), self._retrieved()])
            if getattr(self, "_relevance_scope_memo", (None, None))[0] != basis:
                try:
                    self._relevance_scope_memo = (basis, self.preview(stage)["scope_key"])
                except ProcessingError:
                    return False
            return value.get("scope_key") == self._relevance_scope_memo[1]
        try:
            return value.get("scope_key") == self.preview(stage)["scope_key"]
        except ProcessingError:
            return False

    def relevance_state(self):
        value = self.record()["stages"].get("relevance", {})
        if value.get("status") not in FINISHED:
            return "not_assessed"
        if not self._stage_current("relevance"):
            return "stale"
        return "current" if value["status"] == "completed" else "partial"

    def relevance_history(self):
        from research.fulltext import artifacts
        return [row for row in artifacts(self.store, "relevance_assessment_run") if row.get("paper_id") == self.ident]

    def _evidence_preview(self, stage):
        """Return (inputs, request_ceiling) for one evidence stage."""
        if stage == "relevance":
            return self._relevance_preview()
        if stage == "verification_queries":
            return self._queries_preview()
        if stage == "verification_search":
            return self._search_preview()
        if stage == "verification_assessment":
            return self._assessment_preview()
        if stage == "verification_fulltext":
            return self._fulltext_preview()
        if stage == "support_check":
            return self._support_preview()
        raise ProcessingError("Unknown evidence stage.")

    # --- Relevance -------------------------------------------------------

    def _retrieved(self):
        result = self.record()["stages"].get("discovery", {}).get("output")
        return result["papers"] if isinstance(result, dict) else []

    def _relevance_plan(self):
        record, options = self.record(), self.evidence_options()
        if not options.get("relevance"):
            raise ProcessingError("Relevance assessment is not enabled for this pilot.")
        if not self._retrieved():
            raise ProcessingError("Run discovery before relevance assessment.")
        papers = [paper_from_dict(p) for p in self._retrieved()]
        # Previews stay stable across a stage, so per-paper caching is not used
        # here; the scoped response cache makes a restart free instead.
        assessor = RelevanceAssessor(_Named(), batch_size=RELEVANCE_BATCH, max_papers=RETRIEVAL_LIMIT)
        plan = assessor.plan(papers, record["topic"], record["keywords"], options.get("constraints", []))
        calls = [(assessor.request(batch, record["topic"], record["keywords"], options.get("constraints", [])), {"max_output_tokens": 8192})
                 for batch in plan["batches"]]
        return papers, calls

    def _relevance_preview(self):
        record, options = self.record(), self.evidence_options()
        papers, calls = self._relevance_plan()
        inputs = {"topic": record["topic"], "keywords": record["keywords"], "constraints": options.get("constraints", []),
                  "model": MODEL, "titles": [p.title for p in papers], "min_relevance": record["min_relevance"], **self._exact_requests(calls)}
        return inputs, len(calls)

    def assess_relevance(self, approval, ledger):
        """Attach provisional relevance judgments. Selection remains the researcher's."""
        if self.relevance_state() == "current":
            return self.record()["stages"]["relevance"]["output"]

        def runner(model):
            record, options = self.record(), self.evidence_options()
            papers = [paper_from_dict(p) for p in self._retrieved()]
            report = RelevanceAssessor(model, batch_size=RELEVANCE_BATCH, max_papers=RETRIEVAL_LIMIT).assess(
                papers, record["topic"], record["keywords"], options.get("constraints", []))
            chosen, review, excluded = partition(papers, record["min_relevance"], record["candidate_limit"])
            output = {"report": report, "papers": [p.to_dict() for p in chosen],
                      "needs_relevance_review": [p.to_dict() for p in review], "excluded": [p.to_dict() for p in excluded]}
            complete = report["status"] == "complete"
            return ("completed" if complete else "partial"), output, (None if complete else
                    {"message": "Some papers were not judged. They remain in researcher review; no judgment was invented."})
        return self._run_model_stage("relevance", approval, ledger, runner)

    def _relevance_output(self):
        """Only a judgment made from today's inputs may be offered for selection or reporting."""
        return self.record()["stages"]["relevance"]["output"] if self._stage_current("relevance") else None

    def _discovery_output(self):
        """The discovery record a report should cite, including any relevance stage."""
        record = self.record()
        discovery = record["stages"]["discovery"]["output"]
        relevance = self._relevance_output() if self.evidence_options().get("relevance") else None
        if not relevance:
            return discovery
        return {**deepcopy(discovery), "papers": relevance["papers"], "needs_relevance_review": relevance["needs_relevance_review"],
                "relevance_assessment": relevance["report"], "relevance_status": "model_assessed" if relevance["report"]["status"] == "complete" else "model_assessment_incomplete"}

    # --- Novelty challenge -----------------------------------------------

    def _synthesis_packet(self):
        session = self.record().get("session_id")
        if not session:
            raise ProcessingError("A saved synthesis is required before literature challenge stages.")
        sessions = self._service().sessions
        record = sessions._get(session)
        if (record.get("result_reference") or {}).get("origin") == "partial_review":
            from research.partial_review import load
            return load(sessions, record)
        return sessions.execution.result(record)

    def _challenge_candidates(self):
        if not self.evidence_options().get("verification"):
            raise ProcessingError("Literature challenge verification is not enabled for this pilot.")
        synthesis = self._synthesis_packet()["model_result"]["synthesis"]
        return [{"candidate_id": o["opportunity_id"], "question": o["question"], "verification_queries": o.get("verification_searches", [])}
                for o in synthesis["opportunities"][:self.evidence_options()["max_candidates"]]]

    def _stage_status(self, stage):
        return self.record()["stages"].get(stage, {}).get("status")

    def _stage_output(self, stage, required=True):
        value = self.record()["stages"].get(stage, {})
        if value.get("status") in FINISHED and isinstance(value.get("output"), (dict, list)):
            return value["output"]
        if required:
            raise ProcessingError(f"The {stage} stage must finish first.")
        return None

    def _queries_preview(self):
        options, candidates = self.evidence_options(), self._challenge_candidates()
        calls = [(chal.query_request(c, max_queries=options["max_queries"]), {"max_output_tokens": 2048}) for c in candidates]
        return {"questions": [c["question"] for c in candidates], "model": MODEL, "inputs_shared": ["research_question"], **self._exact_requests(calls)}, len(calls)

    def plan_challenges(self, approval, ledger):
        """Write challenge queries from each question alone, in a separate model invocation."""
        def runner(model):
            options, output, errors = self.evidence_options(), {}, []
            for candidate in self._challenge_candidates():
                try:
                    output[candidate["candidate_id"]] = chal.build_query_plan(candidate,
                        model.generate(*chal.query_request(candidate, max_queries=options["max_queries"]), max_output_tokens=2048),
                        model=MODEL, max_queries=options["max_queries"])
                except (ProcessingError, DiscoveryError) as exc:
                    errors.append({"candidate_id": candidate["candidate_id"], "category": type(exc).__name__})
                    break
            return ("completed" if not errors else "partial"), output, ({"failures": errors} if errors else None)
        return self._run_model_stage("verification_queries", approval, ledger, runner)

    def _search_preview(self):
        plans, options = self._stage_output("verification_queries"), self.evidence_options()
        queries = {cid: plan["queries"] for cid, plan in plans.items()}
        count = sum(len(v) for v in queries.values())
        return {"queries": queries, "providers": ["openalex", "semantic_scholar"], "date_constraint": options["date_constraint"],
                "result_limit": SEARCH_RESULT_LIMIT, "first_page_only": True, "failure_policy": "record_and_continue_independent_operations"}, count * 2

    def search_challenges(self, approval, ledger):
        """Search with no year floor unless the researcher set an explicit constraint."""
        from research.independent_pilot import Capture, PreviewTransport, _metadata_shape
        previous = self.record()["stages"].get("verification_search", {})
        if previous.get("status") == "completed" and self._stage_current("verification_search"):
            return previous["output"]
        gate = self._gate("verification_search", approval, ledger)
        scope, plans, record = gate.authority.preview["scope_key"], self._stage_output("verification_queries"), self.record()
        constraint = self.evidence_options()["date_constraint"] or {}
        allowed = {q["query"] for plan in plans.values() for q in plan["queries"]}
        sources = []
        for cls, key_name in ((OpenAlex, "OPENALEX_API_KEY"), (SemanticScholar, "SEMANTIC_SCHOLAR_API_KEY")):
            transport = BoundedTransport(self.store, gate, lambda *a: None, opener=self.opener, validator=lambda p, c=cls: _metadata_shape(p, c))
            transport.operation = None
            source = cls(transport, os.getenv(key_name, "") if not self.mocked else "", start_year=constraint.get("from"),
                         end_year=constraint.get("to") or datetime.now(timezone.utc).year, limit=SEARCH_RESULT_LIMIT)

            def policy(url, params, body, s=source, t=transport):
                if not t.operation or t.operation[0] != "search" or t.operation[1][0] not in allowed:
                    raise ProcessingError("Search is outside the approved challenge queries.")
                capture = type(s)(PreviewTransport(), start_year=s.start_year, end_year=s.end_year, limit=s.limit)
                try:
                    capture.search(t.operation[1][0])
                except Capture as expected:
                    if expected.wire != {"url": url, "params": params or {}, "body": body}:
                        raise ProcessingError("Search request differs from its approved form.")
                else:
                    raise ProcessingError("No external request belongs to this operation.")
            transport.policy = policy
            sources.append(OperationSource(source, record, self.store, scope))
        self._stage("verification_search", "running", scope=scope)
        try:
            output = {cid: chal.search_challenge(plan, sources, date_constraint=self.evidence_options()["date_constraint"]) for cid, plan in plans.items()}
        except (ProcessingError, DiscoveryError, KeyboardInterrupt) as exc:
            self._stage("verification_search", "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed", scope=scope, error="Search stopped; receipts preserved and no automatic retry occurs.")
            raise
        failed = sum(v["coverage"]["failed"] for v in output.values())
        self._stage("verification_search", "partial" if failed else "completed", scope=scope, output=output)
        return output

    def _assessment_work(self):
        candidates = {c["candidate_id"]: c for c in self._challenge_candidates()}
        plans, searches, options = self._stage_output("verification_queries"), self._stage_output("verification_search"), self.evidence_options()
        work = []
        for cid, plan in plans.items():
            sources = chal.select_studies(searches[cid], self.store, max_studies=options["max_studies"], confirmed=self.record()["identities"])
            work.append((candidates[cid], plan, searches[cid], sources))
        return work

    def _assessment_preview(self):
        work = self._assessment_work()
        calls = [(chal.assessment_request(c, sources), {"max_output_tokens": 8192}) for c, _, _, sources in work if sources]
        return {"studies": {c["candidate_id"]: [{"paper_id": s["paper_id"], "evidence_available": s["scope"]} for s in sources] for c, _, _, sources in work},
                "model": MODEL, **self._exact_requests(calls)}, len(calls)

    def assess_challenges(self, approval, ledger):
        """Judge retrieved studies. Rerun under a new approval once full text has been added."""
        def runner(model):
            options, output, stopped = self.evidence_options(), {}, False
            for candidate, plan, search, sources in self._assessment_work():
                if stopped:
                    output[candidate["candidate_id"]] = chal.finalize(candidate, plan, search, sources, [], model=MODEL,
                        errors=[{"category": "not_attempted", "message": "An earlier assessment failed, so this one was not attempted."}])
                    continue
                result = chal.assess_candidate(candidate, plan, search, self.store, model, max_studies=options["max_studies"], confirmed=self.record()["identities"])
                output[candidate["candidate_id"]] = result
                stopped = bool(result["errors"])
            return ("partial" if stopped else "completed"), output, ({"message": "Some assessments failed; no judgment was recorded for them."} if stopped else None)
        return self._run_model_stage("verification_assessment", approval, ledger, runner)

    def _challenge_results(self):
        if not self.evidence_options().get("verification"):
            return None
        output = self._stage_output("verification_assessment", required=False)
        identities = self.record().get("identities") or {}
        return {cid: chal.with_interpretations(result, self.store, confirmed=identities) for cid, result in output.items()} if output else None

    def record_challenge_reading(self, candidate_id, paper, relationship, note, reviewer):
        """A researcher's own reading of a study. It needs no model call and overrides none silently."""
        results = self._stage_output("verification_assessment")
        if candidate_id not in results or paper not in {a["paper_id"] for a in results[candidate_id]["assessments"]}:
            raise ProcessingError("Record a reading only for a study that was assessed for this question.")
        return chal.record_interpretation(self.store, candidate_id, paper, relationship, note, reviewer)

    def prepare_fulltext_followup(self):
        """Freeze the follow-up list offline, so approval covers one exact set of sources."""
        rows = chal.followup_plan(self._stage_output("verification_assessment"), self.store, max_followups=self.evidence_options()["max_followups"])
        record = self.record()
        record["fulltext_followup_plan"] = {"rows": rows, "assessment_sha256": signature(self._stage_output("verification_assessment")), "created_at": now()}
        self._save(record)
        return rows

    def _frozen_followups(self):
        options, plan = self.evidence_options(), self.record().get("fulltext_followup_plan")
        if not options.get("fulltext_followup"):
            raise ProcessingError("Full-text follow-up is not enabled for this pilot.")
        if not plan or plan["assessment_sha256"] != signature(self._stage_output("verification_assessment")):
            raise ProcessingError("Prepare the full-text follow-up plan for the current assessment first.")
        return plan["rows"]

    def _fulltext_preview(self):
        rows = self._frozen_followups()
        downloads = [r for r in rows if r["status"] == "download_candidate"]
        return {"followups": rows, "max_redirects": 3, "no_access_bypass": True, "no_retries": True,
                "ssrn_and_restricted_sources": "excluded_by_existing_source_rules"}, 4 * len(downloads)

    def acquire_challenge_fulltext(self, approval, ledger):
        """Fetch open full text under the existing downloader limits. Failure keeps the abstract challenge."""
        from extraction.reader import Extractor
        from research.fulltext import PLAN_VERSION, artifacts, attempted_urls, inspect_identity, public_url_shape, url_identity
        from research.fulltext_acquisition import immutable, save_identity
        from research.independent_pilot import PilotAcquirer
        gate = self._gate("verification_fulltext", approval, ledger)
        scope, rows = gate.authority.preview["scope_key"], self._frozen_followups()
        records = {p["paper_id"]: p for result in self._stage_output("verification_assessment").values() for p in result["papers"]}
        denied = {h for o in artifacts(self.store, "pdf_source_outcome") if o.get("http_status") in {401, 403, 429, 451} or o.get("status") == "access_restricted" for h in o.get("hosts", [])}
        self._stage("verification_fulltext", "running", scope=scope)
        results = []
        for row in rows:
            if row["status"] != "download_candidate":
                results.append(row)
                continue
            paper, root, hops = paper_from_dict(records[row["paper_id"]]), row["source"]["url"], []
            item = {"paper_id": row["paper_id"], "url": root, "status": "interrupted_or_uncertain", "http_status": None}
            if urlsplit(root).hostname in denied:
                results.append({**item, "status": "host_access_review_required_abstract_challenge_retained"})
                continue

            def reserve(url, paper_ident=row["paper_id"]):
                public_url_shape(url)
                gate.authority.check()
                if url_identity(url) in attempted_urls(self.store):
                    raise DownloadError("previous_attempt_not_replayed", "A previous URL intent exists; requests are never replayed.")
                key = signature(url_identity(url))
                intent = {"url": url, "root": root, "pilot_id": self.ident, "source_paper_id": paper_ident, "scope_key": scope, "at": now(), "state": "intent_no_replay"}
                with closing(sqlite3.connect(self.store.path)) as db, db:
                    try:
                        db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?)", ("pdf_url_intent", key, PLAN_VERSION, key, now(), json.dumps(intent)))
                    except sqlite3.IntegrityError:
                        raise ProcessingError("URL already reserved; no replay.") from None
                gate.reserve({"source_plan_version": PLAN_VERSION, "paper_id": paper_ident, "permitted_root": root, "url": url, "hop": len(hops), "redirect_chain": hops[:]})
                hops.append(url)
            downloader = PublicPDFDownloader(max_redirects=3, max_requests=4, before_request=reserve, **self.downloader_options)
            before = len(gate.receipts)
            try:
                content, final = downloader.download(root)
                report = inspect_identity(content, paper, expected_version=row["source"].get("publication_version"))
                item.update(status=report["status"], http_status=200, content_hash=report["content_hash"])
                if report["status"] == "verified":
                    PilotAcquirer(self.store)._save(paper, content, "downloaded", source_url=final, source_plan_scope=scope, identity_status="deterministically_verified")
                    save_identity(self.store, paper, report)
                    extraction = Extractor(self.store, engine=self.extraction_engine).extract(paper, self.store.get("acquisition", paper_id(paper)))
                    item["extraction_status"] = extraction["status"]
                else:
                    # Unconfirmed bytes are never evidence, so the abstract-level challenge stands.
                    path = self.store.local_path("pdf-identity-review/" + digest(content) + ".pdf")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if not path.exists():
                        path.write_bytes(content)
                    item["private_review_path"] = str(path.relative_to(self.store.data_dir))
            except DownloadError as exc:
                item.update(status=exc.status, http_status=exc.http_status)
            except (ProcessingError, DiscoveryError):
                item["status"] = "authorization_or_integrity_blocked"
            finally:
                item.update(hosts=sorted({urlsplit(u).hostname for u in hops}), http_attempts=len(gate.receipts) - before)
                if item["http_attempts"]:
                    gate.finish(item["status"], http_status=item["http_status"])
                    immutable(self.store, "pdf_source_outcome", signature([scope, root]), PLAN_VERSION, scope, item)
                results.append(item)
        self._stage("verification_fulltext", "completed", scope=scope, output=results)
        return results

    # --- Pilot continuation and report hooks ------------------------------

    def _advance_evidence(self, wait, permitted, approvals):
        """Pause at each separately approved evidence stage before the final report."""
        options = self.evidence_options()
        if options.get("support") and not self._stage_current("support_check"):
            if not permitted("support_check"):
                return wait("support_check", "requires_approval", self.preview("support_check"))
            self.check_statements(*approvals["support_check"])
        if not options.get("verification"):
            return None
        for stage, method in (("verification_queries", self.plan_challenges), ("verification_search", self.search_challenges)):
            if not self._stage_current(stage):
                if not permitted(stage):
                    return wait(stage, "requires_approval", self.preview(stage))
                method(*approvals[stage])

        def assess():
            preview = self.preview("verification_assessment")
            stage = self.record()["stages"].get("verification_assessment", {})
            if stage.get("status") in FINISHED and stage.get("scope_key") == preview["scope_key"]:
                return None
            if preview["request_ceiling"] == 0:
                work = self._assessment_work()
                self._stage("verification_assessment", "completed", scope=preview["scope_key"],
                            output={c["candidate_id"]: chal.finalize(c, plan, search, sources, [], model=MODEL) for c, plan, search, sources in work})
                return None
            if not permitted("verification_assessment"):
                return wait("verification_assessment", "requires_approval", preview)
            self.assess_challenges(*approvals["verification_assessment"])
            return None
        paused = assess()
        if paused is not None:
            return paused
        if options.get("fulltext_followup") and self._stage_status("verification_fulltext") not in FINISHED:
            rows = self.prepare_fulltext_followup()
            if any(r["status"] == "download_candidate" for r in rows):
                if not permitted("verification_fulltext"):
                    return wait("verification_fulltext", "requires_approval", self.preview("verification_fulltext"))
                self.acquire_challenge_fulltext(*approvals["verification_fulltext"])
                paused = assess()
                if paused is not None:
                    return paused
            else:
                self._stage("verification_fulltext", "completed", output=rows)
        return None

    def _report_scope_extras(self):
        extras = [value for value in (self._challenge_results(), self._support_report()) if value]
        return [signature(value) for value in extras]

    # --- Statement support ------------------------------------------------

    def _support_statements(self):
        if not self.evidence_options().get("support"):
            raise ProcessingError("Statement support checking is not enabled for this pilot.")
        result = self._synthesis_packet()["model_result"]
        return sup.statements_from_synthesis(result["synthesis"], result["source_catalog"], self.store)

    def _support_preview(self):
        statements = self._support_statements()
        batches = sup.batches(statements)
        calls = [(sup.support_request(batch), {"max_output_tokens": 8192}) for batch in batches]
        return {"statements": len(statements), "model": MODEL, "evidence_passages_shared": sum(len(s["evidence"]) for s in statements), **self._exact_requests(calls)}, len(calls)

    def check_statements(self, approval, ledger):
        """Ask a separate invocation whether cited evidence supports each statement."""
        finished = self.record()["stages"].get("support_check", {})
        if finished.get("status") == "completed" and self._stage_current("support_check"):
            return finished["output"]

        def runner(model):
            statements = self._support_statements()
            report = sup.check_statements(statements, model)
            if not sup.preserved(report, statements):
                raise ProcessingError("Statement support results no longer match the checked statements.")
            complete = report["status"] == "complete"
            return ("completed" if complete else "partial"), report, (None if complete else {"message": "Some statements could not be checked and stay uncertain."})
        return self._run_model_stage("support_check", approval, ledger, runner)

    def _support_report(self):
        if not self.evidence_options().get("support"):
            return None
        return self._stage_output("support_check", required=False)

    def _evidence_summary(self):
        options = self.evidence_options()
        if not options:
            return {}
        return {"evidence_options": options, **({"relevance_state": self.relevance_state()} if options.get("relevance") else {}), "evidence_stages": {s: {k: v for k, v in self.record()["stages"].get(s, {"status": "not_started"}).items() if k != "output"} for s in self.EVIDENCE_STAGES}}
