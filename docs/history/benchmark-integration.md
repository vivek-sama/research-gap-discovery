# External benchmark draft integration

The four-paper benchmark lives in `data/discovery.sqlite3`. The separate
`data/technical-evaluation/discovery.sqlite3` remains the dashboard default.
Neither workspace makes research API calls during import, review or reporting.
All commands below run from the repository root using the existing external
Python virtual environment. No new dependencies are required.

## Validate and import

The draft file currently saved in this checkout is `data/Ai_review_drafts.json`.
The originally requested `data/benchmark_ai_review_drafts.json` was absent; no
file was renamed or rewritten. If you save a later version under that name,
change only the `--drafts` argument.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$researchPython = Join-Path $env:LOCALAPPDATA 'venvs/research-gap-discovery/Scripts/python.exe'

# Read-only validation. Strict mode stops if any supporting passage fails.
& $researchPython -m research.external_review validate --data-dir data --papers data/benchmark-papers.json --drafts data/Ai_review_drafts.json

# Explicitly quarantine invalid non-objective interpretations, without editing them.
& $researchPython -m research.external_review validate --data-dir data --papers data/benchmark-papers.json --drafts data/Ai_review_drafts.json --quarantine-invalid-claims
& $researchPython -m research.external_review import --data-dir data --papers data/benchmark-papers.json --drafts data/Ai_review_drafts.json --quarantine-invalid-claims
```

The importer checks the complete selected manifest, stable IDs, acquisition
identity and status, actual PDF SHA-256, physical page count, matching extraction,
bounded analysis schema, and every quotation on its stated physical page.
Matching uses the existing whitespace-normalization rule only. It does not
correct spelling, punctuation, quotations, page numbers or interpretation.
Every selectable claim needs at least one located supporting passage.
An invalid objective prevents importing the entire batch, even with quarantine.

Validation is read-only. Import revalidates before one SQLite transaction inserts
immutable `external_review_source` artifacts and an `external_review_import`
snapshot containing the original document and manifest. Failure rolls back the
batch. Repeating an identical import is idempotent. Changed input creates new
source IDs while preserving old sources, drafts and approvals. A new source
opens a fresh review; it never inherits the old source's approval automatically.

The original cross-paper directions and input validation assertions are preserved
as unvalidated input, but are not promoted to findings or synthesis results.
Supplied relevance and publication notes remain external notes, not verified
metadata. The model identity behind the external ChatGPT session is not asserted.

## Current benchmark validation

| Paper | Physical PDF pages | Saved extraction | Candidate questions |
| --- | ---: | --- | ---: |
| Data-driven Investors | 114 | Partial; inspect extraction warnings | 3 |
| Building Trust in AI-Driven Venture Capital Decisions | 53 | Extracted | 3 |
| A fused large language model for predicting startup success | 17 | Extracted | 3 |
| Startup Evaluations with Generative Artificial Intelligence | 43 | Extracted | 3 |

All four imported PDF hashes and page counts match the drafts and database.
Of 63 supporting quotation occurrences, 62 match the extracted page text.
One passage in the fourth paper's **second limitation**, claimed on physical
page 33, fails validation. That entire limitation is quarantined, unchanged,
and cannot be selected or approved. All 12 candidate questions have matching
supporting quotations. No real finding has been approved by this implementation.

The UI exposes excluded originals under **interpretation excluded: quotation
validation failed**. To correct one, inspect the original PDF, explicitly revise
your external JSON with an exact source quotation/page, validate and reimport.
Do not treat the importer as a correction or endorsement service. Existing
source snapshots are retained. A local pre-import SQLite backup and integrity
audit are kept in the ignored `data/benchmark-integration-validation/` directory.

## Launch and review

```powershell
# Rebuild once after pulling this implementation.
npm.cmd --prefix frontend run build

