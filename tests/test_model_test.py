"""One-shot smoke command tests; all HTTP responses are mocked and synthetic."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from discovery.budget import AttemptLedger
from processing.records import ProcessingError
from research.model import JSONModel
from research.model_test import LIMITS, MODEL, URL, SmokeTransport, expected_body, generate, main


def response(value='{"result":"ok"}', *, finish="STOP"):
    return {"modelVersion": MODEL, "candidates": [{"finishReason": finish, "content": {"parts": [{"text": value}]}}]}


class HTTPResponse(BytesIO):
    def getcode(self):
        return 200


class ModelSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "data/technical-evaluation/live-budget.json"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"gemini_attempts": 13, "pdf_attempts": 5, "metadata_attempts": 0}))
        self.env = self.root / ".env"
        self.env.write_text("GEMINI_API_KEY=synthetic-smoke-key\nGEMINI_MODEL=gemini-existing-alias\nGEMINI_ANALYSIS_MODEL=gemini-unchanged-analysis\nENABLE_PAID_API=false\nFREE_TIER_CONFIRMED=true\n")
        self.receipt = self.root / "data/gemini-model-test/attempt.json"
        for context in (patch.dict(os.environ, {}, clear=True), patch("research.model_test.ROOT", self.root),
                        patch("socket.socket.connect", side_effect=AssertionError("No live requests in tests"))):
            context.start(); self.addCleanup(context.stop)

    def args(self, command="run-once"):
        return [command, "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled", "--approve-one-synthetic-attempt"]

    def run_cli(self, opener=None, args=None):
        opener = opener if opener is not None else Mock(return_value=HTTPResponse(json.dumps(response()).encode()))
        output = StringIO()
        with patch("research.model_test.build_opener", return_value=Mock(open=opener)), redirect_stdout(output):
            code = main(args or self.args())
        self.assertNotIn("synthetic-smoke-key", output.getvalue())
        return code, json.loads(output.getvalue()), opener

    def test_offline_preflight_does_not_reserve_or_call_http_or_change_models(self):
        before, env = self.path.read_bytes(), self.env.read_bytes()
        code, result, opener = self.run_cli(args=self.args("preflight"))
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "preflight_passed")
        self.assertEqual(result["ledger_before"]["gemini_attempts"], 13)
        self.assertEqual(result["remaining_gemini_attempts"], 5)
        self.assertEqual(result["http_attempts"], 0)
        opener.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.env.read_bytes(), env)
        self.assertFalse(self.receipt.exists())
        self.assertEqual(os.environ["GEMINI_MODEL"], "gemini-existing-alias")
        self.assertEqual(os.environ["GEMINI_ANALYSIS_MODEL"], "gemini-unchanged-analysis")

    def test_success_exact_request_one_reservation_before_send_and_no_cache(self):
        original_env = self.env.read_bytes()
        def opening(request, **kwargs):
            self.assertEqual(json.loads(self.path.read_text())["gemini_attempts"], 14)
            self.assertEqual(json.loads(self.receipt.read_text())["status"], "attempt_intent")
            self.assertEqual(request.full_url, URL)
            body = json.loads(request.data)
            self.assertEqual(json.loads(body["contents"][0]["parts"][0]["text"]), {"synthetic_test": "connectivity_and_structured_json_only"})
            self.assertNotIn("synthetic-smoke-key", request.data.decode())
            self.assertEqual(body["generationConfig"]["maxOutputTokens"], 256)
            self.assertEqual(body["generationConfig"]["thinkingConfig"], {"thinkingBudget": 0})
            return HTTPResponse(json.dumps(response()).encode())
        opener = Mock(side_effect=opening)
        code, result, _ = self.run_cli(opener)
        self.assertEqual(code, 0)
        self.assertEqual(result["result"], {"result": "ok"})
        self.assertTrue(result["structured_json_valid"])
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["provider_reported_model"], MODEL)
        self.assertEqual(result["http_attempts"], 1)
        self.assertFalse(result["cache_hit"])
        self.assertEqual(result["ledger_after"], {"gemini_attempts": 14, "pdf_attempts": 5, "metadata_attempts": 0})
        self.assertEqual(result["remaining_gemini_attempts"], 4)
        opener.assert_called_once()
        self.assertEqual(self.env.read_bytes(), original_env)
        self.assertEqual(json.loads(self.receipt.read_text()), result)

    def test_503_no_retries_then_persistent_guard_blocks_second_invocation(self):
        opener = Mock(side_effect=HTTPError(URL, 503, "private provider body", {}, BytesIO(b"private response")))
        code, result, _ = self.run_cli(opener)
        self.assertEqual(code, 2)
        self.assertEqual(result["error_category"], "http_503")
        self.assertEqual(result["http_attempts"], 1)
        opener.assert_called_once()
        code, blocked, second = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(blocked["status"], "precondition_failed")
        second.assert_not_called()
        self.assertEqual(json.loads(self.path.read_text())["gemini_attempts"], 14)
        self.assertEqual(json.loads(self.receipt.read_text()), result)

    def test_http_failure_categories_no_body_leaks_and_no_retries(self):
        for status, expected in [(429, "http_429"), (403, "http_403_access_or_model_unavailable"),
                                 (404, "http_404_model_not_found"), (401, "authentication_error"), (500, "provider_unavailable")]:
            with self.subTest(status=status):
                self.receipt.unlink(missing_ok=True)
                self.path.write_text(json.dumps({"gemini_attempts": 13, "pdf_attempts": 5, "metadata_attempts": 0}))
                opener = Mock(side_effect=HTTPError(URL, status, "private", {}, BytesIO(b"do not log this response")))
                code, result, _ = self.run_cli(opener)
                self.assertEqual(code, 2)
                self.assertEqual(result["error_category"], expected)
                self.assertEqual(result["http_status"], status)
                self.assertEqual(result["http_attempts"], 1)
                self.assertNotIn("do not log", json.dumps(result))
                opener.assert_called_once()

    def test_invalid_api_key_http400_is_distinct_from_access_failure(self):
        raw = json.dumps({"error": {"message": "private invalid key", "details": [{"reason": "API_KEY_INVALID"}]}}).encode()
        opener = Mock(side_effect=HTTPError(URL, 400, "private", {}, BytesIO(raw)))
        code, result, _ = self.run_cli(opener)
        self.assertEqual(code, 2)
        self.assertEqual(result["error_category"], "authentication_error")
        self.assertEqual(result["http_status"], 400)

    def test_timeout_and_network_categories_are_distinct(self):
        for error, expected in [(TimeoutError(), "timeout"), (URLError(TimeoutError()), "timeout"), (URLError("private DNS failure"), "network")]:
            with self.subTest(expected=expected):
                self.receipt.unlink(missing_ok=True)
                self.path.write_text(json.dumps({"gemini_attempts": 13, "pdf_attempts": 5, "metadata_attempts": 0}))
                opener = Mock(side_effect=error)
                _, result, _ = self.run_cli(opener)
                self.assertEqual(result["error_category"], expected)
                self.assertEqual(result["http_attempts"], 1)
                self.assertIsNone(result["http_status"])
                opener.assert_called_once()

    def test_invalid_json_schema_incomplete_and_duplicate_keys_never_cached(self):
        replies = [b"not JSON", json.dumps(response("not JSON")).encode(),
                   json.dumps(response('{"result":"wrong"}')).encode(),
                   json.dumps(response('{"result":"ok","extra":true}')).encode(),
                   json.dumps(response('{"result":"ok","result":"ok"}')).encode(),
                   json.dumps(response(finish="MAX_TOKENS")).encode(),
                   json.dumps(response('synthetic-smoke-key')).encode()]
        for raw in replies:
            with self.subTest(raw=raw):
                self.receipt.unlink(missing_ok=True)
                self.path.write_text(json.dumps({"gemini_attempts": 13, "pdf_attempts": 5, "metadata_attempts": 0}))
                opener = Mock(return_value=HTTPResponse(raw))
                _, result, _ = self.run_cli(opener)
                self.assertEqual(result["error_category"], "invalid_json_or_schema")
                self.assertFalse(result["structured_json_valid"])
                self.assertFalse(result["cache_hit"])
                self.assertEqual(result["http_attempts"], 1)
                opener.assert_called_once()

    def test_missing_approval_or_free_confirmation_never_sends(self):
        for flag in ("--approve-one-synthetic-attempt", "--confirm-free-tier-and-billing-disabled"):
            args = self.args(); args.remove(flag)
            _, result, opener = self.run_cli(args=args)
            self.assertEqual(result["http_attempts"], 0)
            opener.assert_not_called()
        self.assertFalse(self.receipt.exists())

    def test_environment_flags_do_not_override_disabled_paid_and_free_checks(self):
        for name, value in (("ENABLE_PAID_API", "true"), ("FREE_TIER_CONFIRMED", "false"), ("GEMINI_API_KEY", "")):
            with self.subTest(name=name), patch.dict(os.environ, {name: value}):
                _, result, opener = self.run_cli(args=self.args("preflight"))
                self.assertEqual(result["status"], "precondition_failed")
                opener.assert_not_called()
        self.assertFalse(self.receipt.exists())

    def test_exhausted_missing_malformed_or_locked_ledger_blocks_send(self):
        original = self.path.read_bytes()
        for condition in ("exhausted", "missing", "malformed", "locked"):
            with self.subTest(condition=condition):
                self.path.write_bytes(original)
                lock = self.path.with_name(self.path.name + ".lock")
                if condition == "missing": self.path.unlink()
                if condition == "malformed": self.path.write_text('{"gemini_attempts":true}')
                if condition == "exhausted": self.path.write_text(json.dumps({"gemini_attempts": 18, "pdf_attempts": 5, "metadata_attempts": 0}))
                if condition == "locked": lock.touch()
                _, result, opener = self.run_cli()
                self.assertEqual(result["http_attempts"], 0)
                opener.assert_not_called()
                lock.unlink(missing_ok=True)
        self.assertFalse(self.receipt.exists())

    def test_transport_refuses_changed_payload_endpoint_and_second_request(self):
        os.environ["ENABLE_PAID_API"] = "false"
        ledger = AttemptLedger(self.path, LIMITS)
        opener = Mock(return_value=HTTPResponse(json.dumps(response()).encode()))
        transport = SmokeTransport(ledger, self.receipt, "synthetic-smoke-key", opener=opener)
        body = expected_body("synthetic-smoke-key")
        changed = deepcopy(body); changed["contents"][0]["parts"][0]["text"] = '"PRIVATE RESEARCH TEXT"'
        for url, candidate in ((URL, changed), (URL.replace(MODEL, "gemini-other"), body), ("https://api.openalex.org/works", body)):
            with self.assertRaises(ProcessingError):
                transport.request(url, headers={"x-goog-api-key": "synthetic-smoke-key"}, body=candidate)
        opener.assert_not_called()
        model = JSONModel(transport, "synthetic-smoke-key", MODEL, approved=True, sharing_authorized=True, free_tier_confirmed=True)
        generate(model)
        with self.assertRaises(ProcessingError):
            generate(model)
        opener.assert_called_once()

    def test_receipt_race_preserves_other_invocation_record_and_sends_nothing(self):
        os.environ["ENABLE_PAID_API"] = "false"
        transport = SmokeTransport(AttemptLedger(self.path, LIMITS), self.receipt, "synthetic-smoke-key", opener=Mock())
        self.receipt.parent.mkdir(parents=True)
        self.receipt.write_text('{"status":"owned by other invocation"}')
        with self.assertRaises(FileExistsError):
            generate(JSONModel(transport, "synthetic-smoke-key", MODEL, approved=True, sharing_authorized=True, free_tier_confirmed=True))
        self.assertFalse(transport.owns_receipt)
        self.assertEqual(transport.requests, 0)
        transport.http_opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
