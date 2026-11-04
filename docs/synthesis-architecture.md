# Synthesis architecture: deterministic papers and semantic cross-paper inference

V3 generated complete JSON but failed because a model-written individual-paper
assessment cited a different paper. Assigning known source claims to known papers
is Python's responsibility. V4 removes that task from the model entirely.

The previous v3 diagnostics establish the failed check, but failed structured
content was not retained then. Its specific references and other response portions
cannot be recovered retrospectively. All prior receipts, results, caches and
request keys remain intact. This milestone uses **zero live research API calls**.

## Division of work

`analysis.exploratory_crosspaper` defines version
`external-exploratory-synthesis-v4-crosspaper`. Its model response contains only
`semantic_relationships`, `opportunities` and `limitations`. A model-supplied
`paper_comparison` is an unsupported field and fails schema validation.

Python builds four paper sections directly from the source-validated external
ChatGPT-assisted analyses. It copies every eligible objective, finding, limitation,
future-research interpretation and candidate question, along with the original
attribution, warnings, provenance and exact evidence. It creates no new per-paper
conclusions and labels these source sections provisional. The complete original
interpretation remains available in JSON and Excel, including explicit/inferred
classification and explanations. The assembly method is recorded as
`deterministic_source_validated_external_analyses`.

Gemini's responsibility is semantic comparison: connections, methodological/data
differences, contextual comparability, potential contradictions and research
opportunities. It selects claim aliases only. Python attaches their original
quotations, evidence IDs, paper identities, PDF hashes and physical page references.
Unknown, duplicate, quarantined or invalid claims still fail. Every cross-paper
relationship and opportunity needs located evidence from at least two distinct
papers; discussion/counterevidence stays within the opportunity's declared sources.
No keyword synthesis fallback, citation substitution, automatic approval or global
novelty claim is introduced.

The complete input catalog remains: four papers, 50 eligible claims, 48 distinct
passages and 12 provisional individual-paper questions. Bonelli's partial-extraction
warning and the existing quarantined Kleinert limitation exclusion remain visible.
Source hashes, physical pages and quotations are revalidated using the existing
read-only catalog builder. V1/v2/v3 schemas, prompts and original request keys
reproduce unchanged; their commands and report formats remain versioned.

