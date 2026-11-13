# Architecture

This describes the code as it is. Earlier design notes and phase reports are in
[history/](history/README.md).

The system finds candidate research gaps in a set of academic papers and keeps every
statement tied to located source text. It runs locally. Every provider request is
approved one at a time by the researcher, recorded before it is sent, and never retried
automatically. Nothing the model produces is treated as approved research.

## Execution flow

```
topic -> queries -> discovery -> relevance* -> selection (human) -> PDF acquisition
      -> extraction -> paper analysis -> cross-paper synthesis
      -> statement support* -> novelty challenge* -> report -> dashboard
```

`*` Optional evidence stages, enabled per pilot (`evidence_options`). In the code,
statement support runs **before** the novelty challenge (`Pilot.advance` ->
`EvidenceStages._advance_evidence`).

| Stage | What it does | Authoritative code | Other paths |
|---|---|---|---|
| Topic and queries | Records the topic; search queries are manual or one model request | `research/independent_pilot.py`, `discovery/queries.py` | `python -m discovery` |
| Discovery | OpenAlex and Semantic Scholar metadata search, one-hop citation expansion, de-duplication | `discovery/pipeline.py`, `discovery/clients.py` | — |
| Relevance | Deterministic checks, then a batched model judgment per paper | `discovery/relevance.py`, stage in `research/evidence_stages.py` | Keyword rules in `discovery/ranking.py`, used only for the frozen pilot `pilot-d5a6472d…` |
| Selection | The researcher chooses 2–5 papers and gives a reason | `Pilot.select` | — |
| PDF acquisition | Public HTTPS download or manual import; stored by content hash | `processing/acquisition.py` | Source-plan path: `research/fulltext.py`, `research/fulltext_acquisition.py` |
| Identity | Whether the stored bytes are the publication the metadata names | `verification/identity.py`, `research/fulltext.py` | — |
| Extraction | Page-mapped text with quality flags | `extraction/reader.py` | — |
| Paper analysis | One bounded request per text segment; quotations are located on physical pages | `analysis/paper.py` with contracts v2–v6 | Recovery and review: `analysis/recovered.py`, `analysis/review.py`, `analysis/external.py` |
| Synthesis | Cross-paper relationships and candidate questions citing source claims | `analysis/citation_synthesis.py` (v5.1), run by `research/session_execution.py` and `research/exploratory.py` | v1–v4 contracts and `analysis/synthesis.py` for older records and `python -m research run` |
| Statement support | A separate request checks each generated statement against its cited quotations | `verification/support.py` | — |
| Novelty challenge | Independent queries look for studies that already answer the question | `verification/challenge.py` | `verification/engine.py` (`verify`), used by `python -m research run` |
| Report | HTML, Excel and JSON from a saved run | `research/workflow.py`, `reporting/` | `reporting/exploratory.py` for v1–v4 results |
| Dashboard | Local web app over saved data | `api/`, `frontend/` | — |

## Where state lives

All state is local and gitignored.

| Location | Contents |
|---|---|
| `data/discovery.sqlite3` | Tables `artifacts` (versioned records keyed by kind, id, version, content hash), `processing_events` (append-only history), `runs` (saved research runs), `cache` (HTTP response cache, 7-day expiry) |
| `data/pdfs/<sha256>.pdf` | Acquired PDFs, named by content hash |
| `data/research-sessions/source-*/` | Per data source: `sessions.sqlite3`, `exec/` (execution receipts), `q/` (quarantined responses), `p/` (partial reviews), `exports/` |
| `data/<phase folders>` | Approvals, allowances, ledgers and receipts from past authorized runs |
| `reports/` | Exported HTML, Excel and JSON reports |

`RESEARCH_DATA_DIR` moves the data directory. `processing/readonly.py` opens a database
in SQLite read-only mode for commands that must not write.

## Model calls, approval and budgets

- **One call path.** Every model request goes through `research/model.py` (`JSONModel`)
  over `discovery/transport.py` (`Transport`), or `BoundedTransport` in
  `research/pilot_control.py` for pilot stages. There is no automatic retry and no model
  fallback.
- **Pilot stages.** `pilot_control.Gate` and `Authority` require an approval file and an
  existing allowance ledger supplied by the researcher. The approval is bound to the
  stage's `scope_key`, a signature over the exact inputs shown in the offline preview. A
  changed input invalidates the approval.
- **Sessions.** `research/session_execution.py` requires an approval bound to the
  request's `request_key` and `source_key`.
- **Ledgers.** `discovery/budget.py` (`AttemptLedger`) reserves each HTTP attempt on disk
  before it is sent and never resets.
- **Receipts.** Each attempt writes a receipt before transmission and an outcome after.
- **Local API.** `api/server.py` listens on loopback only and checks Host, Origin and a
  CSRF token on writes.
- **Paid use.** Requests are refused unless free-tier use is confirmed and paid mode is
  off (`FREE_TIER_CONFIRMED`, `ENABLE_PAID_API`).

