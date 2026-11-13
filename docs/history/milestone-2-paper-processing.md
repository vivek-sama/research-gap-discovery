# Milestone 2: individual-paper processing

Implemented scope: a final discovery relevance improvement, PDF acquisition and
manual import, PDF text extraction, individual-paper Gemini analysis, and source
quote validation. No cross-paper analysis, literature verification, final
opportunity ranking, or HTML dashboard is implemented.

## Environment and dependency verification

Use the existing Python 3.15.2 environment outside OneDrive. From the repository root:

```powershell
$pythonExe = 'C:\Users\vivek\AppData\Local\venvs\research-gap-discovery\Scripts\python.exe'
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
& $pythonExe -m pip install --only-binary=:all: -r requirements.txt
& $pythonExe -m unittest discover -s tests -v
& $pythonExe -m processing --help
```

`pypdf==6.21.4` is the sole required dependency. Its pure-Python wheel was checked
with pip's binary-only dry run, installed in that environment, and exercised on
synthetic multipage PDFs. `pip check` passed. Tests require this environment or
another environment with `requirements.txt` installed.

PyMuPDF was checked first as requested. Pip resolved its compatible
`1.28.2-cp310-abi3-win_amd64` wheel without extra dependencies. Installation
succeeded, but import failed because Windows Application Control blocked its
native `_mupdf` DLL. No system policy was changed. `auto` prefers PyMuPDF when it
can load and otherwise records a warning and uses pypdf. Optional installation
on a machine where policy permits the DLL:

```powershell
& $pythonExe -m pip install --only-binary=:all: -r requirements-pymupdf.txt
```

