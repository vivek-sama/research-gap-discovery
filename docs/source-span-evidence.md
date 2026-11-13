# Page-local evidence selection (individual-paper-v6)

V6 changes how evidence is chosen, without changing PDF extraction or academic
approval. Gemini generates interpretations and selects `evidence_span_ids` from
the supplied source passages. Python retrieves their exact quotation text and
physical PDF pages. The model cannot supply quotation or page replacements.
V6 is opt-in; v2/v3/v4/v5 keep their original instructions, schemas, input keys,
quotation rules, caches and receipts. No historical records are migrated.

## Construction policy

`page-local-sentences-clauses-v1` operates independently on each physical page:

1. Recognize paragraph breaks (blank lines or Unicode paragraph separators), then
   sentence endings and strong clause boundaries (semicolon/em dash).
2. Preserve each resulting unit verbatim. Split oversized units at whole-word
   boundaries, keeping at most 400 Unicode code points and 50 whitespace-delimited
   words. These fragments may be incomplete sentences and require context review.
3. Add at most one adjacent-pair window per unit, only within the same paragraph
   and physical page and only if the whole window meets both limits. Selecting
   multiple IDs yields separate evidence entries, never an implicit text join.
4. Verify coverage of every non-whitespace source character. Outer whitespace and
   paragraph separators need no standalone evidence entry; internal whitespace,
   punctuation and qualifications remain exactly as extracted. No ellipsis,
   normalization or paraphrase is inserted into quotations.

Each registry row retains the paper ID, original PDF SHA-256, full extraction
hash, physical page, page hash, exact text, zero-based start and exclusive end
offsets, content hash and boundary classification. Registry metadata also records
the extraction version.
Offsets count Python Unicode code points in the original extracted page string.
Span IDs are `sp-` plus 24 hexadecimal digest characters, derived from the policy,
paper/PDF/extraction identity, physical page, offsets and content hash. A registry
digest binds the complete registry, including its policy and extraction version.
Resolution rebuilds and compares this registry against the unchanged extraction.
It rejects unknown, duplicate, out-of-segment, stale or altered selections rather
than finding replacements.

All base units cover the document; adjacent windows add bounded duplication
(roughly up to three times source text, plus ID/JSON overhead). Bounds are 250
nonempty sequential physical pages, two million source characters and 12,000
spans. Empty/missing page text, an indivisible word longer than 400 characters or
exceeded bounds stop preparation without truncation. Existing paper-analysis
segment/request limits still apply; the pilot rejects bodies above 180,000 bytes.

Segments assign a complete span by its starting offset in the original segment.
A boundary span may extend at most 400 characters past that segment boundary on
the same physical page. Each selectable ID is supplied exactly once. No physical
page boundary is crossed. This preserves local context without cutting evidence.

## Request, validation and storage

The actual outgoing request contains a compact `source_registry` header and
`source_spans` with `span_id`, physical `page_number` and raw `text`. Its structured
response schema replaces every evidence array with up to three distinct
`evidence_span_ids`; existing interpretation fields and paper-level bounds remain.
The configured Flash-Lite request profile is unchanged.

Python materializes the selected IDs as the existing `{quote, page_number}`
evidence shape, then runs the existing schema, length/word, exact-source and
physical-page checks. Checkpoints retain the original ID-selection response and
a deterministic evidence audit with source offsets/hashes. Machine-completed
drafts retain all segment selection responses and audits. Multi-segment
consolidation selects existing claim IDs only; it cannot regenerate citations.
Cache and review loading replay the selections against the current source and
reject inconsistencies. V6 has a separate version and registry-dependent input
key, so historical checkpoints cannot satisfy a V6 request or authorization.

The existing review/API evidence viewer, reports and synthesis catalog receive
the canonical evidence format. Their approval rules and citation checks remain
in force. The V5 cross-paper citation validator is unchanged. No frontend change
or migration is needed. Optional rejected-response capture still records the
original HTTP response bytes, including invalid span selections, in the existing
bounded private location; it remains off unless explicitly enabled per execution.
See [private diagnostic capture](history/rejected-paper-diagnostics.md).

## Authenticity is not substantive support

The registry verifies that a passage exists at an exact source location. It does
**not** independently determine whether that passage supports an interpretation.
V6 machine results carry `researcher_approved: false`,
`substantive_verification_status: pending_researcher_review`, and per-claim
`human_review_required` / `evidentiary_relevance` states. `status: analyzed` means
machine processing completed, not academic acceptance. Arbitrary authentic
passages cannot turn an interpretation into researcher-approved research.

Missing evidence remains unverified. Author-stated and inferred gaps remain
distinct, and existing attribution/novelty warnings still apply. Explicit final
approval requires the existing reviewer, per-claim approval and source/evidence/
attribution attestations. It records human-attested support, not independently
verified entailment or literature-wide novelty. Researchers must inspect nearby
context, negation, cited-study attribution, qualifications and relevance.

## Offline preview and tests

From the project root with the existing virtual environment active:

```powershell
$env:PYTHONPATH = 'src'
python -m research.pilot_cli --data-dir data preview `
  --pilot-id pilot-d5a6472d7ce14dd28f66a8659dda08af --stage analysis `
  --analysis-contract individual-paper-v6 `
  --analysis-paper-id paper-1c0a8ff08a2e17299bf5b581de4571e6

$env:PYTHONPATH = 'src;tests'
python -m unittest test_source_spans -v
python -m unittest discover -s tests -v
```

Preview is read-only, requires no credentials and makes no network calls. It does
not create an allowance or authorize execution. A future live run needs separate
exact-scope approval for the changed V6 body and source sharing. Historical unused
allowances do not authorize it. No live execution is part of this implementation.

Synthetic regressions cover the cross-page sentence and omitted-qualification
failure mechanisms, source coverage and Unicode, invalid/stale/duplicate IDs,
cache replay/resumption, private failure capture, draft/final approval, API evidence,
HTML/Excel exports and V5 citation compatibility. Private Perazzo text is used only
for an offline local registry check, not copied into committed tests or promoted
from its rejected response.

Remaining limitations include sentence-boundary heuristics (abbreviations and
PDF reading order), fragmented context at word/page boundaries, larger request
bodies from selectable windows, and no automatic semantic entailment test. An
unsupported interpretation can remain a machine draft with genuine quotations;
human review is essential before academic use. The new provider schema has only
been tested offline; live compatibility and research quality require separately
authorized evaluation.
