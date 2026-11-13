# Independent-paper backend workflow

This milestone connects the existing engines. It does **not** authorize a live
pilot, create live allowances, discover real papers, or establish research accuracy.
The frontend and historical research remain unchanged. No new dependency or
database technology is required. Use the existing external Python environment.

## Prepare the first independent experiment offline

From the repository root in PowerShell:

```powershell
$env:PYTHONPATH = 'src'
$python = "$env:LOCALAPPDATA\venvs\research-gap-discovery\Scripts\python.exe"
& $python -m research.pilot_cli --data-dir data prepare `
  --topic 'How AI-assisted venture capital investment screening affects startup selection, investor decision-making and information asymmetry.' `
  --year-from 2020 --candidate-limit 20 --analysis-target 5 --expansion-seeds 1 `
  --query 'artificial intelligence venture capital startup screening' `
  --query 'machine learning venture capital startup selection' `
  --query 'venture capital investor decision making artificial intelligence' `
  --query 'AI startup screening information asymmetry SSRN'
```

Save the returned `pilot_id` in `$pilotId`. Preparation writes a new pilot artifact
in the selected existing `data/discovery.sqlite3`; it does not change previous
research. There is no seed manifest of benchmark titles. The topic, years,
queries, selection reason, source hashes and request profile bind later stages.
Use a separate data directory when a separate workspace is desired; the same
SQLite store/format is used. Synthetic demonstrations always use isolated stores.

```powershell
& $python -m research.pilot_cli --data-dir data advance --pilot-id $pilotId
& $python -m research.pilot_cli --data-dir data preview --pilot-id $pilotId --stage discovery
& $python -m research.pilot_cli --data-dir data status --pilot-id $pilotId
```

`advance` is the single continuation entry point. It reuses completed work and
pauses for missing approvals, candidate selection or PDF identity confirmation.
Without `--execute`, it cannot start an external operation. `preview` is read-only,
does not resolve PDF destinations, and does not create an allowance. Status output
contains stage states and controlled diagnostics, not source passages or credentials.

To use Gemini query planning instead, omit all `--query` arguments at preparation,
preview `--stage queries`, and separately authorize that one request. The existing
query generator produces 4–6 queries; those exact saved queries determine the
subsequent metadata preview. There is no automatic manual/model fallback.

## Stage-specific execution control

No command issues or approves live budgets. The researcher must separately review
each preview and supply **both** an approval and an existing allowance. Keep them
in ignored storage, for example:

```
data/pilot-approvals/<pilot-id>/<stage>/approval.json
data/pilot-approvals/<pilot-id>/<stage>/allowance.json
```

Stages are `queries`, `discovery`, `pdfs`, `analysis`, and `synthesis`. Each has its
own approval identity, scope and hard ceiling. Do not reuse any 18/18, 1/1 or 1/1
historical ledger. The following is an **inactive format illustration**, not an
authorization or a file created by the application:

```json
{
  "version": "independent-pilot-control-v1",
  "approval_id": "pilot-approval-<32 lowercase hex digits>",
  "pilot_id": "<the saved pilot ID>",
  "stage": "discovery",
  "scope_key": "<exact current preview scope_key>",
  "max_http_attempts": 0,
  "retries": 0,
  "model_fallback": false,
  "paid_usage_enabled": false,
  "execution_approved": false,
  "synthetic": false,
  "mocked": false,
  "approved_by": "<reviewer>",
  "approved_at": "<approval timestamp>",
  "model": "gemini-3.5-flash-lite",
  "source_sharing_authorized": false,
  "independent_free_tier_verified": false,
  "billing_disabled_verified": false,
  "partial_text_authorized": false
}
```

The corresponding ledger records `identity` (the approval ID), `stage`,
`scope_key`, `max_http_attempts` (the same separately approved integer) and
`http_attempts` (initially zero). A valid reviewed allowance must be positive and
no larger than the preview ceiling. Model stages additionally require explicit
source sharing; partial-text analysis requires `partial_text_authorized` as well
as the runtime opt-in. Account billing/free-tier confirmation is independent;
the program cannot determine a Google or metadata-provider billing tier itself.
Do not paste credentials into approval files, commands or chat.

Only **after separate authorization**, the execution syntax is:

```powershell
& $python -m research.pilot_cli --data-dir data advance --pilot-id $pilotId `
  --approval-dir "data/pilot-approvals/$pilotId" --execute --env-file .env
