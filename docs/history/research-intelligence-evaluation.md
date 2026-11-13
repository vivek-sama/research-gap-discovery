# Research-intelligence validation handoff

## November 3: offline segment-review evaluation

The current complete suite passes **204 tests** on the existing Windows/Python
3.15.2 environment: all 171 earlier tests and 33 new offline-review tests. The
historical counts and live outcomes below remain recorded as earlier milestones.
No dependency was added. New tests use synthetic PDFs, mock provider responses,
temporary stores and blocked socket connections; they never approve real data.

The offline loader recovered **five source-backed question formulations** from
the fraud/risk-assessment paper's four saved segments (42-page PDF,
`10.32628/cseit2410787`). These include overlapping empirical-validation
formulations; one pair is flagged for researcher comparison. All five have
located quotations on the recorded physical pages, but their interpretation,
explicit/inferred attribution and distinctness remain provisional. They are not
five confirmed research gaps. The conceptual-framework paper (43 pages,
`10.32628/ijsrset241482`) has no segment checkpoints, so the report displays its
metadata and extraction limitations without invented findings.

The real packet contains a local browser review interface, one consolidated
technical HTML report, source snapshots, a reusable run JSON and one workbook.
Unapproved originals are kept outside the usable-analysis catalog. Explicit
reviewer approval creates `researcher_reviewed_from_segment_results`, preserving
AI completion status and source provenance separately. Mocked tests demonstrate
mixed automated/reviewed and two-reviewed-paper synthesis. In the real store,
**0** automatically completed analyses and **0** approved researcher-reviewed
analyses exist; no cross-paper findings or literature verification were invented.
See [offline review instructions](offline-segment-review.md).

All three Gemini credential/model variables are configured; the key was not
displayed. Both requested model names remain `gemini-3.5-flash`. All four cached
successful responses independently report `gemini-3.6-flash`, consistent with
Google's documented alias routing. This does not establish the cause of HTTP
503. The review guide records official sources, alternatives and a bounded
proposal requiring separate approval; no model setting was changed.

This task made **0 Gemini, metadata or PDF requests**. The existing ledger
remains byte-for-byte unchanged at **12/18 Gemini attempts**, **5/8 PDF requests**
and **0/8 metadata attempts**. The `.env` hash, both acquired PDF hashes, and
all four original checkpoint responses, versions and creation timestamps were
checked unchanged. Earlier reports remain available; regenerated packets use
new directories. Credentials, datasets and generated artifacts stay ignored.

JavaScript syntax and HTML escaping checks passed. Headless Edge failed to
initialize its GPU process in restricted execution, and a headless Chrome trial
timed out. No Windows security setting was changed. Actual browser download and
file-import interactions still need a manual check; CLI import, approval,
history, validation and exports are covered by automated tests.

Remaining research validation: researcher adjudication of source meaning and
attribution, the original four benchmark PDFs and independent annotations,
independent topic-only discovery evaluation, and separately approved bounded
searches for answering studies. Neither quote matching nor researcher review
alone establishes novelty or benchmark accuracy.

## Automated validation

The full Windows/Python 3.15.2 suite passes **157 tests**: all 103 pre-existing
tests plus 54 new tests. No tests make real provider requests. Coverage includes
source-ID and quotation validation, exact versus semantic question grouping,
context-sensitive potential contradictions, minority evidence, provisional
abstract assessments, all four verification statuses, provider failures, cache
reuse, separate ordinal scoring, human review history, escaped HTML, safe source
URLs, literal-cell workbook export, SQLite backup, and the complete mocked
discovery → PDF processing → synthesis → verification → report workflow.

`pip check` found no broken requirements. No dependencies were added for the new
research-intelligence/reporting modules. Existing pypdf/PyMuPDF installations were
used; Windows security policy was not changed.

## Original benchmark

No PDFs for the four originally specified benchmark titles were present in the
original project data directory. The existing benchmark template was preserved.
Authors, versions, findings and human annotations were not invented. Use the
import/annotation instructions in [the workflow guide](research-intelligence.md).

## Separate authorized public-paper technical demonstration

The researcher explicitly approved two public PDFs and their Gemini submission,
with independent confirmation that provider billing was disabled and free-tier
access available. The agreed limits were 8 PDF requests including redirects,
18 Gemini attempts including retries, and 8 academic metadata attempts. The
private `.env` was explicitly loaded after the researcher saved it; its contents
were neither printed nor committed. Both configured models were
`gemini-3.5-flash`, with free-tier confirmation enabled and paid usage disabled.

