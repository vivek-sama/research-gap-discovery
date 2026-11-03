# Local research dashboard

The dashboard is a local review application over the existing Python research
engine. React/Vite/TypeScript live in `frontend/`; the small Python API lives in
`src/api/`. Existing research modules and storage have not been reorganized.
There is no cloud service, account system, paid feature, or research API call in
the dashboard workflow.

## Installation and startup

Use the existing Python environment and a supported Node.js version (24.21 was
tested; see `frontend/package.json` for the supported range). This milestone
adds **no Python dependencies**; its API uses the Python 3.15 standard library.
From the repository root, install the locked frontend dependencies and build:

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\start-dashboard.cmd
```

The first two commands are one-time setup, repeated after frontend dependency
or source updates. Afterwards, **`.\start-dashboard.cmd` is the only startup
command**. A browser opens at `http://127.0.0.1:8765`. Keep the terminal open and
press Ctrl+C to stop. Startup never installs packages or contacts research APIs.
Frontend dependencies and builds stay ignored by Git.

The launcher finds the existing external environment at
`%LOCALAPPDATA%\venvs\research-gap-discovery\Scripts\python.exe`. If yours is
elsewhere, set its path once in the terminal:

```powershell
$env:RESEARCH_PYTHON = 'C:\path\to\existing-venv\Scripts\python.exe'
.\start-dashboard.cmd
```

The default source is `data/technical-evaluation`. A different **existing** store
can be selected at startup; the browser cannot request arbitrary local paths:

```powershell
.\start-dashboard.cmd --data-dir 'C:\path\to\saved-research' --label 'My research'
```

Synthetic data requires a separate directory and explicit `--synthetic` mode.
Mixed real/synthetic paper stores are refused. No synthetic records are created
automatically. Missing databases produce a startup error rather than an empty
lookalike workspace. The private `.env` is neither loaded nor exposed.

For development, use **`.\start-dashboard.cmd --dev`**. The launcher starts the
API on 8765 and a managed Vite child on `127.0.0.1:5173`, opens the frontend, and
stops its child on exit. Vite proxies `/api` to the Python server. It refuses an
occupied frontend port. Production-like startup serves the built React assets
and API from one Python process and one origin. `--no-browser` suppresses opening
a tab; `--port 8767` selects another production-like local port.

## Navigation and the existing real records

The sidebar provides Dashboard, Paper Library, Research Questions, Research
Opportunities, Reports and Settings. The header always names the active data
source and distinguishes real research from synthetic demonstrations.

The technical-evaluation dashboard initially shows two acquired PDFs, **zero
completed paper analyses**, one paper with saved AI segments, five provisional
question formulations, and zero researcher-approved questions:

- The 42-page fraud/risk-assessment paper (`10.32628/cseit2410787`) has four
  saved segments and five formulations, including possible overlap.
- The 43-page conceptual-framework paper (`10.32628/ijsrset241482`) has no saved
  segment analyses. Its PDF is readable; findings are not invented.

**Papers Analyzed** counts usable completed automated or approved researcher
analyses. Saved provisional segments are reported separately. Candidate counts
describe formulations, not unique verified gaps or established novelty.

## Review a paper and save progress

1. Click **Review 5 questions**, or search the Paper Library by title, author,
   DOI or year. Filters distinguish relevance, PDF access, analysis and review.
2. Open the paper workspace. Use Overview, Research Questions, Evidence,
   Original PDF and Review History. Technical hashes/model IDs and extraction
   diagnostics are under expandable Technical Details.
3. Read a question and click a supporting passage. The evidence viewer opens the
   recorded physical page and highlights the quotation in extracted text. On a
   narrow screen, it switches to the Evidence tab. The native PDF can be opened
   alongside it or in a new tab at the physical page. Extraction order can differ
   from PDF layout; exact in-PDF highlighting is not implemented.
4. **Keep** selects an interpretation for your draft. It does not approve it.
   **Edit** changes wording, attribution, rationale and structured quote/page
   fields; substantive changes require an explanation. **Reject** records a
   reason. **Leave pending** clears the selection.
5. **Merge** lets you compare two or more formulations, write one question and
   explain the consolidation. Source IDs and original interpretations remain
   preserved. All distinct proposed passages are collected; if more than three
   remain, explicitly choose which to include. The tool never silently drops
   excess evidence or decides that similar questions mean the same thing.
6. Click **Save Draft**. The existing `apply_review(..., approve=False)` persists
   a revision and append-only history. Reloading or reopening the browser restores
   the draft. Browser navigation warns before discarding unsaved applied edits.
   Canceling an edit dialog discards that dialog's unapplied changes.

Two windows cannot silently overwrite one another: saving supplies the last
revision ID, and a stale revision returns a conflict. Reload the saved draft
after preserving any unsaved wording you still need. Use **one application
instance per data directory** and avoid concurrent CLI/database writes. OneDrive
file synchronization is not multi-writer database synchronization.

## Final approval

On Overview, keep exactly one supported objective and any findings/limitations
you want included. On Research Questions, select at most three final questions.
Then choose **Finalize Review** and:

