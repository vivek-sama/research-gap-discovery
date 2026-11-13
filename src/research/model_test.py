"""One synthetic Gemini 2.5 Flash request, using the original fixed ledger."""

import argparse
from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.request import build_opener

from discovery.budget import AttemptLedger
from discovery.models import DiscoveryError
from discovery.transport import NoRedirects, Transport
from processing.records import ProcessingError, now
from .config import load_environment
from .consolidation import LIMITS
from .model import JSONModel

ROOT = Path(__file__).resolve().parents[2]
MODEL = "gemini-2.5-flash"
VERSION = "synthetic-connectivity-test-v1"
INSTRUCTION = 'Synthetic connectivity test only. Return exactly {"result":"ok"}.'
PAYLOAD = {"synthetic_test": "connectivity_and_structured_json_only"}
SCHEMA = {"type": "OBJECT", "properties": {"result": {"type": "STRING", "enum": ["ok"]}}, "required": ["result"]}
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"


@dataclass(frozen=True)
class SmokeProfile:
    model: str
    directory: str
    approval_flag: str
    thinking_budget: int | None
    omit_sampling: bool = False
    immutable_receipt: bool = False


LEGACY_PROFILE = SmokeProfile(MODEL, "gemini-model-test", "--approve-one-synthetic-attempt", 0)
FLASH_LITE_PROFILE = SmokeProfile("gemini-3.5-flash-lite", "gemini-flash-lite-test",
    "--approve-gemini-3-5-flash-lite", None, omit_sampling=True, immutable_receipt=True)


class MemoryCache:
    """Fresh per invocation; never reads or writes any research database."""
    def __init__(self):
        self.values = {}

    def cached(self, key):
        return self.values.get(key)

    def cache(self, key, payload):
        self.values[key] = payload


def generate(client, *, profile=LEGACY_PROFILE):
    return client.generate(VERSION, INSTRUCTION, deepcopy(PAYLOAD), deepcopy(SCHEMA),
                           max_output_tokens=256, thinking_budget=profile.thinking_budget)


def validate_value(value):
    if not isinstance(value, dict) or set(value) != {"result"} or value["result"] != "ok":
        raise ProcessingError("Synthetic result failed the exact JSON schema/value check.")


def parse_response(response, api_key):
    def pairs(entries):
        result = {}
        for key, value in entries:
            if key in result:
                raise ValueError()
            result[key] = value
        return result
    try:
        candidates = response["candidates"]
        if len(candidates) != 1 or candidates[0].get("finishReason") != "STOP":
            raise ValueError()
        text = "".join(p["text"] for p in candidates[0]["content"]["parts"] if "text" in p and not p.get("thought"))
        if api_key in text:
            raise ValueError()
        value = json.loads(text, object_pairs_hook=pairs)
        validate_value(value)
        return value
    except (TypeError, KeyError, IndexError, ValueError, AttributeError, RecursionError):
        raise ProcessingError("Synthetic response contains invalid JSON, duplicate keys, or incomplete structured output.") from None


def expected_body(api_key, *, profile=LEGACY_PROFILE):
    class Preview:
        def request(self, url, *, headers, body):
            self.body = body
            return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"result":"ok"}'}]}}]}
    preview = Preview()
    generate(JSONModel(preview, api_key, profile.model, approved=True, sharing_authorized=True, free_tier_confirmed=True), profile=profile)
    return preview.body


def wire_body(body, profile):
    """Test-only compatibility adapter; the shared model client stays unchanged."""
    result = deepcopy(body)
    if profile.omit_sampling:
        for field in ("temperature", "topP", "topK"):
            result["generationConfig"].pop(field, None)
    return result