The selected papers came from the existing Phase 1 export, rather than a new
literature crawl:

| Technical demonstration paper | DOI | PDF pages |
| --- | --- | --- |
| A Conceptual Framework for AI-Enhanced Investment Decision-Making in Venture Capital: Unlocking Opportunities in Emerging Markets | 10.32628/ijsrset241482 | 43 |
| AI-Driven Data Analytics Framework for Risk Assessment and Detection of Venture Capital and Private Equity Investment Fraud in U.S. Capital Markets | 10.32628/cseit2410787 | 42 |

The downloaded first pages matched the recorded titles, author names, DOI strings
and 2024 publication dates. This checks document identity against its own front
matter, not independent certification of publication quality. The first and a
middle page of the 43-page paper were also visually inspected, including its
two-column layout and physical-versus-printed page distinction.

Both PyMuPDF and pypdf retained all physical pages with nonempty extracted text.
PyMuPDF now loads in this execution environment, unlike the previous milestone;
no Windows Application Control setting was changed. Comparing real outputs
exposed recurring margin text and substantial layout spacing differences. The
reader now flags affected pages for inspection without deleting original text.
No claim is made that every table, equation, footnote or column order was checked.

Actual request counts for this approved batch:

- PDF HTTP requests: **5** (within 8).
- Gemini HTTP attempts: **11** (within 18), including bounded retries and a
  continuation after a provider cooldown.
- New OpenAlex/Semantic Scholar requests: **0** (within 8).
- Completed segment checkpoints: **4**.
- Completed individual-paper analyses: **0**.
- Accepted real cross-paper candidates / completed live verification searches:
  **0 / 0**.

Gemini returned HTTP 503 during consolidation. The first failed run had used
eight attempts; after cooldown, the continuation reused the four checkpoints
without resending their source text but exhausted three bounded consolidation
attempts. The model was not switched, billing was not enabled, and further
repeated availability requests were stopped. Seven of the authorized Gemini
attempts remain unused; this does not authorize unbounded retries later.

A local audit of the saved segment responses found **30 of 30 quoted passages**
in the extracted text on their claimed physical pages. This is an automated
text-location check on unconsolidated segment responses. It is **not** measured
gap precision/recall, semantic correctness, independent citation accuracy, or a
completed paper analysis. Segment proposals were not promoted into final gaps.

No purchase or paid service was enabled. The requests used a model with published
free-tier text pricing and researcher-confirmed billing-disabled settings;
expected API charges are $0. Provider billing records were not independently
queried, so no invoice-based spending measurement is claimed.

All source PDFs, checkpoints, evaluations, hashes, private configuration and
generated outputs remain local and Git-ignored. The local budget ledger is
`data/technical-evaluation/live-budget.json`; subsequent evaluation must read it
before continuing so these limits are not accidentally reset.

## Reviewable outputs

- **Synthetic completed example:**
  `reports/research-intelligence-demo/research-report.html` and optional
  `research-workbook.xlsx` in the same folder. The banner explicitly identifies
  fixture papers and findings as synthetic. It demonstrates two candidates,
  one already addressed and one partially addressed, with one eligible priority
  question. It is not an academic result.
- **Actual incomplete technical evaluation:**
  `reports/technical-evaluation/research-report.html` and
  `reports/technical-evaluation/research-workbook.xlsx`. These show no accepted
  research questions and explicitly describe the capacity failure; zero accepted
  questions does not mean the literature contains no gaps.
- **Detailed local audit:** acquisition/extraction comparisons, segment evidence
  audit, model failures, budget counts and canonical run JSON are under
  `data/technical-evaluation/`. Generated research material is not in Git.

The implementation is ready for review and an authorized continuation when the
provider is available. The four original PDFs and independent human annotations
are still required before reporting research-gap precision/recall or expanding
the study to 20–50 papers.

## Consolidation reliability follow-up — November 3, 2026

This follow-up preserves the preceding evaluation and its original files. It
does not replace the four-paper benchmark or introduce new research features.

### Observed request and checkpoint state

The four saved checkpoints belong to the fraud/risk-assessment paper
(`10.32628/cseit2410787`). They use the original `individual-paper-v2`, configured
`gemini-3.5-flash`, and the cached physical-page extraction. The old consolidation
request was **18,647 bytes**, with a **1,847-byte output schema**, an **8,192-token
output ceiling**, 28 claim records, and 30 quotation occurrences. Four quoted
page/text pairs were repeated; there were 26 unique pairs. Five claim records
were missing-section placeholders rather than substantive paper findings.

