# Development and repository plan

**Deadline target:** November 16, 2026. This is a small working research prototype, not a production SaaS platform.

## Milestones

1. **Repository and environment:** Docs, ignore rules, Windows clone, VS Code, virtual environment, local credential configuration. No pipeline code until design approval.
2. **Discovery:** AI query generation, OpenAlex/Semantic Scholar connectors, filtering/deduplication, one bounded citation round. Validate independently from the four known titles.
3. **Full-text extraction:** Authorized PDF acquisition and manual upload, reliable page-by-page text, handling abstract-only documents.
4. **Paper analysis:** Structured extraction of objectives, findings, significant author-stated gaps, evidence and inferred follow-ups; test against four-paper benchmark.
5. **Cross-paper synthesis:** Group overlapping questions and surface contradictions while preserving paper-level attribution.
6. **Gap verification:** Targeted searches for answering studies, conservative status classification, human approval and rejection history.
7. **Reporting + evaluation:** Single HTML report and optional Excel workbook; benchmark metrics, costs, failure cases, demo notes.

## Workflow

- Protect a stable **main** branch by using short-lived **feature/** branches once coding starts.
- Proposed branch sequence: feature/paper-discovery, feature/pdf-extraction, feature/ai-analysis, feature/gap-verification, feature/reporting.
- Prefer a small focused commit for each testable milestone. Merge only after checking tests and changes.
- Do not commit .env, API keys, local PDFs, SQLite data, or generated exports.
- The project stays private during active research; publication of code, quotes, or reports requires a rights/confidentiality review.

## Initial demo priorities

1. Working extraction and verified gaps on 4–5 papers.
2. Independent topic-only discovery.
3. One defensible HTML report with approximately five promising opportunities.
4. Expand toward 20–50 papers only if quality, source access, and free-tier quotas allow.

## Current status

Phase 1 discovery is implemented, with the prior live run preserved in
`phase-1-evaluation.md`. Milestone 2 adds core/background relevance classification,
PDF acquisition/manual import, page-preserving extraction, and structured
individual-paper Gemini analysis with quote validation. Offline tests use
synthetic PDFs and mocked APIs. The four benchmark PDFs and human annotations
are still needed; no live paper analysis has been approved for this milestone.
The research-intelligence milestone now implements cross-paper synthesis,
counterevidence searches, coverage-qualified verification, four separate scores,
append-only human review, one HTML report and an optional workbook. See
`research-intelligence.md` for the complete workflow. The original four-paper
benchmark and independent human annotations remain prerequisites for measured
research accuracy; the separate public-paper technical demonstration does not
replace that benchmark.

The offline segment-review fallback now makes saved real-paper interpretations
available for explicit researcher adjudication without another API request.
Review approvals are versioned separately from automated consolidation, and
approved results retain their provenance in downstream synthesis. The
[review guide](offline-segment-review.md) documents browser/CLI steps. Real-paper
approval, the original benchmark annotations and independent novelty assessment
remain researcher tasks; implementation does not supply those judgments.
