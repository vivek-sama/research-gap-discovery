# Synthesis reliability: offline preparation

The first four-paper v1 attempt returned HTTP 200 but failed local validation.
Its original `data/automated-research/attempt.json` and `result.json` remain
unchanged. There is no accepted real synthesis, cache entry or research report.
This milestone makes **zero external research API requests**.

## What the retained record establishes

The saved result records one HTTP attempt, `invalid_json_or_schema`, no cache hit,
an output cap of 8,192, and a null provider model. The ledger records 16/18 Gemini
attempts consumed, leaving two. PDF attempts remain 5/8; metadata attempts 0/8.

**The exact cause is unknown.** No response text, finish reason, validation path
or token usage was retained. Truncation, malformed JSON, missing fields, invalid
source relationships and other local validation failures cannot be distinguished
retrospectively. HTTP 200 establishes receipt of a response, not valid research.
The old code assigned provider model metadata *after* validation, explaining why
that field could be null even if the provider supplied it. It does not prove
which model identity was actually present in the discarded response.

## Diagnostic changes

`research.synthesis_diagnostics` allowlists model identity, candidate finish reason,
nonnegative numeric token counts and output text character count. It excludes
thought text, prompts, quotations, arbitrary provider metadata and raw errors.
The transport captures these values before validating the response. Invalid
responses are never cached. The one-shot result includes HTTP status, attempt
count, provider model and diagnostics even when validation fails.

Three separate tri-state fields record JSON parsing, structural schema validation
and academic evidence-reference validation. `null` means not reached/unavailable;
it does not mean success. `MAX_TOKENS` yields `output_truncated`, with downstream
checks unattempted even if the text happens to parse. Other non-STOP outcomes are
`output_incomplete_or_blocked`. Further categories include `malformed_json`,
`schema_missing_field`, `schema_extra_field`, `unknown_source_alias`,
`evidence_relationship`, `cross_paper_support`, and `duplicate_question`.
Safe paths such as `$.opportunities[0].relationship.claim_ids` identify the failing
field. Unknown extra keys and invalid values are never echoed into diagnostics.
Malformed provider envelopes and corrupt cache JSON have separate categories.

HTTP/network errors retain the existing sanitized classification. No retries,
fallbacks or model probes are added. Validation is still required before cache
insertion and again on cache reads. Cached records contain validated structured
results, not failed raw responses; token usage is recorded with the live outcome,
not invented for old cached responses. Evidence validation checks identity and
location, not whether the scientific interpretation is correct.

## Compact v2 contract

`analysis.exploratory_compact` uses version
`external-exploratory-synthesis-v2-compact`. V1's schema, instruction and request
construction remain available and reproduce the original input key:
`389d0a390bf6bbba735c47b2bf5a691780ab472b8073a594d3ba57016cc4ae58`.

V2 asks for four concise, cited paper assessments, at most four important semantic
relationships, three to five supported opportunities (fewer or none if warranted),
and up to four overall limitations. Each assessment combines findings, methods,
AI approach and limitations. Themes and overlaps are discussed within relationships
instead of repeated in separate lists. Opportunities retain separately cited
connections, established findings and unanswered questions, potential counterevidence,
methodology, data needs, feasibility with rationale, uncertainty and verification
queries. At most two counterevidence statements and two queries per opportunity
reduce output repetition. This prioritizes breadth of opportunities over exhaustive
relationship enumeration; it is not a complete literature review.

Sorted immutable IDs map deterministically to short `P1`, `C1`, `E1` aliases. Only
typed identity fields are encoded/decoded. Prose, quotations, physical pages,
hashes, external ChatGPT provenance, warnings and interpretations remain unchanged.
The request contains the full alias map and canonical source-catalog digest. The
original source catalog is retained separately in the result; materialized
references resolve to original IDs and exact evidence. Unknown/wrong-kind aliases
fail without guessing, dropping references or modifying quotations. Alias changes
caused by a changed catalog produce a different request identity.

