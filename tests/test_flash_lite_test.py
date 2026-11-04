"""Separate Flash-Lite authorization, wire compatibility and immutable receipts."""

from contextlib import redirect_stdout, redirect_stderr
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
from research.flash_lite_test import main
from research.model import JSONModel
from research.model_test import (FLASH_LITE_PROFILE, LEGACY_PROFILE, LIMITS, SmokeProfile,
    SmokeTransport, expected_body, generate, main as legacy_main, preflight)
from test_model_test import HTTPResponse

MODEL = "gemini-3.5-flash-lite"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"


def reply(text='{"result":"ok"}', finish="STOP"):
    return {"modelVersion": MODEL, "candidates": [{"finishReason": finish, "content": {"parts": [{"text": text}]}}]}


class FlashLiteSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "data/technical-evaluation/live-budget.json"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"gemini_attempts": 14, "pdf_attempts": 5, "metadata_attempts": 0}))
        self.env = self.root / ".env"
        self.env.write_text("GEMINI_API_KEY=synthetic-private-key\nGEMINI_MODEL=gemini-existing\nGEMINI_ANALYSIS_MODEL=gemini-existing-analysis\nENABLE_PAID_API=false\nFREE_TIER_CONFIRMED=true\n")
        self.old = self.root / "data/gemini-model-test/attempt.json"
        self.old.parent.mkdir(parents=True)
        self.old.write_text('{"requested_model":"gemini-2.5-flash","http_status":404,"http_attempts":1}')
        self.old_bytes = self.old.read_bytes()
        self.receipt = self.root / "data/gemini-flash-lite-test/attempt.json"
        self.result = self.receipt.with_name("result.json")
        for context in (patch.dict(os.environ, {}, clear=True), patch("research.flash_lite_test.ROOT", self.root),
                        patch("research.model_test.ROOT", self.root),
                        patch("socket.socket.connect", side_effect=AssertionError("Only mocked provider calls permitted"))):
            context.start(); self.addCleanup(context.stop)

    def args(self, command="run-once"):
        return [command, "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled", "--approve-gemini-3-5-flash-lite"]

    def run_cli(self, opener=None, args=None):
        opener = opener if opener is not None else Mock(return_value=HTTPResponse(json.dumps(reply()).encode()))
        output = StringIO()
        with patch("research.model_test.build_opener", return_value=Mock(open=opener)), redirect_stdout(output):
            code = main(args or self.args())
        self.assertNotIn("synthetic-private-key", output.getvalue())
        self.assertEqual(self.old.read_bytes(), self.old_bytes)
        return code, json.loads(output.getvalue()), opener

    def test_preflight_readonly_with_previous_receipt_present(self):
        before = self.path.read_bytes(), self.env.read_bytes()
        code, report, opener = self.run_cli(args=self.args("preflight"))
        self.assertEqual(code, 0)
        self.assertEqual(report["requested_model"], MODEL)
        self.assertEqual(report["http_attempts"], 0)
        self.assertEqual(report["ledger_before"]["gemini_attempts"], 14)
        self.assertEqual(report["remaining_gemini_attempts"], 4)
        self.assertIsNone(report["thinking_budget"])
        self.assertTrue(report["sampling_parameters_omitted"])
        self.assertEqual(report["thinking_configuration"], "provider_default_minimal")
        self.assertEqual(before, (self.path.read_bytes(), self.env.read_bytes()))
        self.assertFalse(self.receipt.exists())
        self.assertFalse(self.result.exists())
        opener.assert_not_called()

    def test_success_uses_compatible_wire_request_and_one_durable_reservation(self):
        env = self.env.read_bytes()
        intent = []
        def opening(request, **kwargs):
            self.assertEqual(json.loads(self.path.read_text())["gemini_attempts"], 15)
            self.assertEqual(request.full_url, URL)
            intent.append(self.receipt.read_bytes())
            body = json.loads(request.data)
            config = body["generationConfig"]
            self.assertEqual(set(config), {"maxOutputTokens", "responseMimeType", "responseSchema"})
            self.assertEqual(config["maxOutputTokens"], 256)
            self.assertEqual(config["responseMimeType"], "application/json")
            self.assertEqual(config["responseSchema"]["required"], ["result"])
            self.assertEqual(json.loads(body["contents"][0]["parts"][0]["text"]), {"synthetic_test": "connectivity_and_structured_json_only"})
            self.assertNotIn("synthetic-private-key", request.data.decode())
            return HTTPResponse(json.dumps(reply()).encode())
        opener = Mock(side_effect=opening)
        code, report, _ = self.run_cli(opener)
        self.assertEqual(code, 0)
        self.assertTrue(report["structured_json_valid"])
        self.assertEqual(report["result"], {"result": "ok"})
        self.assertEqual(report["provider_reported_model"], MODEL)
        self.assertEqual(report["http_status"], 200)
        self.assertEqual(report["http_attempts"], 1)
        self.assertEqual(report["ledger_after"], {"gemini_attempts": 15, "pdf_attempts": 5, "metadata_attempts": 0})
        self.assertEqual(report["remaining_gemini_attempts"], 3)
        self.assertFalse(report["cache_hit"])
        self.assertEqual(self.receipt.read_bytes(), intent[0])
        self.assertEqual(json.loads(self.result.read_text()), report)
        self.assertEqual(self.env.read_bytes(), env)
        opener.assert_called_once()
        _, blocked, repeated = self.run_cli()
        self.assertEqual(blocked["status"], "precondition_failed")
        repeated.assert_not_called()
        self.assertEqual(self.receipt.read_bytes(), intent[0])

    def test_failures_consume_one_attempt_and_cannot_repeat(self):
        cases = [(HTTPError(URL, 503, "private", {}, BytesIO(b"private")), "http_503"),
                 (HTTPError(URL, 429, "private", {}, BytesIO(b"private")), "http_429"),
                 (HTTPError(URL, 403, "private", {}, BytesIO(b"private")), "http_403_access_or_model_unavailable"),
                 (HTTPError(URL, 404, "private", {}, BytesIO(b"private")), "http_404_model_not_found"),
                 (HTTPError(URL, 401, "private", {}, BytesIO(b"private")), "authentication_error"),
                 (TimeoutError(), "timeout"), (URLError("private DNS failure"), "network")]
        for error, expected in cases:
            with self.subTest(expected=expected):
                # Only disposable synthetic fixtures are reset between cases.
                self.receipt.unlink(missing_ok=True); self.result.unlink(missing_ok=True)
                self.path.write_text(json.dumps({"gemini_attempts": 14, "pdf_attempts": 5, "metadata_attempts": 0}))
                opener = Mock(side_effect=error)
                _, report, _ = self.run_cli(opener)
                self.assertEqual(report["error_category"], expected)
                self.assertEqual(report["http_attempts"], 1)
                self.assertEqual(report["ledger_after"]["gemini_attempts"], 15)
                self.assertFalse(report["structured_json_valid"])
                opener.assert_called_once()
                intent = self.receipt.read_bytes()
                _, blocked, repeated = self.run_cli()
                self.assertEqual(blocked["http_attempts"], 0)
                repeated.assert_not_called()
                self.assertEqual(self.receipt.read_bytes(), intent)

    def test_invalid_json_and_schema_are_rejected_without_retry(self):
        for raw in (b"bad JSON", json.dumps(reply('{"result":"wrong"}')).encode(),
                    json.dumps(reply('{"result":"ok","result":"ok"}')).encode(),
                    json.dumps(reply('{"result":"ok","extra":1}')).encode(),
                    json.dumps(reply(finish="MAX_TOKENS")).encode()):
            with self.subTest(raw=raw):
                self.receipt.unlink(missing_ok=True); self.result.unlink(missing_ok=True)
                self.path.write_text(json.dumps({"gemini_attempts": 14, "pdf_attempts": 5, "metadata_attempts": 0}))
                opener = Mock(return_value=HTTPResponse(raw))
                _, report, _ = self.run_cli(opener)
                self.assertEqual(report["error_category"], "invalid_json_or_schema")
                self.assertEqual(report["http_attempts"], 1)
                self.assertFalse(report["structured_json_valid"])
                opener.assert_called_once()

    def test_requires_model_specific_approval_and_independent_confirmation(self):
        for flag in ("--approve-gemini-3-5-flash-lite", "--confirm-free-tier-and-billing-disabled"):
            args = self.args(); args.remove(flag)
            _, report, opener = self.run_cli(args=args)
            self.assertEqual(report["http_attempts"], 0)
            opener.assert_not_called()
        # The prior generic authorization flag is not accepted by this command.
        args = self.args(); args[-1] = "--approve-one-synthetic-attempt"
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            main(args)
        self.assertFalse(self.receipt.exists())

    def test_budget_configuration_and_locked_or_missing_ledger_block_before_send(self):
        for counter in (18, 19, True):
            self.path.write_text(json.dumps({"gemini_attempts": counter, "pdf_attempts": 5, "metadata_attempts": 0}))
            _, report, opener = self.run_cli()
            self.assertEqual(report["http_attempts"], 0)
            opener.assert_not_called()
        self.path.write_text(json.dumps({"gemini_attempts": 14, "pdf_attempts": 5, "metadata_attempts": 0}))
        for env in ({"ENABLE_PAID_API": "true"}, {"FREE_TIER_CONFIRMED": "false"}, {"GEMINI_API_KEY": ""}):
            with patch.dict(os.environ, env):
                _, report, opener = self.run_cli()
                self.assertEqual(report["http_attempts"], 0)
                opener.assert_not_called()
        lock = self.path.with_name(self.path.name + ".lock"); lock.touch()
        _, report, opener = self.run_cli()
        self.assertEqual(report["http_attempts"], 0); opener.assert_not_called()
        lock.unlink(); self.path.unlink()
        _, report, opener = self.run_cli()
        self.assertEqual(report["http_attempts"], 0); opener.assert_not_called()
        self.assertFalse(self.receipt.exists())

    def test_final_result_alone_also_blocks_new_invocation(self):
        self.result.parent.mkdir(parents=True)
        self.result.write_text('{"status":"already used"}')
        _, report, opener = self.run_cli()
        self.assertEqual(report["http_attempts"], 0)
        opener.assert_not_called()
        self.assertFalse(self.receipt.exists())

    def test_legacy_command_still_respects_its_original_receipt(self):
        output = StringIO()
        with redirect_stdout(output), patch("research.model_test.build_opener") as opener:
            code = legacy_main(["run-once", "--env-file", str(self.env), "--confirm-free-tier-and-billing-disabled", "--approve-one-synthetic-attempt"])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue())["http_attempts"], 0)
        opener.assert_not_called()
        self.assertEqual(self.old.read_bytes(), self.old_bytes)
        self.assertFalse(self.receipt.exists())

    def test_strict_payload_endpoint_and_budget_cannot_be_overridden(self):
        os.environ["ENABLE_PAID_API"] = "false"
        opener = Mock(return_value=HTTPResponse(json.dumps(reply()).encode()))
        transport = SmokeTransport(AttemptLedger(self.path, LIMITS), self.receipt, "synthetic-private-key", opener=opener, profile=FLASH_LITE_PROFILE)
        original = expected_body("synthetic-private-key", profile=FLASH_LITE_PROFILE)
        changed = deepcopy(original); changed["contents"][0]["parts"][0]["text"] = '"research content forbidden"'
        for url, body in ((URL, changed), (URL.replace(MODEL, "gemini-other"), original), ("https://api.openalex.org/works", original)):
            with self.assertRaises(ProcessingError):
                transport.request(url, headers={"x-goog-api-key": "synthetic-private-key"}, body=body)
        opener.assert_not_called()
        client = JSONModel(transport, "synthetic-private-key", MODEL, approved=True, sharing_authorized=True, free_tier_confirmed=True)
        generate(client, profile=FLASH_LITE_PROFILE)
        with self.assertRaises(ProcessingError):
            generate(client, profile=FLASH_LITE_PROFILE)
        opener.assert_called_once()
        self.assertEqual(transport.max_attempts, 1)
        self.assertEqual(transport.max_requests, 1)
        other = SmokeProfile("gemini-other", "elsewhere", "--approve", None)
        with self.assertRaises(ProcessingError):
            preflight(self.env, independent_free_confirmation=True, profile=other, root=self.root)
        self.assertEqual(LEGACY_PROFILE.thinking_budget, 0)


if __name__ == "__main__":
    unittest.main()
