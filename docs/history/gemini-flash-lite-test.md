# Isolated Gemini 3.5 Flash-Lite test

`python -m research.flash_lite_test` reuses the tested smoke infrastructure in
`research.model_test`, `research.model.JSONModel` and `discovery.transport.Transport`.
Its fixed model is `gemini-3.5-flash-lite`. It accepts no research content, model
override, ledger override or alternative endpoint. The shared JSON model client
and dashboard are unchanged.

## Compatible request configuration

Google lists structured-output support on the
[Gemini 3.5 Flash-Lite model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite).
Its [migration guide](https://ai.google.dev/gemini-api/docs/generate-content/whats-new-gemini-3.6)
specifies minimal thinking by default and removal of deprecated sampling controls.
This test leaves thinking at that documented default: it sends no
`thinkingBudget` or `thinkingConfig`. A small smoke-transport adapter omits
`temperature`, `topP` and `topK` before transmission. The shared model client
keeps its existing defaults for all other callers.

The entire request is fixed synthetic input asking for `{"result":"ok"}`.
`generationConfig` contains only `maxOutputTokens: 256`,
`responseMimeType: "application/json"`, and the minimal response schema. Local
validation additionally requires exactly the expected object, a normal `STOP`
completion, and no duplicate JSON keys. The expected body and exact model
endpoint are checked before reservation and transmission. No tools, search
grounding, files, PDFs, research quotations or database contents are included.

## Commands

From the repository root, use the existing external virtual environment:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m research.flash_lite_test preflight --env-file .env --confirm-free-tier-and-billing-disabled
& $researchPython -m unittest discover -s tests -p 'test_*_test.py' -v
```

Preflight reads the private key without displaying it, checks disabled paid
usage, `FREE_TIER_CONFIRMED=true`, independent account confirmation, the original
ledger and its lock, available allowance, receipt availability and request
construction. It performs no provider request, reservation or receipt write.
The researcher has independently confirmed the Research Pipeline project's free
tier with paid billing disabled; environment flags alone do not establish that.
Neither `.env` nor its configured model names are edited.

The live command below is for audit/reproducibility. It consumes the separate
Flash-Lite authorization; never rerun it or remove a receipt to repeat a request:

```powershell
& $researchPython -m research.flash_lite_test run-once --env-file .env --confirm-free-tier-and-billing-disabled --approve-gemini-3-5-flash-lite
```

The previous `--approve-one-synthetic-attempt` flag is not accepted by this
command. The original `research.model_test` command and its Gemini 2.5 Flash
receipt at `data/gemini-model-test/attempt.json` retain their existing guards.

## Receipts, budget and failures

The new authorization uses `data/gemini-flash-lite-test/attempt.json`. It is
created exclusively and flushed before `AttemptLedger.consume` durably reserves
one attempt, then the HTTP request is sent. That intent receipt is never rewritten
or removed. A separate `result.json` is written exclusively once with sanitized
status, requested/observed model, validation, cache status and before/after
counters. Either file blocks another invocation, including after failure.
An interruption before sending leaves the intent in place; inspect records
instead of automatically resending. Concurrent invocations cannot share it.

The ledger remains `data/technical-evaluation/live-budget.json`; limits remain
18 Gemini, 8 PDF and 8 metadata attempts. The transport enforces at most one HTTP
attempt, zero retries and no redirects. Fresh in-memory cache storage avoids
opening or changing research databases or historical caches/checkpoints. There
is no fallback or extra availability/model-list probe.

HTTP 503, 429, 403/access or unavailable model, 404, authentication, invalid JSON
or schema, timeout and network failures have sanitized categories. Keys and raw
provider error bodies are never logged. Failure retains the spent authorization.
Internal counters are distinct from Google's per-minute/day limits.

The focused mocks exercise both old and new commands, compatible request fields,
immutable/separate receipts, model-specific approval, free-tier checks, ledger
enforcement, malformed responses and single-attempt failures. Full Python tests:

```powershell
& $researchPython -m unittest discover -s tests -v
```

All isolated results stay under ignored `data/gemini-flash-lite-test/`. Connectivity
and minimal structured-output success cannot establish full-paper accuracy,
consolidation compatibility or synthesis reliability. Any real research test
requires separate authorization and fresh model-specific provenance.

## Observed result: November 4, 2026

The offline preflight and all 21 smoke-test mocks (9 Flash-Lite tests and 12
previous model tests) passed. The full Python regression suite passed all
314 tests before the authorized live request.

The single request returned **HTTP 200**, with requested and provider-reported
model both **`gemini-3.5-flash-lite`**. The returned `{"result":"ok"}` passed
structured JSON/schema validation. Exactly **one HTTP attempt**, **zero retries**,
and **no cache hit** were recorded. The request contained 588 bytes of synthetic
JSON; the output cap was 256 tokens and no thinking budget or sampling parameters
were sent.

The existing ledger changed from **14/18 to 15/18 Gemini attempts**, leaving
**3 internal attempts**. PDF and metadata counters remain **5/8** and **0/8**.
The previous Gemini 2.5 receipt was unchanged. Of 537 protected existing files,
536 were unchanged; only the required ledger reservation changed. Private
credentials, databases, PDFs, historical checkpoints and earlier results remain
unchanged. The new immutable intent receipt and separate result are preserved
under the ignored Flash-Lite test directory.

No errors occurred. Connectivity and this minimal structured-output contract are
confirmed. A bounded real research test is now a reasonable next step after
separate authorization; full-paper interpretation and cross-paper synthesis have
not been tested with this model. No additional provider request was made.
