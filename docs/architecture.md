# Project architecture

The end-to-end workflow is implemented with bounded discovery, individual-paper
analysis, cross-paper synthesis, counterevidence verification, review and local
exports. Research accuracy remains under evaluation. See the [complete workflow](history/research-intelligence.md)
and the historical [Milestone 2](history/milestone-2-paper-processing.md) for commands,
records, bounds and limitations.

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

## Research intelligence boundaries

- `analysis.synthesis` reconstructs a source-claim/evidence catalog from stored
  analyses and rechecks quotations against the exact extraction version and PDF
  content hash. Semantic synthesis uses structured records and source IDs, not
  repeated entire PDFs. An offline fallback groups exact question text only.
- `verification.engine` generates adversarial answering-study queries, reuses
  OpenAlex/Semantic Scholar/SSRN discovery, retains partial search results, and
  distinguishes metadata assessments from located full-text evidence. Search
  failures and absence of hits never establish novelty. Every attempt is audited.
- `research.ranking` implements a versioned ordinal rubric with four separate
  scores; reviewer decisions/comments are append-only events. Rejected and
  answered candidates remain stored while leaving the priority list.
- `research.workflow` snapshots source metadata, model/method versions, candidates,
  search coverage, verification, rankings, metrics and uncertainty in one run.
  Regenerating reports does not repeat analysis or provider calls.
- `reporting.html` escapes text and filters URLs into one standalone HTML file.
  `reporting.excel` emits one simple OOXML workbook using the standard library,
  with literal text cells (no formulas). No frontend, external assets or new
  third-party dependency is introduced.
- `RESEARCH_DATA_DIR` optionally selects a local directory without moving existing
  data. SQLite online backup creates a consistent snapshot; OneDrive remains
  file synchronization, not simultaneous database replication.

## Offline segment review boundary

- `analysis.review` reconstructs saved checkpoint identities from the original
  PDF, extraction/model/prompt versions and segmentation policy. Immutable
  source snapshots preserve original outputs and response fingerprints.
- A static `reporting.segment_review` form edits local decisions and downloads
  JSON. `research.segment_review` imports drafts, rechecks quotes/pages and
  source hashes, and requires explicit reviewer and CLI approval to publish a
  separate `analysis_reviewed` artifact. Revisions and review history are retained.
- `analysis.status` keeps completed AI analysis and
  `researcher_reviewed_from_segment_results` distinguishable. Downstream
  synthesis accepts only usable analyses, revalidates evidence and preserves
  mixed source provenance. Original AI completion status is never upgraded by
  mechanically combining segments.
- Review has no API client or credential-loading path. Technical reports and
  optional workbooks can expose provisional evidence while confirmed downstream
  results exclude unapproved segment interpretations. See the
  [review guide](history/offline-segment-review.md) for commands and limitations.
