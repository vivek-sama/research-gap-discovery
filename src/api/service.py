"""Offline data adapter over versioned research artifacts and review contracts."""

from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import re
import sqlite3
from threading import RLock
from uuid import uuid4

from analysis.evidence import compact, validate_evidence
from analysis.review import REVIEW_VERSION, apply_review, artifact_rows, draft_document, prepare_review
from analysis.schema import validate_response, quote_limit, source_contract
from analysis.status import REVIEWED_STATUSES, latest_analysis, usable_analysis
from processing.records import ProcessingError, ProcessingStore, digest, paper_from_dict, paper_id, stable_id
from research.segment_review import export_review_packet
from reporting.excel import export_workbook
from reporting.research_report import report_document, standalone_html


class APIError(Exception):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def strict_keys(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise APIError("The request has missing or unsupported fields. Refresh the application and try again.")


def is_synthetic(paper):
    return "synthetic_fixture" in paper.get("publication_status", [])


class ResearchService:
    """One selected data directory; browsers never choose a filesystem path."""

    def __init__(self, data_dir, reports_dir, *, synthetic=False, label=None, segment_chars=48000, paper_ids=None, project_root=None, execution_runtime=None):
        self.project_root = Path(project_root or Path(__file__).resolve().parents[2]).resolve()
        self.execution_runtime = execution_runtime
        self._sessions = None
        self.data_dir = Path(data_dir).resolve()
        if not (self.data_dir / "discovery.sqlite3").is_file():
            raise APIError("No saved research database was found. Select an existing data directory at startup.", 404)
        self.store = ProcessingStore(self.data_dir / "discovery.sqlite3", self.data_dir)
        self.reports_dir = Path(reports_dir).resolve()
        self.synthetic = synthetic
        self.segment_chars = segment_chars
        if paper_ids is not None and (not isinstance(paper_ids, list) or not 1 <= len(paper_ids) <= 50
                or any(not isinstance(p, str) or not re.fullmatch(r"paper-[a-f0-9]{32}", p) for p in paper_ids)
                or len(set(paper_ids)) != len(paper_ids)):
            raise APIError("Workspace selection requires unique stable paper IDs from a bounded manifest.")
        self.paper_ids = frozenset(paper_ids) if paper_ids is not None else None
        self.source_id = "source-" + (stable_id(str(self.data_dir), synthetic, sorted(self.paper_ids)) if self.paper_ids else stable_id(str(self.data_dir), synthetic))
        self.label = label or ("Synthetic demonstration" if synthetic else self.data_dir.name.replace("-", " ").title())
        self.lock = RLock()
        self._report_files = {}
        self._report_documents = {}
        self.metadata()  # Refuse accidental mixing before opening the application.

    @property
    def sessions(self):
        with self.lock:
            if self._sessions is None:
                from .sessions import ResearchSessions
                self._sessions = ResearchSessions(self)
            return self._sessions

    @property
    def source(self):
        return {"id": self.source_id, "label": self.label, "kind": "synthetic" if self.synthetic else "real",
                "topic": "AI in Venture Capital", "offline": True}

    def metadata(self):
        records = {}
        path = self.data_dir / "discovery.json"
        if path.is_file():
            value = json.loads(path.read_text(encoding="utf-8"))
            for p in value.get("papers", []):
                records[paper_id(paper_from_dict(p))] = p
        for kind in ("analysis", "analysis_reviewed", "acquisition"):
            for value in self.store.list_artifacts(kind):
                if isinstance(value.get("paper"), dict):
                    records[value["paper_id"]] = value["paper"]
        if self.paper_ids is not None:
            records = {ident: value for ident, value in records.items() if ident in self.paper_ids}
            if set(records) != self.paper_ids:
                raise APIError("Some selected workspace papers have no stored metadata. Check the benchmark import.")
        if any(is_synthetic(p) != self.synthetic for p in records.values()):
            raise APIError("This data source mixes real and synthetic records or has the wrong source mode. Start a separate synthetic workspace with --synthetic.")
        return records

    def _paper(self, ident):
        if not re.fullmatch(r"paper-[a-f0-9]{32}", ident or "") or ident not in self.metadata():
            raise APIError("That paper is not in the active research library.", 404)
        return self.metadata()[ident]

    def _pdf(self, ident):
        self._paper(ident)
        acquired = self.store.get("acquisition", ident)
        if not acquired or not acquired.get("pdf_path"):
            raise APIError("This paper does not have an acquired PDF.", 404)
        path = self.store.local_path(acquired["pdf_path"])
        if (not path.is_file() or path.suffix.lower() != ".pdf" or path.stat().st_size > 30 * 1024 * 1024
                or digest(path.read_bytes()) != acquired.get("content_hash")):
            raise APIError("The saved PDF is missing or changed. Reimport the original source before reviewing it.", 409)
        return acquired, path

    def pdf(self, ident):
        return self._pdf(ident)[1]

    def bundle(self, ident):
        self._paper(ident)
        if not self.store.get("acquisition", ident):
            return {"paper_id": ident, "paper": self._paper(ident), "claims": [], "original_segments": [],
                    "status": "no_pdf", "warnings": ["Import an authorized PDF before analyzing or reviewing this paper."]}
        # Legacy checkpoints do not record segmentation size. Try the configured
        # policy then the engine's historical default, never combine their results.
        bundle = prepare_review(self.store, ident, segment_chars=self.segment_chars)
        if not bundle.get("review_source_id") and self.segment_chars != 12000:
            bundle = prepare_review(self.store, ident, segment_chars=12000)
        return bundle

    def _revision(self, bundle):
        if not bundle.get("review_source_id"):
            return None
        rows = artifact_rows(self.store, "segment_review_draft", bundle["paper_id"])
        return next((r["record"] for r in reversed(rows) if r["record"].get("review_source_id") == bundle["review_source_id"]), None)

    def review(self, ident):
        bundle = self.bundle(ident)
        revision = self._revision(bundle)
        published = self.store.get("analysis_reviewed", ident, REVIEW_VERSION, revision["revision_id"]) if revision and revision["approved"] else None
        return {"bundle": bundle, "document": deepcopy(revision["original_request"]) if revision else draft_document(bundle) if bundle.get("review_source_id") else None,
                "revision_id": revision["revision_id"] if revision else None,
                "saved_at": revision["created_at"] if revision else None,
                "finalized": usable_analysis(published),
                "validation": revision["items"] if revision else [],
                "approved_analysis": latest_analysis(self.store, ident)}

    def paper(self, ident):
        metadata = self._paper(ident)
        error = None
        try:
            result = self.review(ident)
        except ProcessingError as exc:
            result = None
            error = str(exc)
        except APIError as exc:
            result = None
            error = str(exc)
        acquired = self.store.get("acquisition", ident)
        extraction = self.store.get("extraction", ident, content_hash=acquired["content_hash"]) if acquired else None
        analysis = latest_analysis(self.store, ident)
        if analysis and acquired and analysis.get("content_hash") != acquired["content_hash"]:
            analysis = None
        bundle = result["bundle"] if result else {}
        claims = bundle.get("claims", [])
        gaps = [c for c in claims if c["role"] == "gaps"]
        reviewed = bool(analysis and analysis["status"] in REVIEWED_STATUSES)
        approved_ids = {cid for g in (analysis.get("gaps", []) if reviewed else []) for cid in g.get("source_claim_ids", [])}
        final_revision = self.store.get("segment_review_draft", ident, REVIEW_VERSION,
                                       analysis["researcher_review"]["revision_id"]) if reviewed else None
        rejected_ids = {cid for i in (final_revision.get("items", []) if final_revision else []) if i["decision"] == "reject" for cid in i["source_claim_ids"]}
        awaiting = sum(c["claim_id"] not in approved_ids | rejected_ids for c in gaps)
        status = "attention_required" if error else "researcher_reviewed" if reviewed else "analyzed" if analysis else "external_draft" if bundle.get("status") == "external_draft" else "segments_saved" if claims else "no_analysis"
        pdf_available = False
        if acquired:
            try:
                self._pdf(ident)
                pdf_available = True
            except (APIError, ProcessingError, OSError):
                pass
        return {"paper_id": ident, "paper": metadata, "analysis_status": status, "review_status": "reviewed" if reviewed else "draft" if result and result["revision_id"] else "awaiting_review" if gaps else "not_started",
                "pdf_available": pdf_available, "pdf_pages": len(extraction.get("pages", [])) if extraction else None,
                "analysis_origin": bundle.get("provenance", {}).get("label"), "saved_segments": bundle.get("saved_segments", 0), "expected_segments": bundle.get("expected_segments"),
                "question_count": len(gaps), "awaiting_questions": awaiting, "approved_questions": len(analysis.get("gaps", [])) if reviewed else 0,
                "error": error, "source": self.source, "review": result}

    def papers(self):
        result = []
        for ident in self.metadata():
            value = self.paper(ident)
            value.pop("review")
            result.append(value)
        return sorted(result, key=lambda p: (-p["awaiting_questions"], p["paper"]["title"]))

    def dashboard(self):
        papers = self.papers()
        with closing(sqlite3.connect(self.store.path)) as db:
            rows = db.execute("SELECT kind,paper_id,created,payload FROM processing_events ORDER BY id DESC LIMIT 100").fetchall()
        labels = {"analysis": "Paper analysis", "segment_review_history": "Research review", "acquisition": "PDF acquisition", "extraction": "Text extraction"}
        activity = []
        known = {p["paper_id"]: p for p in papers}
        for kind, ident, created, raw in rows:
            if ident not in known or kind not in labels:
                continue
            value = json.loads(raw)
            activity.append({"paper_id": ident, "title": known[ident]["paper"]["title"], "action": labels[kind], "created_at": created,
                             "status": "Review approved" if value.get("approved") is True else "Draft saved" if kind == "segment_review_history" else value.get("status", "Recorded")})
            if len(activity) == 6:
                break
        reports = self.reports()
        return {"source": self.source, "counts": {"papers_discovered": len(papers), "acquired_pdfs": sum(p["pdf_available"] for p in papers),
                "papers_analyzed": sum(p["analysis_status"] in {"analyzed", "researcher_reviewed"} for p in papers),
                "papers_with_segments": sum(p["saved_segments"] > 0 for p in papers),
                "papers_with_external_drafts": sum(bool(p.get("analysis_origin")) for p in papers),
                "candidate_questions": sum(p["question_count"] for p in papers), "awaiting_review": sum(p["awaiting_questions"] for p in papers),
                "approved_questions": sum(p["approved_questions"] for p in papers), "reviewed_papers": sum(p["review_status"] == "reviewed" for p in papers)},
                "papers": papers, "activity": activity, "latest_report": reports[0] if reports else None}

    def questions(self):
        questions = []
        for summary in self.papers():
            result = self.review(summary["paper_id"]) if not summary["error"] else None
            if not result or not result["document"]:
                continue
            for item in result["document"]["items"]:
                if item["role"] != "gaps":
                    continue
                sources = [c for c in result["bundle"]["claims"] if c["claim_id"] in item["source_claim_ids"]]
                approved = bool(result["finalized"] and item["decision"] == "select" and item["approved"])
                questions.append({**item, "paper_id": summary["paper_id"], "paper_title": summary["paper"]["title"],
                    "analysis_origin": result["bundle"].get("provenance", {}).get("label"),
                    "relevance_category": summary["paper"].get("relevance_category", "unclassified"),
                    "researcher_approved": approved, "overlap": any(set(h["claim_ids"]) & set(item["source_claim_ids"]) for h in result["bundle"]["duplicate_hints"]),
                    "validation": [c["validated"] for c in sources]})
            published = result["approved_analysis"]
            if published and published["status"] in REVIEWED_STATUSES and not result["finalized"]:
                # A later draft does not revoke or hide the published review.
                # Show its approved questions as a separately labeled version.
                for gap in published.get("gaps", []):
                    questions.append({"source_claim_ids": gap["source_claim_ids"], "role": "gaps", "decision": "select", "approved": True,
                        "proposed": {k: gap[k] for k in ("question", "kind", "reason_unanswered", "evidence")},
                        "comment": gap.get("review_notes", ""), "paper_id": summary["paper_id"], "paper_title": summary["paper"]["title"],
                        "relevance_category": summary["paper"].get("relevance_category", "unclassified"),
                        "researcher_approved": True, "published_version": True, "overlap": False, "validation": [gap],
                        "analysis_origin": published.get("provenance", {}).get("label")})
        return {"source": self.source, "questions": questions}

    def history(self, ident):
        self._paper(ident)
        return self.store.events("segment_review_history", ident)

    def save_review(self, ident, body, *, approve=False):
        strict_keys(body, {"document", "base_revision", "confirm_final_approval"} if approve else {"document", "base_revision"})
        document = body["document"]
        strict_keys(document, {"paper_id", "review_source_id", "reviewer", "finalize", "attestations", "items"})
        if document["paper_id"] != ident or type(document["finalize"]) is not bool or document["finalize"] != approve:
            raise APIError("Draft saving and final approval are separate actions. Refresh and use the appropriate button.")
        if approve and body["confirm_final_approval"] is not True:
            raise APIError("Final approval requires your explicit confirmation.")
        if body["base_revision"] is not None and not isinstance(body["base_revision"], str):
            raise APIError("The saved revision reference is invalid.")
        # Reject caller-supplied validation/provenance flags instead of letting
        # unknown fields appear to influence the engine's approval decisions.
        if not isinstance(document["items"], list):
            raise APIError("Review items must be a list.")
        for item in document["items"]:
            strict_keys(item, {"source_claim_ids", "role", "decision", "approved", "proposed", "comment"})
        with self.lock:
            current = self.review(ident)
            if not current["document"] or document["review_source_id"] != current["bundle"]["review_source_id"]:
                raise APIError("The original analysis version changed. Reload this paper before saving.", 409)
            if body["base_revision"] != current["revision_id"]:
                raise APIError("A newer review was saved in another window. Reload the saved draft before making further changes.", 409)
            strict_keys(document["attestations"], draft_document(current["bundle"])["attestations"])
            if any(type(v) is not bool for v in document["attestations"].values()):
                raise APIError("Each researcher confirmation must be an explicit checkbox value.")
            result = apply_review(self.store, document, approve=approve)
        return {"status": result["status"], "revision_id": result["revision"]["revision_id"], "saved_at": result["revision"]["created_at"],
                "finalized": result["revision"]["approved"], "validation": result["revision"]["items"]}

    def evidence(self, ident, body):
        strict_keys(body, {"evidence"})
        bundle = self.bundle(ident)
        contract = source_contract(bundle)
        validate_response({"research_objective": {"text": "Evidence check", "evidence": body["evidence"]},
                           "main_findings": [], "limitations": [], "future_research": [], "gaps": []},contract_version=contract)
        extraction = self.store.get("extraction", ident, bundle.get("extraction_version"), bundle.get("content_hash")) or {}
        return {"evidence": validate_evidence(body["evidence"], extraction.get("pages", []), ident, bundle.get("content_hash"),contract_version=contract)}

    def page(self, ident, page_number, quote=""):
        self._pdf(ident)
        bundle = self.bundle(ident)
        extraction = self.store.get("extraction", ident, bundle.get("extraction_version"), bundle.get("content_hash")) or {}
        page = next((p for p in extraction.get("pages", []) if p["page_number"] == page_number), None)
        if not page:
            raise APIError("That physical PDF page is not available in the saved extraction.", 404)
        if not isinstance(quote, str) or len(quote) > quote_limit(source_contract(bundle)):
            raise APIError(f"Use a saved quotation of at most {quote_limit(source_contract(bundle))} characters.")
        highlight = None
        validation = validate_evidence([{"page_number": page_number, "quote": quote}], [page], ident, bundle.get("content_hash"),contract_version=source_contract(bundle))[0] if quote else None
        if validation and validation["validation_status"] == "verified_quote":
            normalized, positions = [], []
            for word in re.finditer(r"\S+", page["text"]):
                if normalized:
                    normalized.append(" ")
                    positions.append(word.start())
                normalized.extend(word.group())
                positions.extend(range(word.start(), word.end()))
            start = "".join(normalized).find(compact(quote))
            highlight = [positions[start], positions[start + len(compact(quote)) - 1] + 1]
        return {"page_number": page_number, "text": page["text"], "printed_label": page.get("printed_label"), "highlight": highlight,
                "validation_status": validation["validation_status"] if validation else None, "warnings": page.get("warnings", []),
                "extraction_version": bundle.get("extraction_version"), "pdf_url": f"/api/papers/{ident}/pdf#page={page_number}"}

    def _runs(self):
        known = self.metadata()
        with closing(sqlite3.connect(self.store.path)) as db:
            rows = db.execute("SELECT payload FROM runs ORDER BY created DESC").fetchall()
        for (raw,) in rows:
            value = json.loads(raw)
            papers = value.get("papers", [])
            versions = [*value.get("analyses", []), *value.get("segment_reviews", []), *value.get("external_reviews", [])]
            compatible = all(v.get("paper_id") in known and v.get("content_hash") ==
                             (self.store.get("acquisition", v["paper_id"]) or {}).get("content_hash") for v in versions)
            if (value.get("synthetic") is self.synthetic and papers and compatible
                    and all(p.get("paper_id") in known and is_synthetic(p) == self.synthetic for p in papers)
                    and isinstance(value.get("synthesis"), dict)):
                yield value

    def opportunities(self):
        run = next(self._runs(), None)
        if not run:
            return {"source": self.source, "opportunities": [], "run_date": None}
        from research.workflow import current_conclusions
        # Saved verification is shown with its current standing, never as originally stored.
        run = current_conclusions(deepcopy(run), self.store)
        ranking = {r["candidate_id"]: r for r in run.get("rankings", [])}
        return {"source": self.source, "run_date": run["created_at"], "opportunities": [
            {**c, "ranking": ranking.get(c["candidate_id"]), "verification": run.get("verification", {}).get(c["candidate_id"]),
             "papers": [p for p in run["papers"] if p["paper_id"] in c["source_paper_ids"]]} for c in run["synthesis"].get("candidates", [])
             if len(set(c.get("source_paper_ids", []))) >= 2]}

    def reports(self):
        known = self.metadata()
        run_lookup = {r["run_id"]: r for r in self._runs()}
        result, files, documents, runs, standings = [], {}, {}, {}, {}
        # Serve named reports only when a saved run establishes their provenance.
        for path in self.reports_dir.glob("**/research-report.html"):
            directory = path.parent
            manifest = directory / "review-run.json"
            try:
                run = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else run_lookup.get(directory.name)
                if not run or run.get("synthetic") is not self.synthetic or not run.get("papers"):
                    continue
                if any(p.get("paper_id") not in known or is_synthetic(p) != self.synthetic for p in run["papers"]):
                    continue
                # A lookalike run from another directory cannot serve a different
                # PDF version under the current source's name.
                if any(a.get("content_hash") != (self.store.get("acquisition", a["paper_id"]) or {}).get("content_hash") for a in run.get("analyses", [])):
                    continue
                if run["run_id"] not in run_lookup:
                    continue
                saved_run = run_lookup[run["run_id"]]
                # A saved report is shown with its verification re-checked now; its files stay as saved.
                current_run, standing = self._report_standing(saved_run)
                document = self._label_report(report_document(current_run, topic=self.source["topic"]), standing)
                ident = "report-" + stable_id(self.source_id, str(directory.relative_to(self.reports_dir)))
                available = {"html": path}
                workbook = directory / "research-workbook.xlsx"
                if workbook.is_file():
                    available["excel"] = workbook
                if any(not p.resolve().is_relative_to(self.reports_dir) for p in available.values()):
                    continue
                files[ident] = available
                runs[ident], standings[ident] = current_run, standing
                document["technical_appendix"]["fields"].append({"label": "Original report directory", "value": str(directory.relative_to(self.reports_dir))})
                documents[ident] = document
                result.append({"report_id": ident, "created_at": run["created_at"], "topic": run.get("topic", "Saved research report"),
                               "source": self.source, "paper_count": len(run["papers"]), "has_excel": "excel" in available,
                               "title": document["title"], "report_kind": document["kind"], "review_status": document["state"],
                               "approved_questions": document["counts"]["approved_questions"], "question_formulations": document["counts"]["original_question_formulations"],
                               "history_group": document["history_group"], "content_signature": document["content_signature"],
                               "viewer_url": f"#/reports/{ident}", "verification_standing": standing["state"], "historical_verification": standing["historical"],
                               "html_url": f"/api/reports/{ident}/html", "current_excel_url": f"/api/reports/{ident}/current-excel",
                               # A historical workbook is never offered as the current export.
                               "excel_url": (f"/api/reports/{ident}/current-excel" if standing["historical"] else f"/api/reports/{ident}/excel") if "excel" in available else None})
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self._report_files = files
        self._report_documents = documents
        self._report_runs, self._report_standings = runs, standings
        return sorted(result, key=lambda r: r["created_at"], reverse=True)

    def _report_standing(self, saved_run):
        """A re-checked copy of a saved run and whether its saved verification conclusions still hold."""
        from research.workflow import current_conclusions, standing_notice, verification_standing
        current = current_conclusions(deepcopy(saved_run), self.store, snapshot_reviews=True)
        standing = verification_standing(saved_run, current)
        standing["notice"] = standing_notice(standing, saved_run.get("created_at"))
        if standing["notice"]:
            current["warnings"] = [standing["notice"], *current.get("warnings", [])]
        return current, standing

    @staticmethod
    def _label_report(document, standing):
        """Mark a historical report wherever it is read: title, notice, summary and audit fields."""
        from reporting.research_report import VERIFICATION
        document["verification_standing"] = {k: v for k, v in standing.items() if k != "notice"}
        label = lambda status: VERIFICATION.get(status, status or "not recorded")
        if standing["historical"]:
            document["title"] += " (historical: saved verification superseded)" if standing["state"] == "superseded" else " (historical: saved verification not validated)"
            document["notice"] = standing["notice"] + " " + document["notice"]
            document["summary"][0:0] = [standing["notice"]] + [
                f"Saved conclusion for \u201c{row['question']}\u201d: {label(row['saved_status'])}. Current standing: {label(row['current_status'])}."
                for row in standing["changed"] + standing["unvalidated"]]
        document["technical_appendix"]["fields"].append({"label": "Verification standing when opened", "value": standing["state"].replace("_", " ") + (
            "; saved conclusions are history only" if standing["historical"] else "; saved conclusions re-checked and still hold" if standing["state"] == "current" else "")})
        return document

    def report_view(self, ident):
        reports = self.reports()
        report = next((r for r in reports if r["report_id"] == ident), None)
        if not report:
            raise APIError("That report is not available for the active data source.", 404)
        return {"report": report, "document": self._report_documents[ident]}

    def report_html(self, ident):
        return standalone_html(self.report_view(ident)["document"]).encode("utf-8")

    def report_file(self, ident, format):
        self.reports()
        path = self._report_files.get(ident, {}).get(format)
        if not path or not path.resolve().is_relative_to(self.reports_dir):
            raise APIError("That report is not available for the active data source.", 404)
        if self._report_standings[ident]["historical"]:
            raise APIError("This saved workbook records literature-verification conclusions that no longer meet the current source-identity or scope "
                           f"requirements, so it is not served as a current export. The original file is preserved unchanged. Download a workbook "
                           f"regenerated from the re-checked conclusions at /api/reports/{ident}/current-excel, or open the report to see the current standing.", 409)
        return path

    def report_current_workbook(self, ident):
        """A workbook regenerated on request from the re-checked run. Nothing is written to the report library."""
        import tempfile
        self.report_view(ident)
        run = deepcopy(self._report_runs[ident])
        run["warnings"] = ["Workbook regenerated on request from the saved run with re-checked verification conclusions. "
                           "It is not the original saved workbook, which is preserved unchanged.", *run.get("warnings", [])]
        with tempfile.TemporaryDirectory() as folder:
            return Path(export_workbook(run, Path(folder) / "research-workbook.xlsx")).read_bytes()

    def generate_report(self, body):
        strict_keys(body, {"excel"})
        if type(body["excel"]) is not bool:
            raise APIError("The Excel export setting must be true or false.")
        with self.lock:
            known = self.metadata()
            acquired = [a["paper_id"] for a in self.store.list_artifacts("acquisition") if a["paper_id"] in known]
            if not acquired:
                raise APIError("No acquired papers are available to include in a segment review report.")
            directory = self.reports_dir / "dashboard" / self.source_id / str(uuid4())
            export_review_packet(self.store, acquired, directory, segment_chars=self.segment_chars, excel=body["excel"])
            # export_review_packet defaults to real mode; keep the source label
            # correct for explicitly selected synthetic workspaces as well.
            path = directory / "review-run.json"
            run = json.loads(path.read_text(encoding="utf-8"))
            run["synthetic"] = self.synthetic
            self.store.update_run(run)
            self.store.export(run, path)
            if self.synthetic and body["excel"]:
                export_workbook(run, directory / "research-workbook.xlsx")
            # Only this newly requested export is written. Older HTML files and
            # their saved run records remain untouched by the presentation layer.
            (directory / "research-report.html").write_text(standalone_html(report_document(run, topic=self.source["topic"])), encoding="utf-8")
        return next(r for r in self.reports() if self._report_files[r["report_id"]]["html"].parent == directory)
