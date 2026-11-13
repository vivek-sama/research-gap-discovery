# Caches, quarantine and historical compatibility

Stored records are never rewritten. Each one carries the version of the contract that
produced it, and readers dispatch on that version. This page lists the versions, what
still uses each one, and how saved results are reused.

The authoritative list of version constants is the `version` section of
`scripts/fingerprint.py` output (see [development](development.md)).

## Paper-analysis contracts

Defined in `analysis/schema.py`; executed by `analysis/paper.py`. A pilot is opened with
one contract (`--analysis-contract`), and its checkpoints and cache keys include it, so
results from different contracts are never mixed.

| Version | Constant | What it is | Still used for |
|---|---|---|---|
| `individual-paper-v2` | `LEGACY_CONTRACT` | Original prompt; quotations up to 300 characters; unbounded schema | Default when no contract is given; reading the earliest saved analyses |
| `individual-paper-v3` | `BOUNDED_CONTRACT` | Bounded response schema (`maxItems`, page `minimum`/`maximum`) and stricter diagnostics | Reading analyses saved under it |
| `individual-paper-v4` | `RECOVERY_CONTRACT` | v3 plus fail-closed recovery of redundant quotations (`analysis/quote_recovery.py`) | Reading analyses saved under it |
| `individual-paper-v5` | `QUOTATION_CONTRACT` | Quotations up to 400 characters | Reading analyses saved under it |
| `individual-paper-v6` | `SPAN_CONTRACT` | The model selects page-local span IDs; Python materializes the quotation | Current. The frozen five-paper pilot's analyses |

Two offline span-recovery policies (`source-span-exact-mapping-v1`,
`source-span-literal-prefix-v1`, in `analysis/span_resolution.py`) re-check a rejected
v6 response. An analysis recovered this way records its policy and capture ID in its
provenance and stays provisional.

## Synthesis contracts

| Version | Module | What it is | Still used for |
|---|---|---|---|
| `external-exploratory-synthesis-v1` | `analysis/exploratory.py` | First exploratory synthesis over external drafts | Reading its saved result; its catalog and validation helpers are shared by later versions |
| `external-exploratory-synthesis-v2-compact` | `analysis/exploratory_compact.py` | Compact aliases for sources | Reading its saved result; alias scheme reused by v5 |
| `external-exploratory-synthesis-v3-claims` | `analysis/exploratory_claims.py` | The model cites claims; Python attaches evidence | Reading its saved result |
| `external-exploratory-synthesis-v4-crosspaper` | `analysis/exploratory_crosspaper.py` | Deterministic paper sections plus model inference | The saved corrected V4 research draft and sessions imported from it |
| `source-aware-synthesis-v5` | `analysis/citation_synthesis.py` (read only) | Original v5 rules, at git commit `1742604` | Reading the Phase 4 quarantined response and any v5 record. A v5 session displays but builds no request |
| `source-aware-synthesis-v5.1` | `analysis/citation_synthesis.py` | Current instruction and rules; `minItems: 2` on `supporting_paper_ids` | All new sessions and pilots |
| `cross-paper-v1` | `analysis/synthesis.py` | General grouping of paper gaps | `python -m research run` and runs saved by it |

`reporting/exploratory.py` (`validate_result`) and `research/session_execution.py`
(`prepare_sources`) are the version dispatch points. An unknown version is refused; there
is no fallback to another contract. Results record `validation_rules_version`, naming
the rules that judged them. Details of v5 and v5.1 are in
[citation reliability](citation-reliability.md).

Whether the provider accepts `minItems` in a response schema is **unverified**: no
request containing it has been sent.

### Request size

A synthesis request carries the whole source catalog. The limit is 180,000 bytes
(`research/exploratory.py`, `MAX_REQUEST_BYTES`); a larger request is refused, never
truncated. The v5.1 request for the five-paper pilot is **166,866 bytes**, about 13 KB
under the limit. Twenty to fifty papers will not fit in one request. That needs batched
synthesis, which is design work that has not been done and is not part of the current
code.

## Verification contracts

