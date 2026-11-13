# Evaluation plan

**Goal:** Demonstrate that the pipeline finds relevant papers and makes evidence-backed, appropriately qualified research-gap suggestions. Do not substitute appealing prose for verification.

## Test A — Known-paper benchmark

Use the four previously reviewed papers as a manually evaluated benchmark. Record the exact PDFs/versions and DOI/URL. A human independently annotates each paper with (a) main objective, (b) 1–3 significant unresolved questions, (c) explicit author limitations, (d) supporting page/section, and (e) confidence/ambiguity notes.

Run AI extraction *without showing it the answer annotations*. Evaluate:
- **Gap recall:** fraction of the human-identified major gaps found (count materially equivalent questions; document adjudication).
- **Gap precision:** fraction of AI-proposed major gaps that are adequately supported by the text.
- **Evidence correctness:** fraction of extracted supporting passages and page references verifiably matching the source.
- **Unsupported-claim count:** hallucinated passages, wrong attribution, or abstract-only claims presented as full text.
- **Time comparison:** record comparable manual versus automated time, including human corrections.

With only four papers the results are **pilot estimates**, not generalized accuracy claims; report counts and denominators.

## Test B — Independent discovery

Seed only the broad topic and year range (2020 onward), **not** existing paper titles. Track queries, hits, duplicates, full-text access, papers selected, and human-rated relevance. Measure precision among selected papers and whether the system independently retrieves the four known papers as a diagnostic, not a sole success metric.

## Verification quality

For each shortlisted gap, save verification search terms, papers found, papers that partially or fully answer it, confidence/coverage limitations, and human acceptance. Explicitly label already-addressed and uncertain gaps. Do not claim global novelty on the basis of 20–50 papers.

## Practical acceptance checks

- Correct year limits and deduplication; traceable metadata/links.
- No made-up excerpts or page references.
- Clear statuses: full text / abstract only / inaccessible.
- Gap evidence and any counterevidence visible in final report.
- Separate 1–5 importance, evidence, apparent novelty, and feasibility ratings; no faux precision.
- Pipeline avoids repeated charges for identical inputs via caching.
- Paid usage off by default; no secrets or copyrighted PDFs pushed to GitHub.
- HTML report usable as a meeting handout; optional Excel workbook is a single export.

## Results log

During implementation record benchmark version, run date, model version, prompt version, paper counts, failure rates, correction time, API spend, and evaluation outcomes. Only use measured numbers in CV statements.

Offline segment review is a separate evaluation path when provider consolidation
is unavailable. Record original and edited interpretations, duplicate decisions,
quote-location checks, explicit/inferred attribution corrections and researcher
approval separately from automatic completion. A reviewed segment result does
not count as a completed AI consolidation or an independently verified research
gap. Current measured outcomes and the remaining benchmark requirements are in
[the validation handoff](research-intelligence-evaluation.md); browser/CLI steps
are in [the offline review guide](offline-segment-review.md).