```

It reads the already-existing files for each stage it reaches. Future stages whose
exact sources are not yet known remain blocked until their previews are reviewed.
Individual commands `queries`, `discover`, `acquire`, `analyze`, and `synthesize`
also accept `--pilot-id`, `--execute`, `--approval`, `--ledger`, and `--env-file`.
The model is explicitly pinned; `.env`, `GEMINI_MODEL` and `GEMINI_ANALYSIS_MODEL`
are never overwritten. Ordinary status, report and review work do not load credentials.

Approvals are snapshotted immutably at execution. Changing a maximum or scope
under the same approval identity is rejected. A request reservation is inserted
exclusively in SQLite, then the stage ledger is fsynced **before transmission**.
Outcomes are append-only events. A crash/failure retains the receipt, so the same
authorization cannot silently repeat that request. Reservations can conservatively
consume an attempt even if DNS/TLS or the process fails before HTTP reaches a
provider. Compatible validated caches require no new reservation.

Discovery authorization covers an exact logical request graph: saved queries,
providers, year filters, per-page limits, SSRN lookup policy and at most one round
over the initial ranked seed snapshot. The existing provider adapters reconstruct
each exact HTTP request; arbitrary query/URL substitutions fail. SSRN source IDs
are obtained only from the authorized source lookup. Dynamic citation endpoints
use only the initial snapshot, never expansion hits. Every concrete wire request
also has its own recorded digest. PDF authorization similarly covers one exact
permitted root URL per paper and up to three validated redirects, not arbitrary
downloads or fallback URLs.

## Review candidates, acquire full text, and confirm identity

```powershell
& $python -m research.pilot_cli --data-dir data candidates --pilot-id $pilotId
& $python -m research.pilot_cli --data-dir data select --pilot-id $pilotId `
  --paper-id <paper-id-1> --paper-id <paper-id-2> `
  --paper-id <paper-id-3> --paper-id <paper-id-4> `
  --reason 'Four source-relevant studies selected after checking methods, scope and accessible full text.'
```

Select 4–5 papers for this experiment; the general backend accepts 2–5. Selection
is frozen once recorded; a changed selection needs a new pilot rather than
silently reinterpreting previous results. Inspect provider-reported relevance,
year, publication type, identity and full-text access. Metadata/abstracts are not
verified full-text findings. No candidate is automatically analyzed.

For each authorized local PDF:

```powershell
& $python -m research.pilot_cli --data-dir data import-pdf --pilot-id $pilotId `
  --paper-id <paper-id> --file 'C:\path\to\authorized-paper.pdf' `
  --confirm-identity --confirm-permitted
```

For an explicitly permitted public provider-reported link, first use `permit-pdf
--pilot-id ... --paper-id ... --url ... --confirm-identity --confirm-permitted`.
Then preview/authorize `pdfs` and execute `acquire` or `advance`. Downloading does
**not** confirm publication identity. Inspect the actual saved PDF, then run:

```powershell
& $python -m research.pilot_cli --data-dir data confirm-pdf --pilot-id $pilotId `
  --paper-id <paper-id> --sha256 <exact-acquisition-content-hash> `
  --confirm-identity --confirm-permitted
& $python -m research.pilot_cli --data-dir data extract --pilot-id $pilotId
& $python -m research.pilot_cli --data-dir data preview --pilot-id $pilotId --stage analysis
```

SSRN downloads remain manual. The existing public-IP pinning, HTTPS, redirect,
size/type/encryption and credential-bearing URL restrictions remain in force.
There are no cookies, CAPTCHAs, authentication bypasses or abstract substitution.
An existing source version or damaged content-addressed PDF is never overwritten
by this workflow. Successful PDFs/extractions are reused, including across restart.

## Exact request planning for the proposed pilot

| Stage | Ceiling / required approval |
| --- | --- |
| Manual queries | Zero model requests |
| Optional Gemini queries | One model request; separate query approval |
| Four manual queries, one expansion seed | **17 metadata attempts maximum**: `3Q+1+4R`, with Q=4 and R=1; caches/missing relations/failures can reduce calls |
| Up to 20 candidates | Existing bounded first pages, year filtering, deduplication and relevance ranking; researcher selects the analysis subset |
| Manual PDFs | Zero HTTP requests |
| Public PDFs | Up to four attempts per explicitly permitted URL including redirects; at most 20 for five URLs; the approved cap may be lower |
| Individual analysis | `sum(S_i) + M`, where S_i is the locally computed segment count and M counts papers with more than one segment |
| V5 synthesis | One attempt, up to three defensible directions; fewer/none allowed; no repair requests |
| Reports and independent verification | Reports: zero requests. Literature verification: **not authorized or executed** |

The analysis preview lists **actual local** physical page counts, source hashes,
extraction status, each segment request's digest/bytes, completed/missing segment
numbers and remaining request upper bounds. Real segment counts cannot be stated
before independently selected PDFs are acquired and extracted. All text is retained;
the existing 24-segment cap and 180 KB model-request bound fail rather than truncate.
For five single-segment papers the model ceiling would be five analysis requests
plus one synthesis (six total with manual queries). This is arithmetic, not a budget.

