# Complete research-intelligence workflow

This is a local research assistant for AI in venture-capital investment decisions,
not an exhaustive literature search or a novelty certification system. It connects
the existing discovery and paper-processing modules to cross-paper comparisons,
counterevidence verification, four separate scores, researcher decisions, one HTML
report and an optional Excel workbook. No additional dependencies were needed.

## Environment, tests and an offline demonstration

Use Python 3.15.2 in the existing environment outside OneDrive:

```powershell
$pythonExe = 'C:\Users\vivek\AppData\Local\venvs\research-gap-discovery\Scripts\python.exe'
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
& $pythonExe -m unittest discover -s tests -v
& $pythonExe -m research demo --excel
```

The demonstration constructs synthetic PDFs, imports/extracts them, supplies mocked
structured paper analyses, compares two recurring questions, searches a mocked
answering source, classifies one as addressed and one as partially addressed, and
exports one eligible priority question. Synthetic papers, queries, findings and
model responses are labeled throughout. Zero provider requests are made. This
demonstrates integration and traceability, not research precision/recall.

Open `reports/research-intelligence-demo/research-report.html` in a browser.
`research-workbook.xlsx` in that folder contains multiple worksheets in one
workbook. Data/PDFs and versioned run JSON stay under `data/synthetic-demo/`.

## Credentials and approval boundaries

Use private environment variables or explicitly load the ignored `.env`:

```powershell
& $pythonExe -m research --env-file .env run --help
```

Supported settings are documented in `.env.example`. The loader accepts known
`KEY=value` assignments only, never runs shell commands, and does not print keys.
Existing process variables take precedence. `.env` is never committed. Do not put
real credentials in example files, command arguments, chat, or source code.

`GEMINI_ANALYSIS_MODEL` selects the configured structured-output model, falling
back to `GEMINI_MODEL` only when unset/blank. There are no model-availability probes,
automatic upgrades or paid-model fallbacks. Gemini Developer API access is separate
from ChatGPT Plus and Google AI Pro subscriptions.

