# Offline synthesis review recovery

This workflow recovers a separately identified draft from the saved V4 quarantine.
It uses the existing V4 contract, original sorted claim aliases, deterministic
citation attachment, end-to-end workflow, verification engine, four ordinal
rubrics and consolidated reports. There is no V5, new model request, research
database migration, dependency or frontend change.

The original Gemini response completed with HTTP 200 and passed structural checks,
but failed academic citation checks. Its original request identity is
`6a07a3fdf9dcc4dc6f5d1c1cbc7a0f994098cb0f7cd84c9e6cd58c4d2c30f2fd`.
The original ledger remains **18/18** and the separate evaluation allowance is
**1/1**. These commands cannot reserve requests or alter either ledger.

## Inspect the source

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
$quarantineId = '6a07a3fdf9dcc4dc6f5d1c1cbc7a0f994098cb0f7cd84c9e6cd58c4d2c30f2fd'
& $researchPython -m research.synthesis_v4 diagnose --quarantine-id $quarantineId
& $researchPython -m research.synthesis_v4 inspect --quarantine-id $quarantineId
```

Inspection verifies the quarantine response/catalog digests and request version,
then rebuilds the current catalog through the read-only, PDF-hash/extraction/quote
validation path. It checks the unchanged request key and catalog equality.
`diagnose` prints safe paths/statuses; `inspect` creates a new private inspection
file for reading in VS Code. The original quarantine is never rewritten.

The original diagnosis has two `opportunity_paper_scope` failures, at opportunity
1's first counterevidence statement and opportunity 3's established statement.
Other statements passing mechanical checks still require substantive review.
Correcting these two errors alone would not establish semantic correctness.

## Private correction contract

`research.synthesis_recovery` takes a private JSON plan containing:

- `request_version`, `original_response_sha256`, `source_catalog_sha256`, matching
  the original quarantine exactly.
- `changes`: a bounded list of `path`, exact `original`, `replacement` and
  nonempty `rationale`. Paths use `$.opportunities[0].established` syntax, must
  already exist and cannot overlap. Replacements are replayed without fuzzy
  matching, no-op edits, fabricated citations or silent quote changes.
- `external_verification_leads`: title, year, publication, DOI, HTTPS URL,
  researcher-supplied relevance, zero-based opportunity indexes and status
  `externally_supplied_metadata_not_independently_reviewed`. No search logs,
  provider results, abstracts or full-text claims are invented.

The actual recovery plan is local and ignored:
`data/synthesis-review-recovery/correction-plan.json`. It contains 42 proposed
field replacements, including every original value and rationale. Source drafts,
quotations and the original model output remain private, rather than in Git.
All four original relationships, three original questions, superseded assertions
and removed references remain preserved alongside the corrected versions.

Replay uses the existing V4 schema and unchanged academic validator. Every claim
alias must exist, every attached passage retains the original immutable identity,
quote, physical page and paper, and every opportunity still needs at least two
papers. Discussion must stay within its declared paper scope. Irrelevant references
are removed with reasons; contextual evidence can be retained only by explicitly
describing its different setting in the relationship. Unsupported assertions are
removed or qualified, never given invented supporting citations.

The validator checks structure, source relationships and located evidence. It
cannot decide whether every interpretation follows academically from a passage.
The actual corrections were proposed by a coding assistant, not accepted by a
researcher. No correction-acceptance or final-approval action is implemented here.
Those states stay pending; existing academic approval protections are unchanged.

## Recover once; inspect and regenerate later

Initial recovery, when the derived artifact does not already exist:

```powershell
& $researchPython -m research.synthesis_recovery recover `
  --quarantine-id $quarantineId `
  --plan data/synthesis-review-recovery/correction-plan.json
