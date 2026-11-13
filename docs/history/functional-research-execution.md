# Research execution from Start Research

This milestone connects the existing editorial interface to the existing Python
engine. It is tested with an offline provider, **not live-validated**. No new real
allowance is created. The original 18/18 ledger and separate V4 1/1 allowance stay
exhausted. The corrected benchmark session, its wording, quotations, corrections,
notes and unreviewed status are preserved.

## Launch and use

From the repository root, with the existing external virtual environment:

```powershell
npm.cmd --prefix frontend run build
.\start-dashboard.cmd
```

Open the existing **AI in Venture Capital** session to read its saved corrected
research. For a new analysis, enter a different request, expand specifications,
select papers, and click **Start Research**. This saves the request and:

1. Loads a compatible validated result if the prompt, all specifications and
   current source versions match. Changing only a title or notes preserves results.
2. Otherwise verifies selected stable IDs, PDF SHA-256 identities, physical page
   mappings and saved source interpretations. It constructs the actual bounded
   synthesis request offline, without trimming evidence.
3. Shows the source inventory, missing work, provider/content-sharing scope,
   expected and permitted request counts, independently recorded free-tier
   confirmation, and blockers. Currently the permitted count is zero.
4. A separately enabled and budgeted future request additionally requires a named
   reviewer and explicit authorization of one request, sharing excerpts, and the
   provisional nature of the output. Authorization never approves academic findings.

The source inventory distinguishes incomplete analysis from missing PDFs or
extractions. Four validated external drafts use V4. Other selections use the
existing general synthesis contract only with at least two complete usable paper
analyses. Selecting two unapproved external drafts does not fabricate V4 input or
automatically approve them. Missing individual analysis needs a separately
authorized analysis step; this milestone does not fan out provider requests.

Successful questions use the existing Overview, Supporting Papers and Evidence
tabs, physical PDF page links, notes, session switching and HTML/Excel exports.
The requested count is an upper bound (3–5); fewer or zero questions are valid
when the source material cannot support more. Questions remain provisional and
literature verification is pending. Existing correction audits apply to the
corrected benchmark only; fresh syntheses do not claim a correction history.

## Reused components and integration

| Existing component | Use |
| --- | --- |
| `api.sessions` | SQLite sessions, revisions, append-only session history and immutable result references |
| `api.service`, `processing.records`, extraction reader | Workspace isolation, original artifacts, verified PDF access and physical page checks |
| `analysis.status`, `analysis.external` | Compatible usable analyses and source-validated provisional external drafts |
| `analysis.exploratory`, `exploratory_crosspaper` | V4 source catalog, aliases, deterministic citation attachment and two-paper support validation |
| `analysis.synthesis` | General synthesis for other compatible saved paper selections |
| `research.model`, `research.exploratory`, bounded `discovery.transport` | Existing structured-output client, exact request, one attempt, no redirects/retries/fallback |
| `discovery.budget` | Durable reservation before transmission; existing allowance required |
| `research.synthesis_quarantine` | Bounded, credential-filtered, private invalid-response storage |
| `research.workflow`, existing HTML/Excel exporters | Materialization, conservative rankings, pending verification and exports |
| `discovery.pipeline.Options` | Honest preparation of future metadata discovery, without executing it |

New `research.session_execution` is the orchestration layer. It binds the user's
prompt, specifications and source versions into a `session-research-execution-v1`
request context. Existing response contracts stay unchanged. New request keys and
separate caches prevent historic V1–V4 caches from satisfying changed requests.
New cache entries also verify request, context and source-catalog digests.

The API retains localhost, origin, Host, JSON-body and CSRF protection:

- `POST /api/research-sessions/{id}/start`: reuse validated results or save a preview.
- `GET /api/research-sessions/{id}/execution`: persisted stage, authorization,
  source inventory, request requirements and sanitized failure status.
- `POST /api/research-sessions/{id}/execute`: exact preview identity, reviewer and
  three strict boolean acknowledgments; callers cannot supply paths or budgets.
- Existing session detail, update, export and PDF routes remain in use.

No page load sends a provider request. There is no browser API for creating an
allowance or selecting an arbitrary model. Discovery, answering-study searches,
PDF acquisition and individual-paper analysis are not part of the one-request
synthesis operation.

## Persistence and failures

The existing workspace-specific `sessions.sqlite3` gains `research_executions`.
It stores the request/source snapshot, stable execution ID, actual stage history,
named authorization, actual versus simulated provider attempts, validation,
sanitized errors and completion time. Validated `execution_result` artifacts in
the same SQLite store contain the original model response, deterministic evidence
attachments and consolidated run. Session references include their digest.

New artifacts stay under the Git-ignored session directory:

