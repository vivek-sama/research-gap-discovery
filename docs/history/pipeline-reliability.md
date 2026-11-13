# Consolidation reliability and safe continuation

This milestone changes the analysis/cache boundary, not the dashboard design or
research-review policy. No live research calls were made. Internal completion
target: November 14, 2026; presentation: November 16.

## Confirmed findings and limits

The previous real requests returned HTTP 503. Their provider-side cause remains
unknown. Offline tests cannot establish service availability or prove that a
different model, alias, input size or token ceiling would resolve that failure.
The saved segments requested `gemini-3.5-flash`; their raw responses report
`gemini-3.6-flash`. No model configuration or saved response was changed.

Focused local issues corrected:

- Raw responses could enter the HTTP cache before schema/selection validation,
  making a malformed response persist across attempts. Analysis now validates
  before caching, including duplicate JSON keys, nonfinite values, finish reason,
  source IDs, roles, list bounds and duplicate selections. Invalid legacy caches
  fail closed; they are preserved rather than replaced through a hidden call.
- Successful consolidation caches could not rebuild a missing final analysis
  without live authorization. Both validated raw and materialized caches can now
  recover offline, including after local persistence failures.
- Checkpoint metadata, when present, is checked against reconstructed inputs.
  Historical response-only checkpoints remain compatible through their original
  version and content-derived keys. Completed caches are revalidated too.
- Invalid selected quotation/page references could leave a consolidation marked
  `analyzed`. New consolidated completions reject those citations and retain the
  diagnostic claims in an `analysis_failed` event. Historical records are not
  rewritten. Existing single-segment unverified-claim behavior remains compatible;
  citation location never supplies academic approval or semantic verification.
- Failures now identify stage/category/HTTP status, including malformed output,
  quota, timeout, provider unavailability, source validation and local storage.
  SQLite failures return an honest failure even if its history cannot be saved.
  Invalid ledger history is rejected before an attempt can be reserved.
- The existing Windows API regression exposed intermittent resets when rejecting
  oversized review uploads. A bounded discard (at most 1 MB plus one byte) makes
  the HTTP 413 response reliable for that boundary case; the request is rejected
  without decoding, saving or changing approval policy.

Existing bounded retries, exact source-ID materialization, original attribution,
three-question maximum and human approval safeguards remain in force. Evidence
is never shortened to fit a claim bound. Claims combining more than three
distinct passages require explicit evidence review if selected.

## Diagnose offline

From the repository root with the existing external Python environment active:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m research.consolidation diagnose --data-dir data/technical-evaluation --paper-id paper-1ca07cb506037b0818d0a270c5e80865
python -m research.consolidation diagnose --data-dir data/technical-evaluation --paper-id paper-1ca07cb506037b0818d0a270c5e80865 --json
```

This opens SQLite with `mode=ro` and `query_only`, without creating a store,
loading `.env`, extracting PDFs, writing artifacts or contacting a provider.
Output contains counts, hashes, versions and sanitized failure categories, not
paper text or raw model responses. An incompatible/missing source exits 2.
Exit 0 with `ready_for_consolidation` means prerequisites pass, **not** that the
paper is complete. Specify `--source-version` if multiple versions exist;
`--segment-chars` must match the saved analysis (48000 for this real batch).

Read-only real audit on November 3, 2026:

| Record | Physical pages | Matching segments | Completed Gemini analyses |
| --- | --- | --- | --- |
| Fraud/risk assessment, DOI `10.32628/cseit2410787` | 42 | 4/4 | 0 |
| Conceptual framework, DOI `10.32628/ijsrset241482` | 43 | 0/4 | 0 |

Both PDFs are present and unchanged. The first catalog has 23 claims and 26
distinct passages; all 30 original quotation occurrences locate on their recorded
physical pages. There is no successful consolidation cache. The reconstructed
HTTP body is still **16,617 bytes** (compact inner payload 14,022 bytes); the
512-byte schema is 473 bytes when compactly serialized. These are serialization
measurements, not evidence of a provider size-limit problem. The original four
benchmark papers have not been substituted or expanded into this evaluation.

## One later authorized consolidation attempt

**Do not run this until the researcher separately approves one attempt and
submission of the saved structured claims/quotations, confirms the source PDF,
and independently verifies provider-side billing is disabled and this configured
model has free-tier access.** Local environment flags do not verify an account.
Private credentials/model stay in `.env`; paid mode must remain disabled and
`FREE_TIER_CONFIRMED` must also be true. The configured model must match the
saved checkpoint model; the command never probes or switches models.

After that separate authorization, re-run the diagnostic, confirm the input key
is unchanged, and use this exact current-input command:

```powershell
python -m research.consolidation resume-once `
  --data-dir data/technical-evaluation `
  --paper-id paper-1ca07cb506037b0818d0a270c5e80865 `
  --source-version 'individual-paper-v2:gemini-3.5-flash:page-text-v2:pymupdf:1.28.2' `
  --segment-chars 48000 `
  --input-key 372f4074e8673ed77f36807f5b19d187 `
  --env-file .env `
  --approve-one-consolidation-attempt `
  --authorize-provider-submission `
  --confirm-paper-match `
  --confirm-free-tier-and-billing-disabled
