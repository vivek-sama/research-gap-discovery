"""Persistent local sessions and explicit, separately budgeted research orchestration."""

from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from analysis.external import read_document
from processing.records import ProcessingError, ProcessingStore, digest, now, stable_id
from research.synthesis_quarantine import signature
from research.synthesis_recovery import load_original, validate_result
from .service import APIError, strict_keys

PROMPT = "Analyze research on artificial intelligence in venture capital decision-making. Focus on startup screening, investor behavior and limitations of existing AI models. Identify 3–5 promising research questions."
TOPIC = "Artificial intelligence in venture capital decision-making"


def defaults(papers):
    return {"topic": TOPIC, "keywords": "startup screening, investor behavior, limitations of AI models",
        "year_from": 2020, "year_to": 2026, "question_count": 3, "paper_ids": sorted(papers), "paper_mode": "saved"}


class ResearchSessions:
    def __init__(self, service):
        self.service = service
        self._execution = None
        self.root = service.project_root
        folder = service.data_dir / "research-sessions" / service.source_id
        self.store = ProcessingStore(folder / "sessions.sqlite3", folder)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS research_sessions (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS session_history (id TEXT, revision INTEGER, payload TEXT, PRIMARY KEY(id,revision))")

    @property
    def execution(self):
        with self.service.lock:
            if self._execution is None:
                from research.session_execution import SessionExecution
                self._execution = SessionExecution(self)
            return self._execution

    def _saved_run(self, reference=None):
        if self.service.data_dir != (self.root / "data").resolve():
            return None
        if reference is None:
            summary = self.root / "data/synthesis-review-recovery/recovery-summary.json"
            if not summary.is_file():
                return None
            path = Path(read_document(summary)["files"]["json"]).resolve()
        else:
            path = (self.root / reference["path"]).resolve()
        permitted = (self.root / "reports/end-to-end-research").resolve()
        if not path.is_relative_to(permitted) or path.name != "research-result.json" or path.stat().st_size > 3_000_000:
            raise APIError("The saved corrected research reference is not available in this workspace.", 409)
        raw = path.read_bytes()
        if reference and digest(raw) != reference["sha256"]:
            raise APIError("The saved research changed. Its previous session is preserved; inspect the original records before reuse.", 409)
        run = json.loads(raw)
        result = run["exploratory_result"]
        validate_result(result)
        catalog, original = load_original(self.root, result["correction_record"]["original_input_key"])
        if (result["source_catalog"] != catalog or result["synthetic"] is not self.service.synthetic
                or set(catalog["papers"]) != set(self.service.metadata())
                or original["response_sha256"] != result["correction_record"]["original_response_sha256"]):
            raise APIError("Saved research and the selected source papers do not match.", 409)
        opportunities = {o["opportunity_id"]: o for o in result["synthesis"]["opportunities"]}
        candidates = run["synthesis"]["candidates"]
        if (run.get("correction_review") != result["correction_record"]
                or run.get("external_verification_leads") != result["correction_record"]["external_verification_leads"]
                or run["synthesis"]["catalog"]["evidence"] != catalog["evidence"]
                or {c["candidate_id"] for c in candidates} != set(opportunities)
                or len(candidates) != len(opportunities)
                or any(c.get("exploratory_context") != opportunities[c["candidate_id"]]
                    or c["question"] != opportunities[c["candidate_id"]]["question"]
                    or c["source_paper_ids"] != opportunities[c["candidate_id"]]["supporting_paper_ids"] for c in candidates)):
            raise APIError("The consolidated report differs from the validated corrected draft. Import stopped; originals were preserved.", 409)
        # Use the validated corrected result for UI associations, not run ordering.
        return run, {"path": path.relative_to(self.root).as_posix(), "sha256": digest(raw), "derived_id": result["derived_id"]}

    def _fingerprint(self, prompt, specs, result):
        return signature({"prompt": prompt.strip(), "specifications": specs,
            "catalog": result["source_catalog"], "derived_id": result["derived_id"]})

    def bootstrap(self):
        saved = self._saved_run()
        if not saved:
            return
        run, reference = saved
        result = run["exploratory_result"]
        specs = defaults(result["source_catalog"]["papers"])
        ident = "session-" + stable_id(self.service.source_id, reference["derived_id"])
        record = {"session_id": ident, "title": "AI in Venture Capital", "prompt": PROMPT, "specifications": specs,
            "result_reference": reference, "compatible_key": self._fingerprint(PROMPT, specs, result),
            "status": "saved_provisional", "message": "Saved offline-corrected draft. No new AI analysis was generated.",
            "created_at": now(), "updated_at": now(), "revision": 1, "notes": "", "imported": True}
        self._insert(record, ignore=True)

    def _insert(self, record, *, ignore=False):
        raw = json.dumps(record, ensure_ascii=False)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            inserted = db.execute("INSERT OR IGNORE INTO research_sessions VALUES (?,?,?)" if ignore else
                "INSERT INTO research_sessions VALUES (?,?,?)", (record["session_id"], 1, raw)).rowcount
            if inserted:
                db.execute("INSERT INTO session_history VALUES (?,?,?)", (record["session_id"], 1, raw))
        return record

    def _get(self, ident):
        if not re.fullmatch(r"session-[a-f0-9]{32}", ident or ""):
            raise APIError("That research session is unavailable.", 404)
        with closing(sqlite3.connect(self.store.path)) as db:
            row = db.execute("SELECT payload FROM research_sessions WHERE id=?", (ident,)).fetchone()
        if not row:
            raise APIError("That research session is unavailable in this workspace.", 404)
        return json.loads(row[0])

    def _write(self, record, expected):
        record = {**record, "revision": expected + 1, "updated_at": now()}
        raw = json.dumps(record, ensure_ascii=False)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            if not db.execute("UPDATE research_sessions SET revision=?,payload=? WHERE id=? AND revision=?",
                    (record["revision"], raw, record["session_id"], expected)).rowcount:
                raise APIError("This session changed in another window. Reload it before saving; your previous revision is preserved.", 409)
            db.execute("INSERT INTO session_history VALUES (?,?,?)", (record["session_id"], record["revision"], raw))
        return record

    def index(self):
        problem = None
        try:
            self.bootstrap()
        except (ProcessingError, APIError, OSError, ValueError, KeyError, TypeError):
            problem = "The corrected research could not be validated against its original sources. Existing sessions are preserved; inspect the recovery records."
        with closing(sqlite3.connect(self.store.path)) as db:
            rows = db.execute("SELECT payload FROM research_sessions").fetchall()
        sessions = sorted((json.loads(r[0]) for r in rows), key=lambda s: s["updated_at"], reverse=True)
        for s in sessions:
            s.pop("result_reference", None)
            s.pop("compatible_key", None)
        return {"sessions": sessions, "import_warning": problem, "defaults": defaults(self.service.metadata()), "default_prompt": PROMPT}

    def _fields(self, body):
        strict_keys(body, {"title", "prompt", "specifications", "notes"})
        for name, bound in (("title", 160), ("prompt", 6000), ("notes", 10000)):
            if not isinstance(body[name], str) or len(body[name]) > bound or (name != "notes" and not body[name].strip()):
                raise APIError("Use a title and research request within the displayed text limits.")
        s = body["specifications"]
        strict_keys(s, {"topic", "keywords", "year_from", "year_to", "question_count", "paper_ids", "paper_mode"})
        if (not isinstance(s["topic"], str) or not s["topic"].strip() or len(s["topic"]) > 300
                or not isinstance(s["keywords"], str) or len(s["keywords"]) > 1000
                or any(type(s[n]) is not int for n in ("year_from", "year_to", "question_count"))
                or not 2020 <= s["year_from"] <= s["year_to"] <= 2100 or not 3 <= s["question_count"] <= 5
                or s["paper_mode"] not in {"saved", "discover"}
                or not isinstance(s["paper_ids"], list) or not 1 <= len(s["paper_ids"]) <= 50
                or any(not isinstance(p, str) or p not in self.service.metadata() for p in s["paper_ids"])
                or len(set(s["paper_ids"])) != len(s["paper_ids"])):
            raise APIError("Check the topic, years, requested questions and selected papers. Select at least one saved paper.")
        return {**deepcopy(body), "specifications": {**s, "paper_ids": sorted(s["paper_ids"])}}

    def create(self, body):
        from analysis.citation_synthesis import VERSION as CURRENT_SYNTHESIS
        fields = self._fields(body)
        record = {**fields, "session_id": "session-" + uuid4().hex, "result_reference": None, "compatible_key": None,
            "synthesis_contract": getattr(self.service, "synthesis_contract", CURRENT_SYNTHESIS),
            "status": "draft", "message": "Saved research request. Analysis has not been performed.",
            "created_at": now(), "updated_at": now(), "revision": 1, "imported": False}
        return self._insert(record)

    def update(self, ident, body):
        from analysis.citation_synthesis import VERSION as CURRENT_SYNTHESIS
        strict_keys(body, {"revision", "title", "prompt", "specifications", "notes"})
        if type(body["revision"]) is not int or body["revision"] < 1:
            raise APIError("Reload this session before saving.")
        fields = self._fields({k: v for k, v in body.items() if k != "revision"})
        current = self._get(ident)
        # Earlier result references survive in append-only session history.
        changed = fields["prompt"] != current["prompt"] or fields["specifications"] != current["specifications"]
        return self._write({**current, **fields, **({"status": "draft", "result_reference": None, "compatible_key": None,
            "execution_id": None, "synthesis_contract": getattr(self.service, "synthesis_contract", CURRENT_SYNTHESIS),
            "message": "Specifications changed. Start Research will check saved-result compatibility."} if changed else {})}, body["revision"])

    def start(self, ident, body):
        strict_keys(body, {"revision"})
        if type(body["revision"]) is not int:
            raise APIError("Reload this session before starting.")
        current = self._get(ident)
        if (current.get("result_reference") or {}).get("origin") in {"session_recovery", "partial_review"}:
            if current["result_reference"]["origin"] == "partial_review":
                from research.partial_review import load
            else:
                from research.session_recovery import load
            load(self, current)
            return self._write(current, body["revision"])
        try:
            saved = self._saved_run()
        except (ProcessingError, APIError, OSError, ValueError, KeyError, TypeError):
            saved = None
        compatible = False
        if saved:
            run, reference = saved
            result = run["exploratory_result"]
            expected = self._fingerprint(PROMPT, defaults(result["source_catalog"]["papers"]), result)
            compatible = self._fingerprint(current["prompt"], current["specifications"], result) == expected
        if compatible:
            current.update(result_reference=reference, compatible_key=expected, status="saved_provisional",
                message="Loaded compatible saved research. These are existing offline-corrected provisional questions, not newly generated analysis.")
        else:
            cache_issue = False
            try:
                match = self.execution.compatible(current)
            except (ProcessingError, APIError, OSError, ValueError, KeyError, TypeError):
                match, cache_issue = None, True
            if match:
                reference, key = match
                current.update(result_reference=reference, compatible_key=key, status="saved_provisional",
                    message="Loaded compatible saved session synthesis. No new provider request was made.")
            else:
                preview = self.execution.prepare(current)
                if cache_issue:
                    job = self.execution._job(preview["execution_id"], ident)
                    self.execution._save(job, blockers=[*job["blockers"], "Saved source or cache validation failed. Offline inspection is required before a provider request."])
                current.update(result_reference=None, compatible_key=None, status="requires_authorization", execution_id=preview["execution_id"],
                    message="No compatible saved analysis matches this request. Review the saved execution preview before authorizing any new analysis. No external requests were made.")
        return self._write(current, body["revision"])

    def detail(self, ident):
        record = self._get(ident)
        result = None
        if (record.get("result_reference") or {}).get("origin") == "partial_review":
            from research.partial_review import load
            packet = load(self, record)
            response = self._generated_detail(record, packet)
            model = packet["model_result"]
            diagnosis = model["portion_diagnostics"]
            response["provenance"].update(origin="partial_review_not_validated_synthesis", original_input_key=model["original_request_key"], label=model["label"])
            response["partial_review"] = {"full_synthesis_validated": False, "diagnosis": diagnosis,
                "needs_correction": [{"question": row["question"] if isinstance(row, dict) and isinstance(row.get("question"),str) else "Invalid question structure",
                    "path": portion["path"], "status": "Needs citation correction"}
                    for portion in diagnosis["portions"] if portion["path"].startswith("$.opportunities[") and portion["validation_status"] != "passes_local_checks_only"
                    for row in [model["original_response"]["opportunities"][int(portion["path"].split("[")[1].split("]")[0])]]]}
            return response
        if (record.get("result_reference") or {}).get("origin") == "session_recovery":
            from research.session_recovery import load
            packet = load(self, record)
            response = self._generated_detail(record, packet)
            corrected = packet["model_result"]
            audit = corrected["correction_record"]
            response["provenance"].update(label=corrected["label"], origin=audit["origin"],
                original_input_key=audit["original_input_key"], correction_count=len(audit["changes"]),
                correction_acceptance="pending", source_label="Live-pilot draft recovered through offline corrections from provisional external ChatGPT-assisted source interpretations.")
            response["recovery"] = {"derived_id": corrected["derived_id"], "original_execution_state": "validation_failed",
                "correction_acceptance": "pending", "local_validation": "passed_citation_checks_only",
                "original_diagnosis": audit["original_diagnosis"], "changes": audit["changes"]}
            return response
        if (record.get("result_reference") or {}).get("origin") == "execution":
            packet = self.execution.result(record)
            return self._generated_detail(record, packet)
        if record["result_reference"]:
            run, reference = self._saved_run(record["result_reference"])
            result = run["exploratory_result"]
            if self._fingerprint(record["prompt"], record["specifications"], result) != record["compatible_key"]:
                raise APIError("Saved specifications do not match this result. Earlier research is preserved.", 409)
        response = {k: v for k, v in record.items() if k not in {"result_reference", "compatible_key"}}
        response["questions"] = []
        if record.get("execution_id"):
            response["execution"] = self.execution.public(record["execution_id"], ident)
        if result:
            audit = result["correction_record"]
            source = result["source_catalog"]
            opportunities = result["synthesis"]["opportunities"]
            availability = {pid: self.service.paper(pid)["pdf_available"] for pid in source["papers"]}
            # Indexes exist only in the immutable correction audit; convert to IDs
            # before sorting/projecting anything for the browser.
            leads = {o["opportunity_id"]: [{**{k: v for k, v in lead.items() if k != "opportunity_indexes"},
                "opportunity_id": o["opportunity_id"]} for lead in audit["external_verification_leads"] if i in lead["opportunity_indexes"]]
                for i, o in enumerate(opportunities)}
            for o in opportunities:
                statements = [o[k] for k in ("relationship", "established", "unanswered")] + o["potential_counterevidence"]
                eids = list(dict.fromkeys(e for s in statements for e in s["evidence_ids"]))
                cids = list(dict.fromkeys(c for s in statements for c in s["claim_ids"]))
                response["questions"].append({**o, "evidence": [source["evidence"][e] for e in eids],
                    "papers": [{"paper_id": pid, **source["papers"][pid],
                        "relevant_claims": [source["claims"][c]["interpretation"] for c in cids if source["claims"][c]["paper_id"] == pid],
                        "pdf_available": availability[pid]} for pid in o["supporting_paper_ids"]],
                    "verification_leads": leads[o["opportunity_id"]]})
            response["provenance"] = {"label": result["label"], "origin": audit["origin"], "derived_id": result["derived_id"],
                "original_input_key": audit["original_input_key"], "researcher_approved": False,
                "correction_acceptance": "pending", "literature_verification": "not_performed", "correction_count": len(audit["changes"])}
        return response

    def export(self, ident, body):
        strict_keys(body, set())
        record = self._get(ident)
        self.detail(ident)  # Revalidate current sources, immutable reference and specs.
        if not record["result_reference"]:
            raise APIError("This session has no compatible research results to export.", 409)
        from research.workflow import export_run, verification_evidence
        # Exported verification is the re-checked one. What it asserts about each source is recorded, so a later download can be re-checked source by source.
        run = self._current_export_run(self._export_source(record))
        directory = self.store.data_dir / "exports" / uuid4().hex
        directory.mkdir(parents=True)
        export_run(run, directory, excel=True, academic=True)
        export_id = "export-" + directory.name
        self.store.put("session_export", export_id, "v1", ident, {"session_id": ident, "directory": directory.relative_to(self.store.data_dir).as_posix(),
                                                                  "verification_evidence": verification_evidence(run)})
        return {"html_url": f"/api/research-sessions/{ident}/exports/{export_id}/html",
            "excel_url": f"/api/research-sessions/{ident}/exports/{export_id}/excel"}

    def _current_export_run(self, run):
        from research.workflow import current_conclusions
        # Sources live in the research database, not in this session store.
        return current_conclusions(deepcopy(run), self.service.store, snapshot_reviews=True) if run.get("verification") else run

    def _export_source(self, record):
        if record["result_reference"].get("origin") == "partial_review":
            from research.partial_review import load
            run = load(self, record)["run"]
        elif record["result_reference"].get("origin") == "session_recovery":
            from research.session_recovery import load
            run = load(self, record)["run"]
        elif record["result_reference"].get("origin") == "execution":
            run = self.execution.result(record)["run"]
        else:
            run, _ = self._saved_run(record["result_reference"])
        return run

    def export_file(self, ident, export_id, kind):
        self.detail(ident)
        record = self.store.get("session_export", export_id)
        if not record or record["session_id"] != ident:
            raise APIError("That session export is unavailable.", 404)
        session = self._get(ident)
        stale = APIError("This export records literature-verification conclusions that no longer meet, or can no longer be checked against, the current "
                         "source-identity or scope requirements. The file is preserved unchanged but is not served as current. Export the session again for the current standing.", 409)
        from research.workflow import verification_evidence
        # Served only while every source-level verification assertion it exported still holds.
        # An export without that record (made before this check) is refused if there is anything to verify.
        exported = record.get("verification_evidence")
        if not session.get("result_reference"):
            if exported != {}:
                raise stale
        else:
            current = verification_evidence(self._current_export_run(self._export_source(session)))
            if (exported is None and current) or (exported is not None and exported != current):
                raise stale
        return self.store.local_path(record["directory"]) / ("research-report.html" if kind == "html" else "research-workbook.xlsx")

    def _generated_detail(self, record, packet):
        model = packet["model_result"]
        source = model["source_catalog"]
        if packet["kind"] in {"v4", "v5"}:
            opportunities = model["synthesis"]["opportunities"]
        else:
            opportunities = []
            for c in packet["run"]["synthesis"]["candidates"]:
                opportunities.append({"opportunity_id": c["candidate_id"], "question": c["question"],
                    "relationship": {"text": c["rationale"], "claim_ids": c["claim_ids"]},
                    "established": {"text": "See the original supporting-paper interpretations. This contract does not supply a separate established-results summary.", "claim_ids": c["claim_ids"]},
                    "unanswered": {"text": c["question"], "claim_ids": c["claim_ids"]},
                    "potential_counterevidence": [{"text": source["claims"][cid]["text"], "claim_ids": [cid]} for cid in c["counter_claim_ids"]],
                    "methodology": c["methodology_suggestions"], "data_requirements": "Not specified by this synthesis contract; data access requires researcher review.",
                    "feasibility": c["feasibility_basis"], "feasibility_reason": c["feasibility_reason"], "uncertainty": c["uncertainty"],
                    "counterevidence_limitations": "Source-corpus counterevidence only. Independent answering-study searches have not been performed.",
                    "verification_searches": [], "supporting_paper_ids": c["source_paper_ids"], "supporting_evidence": c["supporting_evidence"], "legacy_candidate": c})
        questions = []
        for o in opportunities:
            if packet["kind"] in {"v4", "v5"}:
                statements = [o[k] for k in ("relationship", "established", "unanswered")] + o["potential_counterevidence"]
                cids = list(dict.fromkeys(c for s in statements for c in s["claim_ids"]))
                eids = list(dict.fromkeys(e for s in statements for e in s["evidence_ids"]))
            else:
                c = o["legacy_candidate"]
                cids = list(dict.fromkeys(c["claim_ids"] + c["counter_claim_ids"]))
                eids = c["evidence_ids"]
            questions.append({**o, "evidence": [source["evidence"][e] for e in eids], "verification_leads": [],
                "papers": [{"paper_id": pid, **source["papers"][pid], "pdf_available": self.service.paper(pid)["pdf_available"],
                    "relevant_claims": [source["claims"][c].get("interpretation", {"text": source["claims"][c].get("text", "")}) for c in cids if source["claims"][c]["paper_id"] == pid]}
                    for pid in o["supporting_paper_ids"]]})
        response = {k: deepcopy(v) for k, v in record.items() if k not in {"result_reference", "compatible_key"}}
        response.update(questions=questions, execution=self.execution.public(record["execution_id"], record["session_id"]) if record.get("execution_id") else None,
            provenance={"label": "SIMULATED offline provider output for software testing; not academic findings." if model["synthetic"] or model["execution_mode"] == "mocked" else model["label"],
                "origin": "fresh_session_synthesis", "derived_id": model["input_key"], "original_input_key": model["input_key"],
                "researcher_approved": False, "literature_verification": "not_performed", "correction_count": 0,
                "source_label": "Saved source interpretations (external drafts where labeled); citation checks do not establish academic support." if packet["kind"] == "v5" else "External ChatGPT-assisted paper drafts; new cross-paper inference remains provisional." if packet["kind"] == "v4" else "Existing usable paper analyses; new cross-paper inference remains provisional.",
                "simulated": model["synthetic"] or model["execution_mode"] == "mocked"})
        return response
