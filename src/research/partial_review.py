"""Separate V5 review snapshots from failed responses; never trusted model cache."""
from copy import deepcopy

from analysis import citation_synthesis as v5
from analysis.external import external_source
from processing.records import ProcessingError, ProcessingStore, digest, now
from research.synthesis_quarantine import QuarantineStore, signature, write_private
from research.workflow import build_run, export_run

VERSION = "v5-partial-review-v1"
LABEL = "Partial research review only: original synthesis failed local checks. Academic interpretation and literature verification remain pending."


def validate_partial(result):
    synthesis, diagnosis = v5.partial_synthesis(result["original_response"], result["source_catalog"])
    # Original v5 snapshots predate this diagnostics-only field. Compare their
    # stored format without changing the record or relaxing any other check.
    if (result.get("version") == v5.ORIGINAL_VERSION
            and isinstance(result.get("portion_diagnostics"), dict)
            and "validation_rules_version" not in result["portion_diagnostics"]):
        diagnosis = {k: v for k, v in diagnosis.items() if k != "validation_rules_version"}
    ident = "partial-v5-" + signature([result["original_request_key"],result["original_response"],result["source_catalog"]])
    if (result.get("version") not in v5.READABLE_VERSIONS or result.get("status") != "partial_review_only"
            or result.get("execution_mode") != "partial_review" or result.get("input_key") != ident
            or result.get("synthesis") != synthesis or result.get("portion_diagnostics") != diagnosis
            or result.get("researcher_approved") is not False or result.get("cache_promoted") is not False
            or result.get("full_synthesis_validated") is not False or result.get("human_review_status") != "pending"
            or result.get("literature_verification_status") != "not_performed" or "model_response" in result):
        raise ProcessingError("Partial review identity, lineage, checks or provisional status changed.")
    if (result.get("source_aliases") != v5.aliases(result["source_catalog"]) or result.get("citation_attachment") != v5.CITATION_ORIGIN
            or result.get("paper_comparison_assembly") != v5.PAPER_ORIGIN or result.get("http_attempts") != 0):
        raise ProcessingError("Partial source aliases or attachment provenance changed.")
    return v5


