# Project architecture

Discovery and individual-paper processing are implemented. The end-to-end flow
below remains the target architecture; cross-paper synthesis, gap verification,
and reporting are deferred. See [Milestone 2](milestone-2-paper-processing.md) for
the implemented commands, records, bounds, and limitations.

## Data flow

Topic input + optional keywords
  -> AI-generated search queries
  -> academic metadata search (OpenAlex; Semantic Scholar; SSRN-related results)
  -> relevance filtering, deduplication, bounded citation discovery
  -> authorized full-text retrieval / manual PDF import
  -> text extraction with page and section provenance
  -> per-paper structured analysis
  -> cross-paper clustering of candidate unanswered questions
  -> adversarial verification search for studies that answered them
  -> rankings + human approval
  -> one HTML report + optional Excel export

## Planned module responsibilities

- **src/discovery/**: Query plans, source-specific clients, metadata/DOI normalization, relevance filtering, bounded citation exploration, download eligibility.
- **src/extraction/**: PDF text extraction with page numbers; detect missing text and distinguish full text from abstract/metadata.
- **src/analysis/**: Per-paper extraction and cross-paper candidate synthesis; schema-valid LLM outputs, explicit versus inferred claims.
- **src/verification/**: Search for responses to each candidate question, assess support/contradiction, record unresolved uncertainty and search coverage.
- **src/reporting/**: Human-readable, linked HTML; optional single Excel workbook.
- **tests/**: Contract tests, extraction fixtures, benchmark comparison and regression checks.

## Planned local data model (subject to revision)

**Paper:** stable ID/DOI, title, authors, year, venue/working-paper status, source URLs, SSRN URL if present, access type, full-text status, checksum.

**Evidence:** paper ID, page/section, short supporting excerpt, extraction confidence, text location.

**Candidate gap:** gap ID, normalized question, explicit or inferred, linked supporting and potentially answering papers, status, rationale, separate importance/evidence/novelty/feasibility scores, confidence.

**Search log:** query, date/time, source, result count, inclusion/exclusion decisions, access issues, verification search coverage.

**Review log:** human accept/reject decision, date, comments, version.

Persistent storage: SQLite (local, ignored by Git); exports generated on demand. Keep input PDFs and model responses cached locally, with safe re-use rules.

## Reliability and cost safeguards

- Do not treat an abstract as full-text evidence. Save exact supporting passages with page references when possible.
- Allow multiple papers to support or contradict one gap. Distinguish a question the **authors did not answer** from one **the field has not answered**.
- Include a counterevidence search for candidate gaps; insufficient results -> **uncertain**.
- Validate model output against an explicit schema and compare extracted passages with source text.
- Rate-limit, cache, and retry API calls conservatively. Record failed or blocked downloads rather than circumventing restrictions.
- Keep API keys only in local environment variables. Free by default; block paid requests unless explicitly enabled and spending controls are in place.
- Respect provider terms, intellectual property and professor/university research confidentiality.

## Scope boundary

First develop against the AI-in-venture-capital paper; modular boundaries are intended to support later research topics, but a generalized workflow is **not** part of the first release.

## Implemented individual-paper boundaries

- `processing.records.ProcessingStore` extends the discovery SQLite store with
  versioned artifacts and append-only processing events. Existing discovery tables
  are preserved. IDs derive from normalized DOI, source identifier, or metadata;
  acquired PDFs use SHA-256 content filenames and can be shared by duplicate records.
- `processing.acquisition` is isolated from API transport. Its HTTPS connections
  pin validated public DNS addresses while retaining hostname TLS verification.
  Each redirect is checked again. No API headers, cookies, SSRN authentication,
  paywall access, or browser sessions are used. Manual imports remain local.
- `extraction.reader` prefers PyMuPDF when loadable; `pypdf` is the tested fallback
  for this Windows environment, where Application Control blocks PyMuPDF's DLL.
  Physical page numbers, text, optional block coordinates/printed labels, detected
  headings, engine/version, and quality flags are persisted. No OCR is performed.
- `analysis.paper` sends bounded page fragments to one explicitly configured
  Gemini model and consolidates segments from that same paper only. Segment
  checkpoints permit resumption. Content, metadata, model, prompt, segmentation
  policy, and extraction version participate in cache identities.
- `analysis.schema` validates responses locally; `analysis.evidence` locates exact
  whitespace-normalized quotes on the claimed physical pages. Quote verification,
  semantic interpretation, author attribution, and literature verification are
  distinct. Every analysis requires human review; gaps never imply global novelty.
- `python -m processing` provides explicit acquisition/import/extract/analyze/show
  stages. It processes one selected paper at a time and requires separate approval
  for PDF downloads and provider submission. Failure events preserve earlier
  successful artifacts; source content changes invalidate reuse.
