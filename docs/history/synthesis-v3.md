# V3 synthesis: claim selection and deterministic citations

**Historical v3 guide.** The researcher subsequently executed v3: HTTP 200, STOP,
valid JSON/schema, 18,827 input tokens and 2,993 output tokens, followed by
`wrong_paper` at `$.paper_comparison[0].assessment`. Its spent receipt/result are
preserved; the ledger is now 18/18 and exhausted. Statements below about an unused
receipt and one remaining attempt describe v3's implementation milestone. See the
[architecture fix](synthesis-architecture.md) for current v4 preparation and private
failure recovery. Do not repeat the spent command or alter the exhausted ledger.

V2 completed generation (HTTP 200, STOP, 3,444 output tokens, valid JSON/schema),
then failed its first paper assessment's claim/evidence association check.
The retained diagnostics establish that validation stage, but do not identify the
specific wrong references because failed response content was not retained.
The v1 and v2 attempt receipts/results remain untouched. This milestone makes
**zero external research API requests** and does not recover or repair those failed
responses. A future synthesis requires a fresh, separately authorized v3 request.

## Citation contract

`analysis.exploratory_claims` defines
`external-exploratory-synthesis-v3-claims`. Gemini writes semantic interpretations
and selects claim aliases in `claim_ids`. Paper comparisons retain their `paper_id`
label. No response field accepts model-generated `evidence_ids`, quotations, pages
or citation mappings. Unknown, wrong-kind, duplicate, empty, excessive or excluded
claim references fail; none are guessed, normalized into another identity or merged.

Python expands exact P/C aliases to immutable paper/claim IDs, checks the selected
claims, and attaches **every** original evidence record associated with each claim.
It checks claim identity/status, unique evidence links, evidence identity, located
quote status, source paper, PDF hash and physical page range. The original catalog
builder first revalidates all eligible claims and quotations against the actual
persisted source PDFs/extractions. It preserves the 50 eligible claims and 48
distinct evidence passages, external ChatGPT provenance and source warnings.
The pre-existing quarantined Kleinert limitation remains excluded; Bonelli's
partial-extraction warnings remain. No review decisions or databases are changed.

Each materialized cited statement contains:

- Original `claim_ids` and complete `evidence_ids`.
- `claim_evidence_ids`: every original claim-to-evidence association.
- `supporting_evidence`: exact quotations, original paper identity, physical PDF
  pages, PDF hashes and original quote-validation metadata.
- `supporting_paper_ids`.
- `citation_origin: deterministic_verified_source_catalog`.

Shared passages appear once in a statement's evidence list, while all per-claim
links are retained. The legacy cap on AI-generated evidence references does not
truncate the deterministic attachments; they are bounded by the validated catalog.
Cross-paper relationships/opportunities still require claims with located evidence
from at least two distinct papers. Comparisons cite their own paper, and opportunity
discussion/counterevidence must stay within its declared source papers. Duplicate
questions, unsupported citations and model claims of literature-wide novelty still
fail. Verbatim source quotations are attached after the model-prose novelty check
so a quoted author's words are not confused with the model's own assertions.

The source request still contains all claims and source passages and uses the
established reversible aliases. Read-only evidence indexes remain input context;
the model is never required or permitted to reconstruct their mappings in output.
V1/v2 schemas, instructions and original input keys reproduce unchanged. Their
default validation limits remain unchanged. Shared semantic integrity checks are
reused after each version validates its own raw response schema.