def preserve(execution, job, record, plan):
    sessions = execution.sessions
    quarantine = QuarantineStore(execution.store.data_dir/"q",plan["catalog"],plan["contract"],job["quarantine_id"])
    original = quarantine.load(job["quarantine_id"])
    if original["source_catalog"] != plan["catalog"] or original["input_key"] != job["request_key"]:
        raise ProcessingError("Partial review source and request identities differ.")
    value = original["structured_response"]
    synthesis, diagnosis = v5.partial_synthesis(value, plan["catalog"])
    if len(synthesis["opportunities"]) > plan["context"]["specifications"]["question_count"]:
        raise ProcessingError("Passing partial questions exceed the authorized session bound; the original remains quarantined without truncation.")
    ident = "partial-v5-" + signature([job["request_key"],value,plan["catalog"]])
    result = {"schema_version":1,"version":v5.VERSION,"status":"partial_review_only","label":LABEL,
        "created_at":now(),"execution_mode":"partial_review","input_key":ident,"original_request_key":job["request_key"],
        "original_response":deepcopy(value),"source_catalog":deepcopy(plan["catalog"]),"source_aliases":v5.aliases(plan["catalog"]),
        "synthesis":synthesis,"portion_diagnostics":diagnosis,"researcher_approved":False,"human_review_status":"pending",
        "literature_verification_status":"not_performed","full_synthesis_validated":False,"cache_promoted":False,
        "http_attempts":0,"synthetic":execution.service.synthetic,"requested_model":None,
        "provider_reported_model":None,"original_provider_reported_model":original["diagnostics"].get("provider_reported_model"),
        "citation_attachment":v5.CITATION_ORIGIN,"paper_comparison_assembly":v5.PAPER_ORIGIN,
        "warnings":[LABEL,*plan["catalog"]["warnings"]]}
    validate_partial(result)
    directory = execution.store.data_dir/"p"/ident.removeprefix("partial-v5-")[:32]
    directory.mkdir(parents=True,exist_ok=False)
    write_private(directory/"review.json",result)
    work = ProcessingStore(directory/"work.sqlite3",directory)
    run = build_run(record["specifications"]["topic"],work,plan["analyses"],max_verify=0,
        exploratory_result=result,exploratory_catalog=plan["catalog"],synthetic=execution.service.synthetic,
        external_reviews=[r for pid in plan["catalog"]["papers"] if (r:=external_source(execution.service.store,pid))],
        execution_provenance={"source_material":"saved_source_interpretations","synthesis":"partial_review_not_validated_synthesis","verification":"not_run"})
    run.update(execution_notice=LABEL,partial_review={"diagnosis":diagnosis,"original_request_key":job["request_key"],"full_synthesis_validated":False})
    work.update_run(run)
    report_error = False
    try:
        export_run(run,directory,excel=True,academic=True);work.export(run,directory/"research-result.json")
    except (ProcessingError,OSError,ValueError,KeyError,TypeError):
        report_error = True
    packet = execution.store.put("partial_review",ident,VERSION,job["request_key"],
        {"model_result":result,"run":run,"report_error":report_error,"kind":"v5","session_id":record["session_id"],"execution_id":job["execution_id"],
            "request_context":plan["context"],"source_key":plan["source_key"],"request_key":plan["request_key"],
            "quarantine_sha256":digest(quarantine.path(job["quarantine_id"]).read_bytes())})
    ref = {"origin":"partial_review","derived_id":ident,"sha256":signature(packet)}
    current = sessions._get(record["session_id"])
    from research.session_execution import prepare_sources
    check = prepare_sources(execution.service,current)
    if check.get("request_key") != plan["request_key"] or check.get("source_key") != plan["source_key"]:
        raise ProcessingError("Session changed; partial work remains private for its original scope.")
    sessions._write({**current,"result_reference":ref,"compatible_key":plan["request_key"],"status":"partial_review",
        "message":f"Partial review: {len(synthesis['opportunities'])} questions passed local citation checks; the original synthesis failed. Academic interpretation remains unreviewed."},current["revision"])


def load(sessions, record):
    ref = record["result_reference"]
    packet = sessions.store.get("partial_review",ref["derived_id"],VERSION)
    if not packet or signature(packet) != ref["sha256"] or packet["session_id"] != record["session_id"]:
        raise ProcessingError("Partial review is missing, changed or belongs to another session.")
    from research.session_execution import prepare_sources
    plan = prepare_sources(sessions.service,record)
    job = sessions.execution._job(packet["execution_id"],record["session_id"])
    if (job["state"] != "validation_failed" or job["request_key"] != packet["request_key"]
            or plan.get("request_key") != packet["request_key"] or plan.get("source_key") != packet["source_key"]
            or plan["context"] != packet["request_context"] or record["compatible_key"] != packet["request_key"]):
        raise ProcessingError("Partial review request, execution or source versions changed.")
    q = QuarantineStore(sessions.store.data_dir/"q",plan["catalog"],plan["contract"],job["quarantine_id"])
    original = q.load(job["quarantine_id"])
    result = packet["model_result"]
    if (digest(q.path(job["quarantine_id"]).read_bytes()) != packet["quarantine_sha256"]
            or result["original_request_key"] != packet["request_key"] or result["original_response"] != original["structured_response"] or result["source_catalog"] != plan["catalog"]
            or packet["run"]["exploratory_result"] != result):
        raise ProcessingError("Original quarantine and partial review lineage differ.")
    validate_partial(result)
    if len(result["synthesis"]["opportunities"]) > plan["context"]["specifications"]["question_count"]:
        raise ProcessingError("Partial review exceeds the current session's question bound.")
    return packet
