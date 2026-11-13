# Independent-paper pilot: read-only readiness assessment

This assessment records the state **before** the independent-pilot backend
milestone. Its execution-boundary and model-profile integration work is now
implemented and tested offline; current commands, precise previews and remaining
source-access/authorization prerequisites are in the
[backend workflow guide](independent-pilot-backend.md). No live experiment or
allowance was created by either milestone. The historical assessment follows.

This is a preparation assessment, **not authorization or completed discovery**.
No searches, downloads, token probes, model requests or new allowances were made.
The next experiment should start with the broad topic of AI-assisted VC investment
decisions, publication years 2020 onward, and independently select 4–5 papers.
Do not seed the four benchmark titles or reuse their external drafts as new analyses.

## What is already functional

- `GeminiQueries`: one broad-topic query-generation request, producing 4–6 queries.
- Existing OpenAlex and Semantic Scholar clients: bounded first-page searches,
  SSRN-source discovery through OpenAlex, relevance filtering, deduplication and
  at most one round of citation/reference expansion.
- Existing acquisition/extraction: permitted public PDFs or manual import,
  identity/hash checks, physical page mapping and partial-extraction warnings.
- `PaperAnalyzer`: structured individual-paper analysis, located quotations,
  explicit/inferred gaps, durable segment checkpoints and source-selected
  consolidation for multi-segment papers.
- V5 through research sessions: fresh synthesis of compatible saved analyses
  from 2–50 selected papers, subject to the existing 180 KB request bound. Five
  newly analyzed synthetic non-VC papers were exercised offline. No fixed four-paper
  external-draft assumption is needed for this path.
- Existing review, notes, persistent sessions and HTML/Excel reporting. Research
  conclusions remain provisional until independent explicit approval.

SSRN is an indexed source preference, not a download entitlement. Restricted
PDFs must remain inaccessible or be imported independently with permission.
Metadata/abstract-only records must not be presented as full-paper evidence.

## Requests the future experiment would require

These are **cold-run planning formulas**, not an approved budget. Actual counts
depend on selected sources, extracted lengths, cached work and access failures.

| Stage | Number/type of provider operations |
| --- | --- |
| Query planning | 1 Gemini request, or 0 with researcher-provided manual queries |
| Initial metadata | Nominally `3Q + 1` requests: Q general OpenAlex searches, Q OpenAlex SSRN searches, Q Semantic Scholar searches, plus one successful SSRN source-ID lookup; Q is 4–6 |
| One-hop expansion | Up to `4R` metadata requests for R initial seeds: references/citations through two providers; absent IDs/references and cache hits reduce actual calls |
| PDF access | 0 provider/model calls for manual local import; permitted remote acquisition needs its own bounded HTTP-attempt/redirect allowance, with no restricted retrieval |
| Individual analyses | `sum(S_i)` Gemini segment requests, plus one consolidation for each paper with more than one segment |
| V5 synthesis | 1 Gemini request; no additional repair request |
| Literature verification | 0 in this proposed first experiment unless separately scoped and approved later |

Thus uncached model requests are `1 + sum(S_i) + M + 1`, where M is the number
of multi-segment papers. For 4–5 single-segment papers that is **6–7 model requests**;
this is an illustration only, not permission. Longer papers require more; segment
counts must be computed locally after extraction, using the chosen segmentation
settings. The existing analyzer caps each paper at 24 segments and preserves
checkpoints rather than silently truncating. No live token-count probe is needed.
For Q=4–6 and one expansion seed, the nominal metadata plan is 17–23 operations
when all endpoints are usable. Provider failures and lookup behavior still require
an explicit hard attempt cap; these estimates do not grant retries.

## Blockers before an actual independent pilot

1. Select and approve a concrete discovery/query/metadata plan. The UI's discovery
   option currently prepares requirements; it does not execute discovery.
2. Record new, separately approved durable budgets for discovery, acquisition and
   individual-paper analysis. The existing session allowance mechanism covers one
   exact synthesis request only. All three historical ledgers are exhausted and
   must remain unchanged; no fresh budget exists for this experiment.
3. Configure and verify necessary provider access privately and independently
   confirm free-tier/billing and sharing terms for the new operation. The application
   cannot independently verify account billing through a checkbox.
4. Connect the future stages to those exact-scope ledgers and one-attempt policies.
   Legacy discovery/research CLI entry points use generic transports whose defaults
   permit retries; they are **not a substitute for the zero-retry pilot boundary**.
   Do not run them live merely because an approval flag exists.
5. Obtain permitted full texts and inspect identity/extraction quality. Source
   access, scans, incomplete extraction and recruitment/data availability may
   limit the experiment. Fewer defensible results are preferable to filled quotas.
6. Check the selected model's request configuration for each stage. The minimal
   Flash-Lite configuration is established in the bounded synthesis transport;
   legacy individual-paper analysis still constructs its own sampling configuration.
   That path needs a compatible bounded adapter and offline checks before a live
   pilot, without changing historical checkpoint identities or probing models.
7. Generate genuinely new individual-paper analyses and review their evidence.
   Save them in the existing processing store, then create a new V5 session using
   those compatible records. Reopening Test 1 must continue using its saved V4 result.
8. Separately authorize the final exact V5 synthesis preview. Evaluate actual
   provider output and researcher-audited relevance; offline role checks cannot
   establish scientific interpretation, novelty or improved prompt accuracy.

The immediate synthesis implementation is ready for offline testing and a future
separately authorized acceptance test. The full independent discovery-to-analysis
experiment still needs the stage-specific safety integration, source access and
explicit approvals above. No live experiment was performed by this milestone.
