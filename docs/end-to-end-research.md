# End-to-end benchmark research workflow

**Subsequent offline recovery:** the researcher executed the separate V4
evaluation after this implementation. It is now spent at **1/1**; the original
ledger remains **18/18**. The response is quarantined after citation validation
failure. See [synthesis review recovery](history/synthesis-review-recovery.md) for the
separately identified corrected draft and consolidated provisional reports. The
preparation instructions and original measurements below describe the earlier
milestone; they do not authorize another request or reset either allowance.

This milestone connects existing components. It does not introduce V5, change the
V4 response schema, approve research, or execute provider requests. The original
requirements remain the research scope: AI in venture-capital investment decisions,
2020 onward, working papers eligible, bounded counterevidence searches, separate
importance/evidence/novelty/feasibility judgments, and one consolidated report.

## Capability audit

| Stage | Existing implementation | Actual benchmark status |
|---|---|---|
| Topic-driven discovery | Gemini query generation, OpenAlex/Semantic Scholar, SSRN source constraint, year filtering, deduplication, relevance and one expansion round | Implemented; independent topic-only readiness tested offline, not a new live discovery evaluation |
| Full-text access | Authorized downloads, manual PDF import, SHA-256 acquisition records | Four acquired PDFs; no downloads needed here |
| Extraction | Physical-page extraction, layout diagnostics, read-only source validation | Four extraction records; Bonelli remains partial |
| Individual-paper interpretation | Pipeline Gemini analysis and secure external-draft review pathway | Four external ChatGPT-assisted drafts; 50 eligible claims, 48 passages, 12 questions; not completed Gemini analyses or approved conclusions |
| Semantic synthesis | Existing V4 cross-paper contract with deterministic paper sections/citations | No validated real V4 result; historical failures/quarantine are not promoted |
| Literature verification | `verification.engine.verify`, targeted queries, both metadata sources and SSRN, answering-study assessment, coverage-qualified classification | No compatible real verification results for this V4 run; real searches unexecuted |
| Ranking | Existing four 1–5 rubrics and append-only researcher decisions | Integrated for exploratory candidates; no automatic final approval |
| Reporting | Existing academic presentation, HTML export, literal-cell Excel and reproducible JSON | Working real-data snapshot and separate simulated integration demo produced offline |

Inspection found four acquisition, four extraction and four external-review source
records in the actual benchmark database, plus two historical synthesis artifacts
and 13 metadata cache rows. None was a compatible validated V4 synthesis. The older
workflow's candidate format also differed from V4, and the newer exploratory report
did not invoke verification/ranking. Those were the integration gaps addressed.

## What changed

`research.workflow.build_run` now optionally accepts an exact validated V4 result
and current source catalog. A small adapter retains the immutable source IDs and
all evidence while supplying the existing verifier/ranking candidate fields. The
normal trusted-analysis path and `usable_analysis()` approval protections are
unchanged. External drafts remain explicitly unapproved; no fake Gemini analysis
records or per-paper academic approvals are created.

The adapter preserves V4's established/unanswered statements, methodology, data
requirements, uncertainty, semantic comparisons and source counterevidence. It
retains explicit/inferred individual-paper attribution separately from the
AI-inferred cross-paper connection. Citation validation is still V4's responsibility.

Verification uses the existing engine. Suggested V4 answering-study queries are
passed directly, avoiding an extra query-generation request. Report mode uses
disabled provider/model clients solely to match compatible cache identities; it
cannot search or generate assessments. Cache reuse requires the exact candidate,
queries, bounds, provider/model identity and existing age limit. Unapproved cache
misses remain uncertain and unexecuted. No failed/empty search implies novelty.

Ranking reuses the existing four separate rubric scores, never a weighted total.
V4 does not supply the older rubric's data-access or academic-centrality categories.
The adapter therefore uses the explicit exploratory-importance and unknown-data
baselines, retaining V4's rationale. These conservative baseline scores are not
independent academic judgments. Evidence strength counts located source papers;
apparent novelty remains at the uncertain baseline until qualified verification.
Human approval and literature verification remain distinct from mechanical support.

The academic report now includes answering-study scope, executed/proposed queries,
search dates, established/unanswered context, methods/data and four score reasons.
Abstract evidence is labeled without a physical PDF page and remains provisional.
Up to five eligible questions are displayed in rubric order; answered/rejected
records stay in JSON/Excel and the technical audit. API/internal details stay in
the secondary appendix. No dashboard/frontend code changed.

The discovery query client also omits the sampling parameter for the tested
`gemini-3.5-flash-lite` profile, matching its established research configuration.
Ledger reservations now flush and fsync the temporary record before atomic
replacement and transmission. No credentials, limits or original ledger values
were changed.