# One process launcher; browser opens on 127.0.0.1:8765.
.\start-dashboard.cmd --workspace benchmark
```

Stop an already-running dashboard with Ctrl+C before switching. The benchmark
source badge explicitly names the four-paper workspace and external drafts.
To return to the preserved technical evaluation:

```powershell
.\start-dashboard.cmd --workspace technical-evaluation
```

Workspace selection happens at startup. Browser requests cannot supply data
paths or change the active workspace; reports and review revisions are restricted
to records in the selected store and benchmark manifest. Older discovery-only
records in `data/discovery.json` are retained but excluded from the named benchmark
workspace. `--data-dir` remains available for existing
custom local workspaces and cannot be combined with `--workspace`.

1. Choose **Start Reviewing Research**, then a paper. Read the external assistance
   notice, publication/review notes, objective and limitations.
2. Choose **Review Questions**. Open the original PDF page, check context and
   attribution, then keep, edit, reject or leave pending. Decisions autosave;
   returning to the browser restores the saved revision.
3. Use **Open detailed workspace** to review/edit findings, limitations and
   evidence, or explicitly merge selected questions. Merging retains original
   claim IDs and requires an explanation; supporting evidence is not silently
   discarded. Wording-overlap hints are suggestions only.
4. Finalize only after selecting one objective and at most three questions,
   approving each selected claim, giving your reviewer name, and confirming
   source identity, evidence/attribution checks and pending literature
   verification. Invalid edited quotations or pages block approval.

The existing `apply_review` validator performs final approval. External drafts
use the common draft/revision history contract (`segment_review_draft` and
`segment_review_history` are historical internal names), but their source is
`external_review_source`; no Gemini or segment checkpoints are fabricated.
Finalized artifacts have status `researcher_reviewed_from_external_draft`, retain
external provenance and originals, and remain separate from automatic `analysis`
artifacts. Saving a draft never makes it a usable approved analysis.

## Synthesis and reports

Return through the **Workspace** breadcrumb, then open **Reports** and select
**Generate Report**, leaving **Include an Excel workbook** checked if wanted.
Open the report in the dashboard, **Export HTML**, or **Download Excel**.
Earlier report snapshots remain unchanged.

Reports can include provisional external drafts with clear pending-review labels
and quarantined-evidence warnings. Only genuinely approved external analyses
enter downstream synthesis. Approved and pending interpretations remain separate.
HTML identifies external ChatGPT assistance, approval state and pending literature
verification. Excel adds external provenance, original draft claims (including
quarantine), review decisions and individual-paper questions.

Offline synthesis groups **exact question wording only**. A one-paper question
does not become a cross-paper opportunity; the opportunities page requires at
least two source papers. Even exact wording shared by two papers requires human
assessment of comparability and meaning. Differently worded related questions
are not automatically equated. No external draft cross-paper direction is
treated as a verified opportunity, and no literature search is performed.

For a terminal-only offline report export, the existing command also supports
the new source pathway:

```powershell
& $researchPython -m research.segment_review --data-dir data prepare --all --excel
```

Use the dashboard for external draft review; the exported external-source report
is a snapshot, not a second interactive reviewer. No live Gemini, metadata or
download command is needed for any of these steps.

## Tests and limits

```powershell
& $researchPython -m unittest discover -s tests -v
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test:browser
```

Automated tests use synthetic PDFs and temporary databases with research network
access blocked. They cover validation, batch rollback/idempotency, provenance,
quarantine, editing, rejection, merging, approval, historical versions, workspace
isolation, synthesis, HTML/Excel and browser draft persistence. Browser tests use
local Chrome; no real findings are approved. Quotation matching cannot establish
correct interpretation, source-publication identity, novelty or independent
benchmark accuracy. These ChatGPT-assisted drafts are not independent human
ground-truth annotations. Bonelli's partial extraction remains a coverage limit.

Validation on November 4, 2026: 293 Python tests and 38 frontend unit tests pass;
TypeScript and the production build pass; all 13 Chrome integration tests pass.
The external-draft browser flow was rerun after the final report-metadata change.
A separate read-only Chrome smoke test opened all four actual benchmark papers,
their guided questions and native PDF viewers, without saving decisions or
approving anything. An offline draft HTML/Excel snapshot is available under
Reports. All original benchmark database rows and 450 protected existing files
were checked unchanged; the import only added new versioned sources and exports.