| Version | Module | Used for |
|---|---|---|
| `challenge-verification-v2` | `verification/challenge.py` | Current novelty challenge |
| `counterevidence-v2` | `verification/engine.py` | `python -m research run`; asks for the same scope declarations as the challenge |
| `counterevidence-v1` | read by `verification/reuse.py` | Older saved results. They have no scope review and no source binding, so they are shown without verified standing |
| `statement-support-v1` | `verification/support.py` | Statement support |
| `topic-relevance-v1` | `discovery/relevance.py` | Relevance |
| `vc-relevance-v1` | `discovery/ranking.py` | Keyword rules for the frozen pilot only |

## Caches

A cache entry is reused only for an identical request, and never stands in for an
approval.

| Cache | Where | Key | Notes |
|---|---|---|---|
| HTTP responses | `cache` table in the database (`discovery/storage.py`) | URL, parameters and body | Expires after 7 days |
| Pilot stage responses | `pilot_http_cache` artifacts (`pilot_control.ScopedCache`) | Request key within one approval scope | Validated responses only; a corrupt entry blocks the stage instead of triggering a new call |
| Synthesis results | `execution-cache/` and `execution_result` artifacts (`research/exploratory.py`, `session_execution.py`) | Request key and source key | An entry whose `requestVersion` or catalog hash differs is refused |
| Analysis checkpoints | `analysis_segment` artifacts (`analysis/paper.py`) | Contract, model, profile, extraction and segment | A finished segment is not requested again |
| Relevance judgments | `relevance_assessment` artifacts (`discovery/relevance.py`) | Fingerprint of topic, constraints, paper metadata, prompt and model | A changed input is a miss; a completed stage with changed inputs is stale and needs a new approval |
| Verification results | `verification`, `challenge_verification` artifacts | Candidate, query settings, model | Re-derived against current sources at every use (`verification/reuse.py`) |

Because a request's bytes include its contract version and schema, a new contract
version always produces new request keys: an approval or cache entry made for an older
version cannot match.

## Saved results are re-checked when used

- **Verification** (`verification/reuse.py`). Each saved judgment is rebuilt against
  the current PDF, identity record, extraction and scope rules. If its recorded source
  no longer matches, it is shown as unauthenticated evidence. No model is called, and
  the stored record is unchanged; the original status is kept as history.
- **Reports** (`workflow.current_conclusions`, `verification_standing`). A report whose
  saved conclusions no longer hold, or cannot be checked, is labelled historical in the
  dashboard, and its saved workbook is not served as current.
- **Session exports** (`verification_evidence`). A download is refused once any
  source-level statement it made no longer holds.
- **`python -m research report`** writes a regenerated report to a new
  `regenerated-<time>` folder instead of overwriting.

Files already on disk are not rewritten. Opened outside the application, an old export
shows what it said when it was written.

## Quarantine and diagnostics

| Store | Where | What goes in | Rules |
|---|---|---|---|
| Synthesis quarantine | `q/<request key>.json` under the session or run folder (`research/synthesis_quarantine.py`) | A synthesis response that was valid JSON but failed validation, with its source catalog | Written once; at most 256,000 bytes; excluded from caches, reports and approvals; records the contract version and rules version |
| Partial review | `p/` (`research/partial_review.py`) | The portions of a quarantined response that pass local checks | Marked partial; the full synthesis stays failed |
| Rejected paper responses | Private folder outside the repository (`analysis/rejected_capture.py`) | Exact rejected paper-analysis responses | Opt-in; at most 1,000,000 bytes each; kept 7 days; `python -m analysis.rejected_capture location` shows the folder |

A quarantined response can be diagnosed offline (`diagnose`, `partial_synthesis`) and
corrected only through an explicit, recorded recovery
(`research/session_recovery.py`, `research/synthesis_recovery.py`). It is never promoted
to a cache entry.

## One-time commands

`research.model_test`, `research.flash_lite_test`, `research.synthesis_reliability`,
`research.synthesis_v3`, `research.synthesis_v4` and `research.v4_evaluation` each ran a
single authorized request. Their receipts exist under `data/`, and they refuse to run
again. They are kept because their modules and tests are imported by current code and
fixtures.