This is a modest request size, not evidence of a payload-limit defect. The four
successful source responses finished normally. Their cached usage metadata
records 807–3,027 reasoning tokens in addition to visible output, which is
relevant when choosing an output ceiling but does not explain HTTP 503.

Google documents 503 as temporary service overload/unavailability:
[official API error reference](https://ai.google.dev/gemini-api/docs/generate-content/api-errors).
The actual provider-side root cause for this batch has **not** been established.

### Implemented changes

- Consolidation now asks Gemini to select source claim IDs rather than regenerate
  every claim, quotation and page reference in a second full analysis object.
- Exact duplicate claims/passages are cataloged once with their segment
  provenance. All 26 unique page/quotation pairs remain. The five unestablished
  placeholders become coverage metadata; the original checkpoints stay unchanged.
- Materialization restores original wording, quotations, physical pages and
  explicit/inferred labels. Unknown IDs, wrong claim roles, duplicated selections,
  invented legacy claims and more than three selected questions are rejected.
- Evidence is still checked against the original extracted pages after selection.
  Selection is an AI interpretation requiring review, not automatic semantic or
  literature validation. Failed selection never becomes a mechanical "success."
- Successful selections receive their own versioned cache, in addition to final
  analyses. Existing segment keys are unchanged; compatible older completed
  analyses and exact source-matching legacy outputs remain reusable.
- The transport supports a one-attempt, stop-on-503 policy for this constrained
  evaluation. Existing default three-attempt behavior remains for other callers.
- An approved-attempt ledger reserves each attempt atomically **before** HTTP.
  Existing counters are never initialized/reset. Cache hits consume no allowance;
  invalid, locked or exhausted ledgers block network access.

The revised request was **16,617 bytes** (10.9% smaller), with **23 selectable
claims** and a **512-byte output schema** (72.3% smaller). The single live trial
used a 2,048-token ceiling. Offline inspection of the saved reasoning-token usage
then led to a conservative final ceiling of **4,096**, half the previous ceiling,
to retain reasoning headroom around the short selection response. This final
token-ceiling adjustment has mocked coverage but was not retried live.

### Live outcome and remaining authorization

The ledger was inspected at **11/18** Gemini attempts before any live work.
Exactly **one** revised consolidation request was sent. It reused all four
checkpoints without resending original PDF page/segment text; the request contained
saved structured claims and brief evidence quotations. The provider again returned HTTP 503.
Live work stopped immediately: no automatic retry, model switch, second-paper
analysis, metadata verification or PDF request followed.

Current totals are **12/18 Gemini attempts used, 6 remaining; 5/8 PDF requests
used; 0/8 metadata attempts used**. The ledger retains its previous counts and
now records the pre-request reservation. No billing or paid usage was enabled.
No additional allowance is inferred from a new process or report generation.

Real completed paper analyses remain **0**; accepted real-paper gaps, cross-paper
findings and live verification results remain **0**. The four checkpoints and
their earlier 30/30 text-location audit remain intact. No synthetic output or
mechanical combination was substituted for a completed analysis.

### Research-quality review and outputs

Offline reading of the segment responses confirms that the study describes a
conceptual framework. Its proposal to test the architecture on transaction data
is not an empirical demonstration of fraud-detection performance. A segment's
automation-related question is labeled explicit even though its quotation only
acknowledges data-quality problems; it needs attribution and semantic review.
Locatable quotations alone do not resolve those issues.
Reference-only text must not supply the current paper's conclusions. These are
qualitative triage observations, not independent human benchmark annotations or
accuracy measurements. They have not been promoted to accepted research gaps.

The honest follow-up outputs are:

- `reports/technical-evaluation-reliability/research-report.html`
- `reports/technical-evaluation-reliability/research-workbook.xlsx`
- Local comparison, first-paper failure, semantic triage and run records under
  `data/technical-evaluation/reliability/`.

The earlier `reports/technical-evaluation/` and all previous run records remain
unchanged. The final offline suite passes **171 tests** (the existing 157 plus
14 new reliability regressions), including real mocked HTTP 503 continuation,
checkpoint/selection cache reuse, wrong pages, attribution preservation and
persisted budget exhaustion. No test uses a live API.

The consolidation implementation is more economical and resumes correctly under
mocks. A successful real consolidation remains **unverified**, because the revised
live request also received 503. Before the November 16 demonstration, resume only
when the provider is available, preserve the six-attempt remainder, prioritize one
completed paper, then review its findings/attributions before attempting further
papers or counterevidence searches. The original four benchmark PDFs and
independent human annotations are still needed for measured research accuracy.
