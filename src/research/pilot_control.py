"""Offline previews and pre-transmission controls for the independent pilot.

No approval/allowance creation. A researcher supplies each reviewed authorization
and its existing ledger. Receipts and scoped response caches use the existing DB.
"""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError
from discovery.transport import Transport
from processing.records import ProcessingError, now
from research.synthesis_quarantine import signature

VERSION = "independent-pilot-control-v1"
MODEL = "gemini-3.5-flash-lite"
MODEL_STAGES = {"queries", "analysis", "synthesis", "relevance", "verification_queries", "verification_assessment", "support_check"}


def paid_disabled():
    if os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}:
        raise ProcessingError("Paid usage must remain disabled; no external request is permitted.")


class Authority:
    """Bind a separately supplied approval and durable allowance to one exact stage."""
    def __init__(self, preview, approval_path, ledger_path, *, mocked=False):
        self.preview = deepcopy(preview)
        self.approval_path, self.ledger_path = Path(approval_path).resolve(), Path(ledger_path).resolve()
        self.mocked = mocked
        self.check()

    def check(self):
        paid_disabled()
        try:
            if self.approval_path.stat().st_size>64_000:raise ValueError()
            a = json.loads(self.approval_path.read_text(encoding="utf-8"))
            p = self.preview
            maximum = a["max_http_attempts"]
            allowed={"version","approval_id","pilot_id","stage","scope_key","max_http_attempts","retries", "model_fallback",
                "paid_usage_enabled","execution_approved","synthetic","mocked","approved_by","approved_at","model",
                "source_sharing_authorized","independent_free_tier_verified","billing_disabled_verified","partial_text_authorized"}
            if (a.get("version") != VERSION or not re.fullmatch(r"pilot-approval-[a-f0-9]{32}", a["approval_id"])
                    or not set(a)<=allowed
                    or any(a.get(k) != p[k] for k in ("pilot_id", "stage", "scope_key"))
                    or type(maximum) is not int or not 1 <= maximum <= p["request_ceiling"]
                    or a.get("retries") != 0 or type(a.get("retries")) is not int
                    or a.get("paid_usage_enabled") is not False or a.get("model_fallback") is not False
                    or not isinstance(a.get("approved_by"), str) or not a["approved_by"].strip()
                    or not isinstance(a.get("approved_at"), str) or not a["approved_at"].strip()
                    or a.get("execution_approved") is not True or a.get("synthetic") is not p["synthetic"]
                    or a.get("mocked") is not self.mocked or (self.mocked != p["synthetic"])
                    or a.get("independent_free_tier_verified") is not True or a.get("billing_disabled_verified") is not True):
                raise ValueError()
            if p["stage"] in MODEL_STAGES and (
                    a.get("model") != MODEL or a.get("source_sharing_authorized") is not True
                    or a.get("independent_free_tier_verified") is not True or a.get("billing_disabled_verified") is not True):
                raise ValueError()
            if p["stage"]=="analysis" and any(x["extraction_status"]!="extracted" for x in p["inputs"]["papers"]) and a.get("partial_text_authorized") is not True:
                raise ValueError()
            # A historical ledger cannot be repurposed even when its counters happen to fit.
            ledger = AttemptLedger(self.ledger_path, {"http_attempts": maximum})
            state = ledger.snapshot()
            if type(state.get("max_http_attempts")) is not int or any(state.get(k) != v for k,v in {"identity":a["approval_id"], "scope_key":p["scope_key"],
                    "stage":p["stage"], "max_http_attempts":maximum}.items()):
                raise ValueError()
        except (OSError, ValueError, KeyError, TypeError, DiscoveryError):
            raise ProcessingError("Stage approval/allowance is absent, invalid or outside this exact preview. No request was sent.") from None
        self.approval, self.ledger = a, ledger
        return a


class ScopedCache:
    """Durable validated responses; corrupt entries block rather than call again."""
    def __init__(self, store, scope):
        self.store, self.scope = store, scope

    def cached(self, key):
        record = self.store.get("pilot_http_cache", key, VERSION, self.scope)
        if record is None:
            return None
        if record.get("response_sha256") != signature(record.get("response")):
            raise ProcessingError("Scoped pilot cache changed; no replacement request is allowed.")
        return record["response"]

    def cache(self, key, value):
        old = self.cached(key)
        if old is not None and old != value:
            raise ProcessingError("A different scoped response already exists; it was preserved.")
        if old is None:
            self.store.put("pilot_http_cache", key, VERSION, self.scope,
                {"response":value, "response_sha256":signature(value)})