## Offline preflight

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m research.synthesis_v3 preflight --env-file .env --confirm-free-tier-and-billing-disabled
```

The existing key is read privately; neither `.env` model setting is changed.
The original ledger and free-tier/billing checks still apply. Preflight constructs
the exact request through the existing JSONModel/wire adapter without opening an
HTTP connection, writing an attempt receipt or reserving allowance.

Measured against the actual benchmark on November 4, 2026:

| Measure | Result |
|---|---:|
| Papers / eligible claims / evidence passages | 4 / 50 / 48 |
| Candidate individual-paper questions | 12 |
| Request bytes, including schema | 57,960 |
| Schema bytes | 2,609 |
| Estimated input tokens, UTF-8 bytes / 4 | 14,490 |
| Target / maximum output tokens | 2,500–4,500 / 8,192 |
| Existing internal ledger | 17/18; one remains |
| V3 receipt | Unused |
| Live requests in this milestone | 0 |

Exact v3 input key:
`5c63a97319a26fb5fdf96f8730572bc7fecb0761b1e42c4a3e0baa45ff822f63`.

The modest input-size reduction is intentional: source evidence has not been
removed to shorten the request. The main benefit is eliminating redundant
model-generated evidence associations. Token estimates are heuristic; v2's actual
provider input count differed from its bytes/4 estimate. No token-count probe or
additional provider request was made. Future output fit is still untested.

## Separately authorized one-shot execution — not performed

Implementation approval is not permission to transmit these papers. The researcher
must separately authorize one v3 Gemini 3.5 Flash-Lite request and sharing the four
papers' structured material, independently confirm that free-tier access remains
available with billing disabled, and inspect the exact current preflight input key.

Only after that authorization, use the PowerShell setup above and:

```powershell
& $researchPython -m research.synthesis_v3 run-once `
  --env-file .env `
  --approve-gemini-3-5-flash-lite-v3-research `
  --authorize-benchmark-content-sharing `
  --confirm-free-tier-and-billing-disabled `
  --input-key 5c63a97319a26fb5fdf96f8730572bc7fecb0761b1e42c4a3e0baa45ff822f63
```

All four conditions are required. V1/v2 approval flags cannot authorize v3.
The fixed model is `gemini-3.5-flash-lite`; no fallback, retries, redirects,
metadata/discovery requests, PDF downloads or paid usage are introduced. Original
sources are rechecked immediately before the exclusive intent receipt and durable
reservation in `data/technical-evaluation/live-budget.json`. The distinct v3 files
are `data/synthesis-v3/attempt.json` and `result.json`. Never delete historical
receipts or reset/increase allowance. One transmitted request would exhaust the
remaining internal allowance, moving 17/18 to 18/18, even if validation fails.

## Versioned outputs and cache regeneration

A fully validated success produces a fresh, non-overwriting directory under
`reports/automated-research/v3-<unique-id>/` containing `exploratory-result.json`,
`exploratory-report.html` and `exploratory-workbook.xlsx`. All outputs state:
**AI-assisted exploratory research — pending researcher review and literature
verification.** HTML labels the deterministic citations and links to original
passages/pages. Excel includes a Citation links sheet that identifies the source
claim, evidence, paper, page and attachment method. JSON retains both the claim-only
model response and fully materialized citations with the complete original catalog.

Report validation dispatches by exact version; v3 is not passed through a v1/v2 raw
schema validator. Tampered attachments, provenance or approvals are rejected.
V1/v2 reports and caches remain supported independently. Each cache is bound to its
request version, exact request identity and source-catalog digest. Only validated
claim-only output enters the immutable v3 cache; every read deterministically
reattaches evidence from freshly validated original sources and validates it again.

After a valid v3 cache exists, regenerate all three outputs entirely offline:

```powershell
& $researchPython -m research.synthesis_v3 report
```

Regeneration needs no API key, approval flags or ledger reservation and initializes
no HTTP connection. Missing, corrupt or incompatible caches fail without a fallback
call. Report-write failures can be recovered from a valid cache after fixing local
storage, using `report`, never another `run-once`. The real workspace has no valid
v3 cache yet; that command currently stops safely there.

## Validation and remaining limits

All **390 Python tests** pass: the existing 370 plus 20 new v3 tests. Synthetic
fixtures and mocked HTTP cover complete citation attachment, invalid/duplicate/
quarantined claims, alias expansion, missing/invalid evidence, source hashes/pages,
same-paper comparisons, cross-paper support, duplicate questions, model novelty
claims, preservation of author quotations, cache version/digest validation,
one-attempt enforcement, approval gates, HTML/Excel/JSON, and offline regeneration.
The real preflight blocked sockets, provider transport and HTTP initialization;
it also verified that original v1/v2 input keys remain unchanged. All 563 pre-existing
protected local files were checked byte-for-byte unchanged. Private preflight,
audit records and test logs stay under ignored `data/synthesis-v3/`.

```powershell
& $researchPython -m unittest discover -s tests -v
```

Deterministic attachment establishes source lineage, not semantic correctness.
Gemini can still choose a valid but irrelevant claim, misinterpret its meaning or
omit context. External drafts remain unapproved and are not independent ground
truth; partial extraction can miss text. No researcher approval, answering-study
search or literature-wide novelty verification is performed automatically. Real v3
provider completion and scientific quality remain untested. No frontend code or
dependencies changed, and frontend/browser suites were not rerun for this backend
milestone.
