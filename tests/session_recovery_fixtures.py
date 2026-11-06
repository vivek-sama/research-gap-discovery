"""Synthetic failed session plus explicit corrections; no real research content."""
from copy import deepcopy
from analysis import exploratory_crosspaper as v4
from research.session_recovery import original
from execution_fixtures import authorize_mock, authorization


def failed_session(service):
    sessions = service.sessions
    record = sessions.create({"title": "SYNTHETIC Test 1 recovery", "prompt": "SYNTHETIC independent source screening recovery test.",
        "specifications": sessions.index()["defaults"], "notes": "SYNTHETIC original persistent notes"})
    sessions.start(record["session_id"], {"revision": 1})
    record = sessions._get(record["session_id"])
    calls, ledger, response = authorize_mock(service, record)
    valid = deepcopy(response)
    # Replace the whole statement to avoid aliasing its shared fixture objects.
    response["opportunities"][0]["established"] = {"text": "SYNTHETIC unsupported draft statement", "claim_ids": ["C999"]}
    preview = sessions.execution.execute(record, authorization(sessions.detail(record["session_id"])))
    assert preview["state"] == "validation_failed" and len(calls) == 1
    job, prepared, quarantined, binding = original(sessions, record, preview["quarantine_id"])
    plan = {k: binding[k] for k in ("session_id", "execution_id", "request_key", "source_key")}
    plan.update(request_version=v4.VERSION, source_catalog_sha256=quarantined["source_catalog_sha256"],
        original_response_sha256=quarantined["response_sha256"], external_verification_leads=[], changes=[{
            "path": "$.opportunities[0].established", "original": deepcopy(response["opportunities"][0]["established"]),
            "replacement": deepcopy(valid["opportunities"][0]["established"]),
            "rationale": "SYNTHETIC: discard the unsupported reference and use the exact source-backed fixture statement; academic acceptance remains pending."}])
    return record, plan, ledger, calls