- `exec/{execution-id-suffix}/`: isolated work database, immutable attempt intent
  and newly generated reports. Short paths accommodate Windows and OneDrive.
- `execution-cache/`: immutable, fully validated responses for the exact request.
- `q/`: bounded invalid drafts, isolated from trusted cache and successful reports.
- Existing `exports/`: explicit session exports, generated without provider calls.

Only real backend transitions are displayed. No fake percentages or streaming.
SQLite claims the execution before transmission; exclusive receipts and durable
ledger reservation prevent duplicate submissions, including concurrent clicks.
HTTP failures consume the reserved authorization and are never retried. Sanitized
failure categories are shown; academic validation failures never become successful
questions or trusted cache entries. Malformed model JSON and schema-invalid output
also enter quarantine when safe and within its 256 KB bound. Credentials, oversized
responses or storage failures can prevent retention; the UI reports this rather
than claiming the draft was saved. Malformed provider envelopes may contain no
recoverable structured draft.

Validated responses survive report-write failures. Questions remain available and
Export can be retried offline. A validated response cache can reconstruct missing
materialization without another request or allowance. Incompatible/corrupt caches
block execution for inspection instead of causing hidden replacement calls.
Changes to scope during execution cannot attach results to the edited session;
validated work remains available for its original scope. Concurrent note saves
are preserved. After a process crash, a running record shows the last saved stage;
it is not automatically replayed. Inspect its receipt/cache before recovery.

## Future pilot: approval required separately

This section documents the boundary; it does **not** authorize or create a budget.
After separate researcher approval, an operator must record a single exact-scope
approval at `data/research-execution/approved-budget.json`. Required fields:

- `approval_id`: `approval-` plus 32 lowercase hexadecimal characters.
- `session_id`, active workspace `source_id`, prepared `request_key` and
  `source_key`: exact values from the current local preview/workspace.
- `model`: `gemini-3.5-flash-lite`; `max_http_attempts`: 1; `retries`: 0.
- `live_pilot_approved`, `sharing_authorized`, `independent_free_tier_verified`,
  `billing_disabled_verified`: true; `paid_usage_enabled`: false.
- `approved_by` and `approved_at`: the researcher's recorded independent approval.

A separately approved existing allowance at
`data/research-execution/budgets/{approval_id}/allowance.json` must contain matching
`identity`, `request_key` and `gemini_attempts: 0`. The application only reads and
reserves this allowance; it has no budget creation/reset endpoint or command.
The browser cannot make an independent billing attestation. Both prior exhausted
allowances are excluded by fixed server-side path selection.

Only after that separate approval, start with
`.\start-dashboard.cmd --enable-authorized-research`, then authorize the exact
preview in the UI. The private key and free-tier flag must be configured, and
`ENABLE_PAID_API` must remain false. The model override stays isolated; `.env`
model settings are not rewritten. No real pilot was executed in this milestone.
Provider availability, response quality, free-tier access and support for the
bounded 8,192-token output still need a separately authorized acceptance test.

## Offline demonstration and checks

With existing dependencies installed:

```powershell
$env:PYTHONPATH = 'src;tests'
& "$env:LOCALAPPDATA\venvs\research-gap-discovery\Scripts\python.exe" -m unittest discover -s tests -v
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test:browser
```

For just the complete new offline UI demonstration:

```powershell
npm.cmd --prefix frontend run test:browser -- execution.spec.ts
```

It starts an ephemeral synthetic workspace, enters a new request, verifies the
zero-budget blocked preview, injects a mock allowance/provider **only in the test
server**, explicitly authorizes, invokes the actual orchestration/client/transport
and validators, displays three newly generated synthetic questions, checks tabs
and source quotations, saves notes, exports HTML/Excel, restarts the backend and
reopens the session. A second scenario rejects invalid citations into quarantine
with no question cards or retry. All outputs are clearly marked synthetic.
Outbound Python connections and PDF downloads are blocked. The production API
does not contain fixture-authority routes. Screenshots are written to ignored
`frontend/test-results/`; no synthetic findings enter the real benchmark workspace.

Real-data offline preflight during implementation used read-only SQLite and
network-denial guards: four source drafts, 50 claims and 48 passages; a 59,371-byte
prepared example request, expected one synthesis request but zero currently
permitted. The actual request key/size depend on the user's scope. Existing source
content and both exhausted ledgers were checked for preservation.

“Discover additional papers” currently shows a bounded preparation plan using
the existing discovery options (five papers, one expansion seed), provider names,
missing query/metadata authorizations and acquisition constraints. It performs no
search. For PDFs obtained independently with permission, use the existing
`python -m processing import-pdf --help` workflow, then extraction/import validation;
restricted downloads, authentication and CAPTCHAs are never bypassed.
