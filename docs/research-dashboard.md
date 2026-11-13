# Local research dashboard

The default interface is now the [minimal research assistant](history/minimal-research-ui.md).
This guide also documents the preserved advanced reviewer/reporting tools, reached
through **Settings → Advanced research tools**. Default startup selects the
four-paper benchmark; old dashboard navigation is no longer the main experience.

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

The default source is the four-paper benchmark in `data`. Use
`--workspace technical-evaluation` for the older workspace. A different **existing** store
can be selected at startup; the browser cannot request arbitrary local paths:

```powershell
.\start-dashboard.cmd --data-dir 'C:\path\to\saved-research' --label 'My research'
```

For the original four papers, use `.\start-dashboard.cmd --workspace benchmark`.
This selects `data/discovery.sqlite3` and restricts the library to
`data/benchmark-papers.json`, preserving older discovery-only records. See the
[benchmark integration guide](history/benchmark-integration.md) for external ChatGPT
draft import, quotation quarantine and researcher approval.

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

## Guided review and automatic saving

1. On Dashboard, click **Start Reviewing Research** and **Open Paper**.
2. **Understand the Paper** shows saved objectives, findings and limitations.
   Additional saved descriptions and technical details stay collapsed. Choose
   the supported research objective if you intend to finalize later. Incomplete
   analysis is labeled provisional; the second real paper has no invented summary.
3. **Review Questions** presents one suggested question at a time, its saved
   explanation, an exact quotation and the physical PDF page. **View in original
   paper** opens the verified local PDF at that page. A checked quotation means
   its location was found, not that its interpretation or novelty was confirmed.
4. **Keep for Further Research** selects for a draft, without approving anything.
   **Not Useful** asks for a rejection reason. **Edit** preserves the original
   interpretation and supports wording, attribution, explanation and evidence
   corrections; substantive changes need an explanation. Use **Next Question**
   or **Previous Question** to navigate; leaving a question pending is allowed.
5. Decisions save automatically through the existing draft endpoint. Wait for
   **Progress saved automatically**. Reopening the same paper restores its saved
   draft and, in the same browser/origin, the last stage/question visited.
6. A possible overlap offers **Compare Questions** side by side. Choose **Keep
   both**, **Keep only Question …** (with a reason for rejecting the other),
   **Leave undecided**, or **Merge them**. Merging requires your consolidated
   wording, attribution, explanation and evidence. Original IDs are retained;
   all distinct passages are collected. If more than three remain, choose the
   passages explicitly before saving. Similar wording never triggers a merge.
7. **Review Summary** separates kept, rejected and pending questions, overlap
   suggestions and the supporting paper. Return to any question or choose the
   separate **Finalize Research Review** action when ready.

If saving fails, the error stays visible and the edited draft stays on screen.
A source-specific recovery copy in this browser restores unsaved applied changes
on reload. **Retry saving** uses the original revision; it cannot silently
replace another window's newer review. After an uncertain response, the app reads
back the database before offering a retry, avoiding duplicate saved revisions.
If there is a conflict, preserve the wording you need, then explicitly choose
**Reload saved review** to discard the recovery copy. Recovery is removed after
successful persistence. If browser storage is disabled/full, a warning says to
keep the window open until saving succeeds. Clearing browser data removes unsaved
recovery and navigation position, but never the database's saved reviews. Use the
same local URL/port to resume browser recovery. Canceling an edit dialog discards
only that dialog's unapplied changes.

All six sidebar pages remain available from Dashboard. **Open detailed workspace**
on the picker or guide opens the existing Overview, Research Questions, Evidence,
Original PDF and Review History tools. This advanced workspace retains manual
**Save Draft** and its extracted-page evidence viewer; guided review needs no
JSON downloads or terminal commands. Append-only review history is shared between
both interfaces.

Use one application instance per data directory. Saving supplies the last
revision ID, and stale writes return a conflict. Avoid concurrent CLI/database
writes. OneDrive synchronization is not multi-writer database synchronization.

## Final approval

In **Understand the Paper**, choose exactly one supported objective. Keep up to
three final questions, then open **Review Summary → Finalize Research Review**
(or **Finalize Review** in the detailed workspace) and:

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

On Reports, choose **Open report** to read a saved snapshot inside the React
application. The viewer uses the same presentation model as its standalone HTML
export: factual progress summary, paper coverage, findings, candidate questions,
source quotations with physical pages, saved opportunities, methodology and
limitations. Provisional and researcher-approved interpretations are labeled
separately. With no approved conclusions, it shows **Research review in progress**.

The latest snapshot is highlighted. Related reports are grouped by report type
and source papers; **Earlier versions** preserves access to every older snapshot.
Creation times include seconds, source/review counts are visible, and history
indicates whether research content and review status match the latest version.
Technical evaluations, substantive research reports and synthetic demonstrations
have different labels. These presentation labels do not upgrade research status.

Hashes, model/extraction versions, storage paths, detailed diagnostics and
processing warnings are under a collapsed **Technical Appendix**. Ordinary
sections contain readable research text rather than raw records. **Open paper
workspace** links return to the current paper, which may have newer decisions
than the saved report.

**Export HTML** downloads a self-contained, escaped report with embedded styles,
working citations and a print layout. It needs no running localhost server or
external assets. Excel downloads retain their existing behavior. Opening or
exporting a saved report reads the existing snapshot only; it never creates
another report or changes database records. Earlier original HTML files remain
on disk, while app exports present their saved structured data using the current
design.

Choose **Generate Report** in the library, or **Regenerate report** in the viewer,
only when you want a new snapshot from current saved results. This explicitly
requested generation retains the existing segment-review/workflow/export path,
creates a new directory and run, and makes no external research requests. Newly
generated on-disk HTML uses the polished design as well. Only named reports with
matching saved-run provenance are served; unmatched legacy files remain on disk.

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
| `GET /api/reports/{id}` | Read the saved snapshot as structured presentation data, without generating or changing records |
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
npm.cmd --prefix frontend run typecheck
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

Validated on Windows with Python 3.15.2: **250 Python tests**, **35 frontend unit
tests** (including all 24 earlier tests), TypeScript checks, production build,
and **12 Chrome browser tests**. The guided-review update adds coverage for
autosave, recovery, conflicting revisions,
lost responses, source isolation, quotation checks and overlap suggestions.
Chrome tests use temporary synthetic databases, including explicit approval of
synthetic claims only. They exercise the guided flow, question-by-question
navigation, edits/rejections, reload persistence, failed saves, lost responses,
comparison/merging, evidence links, missing analysis, final approval failures,
and the existing advanced review/report/mobile workflow. No research-engine or
production API rules changed, and no dependencies were added.

A separate read-only Chrome check confirmed the two actual papers, five pending
suggestions, source PDF access, overlap comparison and the second paper's missing
analysis. It saved no decisions, approved no interpretations and regenerated no
reports. Hash checks confirmed all 43 protected files (credentials, request
ledger, database and existing report artifacts) remained unchanged.
In-PDF highlighting and graphical selection among competing checkpoint versions
remain outside this MVP. Browser recovery is local to the current browser and
origin; saved drafts live in the existing SQLite database.
