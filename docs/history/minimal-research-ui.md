# Minimal local research assistant

## Start and use

After a source update, build once, then launch:

```powershell
npm.cmd --prefix frontend run build
.\start-dashboard.cmd
```

Use `npm.cmd --prefix frontend ci` first only if the existing locked dependencies
are absent. No dependencies were added by this milestone. The existing external
Python environment remains outside OneDrive. Startup opens `http://127.0.0.1:8765`
with the four-paper benchmark selected. `--dev` manages API/Vite together;
`--workspace technical-evaluation` preserves access to the older workspace.

The normal navigation has New Research, saved sessions, Paper Library and Settings.
The **AI in Venture Capital** session references the actual recovered V4 research.
Open it to see three draft questions; View Details has Overview, Supporting Papers
and Evidence tabs. Original quotations link to recorded physical PDF pages through
the existing verified, paper-ID-scoped PDF endpoint. Source interpretations and the
cross-paper corrections are provisional, not researcher-approved findings or
completed Gemini individual-paper analyses.

New Research starts with the provided topic request and four selected papers.
Research Settings contains title, topic, keywords, years, question count, source
mode, paper selection and notes. **Save request / Save changes** persist without
performing analysis. **Start Research** saves the request and checks compatible
saved research. Matching requests load the saved corrected draft with an explicit
saved-results message. Different requests remain saved but require separate
authorization; no provider execution is exposed through this API.

Compatibility is deliberately conservative: prompt text, topic, focus areas,
publication range, question count, source mode, selected IDs, complete validated
source catalog and derived correction identity participate. Cosmetic wording or
parameter changes can therefore require review rather than an approximate match.
No request reuses these questions for another topic or source version. Both Gemini
allowances remain exhausted: original 18/18 and separate V4 evaluation 1/1.

Each result session has one Export button creating new HTML and Excel files with
the existing exporters. The main interface hides scores, source IDs and the full
correction history. Advanced provenance remains expandable, and the complete
original/replacement audit stays in exports. Settings exposes the existing advanced
reviewer tools; all their academic approval protections remain intact.

## Saved data and research integration

Frontend code stays in `frontend/`; new session adaptation lives in
`src/api/sessions.py`. Research-engine modules are not moved or rewritten.

The API reads the server-owned recovery summary and its local consolidated JSON
reference under `reports/end-to-end-research`. It validates the corrected draft
with `research.synthesis_recovery`, verifies the original quarantine/catalog and
current PDF/extraction identities, and checks that consolidated candidates and
the correction audit agree with the validated result. A file outside this fixed
report area is refused. A changed/corrupt original or incompatible source stops
reuse with a visible warning; no invalid content is silently substituted.

Session storage is separate from original research databases:

```text
<active data directory>/research-sessions/<source-id>/sessions.sqlite3
```

It uses the existing ProcessingStore/SQLite infrastructure, with session records
and append-only revisions. Every session persists title, prompt, specifications,
selected papers, notes, timestamps, status, revision and a server-owned immutable
result reference. The import ID derives from workspace and corrected-draft ID;
repeated startup does not duplicate or overwrite it. User edits survive reopening.
Optimistic revision checks prevent a stale browser tab overwriting a newer save.
Earlier result references remain in revision history when specifications change.
Moving an original result invalidates its reference rather than manufacturing a
replacement; restore it or inspect the recovery workflow before reuse.

The browser sends only request fields, never the approximately 1 MB saved report.
It receives a compact question-focused projection, not a browser-uploaded research
dataset. Lead indexes in the immutable historical audit are resolved against that
audit's original opportunity ordering once, then projected as stable opportunity
IDs. All UI question, paper, evidence and lead associations use those IDs.
Reordering visible questions cannot move a lead to another question.

The session API uses the existing localhost, origin, Host and CSRF protections:

- `GET /api/research-sessions`: saved requests and defaults, idempotent import.
- `POST /api/research-sessions`: persist a new request.
- `GET /api/research-sessions/<session-id>`: validated question-focused view.
- `POST /api/research-sessions/<session-id>`: save fields with revision check.
- `POST /api/research-sessions/<session-id>/start`: saved-result compatibility check.
- `POST /api/research-sessions/<session-id>/export`: existing HTML/Excel exporters.
- `GET /api/research-sessions/<session-id>/exports/<export-id>/{html|excel}`:
  named local export files, scoped to the selected session.

There are no arbitrary browser paths, model calls, metadata searches, downloads
from research services, approval flags, raw-response imports or credential settings
in these endpoints. Original research remains in its existing location; exports
and session records stay Git-ignored.

## Validation and troubleshooting

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'
& $researchPython -m unittest discover -s tests -v
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run test:browser
```

Browser tests use explicitly synthetic papers, a private disposable SQLite store
and Chrome, never actual academic approvals. They cover startup, paper/PDF access,
question tabs, lead associations, exports, incompatible requests, errors, mobile
layout and saved sessions after a backend service reopen and fresh browser context.
The existing advanced review, merge, evidence and final-approval browser workflows
remain tested through their explicit advanced entry point. Test reset/reopen
endpoints exist only in the disposable browser server, never production.

Milestone validation: **439 Python tests**, **39 frontend unit tests**, successful
TypeScript/build checks, and **19 Chrome interaction tests**. All 428 existing
Python tests remain passing. A separate browser check opened the actual saved
four-paper/three-question session with no page errors or external requests. After
stopping and relaunching the Windows launcher, the same session ID reopened with
one import record and all three questions. All 618 pre-existing protected files
remained byte-for-byte unchanged; the original 18/18 and separate 1/1 ledgers were
not altered. Actual research screenshots and audit records remain private under
ignored `data/minimal-research-ui/`.

If the saved session is missing, check the visible import warning and confirm the
recovery summary, result JSON, original quarantine, manifest and source PDFs remain
available. The technical-evaluation/custom workspace intentionally does not import
benchmark results. If saving conflicts, reload to inspect the newer saved revision.
If another tab or application stopped the server, restart the launcher and retry.
Never edit or reset the exhausted ledgers to resolve an authorization message.

New model inference, discovery and independent answering-study verification remain
unavailable without separately approved bounded operations. A successful cache
load proves neither academic correctness nor literature novelty. Browser session
persistence does not add cloud synchronization or multi-user collaboration.