```

The command is restricted to the original technical-evaluation directory and
`live-budget.json`. It has no ledger-path, allowance, model-switch or retry-count
override. All matching segments are required before writable storage is opened.
The transport permits only the diagnosed catalog/schema/model endpoint, has one
HTTP attempt and stops on 503. Segment submissions, probes, metadata and PDF
requests are refused. Missing/changed prerequisites spend zero attempts.

The existing ledger is atomically reserved **before** HTTP. Actual current totals
remain Gemini **12/18** (six remaining), PDF **5/8**, metadata **0/8**. A sent
attempt, successful or not, would leave five Gemini attempts. Cache reuse costs
zero. Missing, malformed, locked or exhausted ledgers block transmission; never
reset counters or create a replacement ledger. A stopped request needs another
separate authorization before any later attempt; do not wrap the command in a
retry loop. The broader `research run --approve-live` command is not this bounded
continuation and must not be substituted for it. Use one writer per data store.

## Completion, downstream use and human fallback

A successful continuation reports `status: analyzed`, an analysis ID and the
actual HTTP-attempt count. Re-run the read-only diagnostic: a source-matching
persisted analysis must say `Completed Gemini analysis: True`. Segment count,
HTTP 200, a raw response, or a consolidation cache alone does not prove completion.
Automatic completion still requires researcher review; literature verification
is separately pending. Existing `latest_analysis`/`build_run` and dashboard report
generation consume the completed record without promoting it to human approval.
In the dashboard, use **Reports → Generate Report** to export saved results as
HTML and optional Excel without external calls. No new real report was generated
during this milestone; earlier files remain intact.

If consolidation fails, launch `.\start-dashboard.cmd`, choose **Start Reviewing
Research**, and review the five original suggestions. Keep/Edit/Reject/Compare
save drafts only. Finalize remains explicit, requiring reviewer identity,
per-claim approval, source/evidence attestations and at most three final questions.
The resulting `researcher_reviewed_from_segment_results` analysis remains
distinct from Gemini completion and is usable downstream. Nothing was approved
on the researcher's behalf. See the [dashboard guide](research-dashboard.md) and
[offline review contracts](offline-segment-review.md).

A single usable paper supplies source-backed single-paper questions, not genuine
cross-paper corroboration. Exact offline grouping and semantic synthesis retain
their scope labels; cross-paper support requires at least two distinct usable
paper analyses with supporting evidence. Literature-wide novelty is never inferred
from a failed provider call or an unperformed search.

## Validation

The full Python suite passes **275 tests**, retaining all 250 earlier tests and
adding 25 focused regressions. All **35 frontend unit tests**, TypeScript checks
and the production build pass. All **12 Chrome browser regressions** pass; the
eight existing Excel workbooks also pass archive-integrity checks. New synthetic tests cover four saved
segments, checkpoint/cache reuse, local write failures, 503/429/timeouts, invalid
JSON/selections/citations, missing/changed sources, ledger gates, CLI continuation,
single- and two-paper workflow/reporting, and explicit human-review fallback.
Mocked completion is software validation, not successful live academic analysis.
The actual two-paper audit is read-only; 66 protected file hashes, including the
database, PDFs, model responses, reports, credentials and ledger, remain unchanged.

```powershell
python -m unittest discover -s tests -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run test:browser
```