The PyMuPDF adapter has a mocked API-contract test; its native extraction could
not be exercised here. Native compatibility must not be inferred from that test.
Official references: [PyMuPDF installation/package](https://pypi.org/project/pymupdf/),
[text blocks and positions](https://pymupdf.readthedocs.io/en/latest/app1.html),
[pypdf package](https://pypi.org/project/pypdf/), and
[layout text extraction](https://pypdf.readthedocs.io/en/latest/user/extract-text.html).

## Discovery classification

The existing lexical scores remain for comparison with Phase 1. A separate
metadata direction classifier adds `relevance_category` and `relevance_reasons`:

- `core`: AI methods connected to startup evaluation, investor decisions,
  screening, due diligence, reliance/trust, information asymmetry or similar
  analytical tasks in a venture/startup context.
- `related`: investment **in** AI companies, startup AI innovation, general
  prediction/financing, or adjacent financial research without established
  AI-assisted investor use.
- `unrelated`: no meaningful venture/financial relationship in available metadata.

Core papers sort before related papers, even when a related paper's old lexical
score is higher or it has an SSRN copy. Related papers remain eligible under the
existing threshold, and unselected related metadata is retained as
`background_papers`. The classifier adds no API calls. Its version and reasons
are saved; it is a heuristic for researcher review, not a semantic ground truth.
An investment-in-AI title can still be core if its abstract explicitly establishes
AI use for investment analysis. Other research topics keep general lexical ranking.

The pre-existing `phase-1-evaluation.md` was untracked at the start and is
preserved unchanged. Its earlier relevance judgments and availability/cost
statements describe that reported run, not measured accuracy or fresh provider
verification for this milestone. In particular, its investment-in-AI example is
now treated as background by the new classifier.

## Select a paper and acquire/import its PDF

List the stable identifiers from a discovery export (includes background records):

```powershell
& $pythonExe -m processing list --input data/discovery.json
```

Use an identifier from that output in the commands below:

```powershell
$paperId = '<paper identifier from list>'
# Network download only after approval to retrieve the selected public PDF:
& $pythonExe -m processing acquire --input data/discovery.json `
  --paper-id $paperId --approve-downloads

# Or import a PDF you are authorized to use; this command sends nothing externally:
& $pythonExe -m processing import --input data/discovery.json `
  --paper-id $paperId --pdf 'C:\path\to\authorized-paper.pdf'
```

Provider-reported direct PDF links are tried in their supplied order, up to three
unique links. No landing-page scraping, PDF URL guessing, paid APIs, browser
sessions, or authentication are used. All SSRN hosts are blocked for automated
retrieval; obtain an authorized copy yourself and import it. A public link is
not proof of download rights or accessibility. HTTP denials, rate limits, HTML
CAPTCHA/login pages, and paywalls are reported, never bypassed.

Downloads enforce public HTTPS on port 443, reject user-info and credential-bearing
query parameters, validate all resolved IP addresses, and pin a validated IP for
the connection while retaining hostname TLS verification. Each redirect is
validated independently (maximum three); private/loopback/link-local/multicast,
mixed-public/private DNS answers and IPv6 transition addresses are refused.
No API transport, API headers, cookies, credential stores, or proxy environment
are shared with PDF downloads. The HTTP request timeout is 10 seconds, with a
90-second elapsed-time guard checked between requests/reads. OS DNS resolution
and blocking reads can outlast a guard check; this is not a hard process deadline.

The maximum file size is 30 MiB, enforced from declared size and streamed bytes.
Only PDF/octet-stream responses are considered, then signature, end marker, page
structure and encryption are checked. Compressed HTTP responses are refused.
Conservative validation can reject unusual legitimate PDFs; manual import still
requires a parseable, complete, unlocked PDF. There is no auto-retry storm on
document hosts; retries are explicit later invocations.

Acquisition statuses: `downloaded`, `manually_imported`, `access_restricted`,
`pdf_unavailable`, `download_failed`, and `invalid_pdf`. Failures preserve previous
successful artifacts. URLs are never treated as proof that a PDF was retrieved.

Stable paper IDs use normalized DOI first, then a source ID, then normalized
title/year/authors. PDFs live at `data/pdfs/<sha256>.pdf`. Repeated acquisition
checks the file hash and reuses it; duplicate content can share one local file
across metadata records. This detects byte duplicates, not equivalence between
different publisher/preprint versions. Reimporting a changed PDF creates a new
content version. Complete bibliographic metadata before starting the benchmark:
adding a DOI later changes a metadata-derived paper ID.

## Extract text and inspect coverage

```powershell
& $pythonExe -m processing extract --input data/discovery.json `
  --paper-id $paperId --engine auto
& $pythonExe -m processing show --paper-id $paperId --kind extraction
```

Extraction stores every physical page, including empty pages, with its one-based
PDF page number. Printed page labels are separate and only supplied where the
PDF has them. Text blocks/coordinates are retained with PyMuPDF; its simple gutter
heuristic orders clear two-column pages and warns about that heuristic. pypdf
uses layout text and warns that columns may interleave. Paragraph spacing is
preserved where the source permits. Common headings are recognized, not inferred
as authoritative section boundaries. Tables, equations, references, footnotes,
rotated text, complex layouts, and hidden OCR layers still require visual checks.

Results are bounded to 250 pages and two million extracted characters. Excess
documents fail explicitly instead of being silently shortened. Missing, corrupt,
encrypted, sparse, repaired or suspect-encoding text is flagged. Empty/image-only
PDFs produce `scanned_or_no_text`. Mixed missing-text pages produce `partial`,
with page lists and quality counts. Sparse title/reference pages can also trigger
this conservative status. No OCR is performed. Partial status exits the CLI with
code 2 to draw attention to incomplete coverage; its text remains available.

`extracted` means the available physical PDF text passed the checks, not that
the publication is independently known to be complete or its interpretation is
correct. Inspect PDF identity and completeness yourself. An acquired abstract
or excerpt is not a substitute for the complete paper.

Text/page JSON lives under `data/text/`; the same structured pages and quality
flags are in SQLite. Extraction caches include PDF hash, engine, engine version,
and extraction version. Changing the PDF requires reimport/re-extraction, and
analysis refuses stale or changed source files. An abstract in discovery metadata
is never silently substituted for unavailable PDF text.

## Approved single-paper Gemini analysis

No new live model analysis was performed for this implementation. Complete all
offline preparation before approving a real test. Verify provider-side billing is
disabled and the selected model currently has free-tier quota. An environment
flag cannot prove either fact. Use the existing private `GEMINI_API_KEY`, and set
`GEMINI_ANALYSIS_MODEL` if a separate model is wanted; otherwise `GEMINI_MODEL` is
used. The prior discovery report names a model that worked for that run; this
does not establish current availability. There is no automatic model probing or
fallback and no paid execution path.

After approval, after inspecting the PDF, and only if its submission is authorized:

```powershell
$env:ENABLE_PAID_API = 'false'
# Set true only after independently verifying the provider's free-tier settings:
$env:FREE_TIER_CONFIRMED = 'true'
& $pythonExe -m processing analyze --input data/discovery.json `
  --paper-id $paperId --confirm-paper-match `
  --approve-live-analysis --authorize-provider-submission
```

`--authorize-provider-submission` is explicit authorization to send this selected
paper's text to Gemini, including any confidential/unpublished material it
contains. Do not set it for material you have not authorized for this provider.
No whole local directory is uploaded. No provider-sharing authorization is
inferred from permission to import or extract. `.env` is not auto-loaded.

Full-text and partial-text scopes remain separate. Default analysis rejects
partial extraction. Use `--allow-partial` only after reviewing the missing pages;
the result remains `partial_pdf_text` with `full_text_available=false`. There is
no abstract-only analysis mode in this milestone; absent PDF text yields a failure
record rather than a full-text analysis.

The model receives the paper title and page-tagged fragments, not human benchmark
answers or unrelated local files. The schema includes objective, main findings,
major limitations, future research, and at most three significant unanswered
questions, each with explicit/inferred kind, reason unresolved in this paper,
short evidence passages and physical page numbers. Local schema validation
rejects missing/unexpected fields, malformed/truncated responses, invalid kinds,
oversized quotes and over-three-gap responses; there is no silent truncation.

Long papers are split into at most 24 segments of 12,000 source characters. Every
source character is retained with original page and offset. Excess papers are
rejected before calls. Each segment is analyzed once; multiple segments receive
one final consolidation request concerning that same paper only. Completed
segments are checkpointed so a later quota failure can resume. Consolidation has
a separate size bound and never silently discards segments.

Provider calls reuse discovery's transport: at most 60 HTTP attempts per command,
three attempts on retryable errors, rate spacing, bounded exponential backoff,
`Retry-After`, host isolation, 30-second request timeout, and response-size bound.
Malformed schema results are reported rather than triggering new model probes.
Failures do not replace earlier successful analysis records. The transport's
seven-day response cache and persistent analysis/segment artifacts prevent
repeating completed inputs. Analysis cache identities include content, page text,
paper title/scope, model, extraction version, prompt version and segmentation policy.
Changing any of those inputs can require a new approved run.
Changes to discovery rank or search provenance do not resubmit unchanged text.

## Evidence validation and local records

Each quote is matched on its claimed page after whitespace normalization only.
Quotes are not reconstructed, punctuation is not fabricated, and page numbers
are not guessed. Missing quotes or wrong pages stay in the result with
`unverified`, `quote_not_found`, or `invalid_page` statuses. A successful quote
match is `verified_quote`, meaning text location only. Explicit gaps without
recognizable author-limitation/future-research cues are flagged. Inferred gaps
are labeled AI interpretations and never attributed directly to the authors.
Field-wide absence/novelty language is flagged; every gap records
`literature_verification_status=not_performed`.

**Quote location does not establish that a claim follows from that quote.** All
analyses carry `human_review_required`; semantic correctness, significance and
author attribution need researcher review. No system status certifies novelty.

`data/discovery.sqlite3` is reused with additive `artifacts` and
`processing_events` tables; discovery history/cache remain intact. Successful
acquisition/extraction/analysis artifacts are versioned; failures are events.
Every analysis records original metadata, DOI/source URLs/publication status,
paper/content/analysis IDs, availability and scope, objective/findings/limitations,
explicit and inferred question lists, stable gap and evidence IDs, page references,
model/prompt/extraction versions, timestamps, warnings and validation status.

Per-stage JSON exports are under `data/processed/<paper-id>/`; failure exports
use `*-last-failure.json` and preserve earlier successful exports. Retrieval
needs no network, credentials or rerun of the pipeline:

```powershell
& $pythonExe -m processing show --paper-id $paperId --kind analysis
```

All PDFs, databases, text and generated JSON remain inside ignored `data/`.
Only source code, documentation and synthetic fixture generators are tracked.
Run one local writer at a time; close database tools before moving/syncing files.
OneDrive sync is not a transaction-safe SQLite backup. No per-paper Excel export
or final reporting UI is created.

## Four-paper benchmark preparation

No actual benchmark PDFs were present in the project's data directory at the
start of this milestone. The four supplied titles are starting references only;
authors, years, DOI, findings and gaps have not been invented.

```powershell
Copy-Item docs/benchmark-template.json data/benchmark.json
# Edit data/benchmark.json with verified bibliography and independent human answers.
& $pythonExe -m processing list --input data/benchmark.json
& $pythonExe -m processing import --input data/benchmark.json `
  --paper-id '<identifier from benchmark list>' --pdf 'C:\path\to\actual-benchmark-paper.pdf'
```

Then extract using `--input data/benchmark.json`, visually confirm page mappings,
and request approval for one small live analysis before expanding to all four.
Keep human annotations independent and complete them before examining model
results. The importer drops `human_annotations` from `Paper` metadata; the
analyzer never reads that answer key. The template provides fields for findings,
author-stated limitations, major unanswered questions, short passages/physical
pages, version, confidence, adjudication and measured count denominators.
Leave precision/recall null until actual PDFs and annotations have been compared.

## Validation performed and next milestone boundary

The full suite passes **103 tests** (41 pre-existing discovery tests plus 62 new
tests). Tests use synthetic PDFs and mocked network/model responses, including
the import → extract → analyze → stored-result workflow. Covered cases include
direction classification, restricted/missing/invalid/encrypted PDFs, duplicates,
size/deadline/redirect limits, public-IP pinning, no credential forwarding,
multipage/empty/two-column/corrupt PDF handling, extraction cache invalidation,
schema failures, false quotes/pages, unsupported conclusions, partial/abstract
boundaries, segment resumption and temporary/quota failures. No tests were skipped.

Research validation: **zero real papers processed, zero live Gemini/metadata/PDF
requests for this milestone, $0 provider API charges incurred by this work**.
Package-index requests installed dependencies only. Synthetic evidence matches
were validated against synthetic extracted pages; no real gap examples, precision,
recall or runtime performance claims are offered. PyMuPDF's native import failure
and the tested pypdf fallback are material environment limitations.

Next steps require the original benchmark PDFs, independent human annotations,
and an explicitly approved free-tier single-paper analysis. After that validation,
cross-paper synthesis and adversarial literature re-search can be developed as
separate milestones. This implementation makes no claim that any candidate is a
novel, literature-wide research opportunity.