## Read-only preflight with an exhausted ledger

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m research.synthesis_v4 preflight --env-file .env --confirm-free-tier-and-billing-disabled
```

Preflight privately reads the existing configuration and original ledger, constructs
the request, and assembles all four paper sections without network access, an
attempt reservation or research database writes. Model settings and credentials
are unchanged. V4 alone permits read-only request inspection when the ledger is
exhausted; that exception never applies to `run-once`.

Measured on the actual benchmark on November 4, 2026:

| Measure | Result |
|---|---:|
| Deterministic paper sections | 4 |
| Eligible claims / evidence passages | 50 / 48 |
| Complete request / schema bytes | 57,282 / 2,259 |
| Estimated input tokens, UTF-8 bytes / 4 rounded up | 14,321 |
| Output target / maximum tokens | 2,000–4,000 / 8,192 |
| Gemini attempts used / remaining | 18/18 / 0 |
| Preflight HTTP attempts | 0 |

Exact v4 input key:
`6a07a3fdf9dcc4dc6f5d1c1cbc7a0f994098cb0f7cd84c9e6cd58c4d2c30f2fd`.

The status is `prepared_offline_allowance_exhausted`, `technically_ready` is false,
and `readiness_blockers` contains `request_allowance_exhausted`. The original ledger
at `data/technical-evaluation/live-budget.json` is still 18/18 with its original
limits and history. No replacement ledger, increase or reset is provided. Live
execution remains blocked, even with explicit model/sharing/billing/key flags.
No live command is authorized by this implementation.

The exact model remains `gemini-3.5-flash-lite`, with the established bounded
transport and default minimal thinking configuration. No retries, redirects,
fallback, research discovery calls, metadata calls or downloads are added. Input
token estimates are heuristic, not provider measurements; v3's actual provider
count differed. Real v4 completion and output fit have not been tested.

## Private quarantine and offline inspection

For v4, a response that passes JSON and structural validation but fails academic
validation is retained in `data/synthesis-v4/quarantine/<input-key>.json`, separately
from the validated cache. The file is marked
`quarantined_unvalidated_research_draft`, with `researcher_approved: false`.
It contains the parsed structured response, original catalog snapshot, request
version/input identity, content digests and sanitized diagnostics. Provider response
envelopes, thought parts, HTTP headers and API keys are not archived.

Each file is limited to **256,000 UTF-8 bytes including its source snapshot**.
Writes are exclusive and flushed; an existing artifact is never replaced. Credential
echoes and recognizable API/private-key material are excluded. Capture failure,
oversize content or a credential check is recorded with a sanitized status; the
original academic failure still stands and nothing enters the cache. Malformed,
blocked, truncated or structurally invalid responses are not archived as academic
drafts. A corrupt cache does not trigger a new provider request or quarantine copy.

These are sensitive local research files under Git-ignored `data/`. They use private
file-creation permissions where supported and inherit the Windows user-directory
ACLs; they are not encrypted. They are never served by the dashboard or included
in ordinary diagnostic stdout. Inspection summaries contain safe categories/field
paths, not draft wording or raw errors. Protect the local research directory as
you do the existing PDFs and private datasets.

For a future saved failure, get its `quarantine_id` from the sanitized outcome and
run these commands with that exact 64-character identity:

```powershell
& $researchPython -m research.synthesis_v4 diagnose --quarantine-id <input-key>
& $researchPython -m research.synthesis_v4 inspect --quarantine-id <input-key>
```

`diagnose` is read-only. It checks current original sources against the frozen
snapshot and exact request identity, then lists independent invalid references and
per-portion validation status. It examines every claim reference in bounded sections
rather than stopping at the first unknown ID. Structural errors, duplicate claims,
invalid source evidence, single-paper support and other independent section errors
are also collected where practical. Diagnostics are capped at 100 issues and at
24 inspected items per array; limits are explicit. Some dependent checks remain
blocked until earlier errors are resolved, and this is not a scientific review.

`inspect` additionally writes a new private JSON inspection file under
`data/synthesis-v4/inspections/`, containing the unchanged response/catalog plus
diagnostic paths and statuses for its portions. Open the returned local file in
VS Code to inspect content. `passes_local_checks_only` is deliberately distinct
from researcher approval, semantic correctness or literature verification. Invalid
and document-blocked portions are labeled accordingly. Neither command edits the
draft, reserves allowance, initializes HTTP, changes a review decision or promotes
any portion into the validated cache. Even a quarantined draft that later passes
local checks stays quarantined. Changed sources, corrupt content, incompatible
versions and arbitrary path-like IDs stop inspection safely.

There is no real v4 quarantine file yet. This mechanism cannot recreate v3's
discarded response. The old v3 outcome remains available as sanitized diagnostics.

## Reports and recovery

Only fully validated results can produce the structured JSON, standalone HTML and
Excel workbook. Version-aware validation reconstructs deterministic paper sections
and model-selected cross-paper citations, so modified interpretations or attachments
fail before export. V4 reports label the source-paper assembly method, retain all
original interpretations and include claim/evidence provenance. Cross-paper outputs
remain **AI-assisted exploratory research — pending researcher review and literature
verification.** V1/v2/v3 report validation remains compatible.

A validated response cache supports offline recovery, including after report-write
failure, without another reservation or request:

```powershell
& $researchPython -m research.synthesis_v4 report
```

Successful outputs use a new `reports/automated-research/v4-<unique-id>/` directory
with `exploratory-result.json`, `exploratory-report.html` and
`exploratory-workbook.xlsx`. Regeneration revalidates current sources and cache
identity and recreates deterministic paper sections. Invalid or quarantined drafts
cannot produce research reports. The real workspace has no validated v4 cache,
so `report` currently stops safely. Private inspection files are diagnostic drafts,
not research reports or partially accepted research results.

## Validation and limitations

All **407 Python tests** pass: the prior 390 plus 17 new v4 tests. Tests use synthetic
PDFs, isolated temporary databases/ledgers/receipts and mocked HTTP. They cover source
attribution, faithful paper assembly, cross-paper support, invalid citations,
quarantine bounds/credentials/immutability/write failures, multiple diagnostic
errors, valid/invalid portions, private inspection, unchanged history, exhausted
preflight/live blocking, full report generation and offline cache recovery.
The actual preflight blocked sockets, provider transport and HTTP initialization;
all prior input keys were rechecked unchanged. All 568 pre-existing protected files
were checked byte-for-byte unchanged. Audit records, preflight summary and test logs
are under ignored `data/synthesis-v4/`.

```powershell
& $researchPython -m unittest discover -s tests -v
```

The architecture removes unnecessary model reproduction of paper membership; it
does not establish semantic accuracy. A model may still choose valid but irrelevant
claims, misinterpret source material or propose infeasible work. Original external
drafts are provisional, partial extraction can miss context, and literature-wide
novelty remains unverified. No real v4 inference has been performed. No frontend
code or dependencies changed; frontend/browser suites were not rerun.
