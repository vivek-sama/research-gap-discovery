"""Offline correction of an exact failed session quarantine; never provider execution."""

import argparse
from copy import deepcopy
import json
from pathlib import Path

from analysis import exploratory_crosspaper as v4
from analysis.external import external_source, read_document
from processing.records import ProcessingError, ProcessingStore, digest
from research.exploratory import ROOT
from research.session_execution import prepare_sources
from research.synthesis_quarantine import QuarantineStore, signature, write_private
from research.synthesis_recovery import LABEL, make_result, validate_result
from research.workflow import build_run, export_run

VERSION = "session-quarantine-recovery-v1"


def original(sessions, record, quarantine_id):
    """Resolve scoped requests through existing code, not the older benchmark CLI."""
    job = sessions.execution._job(record.get("execution_id"), record["session_id"])
    plan = prepare_sources(sessions.service, record)
    if (job["state"] != "validation_failed" or job["validation"] != "failed"
            or job["quarantine_id"] != quarantine_id or job["request_key"] != quarantine_id
            or job["actual_provider_attempts"] + job["simulated_provider_attempts"] != 1
            or (not sessions.service.synthetic and job["actual_provider_attempts"] != 1)
            or plan.get("kind") != "v4" or plan["blockers"]
            or any(job[k] != plan[k] for k in ("request_key", "source_key", "context", "inventory"))
            or job["source_snapshot"] != plan["catalog"]):
        raise ProcessingError("Recovery requires the exact failed execution and unchanged request/source snapshot.")
    quarantine = QuarantineStore(sessions.store.data_dir / "q", plan["catalog"], v4, quarantine_id)
    value = quarantine.load(quarantine_id)
    diagnosis = quarantine.inspect(quarantine_id)
    if value["source_catalog"] != plan["catalog"] or diagnosis["fully_valid_under_current_checks"]:
        raise ProcessingError("Session quarantine differs from current sources or is not a failed draft.")
    binding = {"session_id": record["session_id"], "execution_id": job["execution_id"],
        "request_key": job["request_key"], "source_key": job["source_key"], "execution_sha256": signature(job),
        "quarantine_file_sha256": digest(quarantine.path(quarantine_id).read_bytes())}
    return job, plan, value, binding


def load(sessions, record):
    ref = record["result_reference"]
    packet = sessions.store.get("session_recovery", ref["derived_id"], VERSION)
    if (not packet or signature(packet) != ref["sha256"] or packet["session_id"] != record["session_id"]):
        raise ProcessingError("Corrected session result is missing, changed or belongs to another session.")
    job, plan, value, binding = original(sessions, record, packet["binding"]["request_key"])
    result = packet["model_result"]
    validate_result(result)
    if (packet["binding"] != binding or packet["request_context"] != plan["context"]
            or record["compatible_key"] != plan["request_key"] or result["derived_id"] != ref["derived_id"]
            or result["correction_record"]["original_response"] != value["structured_response"]
            or result["source_catalog"] != plan["catalog"] or packet["run"]["exploratory_result"] != result
            or packet["run"]["correction_review"] != result["correction_record"]):
        raise ProcessingError("Corrected result no longer matches its original session, audit or sources.")
    return packet