class SmokeTransport(Transport):
    def __init__(self, ledger, receipt, api_key, *, opener=None, profile=LEGACY_PROFILE):
        self.ledger, self.receipt, self.api_key = ledger, receipt, api_key
        self.profile = profile
        self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{profile.model}:generateContent"
        self.http_status = None
        self.provider_model = None
        self.authentication_error = False
        self.owns_receipt = False
        self.expected = expected_body(api_key, profile=profile)
        self.http_opener = opener or build_opener(NoRedirects()).open
        super().__init__(MemoryCache(), live=True, max_requests=1, max_attempts=1, timeout=30,
                         stop_on_unavailable=True, before_attempt=self.reserve, opener=self.open_once)

    def reserve(self):
        # The exclusive receipt also blocks concurrent invocations. Leave it in
        # place after any error: another live test needs separate authorization.
        self.receipt.parent.mkdir(parents=True, exist_ok=True)
        with self.receipt.open("x", encoding="utf-8") as file:
            self.owns_receipt = True
            json.dump({"status": "attempt_intent", "requested_model": self.profile.model, "created_at": now()}, file)
            file.flush()
            os.fsync(file.fileno())
        self.ledger.consume("gemini_attempts")

    def open_once(self, request, **kwargs):
        try:
            response = self.http_opener(request, **kwargs)
            self.http_status = response.getcode()
            return response
        except HTTPError as exc:
            self.http_status = exc.code
            # Inspect bounded error metadata only to distinguish invalid keys.
            # Never log/store provider error bodies, which may echo input.
            try:
                error = json.loads(exc.read(16384)).get("error", {})
                reasons = [d.get("reason") for d in error.get("details", []) if isinstance(d, dict)]
                self.authentication_error = (exc.code == 401 or error.get("status") == "UNAUTHENTICATED"
                    or any(r in {"API_KEY_INVALID", "API_KEY_EXPIRED"} for r in reasons)
                    or "api key not valid" in str(error.get("message", "")).lower())
            except (ValueError, TypeError, AttributeError, OSError):
                self.authentication_error = exc.code == 401
            raise

    def request(self, url, *, params=None, headers=None, body=None, validator=None):
        if url != self.url or params or body != self.expected or headers != {"x-goog-api-key": self.api_key}:
            raise ProcessingError(f"Only the fixed synthetic request to {self.profile.model} is authorized.")
        if self.requests:
            raise ProcessingError("The single synthetic HTTP attempt has already been used; no retry is allowed.")
        def check(response):
            model = response.get("modelVersion")
            self.provider_model = model if isinstance(model, str) and self.api_key not in model and re.fullmatch(r"gemini-[\w.\-]{1,100}", model, re.ASCII) else None
            parse_response(response, self.api_key)
        return super().request(url, headers=headers, body=wire_body(body, self.profile), validator=check)


def preflight(env_file, *, independent_free_confirmation, profile=LEGACY_PROFILE, root=None):
    root = ROOT if root is None else root
    if profile not in (LEGACY_PROFILE, FLASH_LITE_PROFILE):
        raise ProcessingError("Only the fixed, separately authorized smoke-test profiles are supported.")
    load_environment(env_file)
    if (not os.getenv("GEMINI_API_KEY", "").strip()
            or os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}
            or os.getenv("FREE_TIER_CONFIRMED", "false").lower() != "true"
            or not independent_free_confirmation):
        raise ProcessingError("A private API key, disabled paid usage, FREE_TIER_CONFIRMED=true and independent free-tier/billing confirmation are required.")
    ledger = AttemptLedger(root / "data/technical-evaluation/live-budget.json", LIMITS)
    snapshot = ledger.snapshot()
    receipt = root / "data" / profile.directory / "attempt.json"
    if receipt.exists() or (profile.immutable_receipt and receipt.with_name("result.json").exists()):
        raise ProcessingError("This isolated test already has an attempt record. No additional live request is authorized.")
    if ledger.path.with_name(ledger.path.name + ".lock").exists():
        raise ProcessingError("The original ledger is locked; no request was sent.")
    if snapshot["gemini_attempts"] >= LIMITS["gemini_attempts"]:
        raise ProcessingError("The original Gemini allowance is exhausted; no request was sent.")
    body = wire_body(expected_body(os.environ["GEMINI_API_KEY"], profile=profile), profile)
    return ledger, receipt, {"status": "preflight_passed", "requested_model": profile.model, "synthetic_only": True,
        "http_attempts": 0, "max_http_attempts": 1, "retries": 0, "cache_hit": False,
        "paid_usage_disabled": True, "independent_free_tier_confirmation": True,
        "request_body_bytes": len(json.dumps(body).encode()), "max_output_tokens": 256, "thinking_budget": profile.thinking_budget,
        "thinking_configuration": "provider_default_minimal" if profile == FLASH_LITE_PROFILE else "budget_zero",
        "sampling_parameters_omitted": profile.omit_sampling,
        "ledger_before": {k: snapshot[k] for k in LIMITS}, "remaining_gemini_attempts": LIMITS["gemini_attempts"] - snapshot["gemini_attempts"]}