class Gate:
    def __init__(self, store, authority, recheck):
        self.store, self.authority, self.recheck = store, authority, recheck
        self.receipts = []
        self.approval_sha256=signature(authority.approval)
        a=authority.approval
        with closing(sqlite3.connect(store.path)) as db,db:
            old=db.execute("SELECT payload FROM artifacts WHERE kind='pilot_authority' AND paper_id=?",(a["approval_id"],)).fetchone()
            if old and json.loads(old[0]).get("approval_sha256")!=self.approval_sha256:
                raise ProcessingError("Previously recorded stage authorization changed; obtain a separate approval identity instead.")
            if not old:
                db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?)",("pilot_authority",a["approval_id"],VERSION,a["scope_key"],now(),
                    json.dumps({"approval_sha256":self.approval_sha256,"approval":a,"initial_used":authority.ledger.snapshot()["http_attempts"]})))
            self.initial_used=json.loads(old[0]).get("initial_used",0) if old else authority.ledger.snapshot()["http_attempts"]

    def reserve(self, wire):
        a = self.authority.check()
        if signature(a)!=self.approval_sha256:
            raise ProcessingError("Authorization changed during execution. No request was sent.")
        with closing(sqlite3.connect(self.store.path)) as db:
            rows=db.execute("SELECT payload FROM artifacts WHERE kind='pilot_request'").fetchall()
        prior=[json.loads(r[0]) for r in rows if json.loads(r[0]).get("approval_id")==a["approval_id"]]
        floor=self.initial_used+sum(not any(e.get("outcome")=="allowance_blocked" for e in self.store.events("pilot_request_outcome",p["receipt_id"])) for p in prior)
        if self.authority.ledger.snapshot()["http_attempts"]<floor:
            raise ProcessingError("Ledger rollback or an uncertain prior reservation was detected. Inspect history; no request was sent.")
        if self.recheck()["scope_key"] != self.authority.preview["scope_key"]:
            raise ProcessingError("Stage sources or inputs changed after approval; no request was sent.")
        key = signature([a["approval_id"], wire])
        record = {"receipt_id":key,"approval_id":a["approval_id"], "pilot_id":a["pilot_id"], "stage":a["stage"],
            "scope_key":a["scope_key"], "request_sha256":signature(wire), "reserved_at":now(),
            "state":"reserved_before_transmission", "simulated":self.authority.mocked}
        # INSERT, never REPLACE: even a crash or failed request consumes this identity.
        try:
            with closing(sqlite3.connect(self.store.path)) as db, db:
                db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?)", (
                    "pilot_request", key, VERSION, a["scope_key"], now(), json.dumps(record)))
        except sqlite3.IntegrityError:
            raise ProcessingError("This approved request already has a receipt; it will not be retried. Inspect or obtain separate authorization.") from None
        self.receipts.append(record)
        try:
            self.authority.ledger.consume("http_attempts")
            self.finish("allowance_reserved")
        except BaseException:
            self.finish("allowance_blocked")
            raise
        return key

    def finish(self, status, *, http_status=None):
        if not self.receipts:
            return
        row = {**self.receipts[-1],"outcome":status,"http_status":http_status,"at":now()}
        # The original reservation remains immutable; outcomes are append-only events.
        self.store.event("pilot_request_outcome",row["receipt_id"],row)


class BoundedTransport(Transport):
    """Reuse the ordinary transport with exact policy, durable receipts and one attempt."""
    def __init__(self, store, gate, policy, *, opener=None, validator=None):
        if gate.authority.mocked and opener is None:
            raise ProcessingError("Synthetic execution requires an injected offline provider.")
        self.gate, self.policy, self.additional_validator = gate, policy, validator
        self.active = None
        super().__init__(ScopedCache(store,gate.authority.preview["scope_key"]), live=True,
            max_requests=gate.authority.approval["max_http_attempts"], max_attempts=1,
            before_attempt=lambda: gate.reserve(self.active), stop_on_unavailable=True,
            opener=opener, timeout=60, sleep=(lambda seconds:None) if gate.authority.mocked else time.sleep)

    def request(self, url, *, params=None, headers=None, body=None, validator=None, rejected_response=None):
        self.policy(url, params, body)
        if body is not None and len(json.dumps(body).encode())>180_000:
            raise ProcessingError("Pilot model request exceeds 180 KB; checkpoints preserved without truncation.")
        self.active = {"url":url,"params":params or {},"body":body}
        def check(value):
            secrets=[str(v).removeprefix("Bearer ") for k,v in (headers or {}).items()
                if k.lower() in {"authorization","x-api-key","x-goog-api-key"} and len(str(v))>6]
            if any(secret in json.dumps(value) for secret in secrets):
                raise ProcessingError("Provider response failed credential protection; nothing was cached.")
            if self.additional_validator:
                self.additional_validator(value)
            if validator:
                validator(value)
        before = len(self.gate.receipts)
        try:
            options={"rejected_response":rejected_response} if rejected_response is not None else {}
            result = super().request(url,params=params,headers=headers,body=body,validator=check,**options)
        except BaseException as exc:
            if len(self.gate.receipts) > before:
                self.gate.finish("failed_or_interrupted",http_status=getattr(exc,"http_status",None))
            raise
        if len(self.gate.receipts) > before:
            self.gate.finish("response_validated")
        return result


class OperationSource:
    """Only existing documented source methods construct discovery HTTP requests."""
    def __init__(self, source, plan, store, scope):
        self.source, self.plan, self.store, self.scope = source, plan, store, scope

    def __getattr__(self, name):
        return getattr(self.source, name)

    def _call(self, name, args):
        from processing.records import paper_from_dict
        key = signature([self.source.name,name,[a.to_dict() if hasattr(a,"to_dict") else a for a in args]])
        previous = self.store.get("pilot_discovery_operation",key,VERSION,self.scope)
        if previous:
            if previous.get("output_sha256")!=signature([previous["papers"],previous["log"]]):
                raise ProcessingError("Saved discovery operation changed; no replacement request was made.")
            self.source.log.extend(previous["log"])
            return [paper_from_dict(p) for p in previous["papers"]]
        # The provider adapter alone gets a live operation window. No arbitrary
        # requests outside this planned method can pass its transport policy.
        self.source.transport.operation = (name,args)
        before = len(self.source.log)
        try:
            result = getattr(self.source,name)(*args)
            self.store.put("pilot_discovery_operation",key,VERSION,self.scope,
                {"papers":[p.to_dict() for p in result],"log":self.source.log[before:],
                    "output_sha256":signature([[p.to_dict() for p in result],self.source.log[before:]])})
            return result
        finally:
            self.source.transport.operation = None

    def search(self, query):
        return self._call("search",(query,))

    def search_ssrn(self, query):
        return self._call("search_ssrn",(query,))

    def related(self, paper, direction):
        return self._call("related",(paper,direction))
