# Research-intelligence validation handoff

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