New live calls require `--approve-live`, `--authorize-provider-submission` and
`FREE_TIER_CONFIRMED=true`. Setting the flag does not independently prove Google
billing is disabled: verify provider-side settings before approving a batch.
`ENABLE_PAID_API=true` is refused; no billing setup or purchases are implemented.
The maximum project budget remains $10, but this implementation is designed for
authorized free-tier use. See [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing.md)
and [structured output contracts](https://ai.google.dev/gemini-api/docs/generate-content/structured-output).

Provider-sharing authorization covers the selected paper text/structured analyses,
including any confidential or unpublished material. Importing or extracting a PDF
does not imply permission to send it externally. Approve a bounded batch rather
than individual calls, and identify exactly which papers may be submitted.

Default command budgets are 30 Gemini attempts, 60 metadata attempts and 20 PDF
requests, including retries/redirects. Override with `--gemini-limit`,
`--metadata-limit`, `--pdf-limit` after agreeing the batch. Model/metadata clients
use existing bounded retries, rate spacing, cooldown handling and response caches.
AI calls have a 60-second timeout; metadata retains 30 seconds. PDF safeguards
from Milestone 2 remain, with an additional total request budget.

## Discover from a broad topic, then select papers

For a previously approved free-tier discovery batch:

```powershell
& $pythonExe -m research --env-file .env run --discover `
  --topic 'Artificial Intelligence in Venture Capital Investment Decision-Making' `
  --keyword 'investor confidence' --max-papers 5 --max-verify 0 `
  --approve-live --authorize-provider-submission
```

Gemini generates academic terminology and queries. OpenAlex, Semantic Scholar and
SSRN-indexed copies are searched from 2020 onward, deduplicated, direction-classified
and expanded by one citation/reference round. This command does not download PDFs
unless `--approve-downloads` is supplied. It can generate an honest incomplete
report when full-text analyses are not yet available. The discovery export remains
`data/discovery.json` unless a local data override is selected.

List identifiers, choose a small set, and obtain authorized copies:

```powershell
& $pythonExe -m processing list --input data/discovery.json
$paperId = '<identifier from list>'
& $pythonExe -m processing import --input data/discovery.json `
  --paper-id $paperId --pdf 'C:\path\to\authorized-paper.pdf'
& $pythonExe -m processing extract --input data/discovery.json --paper-id $paperId
& $pythonExe -m processing show --paper-id $paperId --kind extraction
```

Authorized automatic acquisition is available through the existing `processing
acquire --approve-downloads` command. No SSRN access restrictions, authentication,
CAPTCHAs or paywalls are bypassed. No verification phase automatically downloads
new counterevidence PDFs: use metadata provisionally or separately authorize an
import/download and analysis, then refresh verification.

## Inspect real PDF quality before analysis

Check title, authors, year/version and DOI against the PDF. Inspect the first,
middle, conclusion/limitations and final pages; compare physical page numbers with
printed labels. Empty or sparse text, scanned pages, damaged encoding and repaired
documents remain explicitly flagged. Recurring margin lines, possible columns,
tables/figures/equations and uncertain reading order now receive page-level review
notes. Source text is retained verbatim; headers are not silently removed from
the evidence record. No OCR infrastructure was introduced.

PyMuPDF now loads in the execution environment without a Windows policy change;
pypdf remains supported as fallback. The actual two-paper technical comparison
found all physical pages in both engines, repeated headers and substantial layout
spacing differences. That observation does not establish that pypdf universally
preserves reading order. Only visually sampled pages were inspected. Extraction
quality must be reviewed per paper; `full_pdf_text` describes extracted PDF scope,
not guaranteed accurate interpretation of every page or table.

## Analyze selected papers and synthesize questions

After explicit approval and PDF identity checks:

```powershell
& $pythonExe -m research --env-file .env run --input data/discovery.json `
  --topic 'Artificial Intelligence in Venture Capital Investment Decision-Making' `
  --paper-id '<first selected identifier>' --paper-id '<second selected identifier>' `
  --max-papers 5 --max-verify 1 --confirm-paper-match `
  --approve-live --authorize-provider-submission --excel
```

Existing acquisitions, exact extraction versions and completed analyses are reused.
New analyses use at most three important candidate gaps per paper. Segments
preserve every source character and original page/offset. The complete workflow
uses 48,000-character segments by default (`--segment-chars`, maximum 96,000);
the existing individual-paper API keeps its smaller default. At most 24 segments
are permitted; exceeding bounds fails explicitly. Successful segments are saved
before consolidation so quota/capacity failures can resume. Reference lists are
explicitly identified in instructions as bibliography, not the paper's findings.

Partial extraction is rejected by default. `--allow-partial` explicitly opts in
while retaining `partial_pdf_text`; an abstract is never silently promoted to
full-text analysis. Quote validation checks original page text. Empty quotations,
boolean page numbers, unknown pages and fabricated passages cannot validate.

Cross-paper synthesis consumes structured claims, their source IDs and brief
located passages, rather than resending entire PDFs. It proposes up to 15 questions
only when supported, linking at least two source papers for semantic candidates.
It can identify recurring limitations, methodological restrictions, connections
and potential contradictions. Different samples, tasks, outcomes or methods are
recorded as context differences instead of automatic contradictions. Minority
claims and their evidence stay in the catalog and report.

Broader questions are labeled cross-paper AI inferences even when their source
limitations were explicit. Unknown claim/evidence IDs are rejected. Quotes are
rechecked against the exact extraction version and PDF hash, not trusted merely
because an incoming record says `verified`. Exact local grouping is available
without API calls and is explicitly distinguished from semantic synthesis. A
model failure retains that fallback and a visible failure warning.

## Counterevidence verification and scoring

For up to `--max-verify` candidates, Gemini generates 2–4 answering-study queries;
the default executes at most two per candidate. Queries seek experiments,
alternative terminology, answers and contrary findings. Searches reuse both
academic providers and SSRN-oriented OpenAlex filters, from 2020 onward. Dates,
queries, provider operations, limits, errors, raw results and assessed study IDs
are recorded. Unexecuted/planned queries are distinguished from completed calls.

At most eight studies are assessed by default; all retrieved metadata is retained.
Known authorized full-text analyses/evidence are reused. Otherwise titles and
abstracts remain metadata/abstract scope, and any apparent answer is provisional.
Missing abstracts, failed APIs and zero hits yield uncertainty, not proof of a gap.

Verification statuses are:

- `already_addressed`: located full-text passages appear to substantially answer
  the question; semantic confirmation is still required.
- `partially_addressed`: located full-text evidence addresses only part.
- `supported_within_searched_literature`: supported unresolved-question evidence,
  multiple reviewed full-text assessments and completed countersearch coverage
  support further investigation in that searched set only.
- `uncertain`: insufficient source access, metadata-only assessment, incomplete
  coverage, conflicts, unsupported quotations or other uncertainty.

Conflicting full-text findings force uncertainty. Every attempt is audited and
prior results are retained. Results can be reused for seven days; request
`--refresh-verification` to retry a partial search after providers recover.

Four separate ordinal scores use a versioned rubric, never a weighted probability:

- **Academic importance:** central investor decision problems can score 5 even
  when difficult; adjacent/exploratory questions score lower with reasons.
- **Evidence strength:** missing evidence scores 1; one paper 2; located evidence
  from two papers 3, three or more 4. Score 5 additionally needs human approval and
  supported verification. Semantic review remains necessary.
- **Apparent novelty:** unknown/answered 1, partial 2, supported searched-set status
  3; broader completed coverage plus human approval can support 4. Unknown is
  explicitly insufficient evidence, not a finding of low inherent novelty. No
  bounded automatic search earns a claim of globally established novelty.
- **Feasibility:** restricted-data questions can score 1, unknown 2, unconfirmed
  public-data access 3, and a plausible student experiment 4. Methods/data access
  and recruitment remain assumptions for researcher review.

Up to five evidence-linked, non-rejected, not-already-addressed candidates enter
the priority list. Fewer are displayed when support is insufficient. Pending or
uncertain candidates remain visibly pending/uncertain, never automatically
approved. High importance and low feasibility are kept separate.

## Human decisions and report regeneration

The run command prints a canonical JSON filename and output paths. Record a
decision using a candidate ID from that run:

```powershell
& $pythonExe -m research review --run 'data\research-runs\<run-id>.json' `
  --candidate-id '<candidate-id>' --decision rejected --comment 'Needs a narrower outcome'
& $pythonExe -m research report --run 'data\research-runs\<run-id>.json' --excel
```

Rejections require a reason. Approvals, rejections, changes and comments remain
append-only history. Rejected candidates are retained and do not trigger new
verification calls. Regenerating a report incorporates current decisions without
repeating discovery, PDF processing or model calls. Technical/synthetic stores are
separate: select their data directory via `RESEARCH_DATA_DIR` when reviewing them.
Material changes to an approved proposal require renewed human review; a prior
rejection is not automatically reopened by a regenerated explanation.

One self-contained HTML file contains summary counts, up to five priority
questions, source passages/pages, answering/counter studies, separate scores,
method suggestions, review history, cross-paper findings, literature metadata,
search audit, methods and limitations. All text is escaped, unsafe URL schemes
are rejected, and there are no external assets or scripts. The optional workbook
contains papers, individual gaps, candidates, verification, rankings, evidence,
review history and search audit worksheets. Text cells cannot execute formulas;
Excel cell limits are marked with a pointer to the complete canonical JSON.

## Storage, backup and multi-device use

Existing `data/discovery.sqlite3` remains the default. New tables/records are
additive; no existing data was relocated. Models, prompts, method/rubric versions,
PDF hashes, extraction versions, evidence, coverage, errors and timestamps remain
traceable. Search metrics count actual recorded operations and separate failed
ones. Human precision/recall remain null until independently annotated.

For future use, `RESEARCH_DATA_DIR` may select an absolute path outside OneDrive,
or a subdirectory of ignored `data/`. No migration is automatic. A new directory
starts with its own store; select the original path to retrieve original records.
Do not place generated datasets in unignored repository folders.

```powershell
& $pythonExe -m research backup --destination 'C:\local-backups\research-2026-11-03.sqlite3'
```

This uses SQLite's backup API and refuses to overwrite an existing backup. Copy
PDF/text files separately after processing has stopped. Use one writer and one
computer at a time; close SQLite tools and wait for OneDrive synchronization to
finish before switching devices. Keep a consistent snapshot rather than editing
the same synced database simultaneously. Never commit PDFs, databases, `.env`,
generated reports or annotated benchmark data.

## Actual research evaluation and next scale

The four original benchmark PDFs are still absent from the original project data
directory. `docs/benchmark-template.json` is preserved unchanged. Copy it to
`data/benchmark.json`, fill verified bibliography/version information, add the
actual authorized PDFs using `processing import`, and independently annotate
findings, limitations, significant unanswered questions and short page passages
before comparing with model results. Do not submit the human answer key to Gemini.

The approved two-paper public technical demonstration is separate, under
`data/technical-evaluation/`. Its local evaluation files record acquisition,
extraction, API progress, failures and any completed analyses. These papers are
conceptual-framework demonstrations, not substitutes for the four originals or
an independent accuracy benchmark. Provider capacity can interrupt analysis even
when free-tier settings are configured correctly. Stored checkpoints permit a
later authorized continuation without retransmitting completed segments.

Validate the 4–5-paper pilot, paper identity, page locations, author attribution,
semantic evidence, contradiction comparability, source quality and practical data
access before expanding to 20–50 papers. No measured research-gap precision,
recall or globally novel opportunity is claimed by this implementation.