```

Recovery saves a bounded, exclusive private draft under
`data/synthesis-review-recovery/drafts/corrected-v4-<digest>.json`. Its independent
digest binds the original response/catalog, all replacements, rationales, leads
and pending states. The original response is not renamed `model_response` in the
derived result: it is preserved inside the correction audit; the corrected content
is explicitly `corrected_response`, with execution mode `offline_correction`.
There is no Gemini cache promotion or write under the original request identity.

Recovery also saves a separate `-verification-plan.json`, containing the three
questions, two targeted queries each, externally supplied leads, no search
operations, and a prepared-only status. This is a plan, not provider authorization.

The command returns `derived_id` and exact report paths. Once recovered, use:

```powershell
$recoverySummary = Get-Content data/synthesis-review-recovery/recovery-summary.json -Raw | ConvertFrom-Json
$derivedId = $recoverySummary.derived_id
& $researchPython -m research.synthesis_recovery inspect --derived-id $derivedId
Invoke-Item -LiteralPath $recoverySummary.files.html
& $researchPython -m research.synthesis_recovery report --derived-id $derivedId
```

`recovery-summary.json` is the saved local summary from the implementation
demonstration. On another recovery, use the `derived_id` printed by that command
instead. `inspect` validates the audit and original quarantine, prints a safe
summary and gives the private draft path. `report` rechecks source identity and
replays corrections, then creates a **new** report directory. Existing reports
are never overwritten. Do not repeat `recover` to overwrite an existing draft;
use `report` after an export failure or to regenerate files. For a new proposed
revision, provide a new complete plan relative to the immutable original.

Consolidated reports use the existing HTML/Excel/JSON exporters and isolated
working storage. They show original/revised questions, all corrections and
rationales, source evidence, cross-paper context, proposed methodology/data,
uncertainty, externally supplied leads and four separate scores. The notice is:

> AI-assisted exploratory research — corrected draft, pending researcher review and independent literature verification.

Importance and feasibility use conservative existing-rubric baselines until
independently assessed. Evidence strength reflects located papers/passages, not
scientific quality; contextual support must not be read as direct causal evidence.
Apparent novelty remains uncertain. Review history contains no automatic approvals.
Failed corrections cannot produce reports; the original remains quarantined.

## Independent verification next

The three externally supplied studies are **unreviewed leads**, not pipeline
discoveries or validated answers. Their publication details and relevance came
from the researcher and were not browsed or independently checked in this task.
Two are associated with the explanations/hybrid-screening opportunity; the third
with entrepreneurial descriptions/pitches. None supplies full-text evidence here.

Before a separately authorized literature batch, review the corrected wording,
original source passages and correction rationales. Agree the provider/request
bounds and free-tier access separately; neither spent allowance can be reset or
reused. Then retrieve the exact lead versions through authorized sources, inspect
full texts, and compare interventions, populations and outcomes with each question.
Record partial overlap, contradictory or answering evidence and coverage limits;
retain all studies even if they eliminate an opportunity. Broaden adversarial
searches beyond the three leads. Only actual engine searches may produce provider
search logs, and only located full-text evidence supports page-level verification.
An absence of hits must remain uncertain. Final academic approval is a later,
explicit researcher decision.

## Validation and limits

Focused tests use synthetic source records and isolated temporary storage. They
cover immutable quarantine/catalog/digests, exact alias expansion, valid and
unknown/duplicate/single-paper/wrong-scope references, prohibited novelty claims,
correction history/tampering, pending approval, external lead provenance,
HTML/Excel/JSON generation, offline regeneration, separate identities, no Gemini
cache writes and unchanged exhausted ledgers. Socket/provider/HTTP-construction
guards enforce the real-data recovery demonstration's zero-call boundary.
The complete regression suite passes **428 tests**, including ten focused recovery
tests and all 418 existing tests. The real-data audit found all 604 pre-existing
protected files byte-for-byte unchanged, including both exhausted ledgers.

```powershell
& $researchPython -m unittest discover -s tests -v
```

Local validation does not prove scientific interpretation, causality, feasibility
or novelty. Bonelli's partial extraction and the previously excluded source claim
remain unchanged. The derived interpretations and supplied lead metadata still
need researcher review. No new API request, verification search, PDF acquisition,
academic approval or complete literature review occurred. No frontend changed, so
frontend/browser tests are outside this recovery milestone.

## Recover a failed saved research session

The newer session pathway uses `research.session_recovery`, rather than the
benchmark-specific commands above. From the repository root with `PYTHONPATH=src`:

```powershell
python -m research.session_recovery inspect --session-id SESSION_ID --quarantine-id REQUEST_KEY
python -m research.session_recovery recover --session-id SESSION_ID --quarantine-id REQUEST_KEY --plan data/PRIVATE_PLAN.json
.\start-dashboard.cmd
```

Supply the actual stable IDs and an explicitly reviewed private plan. The plan
must bind `session_id`, `execution_id`, `request_key` and `source_key`, plus the
existing correction contract's response/catalog digests and field replacements.
Every change needs the exact original value and a rationale. This command never
calls providers, reserves attempts or changes allowances. It reuses the unchanged
V4 validator and deterministic evidence attachments; mechanical citation checks
cannot decide whether a research interpretation is academically defensible.

The result has its own corrected identity and private plan, HTML, Excel and JSON
under the workspace's `research-sessions/SOURCE_ID/r/DERIVED_ID_PREFIX/` directory.
It adds a separate result reference to the existing session, retaining prompt,
specifications, notes, prior revisions and the failed original execution. It never
promotes corrections into the Gemini response cache. In the assistant, open the
saved session, inspect each question's existing tabs, expand the failed execution
or advanced correction history, and use Export. Restarting uses the saved result;
no authorized-research startup flag is needed for recovery or review.

The live-pilot recovery was checked with 466 Python tests, 44 frontend tests and
10 relevant synthetic browser tests. A separate actual-data browser check opened
all three corrected Test 1 questions, their evidence/PDF references, HTML/Excel
exports and the same session after backend service reinitialization. Correction
acceptance, researcher approval and literature verification remain pending.