- Enter your reviewer name.
- Explicitly approve every selected interpretation.
- Confirm the original PDF identity/version.
- Confirm evidence, context and explicit/inferred attribution were checked.
- Acknowledge that literature-wide novelty is not established.
- Click **Approve selected interpretations** as a separate final action.

The API calls the existing `apply_review(..., approve=True)`. It does not weaken
or duplicate the engine's approval policy. The engine rechecks the PDF hash,
extraction version/digest, source IDs, quotations, physical pages, explanations,
list bounds and approval requirements. The application displays the actual
validation issue if approval fails. A failed approval leaves the previous saved
state intact and keeps your proposed edits in the browser.

Approval creates `researcher_reviewed_from_segment_results`, distinct from
automated AI consolidation. Later drafts do not revoke published approvals;
the Questions page preserves the earlier approved interpretation separately
from later provisional drafts. Reviewer identity is self-supplied, not an
authenticated account. Approval does not establish novelty or benchmark accuracy.

## Opportunities and reports

Research Opportunities reads stored cross-paper synthesis and separate ranking
scores, with supporting sources, verification and human-review status. It shows
an empty state when no saved multi-paper opportunities exist. Single-paper
formulations are not promoted into broader opportunities merely to fill the page.
Opening it does not start AI synthesis or verification.

On Reports, open existing source-matched HTML reports or choose **Generate
Report**, optionally including Excel. Generation reuses the segment-review,
workflow and reporting modules, with no model, metadata or PDF-download client.
New reports use new directories; earlier files remain intact. Only named report
files with matching saved-run provenance are served. Legacy HTML files without
matching source records remain on disk but are intentionally not listed.

## Local API boundary

| Route | Purpose |
| --- | --- |
| `GET /api/session` | Local CSRF token, source label and nonsecret application settings |
| `GET /api/dashboard`, `/api/papers` | Counts, progress/activity and paper library |
| `GET /api/papers/{id}` | Paper workspace and saved review state |
| `GET /api/papers/{id}/analysis`, `/review`, `/history` | Original segments, draft and retained review revisions |
| `GET /api/papers/{id}/pages/{number}?quote=…` | Extracted physical page with located quotation offsets |
| `GET /api/papers/{id}/pdf` | Verified acquired PDF, including native byte-range requests |
| `POST /api/papers/{id}/evidence/validate` | Check edited quote/page fields without saving |
| `POST /api/papers/{id}/review/draft` | Persist a provisional draft via the research engine |
| `POST /api/papers/{id}/review/finalize` | Explicit final approval via the research engine |
| `GET /api/questions`, `/api/opportunities` | Saved formulations and existing multi-paper opportunities |
| `GET /api/reports`; `POST /api/reports` | List or generate reports from the active saved source |
| `GET /api/reports/{id}/html`, `/excel` | Open named, source-checked report files |

The server always binds to `127.0.0.1`. Host/origin checks protect against other
websites and DNS rebinding; writes require JSON, a same-origin request and a
random per-process CSRF header. Development explicitly permits the managed Vite
origin. There is no wildcard CORS. Request shapes, body size and revision IDs
are checked; final validation remains in the engine. PDF hashes are checked
before delivery. File routes accept record IDs, never browser-supplied paths.
API keys, environment variables, generic directory listings and source files
are not served. This is a single-researcher local app, not an internet server.

## Troubleshooting and validation

- **PowerShell blocks npm.ps1:** use `npm.cmd`, as above. No execution policy
  change is needed. The Windows launcher is a `.cmd` file.
- **Frontend not built:** run the build command again. Node is needed for setup
  and development; ordinary built-app use runs through Python.
- **Port in use:** stop the earlier app, or choose another production-like port.
  Use the printed `127.0.0.1` address, not a different hostname.
- **Missing/changed PDF or extraction:** approval is blocked. Reimport the correct
  version using the existing pipeline; never overwrite checkpoints to force it.
- **Multiple incompatible checkpoint versions:** the workspace displays the
  engine's validation issue. This MVP does not provide a graphical checkpoint
  version selector. The current technical-evaluation version is supported.
- **PDF embedding unavailable:** use **Open original PDF page**. The extracted
  text view remains useful and explicitly identifies itself as extraction.
- **Old page after a rebuild:** refresh the browser. API and frontend responses
  are not cached by the local server.

Validation commands (existing Python environment active):

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m unittest discover -s tests -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test:browser
```

Chrome browser tests use a separate temporary synthetic database and never save
or approve real records. They cover the full review flow, persistence, missing
analysis, evidence, approval failures, final approval, history, reports, API
errors and mobile navigation. Installed Google Chrome is used; no browser is
downloaded automatically. If unavailable, manually check: open Dashboard →
search Library → open a paper → Keep/Edit → Save Draft → reload → inspect
evidence/PDF → inspect History → generate/open a report. Test final approval with
synthetic data only until you personally intend to approve a real interpretation.

Validated on Windows with Python 3.15.2: **238 Python tests** (all 204 existing
plus 34 API tests), **17 frontend tests**, production build/type checks, and
**3 Chrome browser tests**. Production-like and development startup/cleanup both
passed. A separate real-data browser check displayed the two PDFs and five
provisional formulations, highlighted a source quotation and generated a report;
it saved no real review decisions. In-PDF highlighting and graphical selection
among competing checkpoint versions remain outside this MVP.
