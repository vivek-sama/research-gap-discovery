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