The new `flash-lite-minimal-v1` paper-analysis profile uses the same minimal
Flash-Lite wire configuration already used by bounded synthesis: JSON schema,
bounded output tokens, no temperature/topP/topK or thinkingBudget override.
Its checkpoint namespace is new; historical keys/configurations are unchanged.
The existing guided review and read-only diagnostics recognize both namespaces.
Provider provenance and original claims/quotes are retained. Runtime compatibility
of this new individual-analysis path has been checked **with mocks only**, not a
new live provider test. No availability or token-count probe was made.

## Storage, reports, recovery and remaining blockers

- Pilot state, discovery-operation checkpoints, immutable authority snapshots,
  request receipts/outcomes, source artifacts and analyses use the existing
  `discovery.sqlite3` artifact/event tables. No new database type/table is added
  for pilot control. Existing session execution uses its normal session/work stores.
- PDFs remain `data/pdfs/<sha256>.pdf`; extraction text remains under `data/text/`.
  Segment checkpoints are `analysis_segment` artifacts with a version ending in
  `:flash-lite-minimal-v1`. Completed analyses preserve the configured model.
- The synthesized session ID appears in `status`. Its original execution,
  quarantine, validated cache and separate partial-review artifact use the existing
  `data/research-sessions/<source-id>/` paths. No V4/Test 1 migration occurs.
- `report` and `advance` export one HTML, Excel and JSON bundle beneath
  `<reports-dir>/<pilot-id-first-16>/<report-scope-first-16>/`. The default report
  root is `data/pilot-reports`; `--reports-dir` can choose another local location.
  Reports include discovery/selection methodology, all considered candidate records,
  selected study findings/limitations, V5 evidence, access caveats and review status.

```powershell
& $python -m research.pilot_cli --data-dir data report --pilot-id $pilotId
```

Partial discovery is retained, and continuation can select from successful results
without repeating its failed provider. Missing PDFs can be manually imported.
Partial extraction needs both explicit recorded permission and `analyze/advance
--allow-partial`. Interrupted analysis reuses completed segments and successful
scoped response caches. A request with a consumed/uncertain receipt needs a
**new separately approved identity and allowance** before another transmission;
never delete/reset the old ones. A changed source/topic/selection needs a new plan.

An invalid synthesis stays failed. Existing V5 handling can expose separately
passing portions for provisional review and report them honestly. Invalid portions
remain quarantined; no new repair/model calls occur. Unparseable failures may
have no reportable portion. Report-write failures keep the run snapshot and can
be retried offline without repeating synthesis. Restarting a command never restores
an allowance. CLI mutations are serialized by an execution lock; after a hard
process termination inspect the saved PID/process before manually removing only
a stale `data/pilots/<pilot-id>/execution.lock`. Never remove request receipts.

Remaining live-pilot prerequisites are concrete source access, candidate/identity
review, the locally calculated analysis preview, privately configured provider
access, independent billing/free-tier confirmation, and separate approvals for each
stage. Real extraction quality, model compatibility/output quality, data feasibility
and academic relevance remain empirical acceptance questions. Mechanically located
evidence is not semantic verification. Findings remain provisional, researcher
approval remains pending, and literature-wide novelty is not established.

## Offline demonstration and regression checks

```powershell
& $python -m research.pilot_cli demo --output-root data/independent-pilot-backend
& $python -m research.pilot_cli demo --output-root data/independent-pilot-backend --failure-scenarios
$env:PYTHONPATH = 'src;tests'
& $python -m unittest test_independent_pilot -v
& $python -m unittest discover -s tests -v
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test:browser
```

The demo creates a new isolated, explicitly synthetic workspace and MOCK approvals
that cannot be used for live execution. It starts from an unrelated soil-sensor
topic, uses fake provider HTTP responses and synthetic PDFs, and writes an
`execution-summary.json` beside its reports. Socket/DNS access is blocked.
Integration tests additionally exercise missing PDFs, partial extraction,
interrupted multi-segment analysis, invalid synthesis/partial review, report-write
failure, request ceilings, scope/approval tampering and restart recovery. The
historical V4, Test 1 recovery and V5 suites remain part of full regression testing.

The second demo command saves the complete failure-and-resume demonstration:
provider failure → retained candidates → unavailable PDF → manual import → partial
extraction → interrupted segments → separately authorized MOCK continuation →
invalid synthesis with two passing directions → failed report write → offline
export recovery → restart. Its summary records each actual recovery assertion;
the original failed synthesis remains failed and its third direction unvalidated.