## Offline commands and generated examples

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m research.end_to_end report
& $researchPython -m research.end_to_end demo
```

Both commands use the four actual benchmark records through read-only SQLite and
source-file access. Each writes a new isolated working database under
`data/end-to-end-research/runs/<id>/` and a new report directory under
`reports/end-to-end-research/working-<id>/` or `simulated-<id>/`. Historical reports
and research databases are never overwritten. Each directory contains:

- `research-report.html`
- `research-workbook.xlsx`
- `research-result.json`

`report` uses an exact validated V4 cache if available; otherwise it honestly shows
the four provisional source analyses and 12 questions with zero cross-paper
opportunities. At delivery no real V4 cache exists, so synthesis and literature
verification are explicitly marked unexecuted. No artificial semantic grouping is
substituted for the missing model result.

`demo` uses the same genuine source catalog with explicitly simulated cross-paper
responses and simulated OpenAlex/Semantic Scholar/SSRN verification. Its two test
questions are software fixtures, not research discoveries. Twelve simulated search
operations are recorded for two questions. The synthetic answering study is
abstract-only; even its mock direct-answer assessment remains **uncertain** under
the real verification engine. Every operation and report has a simulation label.
Real source quotations keep their original IDs, pages and hashes. No real source
analysis is modified or approved.

The demo separately exercises independent discovery through the real query/client/
discovery code with mocked provider responses: five synthetic selected records,
2020 filtering, SSRN coverage, cross-provider deduplication, relevance, one bounded
expansion and PDF-link availability. No benchmark titles seed that query plan.
The resulting `simulated-independent-discovery.json` stays in its isolated run
directory, separately from the benchmark corpus. This validates integration,
not actual discovery precision/recall. Manual fallback remains the existing
`python -m processing import ... --pdf <authorized-local-copy>` command; no access
restriction, authentication requirement, CAPTCHA or PDF download is bypassed.

The exact generated example paths are listed privately in
`data/end-to-end-research/example-reports-final.json`. Simulated results are kept
out of the real V4 cache. Opening/exporting reports triggers no provider work.

## Exactly one additional V4 evaluation, not executed

The original `data/technical-evaluation/live-budget.json` is still **18/18** with
the same bytes/history and limits. It is never used to authorize this additional
evaluation. At the user's explicit implementation request, a distinct persistent
scope has been prepared under `data/v4-evaluation-1/`:

- `authorization.json`: fixed model, unchanged V4 version, exact input key/source
  digest, original-ledger SHA-256, fixed one-attempt limit and preparation time.
  Preparation is explicitly **not live authorization**.
- `allowance.json`: dedicated `gemini_attempts: 0` with a fixed limit of **1**.
- Future exclusive `approval.json`, `attempt.json` and sanitized `result.json`:
  separate content-sharing/model approval, durable attempt intent and outcome.

Preparation is idempotent only for the unchanged unused scope; there is no reset
operation. Spent/locked records, changed source/request/model/original ledger or
changed scope limits stop execution. The legacy V1–V4 interfaces still use their
original budgets and receipts; the new permit does not silently enable them.

To inspect the prepared scope without writes or provider requests:

```powershell
& $researchPython -m research.v4_evaluation preflight --env-file .env --confirm-free-tier-and-billing-disabled
```

The exact V4 key remains:
`6a07a3fdf9dcc4dc6f5d1c1cbc7a0f994098cb0f7cd84c9e6cd58c4d2c30f2fd`.
Request size remains 57,282 bytes; bytes/4 input estimate 14,321; output cap 8,192.
The dedicated scope is unused at **0/1**, the receipt is absent, and no provider
request is approved or performed by this implementation.

After a **separate explicit authorization** for this one model/request, sharing
the benchmark's structured material with Google, and independent confirmation of
free-tier availability with billing disabled, the command would be:

```powershell
& $researchPython -m research.v4_evaluation run-once `
  --env-file .env `
  --approve-one-gemini-3-5-flash-lite-v4-evaluation `
  --authorize-benchmark-content-sharing `
  --confirm-free-tier-and-billing-disabled `
  --input-key 6a07a3fdf9dcc4dc6f5d1c1cbc7a0f994098cb0f7cd84c9e6cd58c4d2c30f2fd
```

**Do not run this until that authorization is given.** At most one HTTP attempt is
possible: zero retries, redirects, fallback, paid execution, automatic second
attempts, discovery calls, verification calls or PDF requests. The original ledger
fingerprint and sources are rechecked before reservation. Only the dedicated
allowance increments, durably before transmission. Failure consumes the scope.
V4 academic failures retain the existing bounded private quarantine and remain
inspectable using `research.synthesis_v4 diagnose/inspect`. Quarantined outputs are
never used for ranking/reports. Report-write failure retains a validated cache;
recover with the offline `research.end_to_end report`, not another evaluation.

On success, the saved validated V4 response automatically flows through the report
adapter and ranking with **cache-only/unexecuted real literature verification**.
No verification API calls are hidden behind that success. A real independent
counterevidence batch still requires its own later approval and coverage review.

## Validation and next research action

All **418 Python tests** pass, preserving the prior 407 and adding 11 necessary
integration tests. They cover the complete V4-to-verifier-to-rubric-to-report path,
metadata/full-text boundaries, unchanged source IDs/quotations, explicit simulation
labels, independent discovery readiness, compatible cache reuse, strict one-request
scope/authorization, durable reservation, immutable receipts, HTTP 503, quarantine
and no extra provider requests. V1–V4 regression tests remain passing.

```powershell
& $researchPython -m unittest discover -s tests -v
```

The actual offline report/demo and permit preflight were run with socket access
blocked. All 571 pre-existing protected local files were checked unchanged,
including `.env`, PDFs, databases, reviews, previous reports and receipts. No live
research API calls occurred. No dependencies or frontend files changed.

The recommended next action is to inspect the working report and separately
authorize the single prepared V4 evaluation, if its scope and provider free-tier
settings are acceptable. A successful response would supply the first real
cross-paper synthesis, not a verified final research gap. Real answering-study
searches/full-text checks, independent benchmark annotations, importance/data-access
judgments and explicit researcher promotion remain outstanding. Mocked integration
success does not establish research accuracy or literature-wide novelty.
