# Exploratory cross-paper research

**Historical v1 preparation guide.** After this preparation milestone, the
researcher ran the separately authorized v1 attempt: HTTP 200, one attempt,
local `invalid_json_or_schema`, no accepted synthesis or report. The ledger is
now 16/18. The original receipt and result are immutable; the live command below
is spent and must not be repeated. The original schema, instructions and input
key remain preserved. See [synthesis reliability](synthesis-reliability.md) for
the current offline v2 preparation and diagnostics. Historical counts and
"unexecuted" statements below describe the earlier preparation milestone only.

This stage compares four **persisted external ChatGPT-assisted drafts** without
requiring individual-paper approval first. It does not change `usable_analysis()`,
trusted synthesis, existing review contracts, historical checkpoints or the
dashboard. It never promotes external drafts into completed Gemini paper analyses.

Every result is labeled:

**AI-assisted exploratory research — pending researcher review and literature verification.**

## Source and output contracts

`analysis.exploratory.build_catalog` reads the existing benchmark SQLite store
through `ReadOnlyStore` and uses `external_source` to verify immutable PDF and
extraction lineage. It checks manifest identity, acquisition status, actual PDF
SHA-256, physical page count, extraction mappings, original claim IDs and every
selected quotation on its physical page. Evidence IDs, original quote text and
physical page numbering are preserved. Invalid/quarantined interpretations are
excluded; changed or mismatched sources stop preparation. Partial extraction and
author-attribution warnings stay visible.

The bounded input contains structured objectives, findings, limitations, future
research and candidate questions, plus one catalog of the located quotations.
It excludes full PDF text, quarantined quotations, external draft cross-paper
directions and user approval flags. Original artifacts are never modified.

The Gemini schema asks for all four paper comparisons, themes, semantic
relationships, question overlaps, up to five distinct research opportunities,
unverified claims, limitations and proposed verification searches. Opportunities
include the relationship, established/unanswered points, available source-backed
counterevidence, proposed methods, data requirements, feasibility and uncertainty.
Supporting paper identities and quoted passages are joined locally from IDs.

Local validation checks the entire response before it is accepted or cached:

- Strict required fields, types, enums and bounded lists/text; no extra approval
  or verification fields, malformed JSON, duplicate JSON keys or truncated output.
- Known, unique claim/evidence references with evidence belonging to each cited
  claim; question overlaps reference original gap claims only.
- All four papers compared exactly once; each opportunity relationship, theme,
  overlap and semantic relationship has evidence from at least two papers.
- Exact duplicate opportunity wording and repeated relationship/overlap groups
  rejected without silently merging them. Semantic distinctness still needs review.
- Unsupported field-wide absence/novelty language and unknown DOI/ID citations
  rejected. These checks do not prove semantic truth or catch every invented fact.

There is **no keyword-grouping fallback** in this stage. Fewer than three
opportunities, including none, are accepted when evidence does not justify more.
Potential contradictions stay qualified by context and comparability. A successful
HTTP response alone never establishes valid research synthesis.

## Read-only preflight

