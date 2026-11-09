"""Optional, separately authorized evidence stages for the independent pilot.

Every stage here is opt-in per pilot. A pilot record without "evidence_options"
behaves exactly as before. Each stage has an exact offline preview bound to a
researcher-supplied approval and allowance, and uses the existing receipts,
scoped response cache and one-attempt transport.
"""
from copy import deepcopy
import json
import os

from discovery.models import DiscoveryError
from discovery.pipeline import RETRIEVAL_LIMIT
from discovery.relevance import RelevanceAssessor, partition
from processing.records import ProcessingError, paper_from_dict
from research.model import JSONModel
from research.pilot_control import MODEL, BoundedTransport
from research.synthesis_quarantine import signature

RELEVANCE_BATCH = 15
MODEL_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
FINISHED = {"completed", "partial"}


def normalize_options(value):
    """Validate researcher-chosen stage settings. Nothing here grants any request."""
    value = dict(value or {})
    allowed = {"relevance", "constraints"}
    if set(value) - allowed:
        raise ProcessingError("Unknown evidence-stage option.")
    if not isinstance(value.get("relevance", False), bool):
        raise ProcessingError("Evidence stages are enabled with explicit true/false values.")
    constraints = value.get("constraints", [])
    if (not isinstance(constraints, (list, tuple)) or len(constraints) > 10
            or any(not isinstance(c, str) or not 1 <= len(c.strip()) <= 300 for c in constraints)):
        raise ProcessingError("Provide at most ten research constraints of up to 300 characters.")
    return {"relevance": value.get("relevance", False), "constraints": [c.strip() for c in constraints]}


class _Named:
    """Lets offline planning record which model an exact request is for."""
    model = MODEL


class EvidenceStages:
    """Mixed into Pilot; uses its record, stage, gate and preview machinery."""

    EVIDENCE_STAGES = ("relevance",)

    def evidence_options(self):
        return self.record().get("evidence_options") or {}

    def configure_evidence(self, **options):
        """Explicit opt-in for a pilot; it authorizes no request by itself."""
        record = self.record()
        merged = normalize_options({**(record.get("evidence_options") or {}), **options})
        if merged["relevance"] and record["selected"]:
            raise ProcessingError("Relevance assessment must precede researcher selection; this selection is frozen.")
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
        return output

    def _evidence_preview(self, stage):
        """Return (inputs, request_ceiling) for one evidence stage."""
        if stage == "relevance":
            return self._relevance_preview()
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
        finished = self.record()["stages"].get("relevance", {})
        if finished.get("status") == "completed":
            return finished["output"]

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
        stage = self.record()["stages"].get("relevance", {})
        return stage["output"] if stage.get("status") in FINISHED and isinstance(stage.get("output"), dict) else None

    def _discovery_output(self):
        """The discovery record a report should cite, including any relevance stage."""
        record = self.record()
        discovery = record["stages"]["discovery"]["output"]
        relevance = self._relevance_output() if self.evidence_options().get("relevance") else None
        if not relevance:
            return discovery
        return {**deepcopy(discovery), "papers": relevance["papers"], "needs_relevance_review": relevance["needs_relevance_review"],
                "relevance_assessment": relevance["report"], "relevance_status": "model_assessed"}
