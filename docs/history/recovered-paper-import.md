# Audited technical import and Phase 3 continuation

An authorized import stores the recovered analysis in the **existing SQLite
`analysis` artifacts**, version `audited-paper-recovery-v1`, and creates an
existing-format `segment_review_source` bundle. One append-only import event
binds both payload hashes to the original failed execution, capture digest,
literal-prefix policy and complete evidence audit. No second research database,
successful native v6 checkpoint or raw response-cache entry is fabricated.

Technical completion uses the existing `analyzed` status, plus
`technical_validation_status: passed`, `researcher_approved: false`, and pending
human/substantive/literature review. Original interpretation text, attribution
and questions remain unchanged. Explicit review concerns are stored separately,
displayed through existing validation-note panels, and retained in saved drafts,
edited decisions and later review history. Keep/Save Draft never provide approval.

The import is transactional and idempotent. It inserts new identities only;
historical artifacts, failed executions, receipts and approvals are not replaced.
Source loading rechecks the immutable import audit, original failed receipt,
PDF/extraction identity, original selections and exact reconstructed evidence.
The existing reviewer identity, per-claim approval, source/evidence attestations,
edit explanations and maximum-three-question rules remain in force.

## Completed local Perazzo import

With the existing environment active, the executed command was equivalent to:

```powershell
$env:PYTHONPATH = 'src'
python -m research.recovered_import --data-dir data `
  --capture-id failure-82bb3802f3614393a1cc15b690b59105 `
  --policy source-span-literal-prefix-v1 `
  --concerns-file data/perazzo-recovery-import/review-concerns.json `
  --authorized-by "Researcher explicit Perazzo technical import authorization" `
  --execute
```

`--execute` authorizes only this offline import; the command has no model,
download, synthesis or academic-approval operation. It loads no credentials.
The concern file is private and ignored. A new import requires the original
unexpired private capture; an already imported source remains reviewable after
diagnostic retention expires because its validated structured source snapshot
and lineage are persisted. Raw diagnostic bytes remain in LocalAppData under
their existing retention rules.

Perazzo now has three original findings, two limitations, one future direction,
one candidate gap and fourteen exact evidence references. All remain provisional.
The six concerns cover consensus strength, both model-versus-paper limitations,
the motivating-versus-unanswered gap, research suggestions versus verified gaps,
and overlapping quotations. No real researcher decision was recorded.

Exports in this workspace:

```text
data/perazzo-recovery-import/reports/perazzo-review.html
data/perazzo-recovery-import/reports/perazzo-review.xlsx
data/perazzo-recovery-import/reports/analysis.json
```

They use existing report/workbook writers and contain no cross-paper synthesis.
All private research data, source snapshots and exports remain Git-ignored.

## Open the existing review interface

```powershell
.\start-dashboard.cmd --data-dir data --label "Local research data"
```

Open `http://127.0.0.1:8765/#/review/paper-1c0a8ff08a2e17299bf5b581de4571e6`
for guided review, or `#/papers/paper-1c0a8ff08a2e17299bf5b581de4571e6`
for the detailed workspace. Restart an older running backend first. Custom
`--data-dir data` is necessary because default startup filters to the separate
four-paper benchmark. The shared local database also contains those preserved
benchmark records; each paper's origin remains labeled separately. Missing
pilot PDFs have frozen candidate metadata but are not fabricated as acquired
library records.

The recovered-source adapter and a small provenance-label correction distinguish
recovered Gemini content from external ChatGPT drafts. Existing layouts and
review actions are unchanged. Approval must still be a separate researcher action.

## Remaining paper readiness

The exact local inventory and frozen identifiers are recorded in the private
`data/perazzo-recovery-import/readiness.md`. Bai/Zhao has a verified eleven-page
extraction and 1,148 spans; its existing v6 profile constructs one 179,206-byte
request within the 180,000-byte backend ceiling. It requires separate live-call
and source-sharing authorization. No allowance was created here.

AlphaVC, Vismara and Setty still require legitimate PDF acquisition/import,
identity verification and extraction. No earlier failed URL was retried. Their
analysis segment counts and total remaining request ceiling cannot be determined
until full text is available. Preserve the five-paper selection.

The pilot reuses an explicitly imported recovery only when original v6 input
identity, PDF/extraction, model and profile match. Historical v2-v6 parsers,
schemas and keys are unchanged. General and V5 source catalogs can load the
provisional analysis with its recovery lineage and warnings; no synthesis runs
during source loading. Full frozen-selection synthesis remains gated on five
compatible analyses and separate authorization.

Tests:

```powershell
$env:PYTHONPATH = 'src;tests'
python -m unittest test_recovered_import -v
python -m unittest discover -s tests -v
```