From the repository root, using the existing external Python environment:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m research.exploratory preflight --env-file .env --confirm-free-tier-and-billing-disabled
```

Preflight privately loads credentials, checks disabled paid usage, the existing
free-tier flag and independent account confirmation, validates the original
ledger and its lock, checks unused research receipts and constructs the exact
request. It makes **zero network requests, reservations, database writes or
receipt writes**. Neither configured model name in `.env` is changed.

Add `--show-request` to inspect the exact private payload. To save that output,
redirect stdout yourself into ignored storage:

```powershell
& $researchPython -m research.exploratory preflight --env-file .env --confirm-free-tier-and-billing-disabled --show-request > data/automated-research/proposed-request.json
```

That file contains private research quotations and must not be committed. It
contains no API key. Preflight's token estimate is UTF-8 bytes divided by four,
including schema, not an actual model tokenizer count; no countTokens probe runs.

## Current real-source readiness: November 4, 2026

| Check | Offline result |
| --- | --- |
| Saved external drafts | All 4 available |
| Physical PDF pages | Bonelli 114; Setty 53; Maarouf 17; Kleinert/Urbig 43 |
| Eligible original claims | 50 |
| Located evidence | 48 distinct passages; original IDs preserved |
| Provisional source questions | 12 |
| Quarantine | One Kleinert/Urbig limitation excluded |
| Partial extraction | Bonelli; warnings preserved |
| Real researcher approvals | None supplied by this implementation |
| Exact proposed HTTP body | 67,979 bytes |
| Response schema | 4,731 bytes, included in request size |
| Heuristic input estimate | 16,995 tokens |
| Output cap | 8,192 tokens |
| Internal ledger | 15/18 Gemini attempts used; 3 remain |
| Real synthesis performed | **No** |

The prepared model is exactly `gemini-3.5-flash-lite`. The existing JSONModel
constructs the request, then the tested Flash-Lite adapter removes deprecated
sampling parameters and leaves thinking at its documented minimal default.
No `thinkingBudget=0` is reused. Configuration follows the
[official Flash-Lite migration guidance](https://ai.google.dev/gemini-api/docs/generate-content/whats-new-gemini-3.6).
The model's earlier synthetic connectivity success does not establish research
quality or guarantee this longer request will complete.

## One future live test — separate authorization required

**This implementation does not authorize or execute the following command.**
After inspecting the implementation, private prepared input and preflight,
the researcher must separately approve one model-specific research request and
sharing these four papers' structured claims/quotations with Gemini, and confirm
provider free-tier access with paid billing disabled.

The exact command for the current prepared request is:

```powershell
& $researchPython -m research.exploratory run-once --env-file .env --confirm-free-tier-and-billing-disabled --approve-gemini-3-5-flash-lite-research --authorize-benchmark-content-sharing --input-key 389d0a390bf6bbba735c47b2bf5a691780ab472b8073a594d3ba57016cc4ae58 --excel
```

If preflight's input key changes, inspect the new request and obtain authorization
for that input. The command requires the original `data/` benchmark workspace and
manifest. Sources are rechecked immediately before reservation. Missing approval,
sharing permission, free-tier confirmation or the exact input key prevents a call.

The only ledger is `data/technical-evaluation/live-budget.json`, with unchanged
limits of 18 Gemini, 8 PDF and 8 metadata attempts. An exclusive, flushed intent
receipt at `data/automated-research/attempt.json` precedes durable reservation and
transmission. It is never rewritten or removed. A separate exclusive `result.json`
records the sanitized outcome. Existing model-test receipts remain separate.

At most one HTTP attempt is allowed: no retries, redirects, fallback, model probes,
metadata requests or PDF downloads. Any failure spends the reserved attempt and
blocks automatic repetition. Do not delete receipts, reset the ledger or use a
broader workflow command to work around the guard. A sent attempt would change
15/18 to 16/18, leaving two, unless another separately approved operation uses
allowance first. Ledger counts are independent of Google's daily quota.

## Results, reports and cache reuse

Successful semantic responses are stored only after full validation in the
isolated `data/automated-research/cache/` directory. Cache identity includes the
exact model, prompt, schema, request configuration and all source lineage. Invalid
cached records fail without triggering replacement calls. Only validated final
JSON and sanitized model identity are cached; thoughts, keys and arbitrary provider
metadata are excluded. No research database is opened for writing.

The one-shot command exports a new UUID directory under
`reports/automated-research/` with `exploratory-result.json`,
`exploratory-report.html`, and optional `exploratory-workbook.xlsx`. Old reports
are never overwritten. HTML/Excel preserve source provenance, original evidence,
pending review/verification, feasibility, limitations and searches that have **not**
been executed. They are standalone outputs; dashboard integration is outside this
milestone. New reports can later be generated from the matching validated cache
without provider access or another receipt:

```powershell
& $researchPython -m research.exploratory report --excel
```

No real research cache currently exists. Running that command now stops with no
new findings rather than inventing output. Trusted ranking, final recommendation
approval, semantic accuracy evaluation and answering-study searches remain separate
stages. Exploratory candidates cannot automatically enter trusted synthesis.

## Offline validation

Tests use temporary synthetic PDFs/stores, block provider sockets and mock the
entire Gemini response. They cover full request/response validation, source IDs,
two-paper support, duplicate detection, quarantine, cache reuse/corruption, source
changes, approval gates, single-attempt failures and HTML/Excel generation.
Guarded CLI tests use explicitly synthetic paper text with real-shaped metadata
and mocked HTTP only; they are not successful live AI research.

```powershell
& $researchPython -m unittest discover -s tests -p test_exploratory.py -v
& $researchPython -m unittest discover -s tests -v
```

Validation on November 4, 2026: all **334 Python tests** pass, including **20 new
exploratory tests**. The real-source preflight ran with both socket connections
and provider transport patched to fail, and passed without invoking either.
Its summary and exact private request are saved under ignored
`data/automated-research/`. A clearly labeled synthetic mocked HTML/Excel example
is recorded in `data/automated-research/mocked-export.json`; it contains no real
research findings. All 541 protected existing files, including the original
ledger, databases, credentials, PDFs, approvals and reports, were checked unchanged.
There is no real exploratory cache, spent research receipt or live result.