def failure_category(exc, transport):
    if transport.authentication_error or transport.http_status == 401:
        return "authentication_error"
    return {503: "http_503", 429: "http_429", 403: "http_403_access_or_model_unavailable", 404: "http_404_model_not_found"}.get(
        transport.http_status, "invalid_json_or_schema" if isinstance(exc, ProcessingError) or getattr(exc, "code", None) == "invalid_json"
        else getattr(exc, "code", "local_failure"))


def main(argv=None, *, profile=LEGACY_PROFILE, root=None):
    root = ROOT if root is None else root
    parser = argparse.ArgumentParser(description=f"One fixed synthetic request to {profile.model}, using the original durable ledger.")
    parser.add_argument("command", choices=("preflight", "run-once"))
    parser.add_argument("--env-file", type=Path, default=root / ".env")
    parser.add_argument("--confirm-free-tier-and-billing-disabled", action="store_true")
    parser.add_argument(profile.approval_flag, dest="approve_one_synthetic_attempt", action="store_true")
    args = parser.parse_args(argv)
    try:
        ledger, receipt, report = preflight(args.env_file, independent_free_confirmation=args.confirm_free_tier_and_billing_disabled,
                                           profile=profile, root=root)
        if args.command == "preflight":
            print(json.dumps(report, indent=2))
            return 0
        if not args.approve_one_synthetic_attempt:
            raise ProcessingError("Explicit approval of one synthetic provider submission is required.")
        transport = SmokeTransport(ledger, receipt, os.environ["GEMINI_API_KEY"], profile=profile)
        report.update(status="failed", structured_json_valid=False, provider_reported_model=None, http_status=None)
        try:
            value = generate(JSONModel(transport, os.environ["GEMINI_API_KEY"], profile.model,
                approved=True, sharing_authorized=True, free_tier_confirmed=True), profile=profile)
            validate_value(value)
            report.update(status="success", structured_json_valid=True, result=value)
        except (DiscoveryError, ProcessingError, OSError, ValueError, TypeError):
            exc = sys.exception()
            report["error_category"] = failure_category(exc, transport)
        after = ledger.snapshot()
        report.update(http_attempts=transport.requests, http_status=transport.http_status,
                      provider_reported_model=transport.provider_model, cache_hit=transport.cache_hits > 0,
                      ledger_after={k: after[k] for k in LIMITS},
                      remaining_gemini_attempts=LIMITS["gemini_attempts"] - after["gemini_attempts"], created_at=now())
        if transport.owns_receipt:
            if profile.immutable_receipt:
                with receipt.with_name("result.json").open("x", encoding="utf-8") as file:
                    json.dump(report, file, indent=2)
                    file.flush()
                    os.fsync(file.fileno())
            else:
                temporary = receipt.with_suffix(".tmp")
                temporary.write_text(json.dumps(report, indent=2), encoding="utf-8")
                temporary.replace(receipt)
        print(json.dumps(report, indent=2))
        return 0 if report["status"] == "success" else 2
    except (ProcessingError, DiscoveryError) as exc:
        print(json.dumps({"status": "precondition_failed", "http_attempts": 0, "error": str(exc)}))
    except (OSError, ValueError, TypeError, KeyError):
        print(json.dumps({"status": "stopped", "error": "Invalid local configuration or unavailable isolated storage. Inspect the attempt record and ledger; do not retry."}))
    return 2


if __name__ == "__main__":
    sys.exit(main())
