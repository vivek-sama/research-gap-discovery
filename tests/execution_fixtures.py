"""Disposable synthetic authority/provider fixtures; never used by production startup."""

import json
from pathlib import Path
from uuid import uuid4

from research.session_execution import ExecutionRuntime, prepare_sources, MODEL
from test_exploratory import provider
from test_model_test import HTTPResponse
from test_synthesis_reliability import compact_response
from test_synthesis_v3 import claim_response


def authorize_mock(service, session, *, value=None, opener=None):
    plan = prepare_sources(service, session)
    if not service.synthetic or not plan["catalog"]["synthetic"]:
        raise AssertionError("Mock authority is only for synthetic fixtures.")
    if value is None:
        if plan["kind"] != "v4":
            raise AssertionError("Supply an explicit synthetic general-contract response.")
        value = claim_response(compact_response(plan["catalog"]))
        value.pop("paper_comparison")
        original = value["opportunities"][0]
        value["opportunities"] = [{**original, "question": f"SYNTHETIC EXECUTED question {letter}: compare independent screening evidence?"} for letter in "ABC"]
    calls = []
    def respond(request, **kwargs):
        calls.append(json.loads(request.data))
        response = provider(value)
        response["modelVersion"] = "gemini-offline-simulation"
        return HTTPResponse(json.dumps(response).encode())
    runtime = ExecutionRuntime(enabled=True, mocked=True, opener=opener or respond)
    service.execution_runtime = runtime
    service.sessions.execution.runtime = runtime
    ident = "approval-" + uuid4().hex
    approval = {"approval_id": ident, "session_id": session["session_id"], "source_id": service.source_id,
        "request_key": plan["request_key"], "source_key": plan["source_key"], "model": MODEL, "max_http_attempts": 1,
        "retries": 0, "live_pilot_approved": True, "sharing_authorized": True, "independent_free_tier_verified": True,
        "billing_disabled_verified": True, "paid_usage_enabled": False, "approved_by": "SYNTHETIC fixture authority", "approved_at": "2026-11-05T00:00:00+00:00"}
    directory = service.project_root / "data/research-execution"
    directory.mkdir(exist_ok=True)
    (directory / "approved-budget.json").write_text(json.dumps(approval))
    ledger = directory / "budgets" / ident / "allowance.json"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(json.dumps({"identity": ident, "request_key": plan["request_key"], "gemini_attempts": 0}))
    return calls, ledger, value


def authorization(session):
    preview = session["execution"]
    return {"execution_id": preview["execution_id"], "request_key": preview["request_key"], "reviewer": "Synthetic researcher",
        "authorize_one_request": True, "authorize_content_sharing": True, "understand_provisional": True}