## Evidence identity and verification

1. **Documents.** A PDF is identified by the SHA-256 of its bytes. It counts as the
   named publication only with a valid identity record or a researcher confirmation
   bound to that exact hash (`verification/identity.py`). Analysis or extraction of a
   file does not authenticate it.
2. **Quotations.** Each quotation must be found on its stated physical page
   (`analysis/evidence.py`). Contract v6 has the model select page-local span IDs
   instead of writing quotations (`analysis/source_spans.py`,
   `analysis/span_resolution.py`). A located quotation shows where text is, not what it
   means.
3. **Synthesis.** Each statement cites claim IDs from the source catalog; Python attaches
   the evidence. `citation_synthesis.validate_synthesis` checks paper boundaries, claim
   roles and that each relationship is supported by at least two papers. A response that
   fails is quarantined, never cached or reported as research.
4. **Scope.** A study answers a question in full only if its declared outcome and scope
   match (`verification/scope.py`, shared by both verification routes).
5. **Saved results.** A saved verification is re-derived against the current sources
   every time it is used (`verification/reuse.py`). Reports and session exports are
   re-checked when read (`workflow.current_conclusions`, `verification_standing`,
   `verification_evidence`).
6. **Human review.** Model output is always provisional. Approval is a separate,
   append-only researcher decision (`research/ranking.py`, `analysis/review.py`); no
   stage sets it.

## Boundaries that must not change without a version change

- Every `VERSION` constant and the instruction and schema it names.
- How request bodies are built, and the inputs to request, cache and scope keys.
- The shape of stored records, and the readers that dispatch on a stored version.
- Identity, quotation, scope, synthesis-validation and revalidation rules.
- Authorization gates, ledgers, receipts and quarantine.

`scripts/fingerprint.py` prints a hash for each of these. See
[development](development.md).

## Module map

Kind: **active** (current pipeline), **compat** (kept to read or reproduce older
records), **one-time** (a command for a single authorized run that has already happened),
**demo** (synthetic, offline), **tool** (offline maintenance or diagnostics).

### discovery — metadata search

| Module | Kind | Stage | Command |
|---|---|---|---|
| `__main__.py` | active | Discovery CLI | `python -m discovery` (live with `--approve-live-calls`) |
| `budget.py` | active | Attempt ledger | — |
| `clients.py` | active | OpenAlex, Semantic Scholar, Unpaywall adapters | — |
| `models.py` | active | Paper record, identity matching | — |
| `pipeline.py` | active | Discovery orchestration | — |
| `queries.py` | active | Query generation | — |
| `ranking.py` | active + compat | Retrieval ordering; keyword rules for the frozen pilot only | — |
| `relevance.py` | active | Relevance assessment | — |
| `storage.py` | active | SQLite store and HTTP cache | — |
| `transport.py` | active | Gated HTTP transport | — |

### processing, extraction — PDFs and text

| Module | Kind | Stage | Command |
|---|---|---|---|
| `processing/__main__.py` | active | One-paper commands | `python -m processing {list,acquire,import,extract,analyze,show}` |
| `processing/acquisition.py` | active | PDF acquisition | — |
| `processing/config.py` | active | Data directory | — |
| `processing/readonly.py` | active | Read-only store | — |
| `processing/records.py` | active | Artifact store, stable IDs | — |
| `extraction/reader.py` | active | Extraction | — |

### analysis — paper analysis and synthesis contracts

| Module | Kind | Stage | Command |
|---|---|---|---|
| `paper.py` | active | Paper analysis (contracts v2–v6) | — |
| `schema.py` | active | Paper-analysis schema and validation | — |
| `response_validation.py` | active | Paper-analysis response diagnostics | — |
| `evidence.py` | active | Quotation location | — |
| `source_spans.py` | active | v6 span registry | — |
| `span_resolution.py` | tool | Offline span recovery policies | — |
| `quote_recovery.py` | compat | v4 quotation recovery | — |
| `consolidation.py` | active | Multi-segment consolidation | — |
| `diagnostics.py` | tool | Consolidation readiness | — |
| `status.py` | active | Analysis status | — |
| `model_provenance.py` | active | Provider model identifiers | — |
| `review.py` | active | Researcher segment review | — |
| `recovered.py` | tool | Audited recovery import | — |
| `rejected_capture.py` | tool | Private capture of rejected responses | `python -m analysis.rejected_capture {location,cleanup}` |
| `external.py` | compat | External (ChatGPT) draft sources | — |
| `citation_synthesis.py` | active | Synthesis v5.1; reads v5 | — |
| `exploratory.py` | compat | Synthesis v1; shared catalog and validation helpers | — |
| `exploratory_compact.py` | compat | Synthesis v2 | — |
| `exploratory_claims.py` | compat | Synthesis v3 | — |
| `exploratory_crosspaper.py` | compat | Synthesis v4 | — |
| `synthesis.py` | compat | General `cross-paper-v1` synthesis | — |