def recover(sessions, session_id, quarantine_id, correction_plan):
    record = sessions._get(session_id)
    job, plan, value, binding = original(sessions, record, quarantine_id)
    if any(correction_plan.get(k) != binding[k] for k in ("session_id", "execution_id", "request_key", "source_key")):
        raise ProcessingError("Correction plan must identify the exact session execution and prepared fingerprints.")
    result = make_result(value, correction_plan)  # Unchanged V4 validator and audit replay.
    plan["contract"].validate_synthesis(result["corrected_response"], plan["catalog"])
    validate_result(result)
    ident = result["derived_id"]
    existing = sessions.store.get("session_recovery", ident, VERSION)
    if existing:
        ref = {"origin": "session_recovery", "derived_id": ident, "sha256": signature(existing)}
        load(sessions, {**record, "result_reference": ref, "compatible_key": plan["request_key"]})
        if record.get("result_reference") != ref:
            raise ProcessingError("An existing recovery needs explicit inspection before reattachment.")
        return summary(existing)
    # New directories and immutable JSON; old caches, receipts, reports and the
    # original execution are never updated by recovery.
    directory = sessions.store.data_dir / "r" / ident.removeprefix("corrected-v4-")[:32]
    directory.mkdir(parents=True, exist_ok=False)
    write_private(directory / "plan.json", correction_plan)
    write_private(directory / "corrected.json", result)
    work = ProcessingStore(directory / "work.sqlite3", directory)
    run = build_run(record["specifications"]["topic"], work, [], max_verify=0,
        exploratory_catalog=plan["catalog"], exploratory_result=result,
        external_reviews=[external_source(sessions.service.store, pid) for pid in plan["catalog"]["papers"]],
        synthetic=sessions.service.synthetic, verification_approved=False,
        execution_provenance={"source_material": "external_ChatGPT_drafts", "synthesis": "offline_correction_of_failed_live_session", "verification": "not_run"})
    run.update(execution_notice=LABEL, correction_review=result["correction_record"],
        external_verification_leads=[], session_request=deepcopy(plan["context"]), original_session_execution=deepcopy(binding))
    for candidate in run["synthesis"]["candidates"]:
        candidate["origin"] = "offline_assistant_proposed_correction_pending_researcher_review"
    work.update_run(run)
    files = export_run(run, directory, excel=True, academic=True)
    files["json"] = str(directory / "research-result.json")
    work.export(run, files["json"])
    # Detect concurrent edits before saving a reference; keep successful exports
    # if attaching fails. The compare-and-swap retains all prior session history.
    current = sessions._get(session_id)
    _, check, _, new_binding = original(sessions, current, quarantine_id)
    if new_binding != binding or check["context"] != plan["context"]:
        raise ProcessingError("Session scope changed during recovery; private exports remain available for inspection.")
    packet = sessions.store.put("session_recovery", ident, VERSION, quarantine_id,
        {"session_id": session_id, "binding": binding, "request_context": plan["context"],
            "model_result": result, "run": run, "kind": "v4", "files": files})
    ref = {"origin": "session_recovery", "derived_id": ident, "sha256": signature(packet)}
    sessions._write({**current, "result_reference": ref, "compatible_key": plan["request_key"], "status": "saved_provisional",
        "message": f"{len(result['synthesis']['opportunities'])} cross-paper research directions recovered from the live pilot. Offline corrections applied. Researcher review and literature verification pending."}, current["revision"])
    load(sessions, sessions._get(session_id))
    return summary(packet)


def summary(packet):
    result = packet["model_result"]
    return {"status": "offline_corrected_provisional_draft", "session_id": packet["session_id"],
        "derived_id": result["derived_id"], "questions": len(result["synthesis"]["opportunities"]),
        "corrections": len(result["correction_record"]["changes"]), "files": packet["files"],
        "original_execution_state": "validation_failed", "additional_provider_attempts": 0,
        "researcher_approved": False, "literature_verification": "not_performed"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("inspect", "recover"))
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--quarantine-id", required=True)
    parser.add_argument("--plan", type=Path)
    args = parser.parse_args(argv)
    try:
        from api.service import ResearchService
        from processing.records import paper_id, paper_from_dict
        manifest = read_document(ROOT / "data/benchmark-papers.json")
        service = ResearchService(ROOT / "data", ROOT / "reports", paper_ids=[paper_id(paper_from_dict(p)) for p in manifest["papers"]])
        if args.command == "recover":
            if args.plan is None:
                raise ProcessingError("Provide a private, auditable correction plan.")
            output = recover(service.sessions, args.session_id, args.quarantine_id, read_document(args.plan))
        else:
            job, plan, value, binding = original(service.sessions, service.sessions._get(args.session_id), args.quarantine_id)
            output = {**binding, "provider_attempts": job["actual_provider_attempts"], "additional_provider_attempts": 0,
                "source_catalog_sha256": value["source_catalog_sha256"], "original_response_sha256": value["response_sha256"],
                "diagnosis": v4.diagnose(value["structured_response"], plan["catalog"])}
        print(json.dumps(output, indent=2))
        return 0
    except (ProcessingError, OSError, ValueError, KeyError, TypeError):
        print(json.dumps({"status": "recovery_stopped", "additional_provider_attempts": 0,
            "reason": "Session, source, quarantine, correction or export integrity checks failed. Originals were preserved."}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