Every cross-paper relationship and opportunity still needs located evidence from
at least two distinct papers. Repeated wording is rejected, not silently merged.
There is no keyword synthesis fallback, researcher approval, novelty verification
or automatic promotion into trusted synthesis. All 50 eligible claims remain;
the pre-existing quarantined Kleinert limitation stays excluded, and Bonelli's
partial-extraction warnings remain visible.

## Measured offline preflight (November 4, 2026)

| Measure | V1 | V2 |
|---|---:|---:|
| Papers / eligible claims / evidence passages | 4 / 50 / 48 | 4 / 50 / 48 |
| Request bytes including schema | 67,979 | 58,260 |
| Schema bytes | 4,731 | 3,089 |
| Input estimate, UTF-8 bytes / 4 rounded up | 16,995 | 14,565 |
| Requested output cap | 8,192 | 8,192 |
| Prompt output target including JSON | 4,000–7,000 | 2,500–4,500 |

Revised input key:
`d45c46421b60753f8c254a4eac51f43e99ce2a64ae92b87d0890c209f1f5021c`.

The 8,192 cap cannot be proved sufficient from retained data. V1 permitted many
repeated cited sections and long IDs, making its requested upper target close to
the cap. V2 reduces maximum cited statement slots from 83 to 33 and shortens each
reference. Short synthetic five-opportunity fixtures serialized to 13,088 bytes
for v1 versus 6,330 for v2; these demonstrate overhead reduction, **not** actual
Gemini token counts or research completeness. Real prose, reference counts,
tokenization and any model thinking may differ. Keeping the cap while reducing
the target offers headroom without asserting guaranteed completion. No token-count
probe or live model experiment was performed.

## Read-only command

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m research.synthesis_reliability preflight --env-file .env --confirm-free-tier-and-billing-disabled
```

The existing `.env` is read privately. Neither model setting nor the key is
modified or printed. The independent free-tier confirmation flag supplements the
existing environment checks; it does not authorize transmission. Preflight
revalidates original PDFs, identities, extractions and quotations, constructs the
request through the existing JSONModel and Flash-Lite wire adapter, checks the
actual ledger and reports its exact input key without writing or reserving an
attempt. The cap and model configuration are unchanged: exact
`gemini-3.5-flash-lite`, default minimal thinking, no `thinkingBudget=0` or sampling
overrides. No new dependencies were installed.

The compact command exposes **preflight only**. It cannot execute a live retry.
The existing live CLI remains v1 and remains blocked by its spent receipt. A future
separately authorized v2 execution must use the inspected v2 key, explicit research
content-sharing/free-tier confirmation, the original ledger, and a distinct
immutable receipt under `data/synthesis-reliability/`. That future live CLI/report
integration is not enabled in this preparation milestone. The common bounded
transport, complete validation and cache path have been tested with v2 using mocked
HTTP. Never delete the original receipt or use a broader command to bypass it.

## Validation and next decision

All **350 Python tests** pass, including 16 new reliability tests. Tests use synthetic
PDFs, temporary databases/ledgers and mocked HTTP; sockets are blocked. They cover
HTTP 200, truncation, malformed JSON, schema paths, invalid references/relationships,
duplicate questions, valid concise three/five-opportunity responses, numeric usage
metadata, immutable failed attempts, no retries, lossless aliases, cache validation,
version isolation, no academic approvals and persisted sanitized failure records.
The real-source offline preflight additionally blocked both sockets and provider
transport. All 551 pre-existing protected local files were checked byte-for-byte
unchanged, including credentials, PDFs, databases, reviews, prior reports, checkpoints,
ledger and original receipts. Private audit records stay under ignored
`data/synthesis-reliability/`.

The revised request is prepared for review before a separately authorized live
attempt. Its reduced overhead is measured; real model reliability and scientific
quality remain untested. No new research findings or report were generated. The
frontend was unchanged, so frontend/browser suites were not rerun for this backend
milestone. The remaining internal allowance is **two Gemini attempts**, unchanged.