### verification — identity, novelty, support

| Module | Kind | Stage | Command |
|---|---|---|---|
| `identity.py` | active | Document identity | — |
| `scope.py` | active | Scope rules | — |
| `challenge.py` | active | Novelty challenge | — |
| `support.py` | active | Statement support | — |
| `reuse.py` | active | Revalidation of saved results | — |
| `engine.py` | compat | Older `verify()` route | — |

### research — orchestration and commands

| Module | Kind | Stage | Command |
|---|---|---|---|
| `independent_pilot.py` | active | Pilot orchestrator | — |
| `evidence_stages.py` | active | Relevance, challenge, support stages | — |
| `pilot_control.py` | active | Approvals, gates, bounded transport | — |
| `pilot_cli.py` | active | Pilot CLI | `python -m research.pilot_cli` |
| `fulltext.py` | active | Source resolution, identity inspection | — |
| `fulltext_acquisition.py` | active | Source-plan acquisition | — |
| `incremental.py` | active | Linked pilot revisions | — |
| `session_execution.py` | active | Session synthesis execution | — |
| `exploratory.py` | active + one-time | Synthesis transport, cache, result; v1 CLI | — |
| `partial_review.py` | active | Partial review of a failed synthesis | — |
| `synthesis_quarantine.py` | active | Quarantine store | — |
| `synthesis_diagnostics.py` | active | Response diagnostics | — |
| `workflow.py` | active | Run assembly, export, revalidation | — |
| `ranking.py` | active | Scores and researcher decisions | — |
| `model.py` | active | Model client | — |
| `contracts.py` | active | Schema builders | — |
| `config.py` | active | Explicit `.env` loading | — |
| `__main__.py` | compat | Older single-command workflow | `python -m research {run,demo,report,review,backup}` |
| `end_to_end.py` | compat | Benchmark drafts to report | `python -m research.end_to_end {report,demo}` |
| `consolidation.py` | tool | Consolidation diagnosis | `python -m research.consolidation {diagnose,resume-once}` |
| `segment_review.py` | tool | Offline segment review | `python -m research.segment_review` |
| `span_replay.py` | tool | Offline span replay | `python -m research.span_replay` |
| `recovered_import.py` | tool | Recovery import | `python -m research.recovered_import` |
| `session_recovery.py` | tool | Session quarantine correction | `python -m research.session_recovery` |
| `synthesis_recovery.py` | tool | v4 quarantine correction | — |
| `external_review.py` | tool | External draft import | `python -m research.external_review` |
| `quality_benchmark.py` | tool | Offline benchmarks | `python -m research.quality_benchmark` |
| `demo.py` | demo | Synthetic fixtures for `research demo` | — |
| `pilot_demo.py` | demo | Synthetic pilot | `python -m research.pilot_cli demo` |
| `evidence_demo.py` | demo | Synthetic evidence stages | `python -m research.evidence_demo --output-root <dir>` |
| `end_to_end_demo.py` | demo | Fixtures for `end_to_end demo` | — |
| `model_test.py` | one-time | Connectivity test (gemini-2.5-flash); its ledger and response helpers are still imported | `python -m research.model_test` |
| `flash_lite_test.py` | one-time | Connectivity test (gemini-3.5-flash-lite) | `python -m research.flash_lite_test` |
| `synthesis_reliability.py` | one-time | v2 synthesis attempt | `python -m research.synthesis_reliability` |
| `synthesis_v3.py` | one-time | v3 synthesis attempt | `python -m research.synthesis_v3` |
| `synthesis_v4.py` | one-time | v4 synthesis attempt | `python -m research.synthesis_v4` |
| `v4_evaluation.py` | one-time | v4 evaluation | `python -m research.v4_evaluation` |

One-time commands refuse to run again once their receipt exists.

### reporting, api

| Module | Kind | Stage | Command |
|---|---|---|---|
| `reporting/research_report.py` | active | Report document | — |
| `reporting/html.py` | active | Technical HTML report | — |
| `reporting/excel.py` | active | Workbook | — |
| `reporting/exploratory.py` | compat | v1–v4 reports; result validation by version | — |
| `reporting/segment_review.py` | tool | Review form | — |
| `reporting/span_replay.py` | tool | Replay preview | — |
| `api/__main__.py` | active | Dashboard startup | `python -m api`, `start-dashboard.cmd` |
| `api/server.py` | active | HTTP routes | — |
| `api/service.py` | active | Data adapter, report library | — |
| `api/sessions.py` | active | Research sessions | — |

## Known structural issues

These are recorded, not fixed; see the
[cleanup report](repository-cleanup-report.md#deferred-work).

- `research/` holds orchestration, one-time commands, demos and tools side by side.
- Packages import each other in both directions (for example `analysis` and
  `verification` import `research.contracts`).
- The same name is used in several packages: `consolidation`, `exploratory`,
  `segment_review`, `span_replay`.
