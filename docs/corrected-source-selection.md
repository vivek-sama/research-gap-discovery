# Selecting corrected extraction text offline

This opt-in CLI route stages a corrected extraction and creates a linked pilot
with explicit source versions and segment sizes. It does not authorize model
requests. Existing pilots, extraction rows, analyses, receipts and sessions stay
preserved. No model instruction, response schema or contract version changes.

A rendering alone is insufficient. A reviewer must compare **every physical PDF
page** with the exact corrected text and record the completed image checks.
Partial review, unresolved source-fidelity problems, missing images, changed
hashes and insufficient image resolution block selection. Image review is a
self-identified technical attestation, not authenticated identity or academic
approval. Interpretation and numerical uncertainties need separate review.

Use an existing offline extraction candidate with a distinct extraction version,
the original paper metadata/PDF SHA-256 and complete sequential physical pages.
Do not edit or overwrite the original extraction or saved model output. The
corrected candidate retains the usual extraction fields, including `paper_id`,
`paper`, `content_hash`, `extraction_version`, `engine: "pymupdf"`, `status:
"extracted"`, and `pages`.

Each corrected page also needs `evidence_eligibility`: a `text_sha256` (SHA-256
of the exact UTF-8 page text), a self-identified `reviewer`, and an `allowed`
list. Each allowed region has `start`, `end` (exclusive Unicode character
offsets), `text_sha256` of that exact substring, and `kind` (`prose` or
`results_table`). An optional `excluded` list uses the same bounds/hash and
a `reason`. Regions must not overlap. Precisely bounded `unreliable_regions`
in the page-review manifest must be covered by explicit excluded ranges;
allowed prose declarations cannot override those flags. Missing/stale/ambiguous declarations
block use. An explicit empty allowed list permits no evidence on that page.

Allow only exact passages whose classification and fidelity are established by
existing image review. Do not infer boundaries from a successful text match.
Where a qualitative defect note lacks precise bounds, leave the surrounding
unclassified material ineligible until its bounds can be established. Never
allow equations, proofs, algorithms, figure-dependent material or references
merely because they occur on a reviewed page. Valid author prose and verified
results tables on mixed pages may have their own separate allowed ranges.

The original text and complete registry are retained. Only spans entirely
inside one allowed region enter corrected-source analysis requests; direct
span selection, final quote validation and catalog construction recheck the
restriction. Repeated quote locations are ambiguous and rejected. Eligibility
is a technical input restriction, never semantic verification or academic
approval. Claims depending on omitted technical material remain unestablished
and require researcher review, even if nearby prose matches exactly.

Staging requires this policy and binds `evidence_eligibility_required: true`.
Known corrected-candidate provenance without complete eligibility also blocks
registry construction. Existing historical extractions without this opt-in
metadata retain their original location-only semantics and stored statuses;
this does not certify their academic suitability. Recompute the page-array
digest and request previews after adding ranges. Existing page checks and
researcher confirmations cannot be inferred from these declarations.

The page-review JSON records:

```json
{
  "reviewer": "Reviewer who actually completed these technical checks",
  "pdf_sha256": "64 lowercase hex characters identifying the original PDF",
  "extraction_sha256": "signature of the complete corrected pages array",
  "pages": [
    {
      "page_number": 1,
      "image_path": "C:/local/review/page-01.png",
      "image_sha256": "64 lowercase hex characters identifying this image",
      "dpi": 155,
      "checked": true
    }
  ]
}
```

Include exactly one entry per physical page, in order. Use actual local PNGs;
image dimensions are checked against the PDF page and declared resolution.
`extraction_sha256` is `research.synthesis_quarantine.signature(candidate["pages"])`;
image/PDF hashes use SHA-256 of bytes. Set `checked` only for checks actually
completed. The tool copies checked images into immutable local source storage.

From the repository, with the existing Python environment and `src` on
`PYTHONPATH`:

```powershell
python -m research.pilot_cli --data-dir C:/local/copy/data stage-corrected-source `
  --pilot-id $parent --file C:/local/corrected.json --page-review C:/local/page-review.json
```

Staging adds an immutable `corrected_source` record. It does not publish a new
`extraction` row, change a pilot, or select the candidate globally.

Supply explicit source choices in a second JSON file:

```json
{
  "paper-<32 hex characters>": {
    "extraction_version": "the exact distinct corrected version",
    "segment_chars": 42000
  }
}
```

Only already staged, fully image-reviewed versions can be selected. Unchanged
papers retain their original extraction versions, configurations and completed
analysis references. Per-paper sizes are an opt-in part of corrected-source
selection; existing pilots retain their shared configuration and behavior.

```powershell
python -m research.pilot_cli --data-dir C:/local/copy/data update-plan `
  --pilot-id $parent --source-selections C:/local/source-choices.json --output C:/local/update.json

# Review the concrete selection plan before this local revision action.
python -m research.pilot_cli --data-dir C:/local/copy/data apply-update `
  --pilot-id $parent --plan C:/local/update.json --reviewer "Selection reviewer" --confirm-selection

python -m research.pilot_cli --data-dir C:/local/copy/data preview `
  --pilot-id $child --analysis-contract individual-paper-v6 --stage analysis
```

Applying the plan freezes the parent's source/analysis dependencies in an
append-only binding record before inserting new extraction rows. It never
rewrites the parent's pilot record. Existing and future pilot sessions get
immutable source bindings without changing the public session schema. The child
selects the exact corrected versions; stale analyses cannot satisfy those plans.
An unrelated pilot cannot silently adopt a corrected completion.

Inspect each selected version, segment size, request digest and byte count, plus
the checkpoint progress. Changed sources need new separately authorized analysis;
unchanged papers can reuse their compatible completed analyses. Synthesis is
blocked while a required corrected-source analysis is missing. No executable
synthesis preview can be promised until all selected analyses exist and pass
source/profile checks.

This engineering route does not resolve contradictory published figures,
approve interpretations, or establish literature novelty. Do not execute live
analysis or synthesis merely because staging or a preview succeeds.
