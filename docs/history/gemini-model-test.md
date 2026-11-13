# Isolated Gemini 2.5 Flash test

`python -m research.model_test` exercises the existing `research.model.JSONModel`
and `discovery.transport.Transport`. It accepts no research input and fixes the
model to `gemini-2.5-flash`. No paper-processing, consolidation, synthesis,
metadata, frontend or download workflow is invoked.

The request contains only a fixed synthetic marker and an instruction to return
`{"result":"ok"}`. The existing JSON schema mechanism constrains the result;
local validation additionally requires exactly that object, a normal `STOP`
completion, and no duplicate JSON keys. Output is capped at 256 tokens, with
thinking disabled for this simple connectivity check. Google documents disabling
Gemini 2.5 Flash thinking with `thinkingBudget: 0` in its
[thinking configuration guide](https://ai.google.dev/gemini-api/docs/generate-content/thinking?hl=en).

The shared JSON client now accepts optional output-token and thinking budgets.
Existing callers keep their original defaults. Only this isolated command passes
the small limits; `.env`, `GEMINI_MODEL`, `GEMINI_ANALYSIS_MODEL` and historical
checkpoint compatibility remain unchanged.

## Offline preflight

Run from the repository root in the existing external virtual environment:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m research.model_test preflight --env-file .env --confirm-free-tier-and-billing-disabled
& $researchPython -m unittest discover -s tests -p test_model_test.py -v
```

Preflight loads the existing credential privately using the project's environment
loader and checks disabled paid usage, `FREE_TIER_CONFIRMED=true`, explicit
independent account confirmation, the existing ledger, remaining allowance, its
lock and the one-shot receipt. It makes no network request or ledger reservation.
Environment flags alone do not establish provider billing state; the researcher
must have independently checked the account/model free-tier access.

## Authorized single live attempt

This command is recorded for reproducibility. Once its one-shot receipt exists,
the current authorization is consumed and the command refuses another execution.
Do not delete the receipt or repeat a request after failure.

```powershell
& $researchPython -m research.model_test run-once --env-file .env --confirm-free-tier-and-billing-disabled --approve-one-synthetic-attempt
```

The exact endpoint and entire synthetic body are checked before any request.
`max_requests=1` and `max_attempts=1` enforce one HTTP attempt with zero retries.
Redirects are disabled. No model fallback, alternate endpoint or model-list
request is allowed. Cache storage is fresh in-memory storage for this invocation;
no research database or historical model cache is opened.

Immediately before sending, an exclusive, flushed receipt is created at
`data/gemini-model-test/attempt.json`, then the existing `AttemptLedger.consume`
durably reserves one Gemini attempt. The ledger is fixed to
`data/technical-evaluation/live-budget.json`, with the existing limits of
18 Gemini, 8 PDF and 8 metadata attempts. There is no limit/ledger override or
reset operation. Concurrent invocations cannot acquire the same receipt.
If the process stops between intent, reservation and sending, the receipt remains
and prevents an automatic resend; inspect it and the ledger rather than retrying.

The final receipt/stdout records requested and observed model, HTTP status,
schema validation, attempts, cache status, and before/after counters. It excludes
the API key and raw provider response/error bodies. Failures distinguish HTTP
503, 429, 403/access or unavailable model, 404, authentication (including invalid
API-key metadata), invalid/incomplete JSON/schema, timeout and other network
errors. A 403 alone does not establish whether the cause is model availability
or project access. Failed network attempts still consume their reservation.

## Scope of the result

A successful response demonstrates connectivity and this minimal structured
output only. Real full-paper accuracy, long outputs, evidence attribution,
multi-segment consolidation and cross-paper synthesis require separate tests
and explicit authorization. This command cannot consolidate earlier checkpoints
with the test model. The internal ledger is independent of Google's daily quota.

All smoke-test records stay under ignored `data/gemini-model-test/`; private data
and credentials are never committed. Focused tests mock all HTTP responses and
block actual sockets. Full regression tests can be run with:

```powershell
& $researchPython -m unittest discover -s tests -v
```

## Observed result: November 4, 2026

The researcher independently confirmed the Research Pipeline project had free
billing tier, paid billing disabled and Gemini 2.5 Flash quotas visible in AI
Studio. Offline preflight passed; all 12 focused mocked tests and all 305 Python
regression tests passed before the authorized live request.

The exact `gemini-2.5-flash:generateContent` request returned **HTTP 404**. There
was no successful model output or provider-reported model version, and no
structured JSON result could be validated. The recorded category is
`http_404_model_not_found`; this test does not determine the underlying reason
for the model/endpoint being unavailable despite its AI Studio listing.

Exactly **one HTTP attempt**, **zero retries**, **no cache hit**. The original
ledger changed from **13/18 to 14/18 Gemini attempts**, leaving **4**. PDF attempts
remain **5/8** and metadata attempts **0/8**. No second request, alternate model,
model-list probe or research workflow was run. The isolated receipt blocks a
repeat. The private `.env`, databases, PDFs and historical checkpoints were
checked unchanged; of 534 protected files, only the required ledger changed.

This result does not establish usable access to Gemini 2.5 Flash or readiness
for a larger research test. Any further connectivity investigation or real-paper
test requires separate authorization. Provider-side quotas and the internal
remaining allowance are different limits.
