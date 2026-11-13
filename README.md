# Research Gap Discovery Pipeline

## Open the research assistant

Run **`.\start-dashboard.cmd`** to open the minimalist local workspace. The
four-paper benchmark is now the default. Choose **AI in Venture Capital** in
the sidebar to inspect the three actual corrected, provisional research questions,
or enter a request and click **Start Research** to check compatible saved results.
Sessions, specifications and notes persist in local SQLite. New requests now
prepare a source-checked synthesis preview and enforce a separately recorded
budget plus explicit authorization. Ordinary startup remains offline; no live
allowance was created. See [functional research execution](docs/history/functional-research-execution.md)
for the saved-paper workflow, offline demonstration and future pilot requirements.
See the [minimal research UI guide](docs/history/minimal-research-ui.md) for setup,
question details, evidence, exports and advanced tools.

New and explicitly edited research requests use [V5 citation checks](docs/citation-reliability.md)
for declared paper boundaries and source-role consistency. Passing portions of a
failed V5 response can be retained as a separate, unreviewed partial artifact.
Historical V4 results and the corrected Test 1 stay unchanged. The
[independent-paper pilot assessment](docs/history/independent-pilot-readiness.md) identifies
remaining access, integration and authorization requirements; no new live run is authorized.

The [full-text recovery and linked revisions guide](docs/history/intelligent-research-recovery.md)
documents bounded multi-source acquisition, offline restart inspection and reuse
of unchanged paper analyses in explicitly reviewed research updates.

The [individual-paper validation repair](docs/paper-analysis-validation.md) adds
content-free field diagnostics and the separately versioned `individual-paper-v5`
contract with 400-character / 50-word quotations and unchanged source checks.
It supports a separately approved single-paper analysis stage. Select it explicitly;
historical
requests, caches and spent allowances remain unchanged. No live test is authorized.

[Opt-in rejected-response diagnostics](docs/history/rejected-paper-diagnostics.md) can
preserve exact failed paper-response bytes in bounded, user-private LocalAppData
storage outside OneDrive. Capture is disabled by default and requires the explicit
per-execution `--capture-rejected-response` flag; it never authorizes a live call.

[Page-local source-span evidence](docs/source-span-evidence.md) adds the opt-in
`individual-paper-v6` contract: Gemini selects supplied passage IDs and Python
retrieves exact quotations and physical pages. Source authenticity and substantive
researcher review remain separate. Historical contracts and allowances are preserved;
the documented preview and regression tests are offline.

[Offline literal-prefix recovery](docs/history/offline-span-recovery.md) can revalidate a
preserved v6 response under a separate, explicit policy. It produces an untrusted
review preview and audit trail without changing v6 behavior, creating a trusted
analysis, consuming an allowance or making a provider request.

[Audited recovered-paper import](docs/history/recovered-paper-import.md) connects an
explicitly authorized reconstruction to existing provisional analysis and review
storage. Perazzo's technical import is complete; academic approval remains pending.
The guide explains access, provenance, review concerns and remaining-paper readiness.

The [independent-pilot backend](docs/independent-pilot-backend.md) now connects
discovery, explicit paper selection, permitted PDF processing, new bounded paper
analyses, V5 synthesis and consolidated reports. With `PYTHONPATH=src`, use
`python -m research.pilot_cli prepare --topic "..." --query "..."`, then `advance`
to continue through explicit review/authorization gates. `python -m research.pilot_cli
demo` runs an isolated synthetic offline demonstration. No live allowances are created.

## Recover the saved V4 research draft offline

The V4 request completed but failed citation validation. Both allowances are now
spent: the original **18/18** and separate evaluation **1/1**. The
[offline recovery guide](docs/history/synthesis-review-recovery.md) explains how to inspect
the immutable quarantine, propose auditable corrections, and open or regenerate
a separate provisional consolidated HTML/Excel/JSON report. Corrections retain
their own identity and never become a successful original Gemini response.
Researcher acceptance, academic approval and independent literature verification
remain pending. No further provider calls are authorized.

## Complete the benchmark research workflow

The [end-to-end guide](docs/end-to-end-research.md) audits the existing engine and
connects source-validated external drafts and saved V4 results to literature
verification, four separate scores, and one consolidated HTML/Excel/JSON report.
From the repository root with `PYTHONPATH=src`, run
`python -m research.end_to_end report` for an honest working snapshot, or
`python -m research.end_to_end demo` for a clearly labeled offline integration
demonstration using real source records and simulated synthesis/searches.
Both commands make zero live research API calls and create new report directories.

The original request ledger remains exhausted at **18/18**. The separate V4
evaluation under `data/v4-evaluation-1/` is also spent at **1/1**: its generated
response failed academic citation validation and was retained in quarantine.
The recovery guide above documents its separately corrected draft. The earlier
offline demonstration remains simulated and does not claim independent literature
verification.

**Status:** Discovery, individual-paper analysis, cross-paper synthesis, bounded counterevidence verification, separate research-opportunity scoring, human review, and local HTML/Excel exports are implemented. Real research accuracy still requires the original benchmark papers and independent human annotations.

## Start the local research dashboard

The React dashboard reads the saved research records and saves reviews directly
to the existing local database. Ordinary review work requires no JSON files or
terminal commands. No external research API requests are made by the dashboard.

One-time frontend setup from the repository root (Node.js 24 tested):

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```

Then launch with one command:

```powershell
.\start-dashboard.cmd
```

Your browser opens **http://127.0.0.1:8765**. The launcher uses the existing
virtual environment at `%LOCALAPPDATA%\venvs\research-gap-discovery`, outside
OneDrive. It defaults to the four-paper benchmark and the simple research
assistant. **Settings → Advanced research tools** opens the existing guided and
detailed reviewer workflows. **Finalize Research Review** remains a separate,
explicit approval action; ordinary session saving never approves findings.

The [dashboard guide](docs/research-dashboard.md) covers setup, review, evidence,
reports and troubleshooting. For frontend development, use the same launcher
with `--dev`; it manages both the API and Vite so you start only one command.

The four original benchmark papers and **external ChatGPT-assisted drafts** have
the default workspace; `--workspace benchmark` remains an explicit option.
External drafts remain provisional until explicit researcher approval; they are
never labeled completed Gemini analyses. The [benchmark integration guide](docs/history/benchmark-integration.md)
documents offline import, quotation quarantine, review and HTML/Excel exports.
Use `--workspace technical-evaluation` to return to the preserved technical dataset.

An [exploratory cross-paper stage](docs/history/automated-research.md) can compare the four
source-validated external drafts without individual-paper approval. The first
authorized v1 request returned HTTP 200 but failed local validation; its receipt
is spent and preserved. The [synthesis reliability guide](docs/history/synthesis-reliability.md)
describes improved sanitized diagnostics and the compact v2 request. Check it
offline with `python -m research.synthesis_reliability preflight --env-file .env
--confirm-free-tier-and-billing-disabled`. Preflight cannot make a live request.
The researcher subsequently ran v2: Gemini returned complete, schema-valid JSON
but its claim/evidence associations failed validation. The [v3 citation guide](docs/history/synthesis-v3.md)
describes the new claim-only response contract: Python attaches the original
verified evidence deterministically. Check it without network access with
`python -m research.synthesis_v3 preflight --env-file .env
--confirm-free-tier-and-billing-disabled`. V3 supports a separately authorized
one-shot request and offline JSON/HTML/Excel report regeneration. No real v3
request was made during that implementation milestone. The researcher subsequently
ran v3: generation completed, but its per-paper assessment cited another paper.
The [architecture fix](docs/history/synthesis-architecture.md) introduces v4: Python copies
the original source-paper analyses, while Gemini is reserved for cross-paper
inference. Failed academic validation can now retain a private quarantined draft
for offline inspection. Check v4 with `python -m research.synthesis_v4 preflight
--env-file .env --confirm-free-tier-and-billing-disabled`. The ledger is **18/18,
exhausted**; preflight is read-only and live execution remains blocked.

**Reports → Open report** now opens a research-focused viewer inside the
dashboard. Earlier snapshots are grouped under **Earlier versions**; **Export
HTML** downloads a self-contained, printable report for sharing. Source hashes,
model details and processing diagnostics remain available in a collapsed
**Technical Appendix**.

A Python research tool supporting an academic paper on **artificial intelligence in venture capital investment decision-making**. The goal is to discover relevant literature, read available full-text papers, identify unanswered questions, check whether other studies have addressed those questions, and produce an evidence-backed report of promising research gaps.

## Initial research scope

- **Topic:** AI in venture capital, including startup evaluation, startup outcome prediction, investor behavior, information asymmetry, and investment decision-making.
- **Publication years:** 2020 onward.
- **Literature:** Peer review is **not** required; SSRN working papers and preprints are eligible.
- **Test set:** Four previously reviewed papers, plus an independent search from the topic alone.
- **Pilot size:** 4–5 papers; then expand to approximately 20–50 if reliability and access permit.
- **Primary output:** One consolidated HTML report of approximately five well-supported research opportunities, with an optional single-workbook Excel export.
- **Budget:** Prefer free services; paid API usage must be opt-in and capped at **$10 total**.
- **First demonstration target:** November 16, 2026.

## Planned process

1. Generate search queries from a broad research topic; permit optional user keywords.
2. Discover academic papers through OpenAlex / Semantic Scholar metadata, prioritizing SSRN-related research and other suitable sources.
3. Follow relevant citations and references for one bounded discovery round; deduplicate and filter results.
4. Retrieve accessible full texts, or accept manual PDF uploads for inaccessible papers. Mark abstract-only coverage explicitly.
5. Extract each paper's research objective, main findings, significant limitations, unanswered questions, and supporting passages/page references.
6. Compare papers to propose both author-stated and AI-inferred candidate gaps.
7. Search again for evidence that each leading gap was addressed, partially addressed, or remains uncertain.
8. Rank academic importance, strength of evidence, apparent novelty, and feasibility **separately**.
9. Generate an HTML report and optional Excel export for human review and final approval.

**Research integrity:** The system will never treat absence of results as proof that a topic has never been researched. Every reported gap needs traceable evidence, publication context, and a verification status.

## Repository organization

- **docs/** — requirements, architecture, development milestones, evaluation plan.
- **src/discovery/** — academic search, direction classification and citation discovery.
- **src/processing/** — PDF acquisition, manual import, local artifacts and processing commands.
- **src/extraction/** — page-preserving PDF/text extraction.
- **src/analysis/** — individual-paper analysis, quote validation and cross-paper synthesis.
- **src/verification/** — counterevidence searches, answering-study assessment and coverage-qualified classification.
- **src/reporting/** — one consolidated local HTML report and optional single Excel workbook.
- **src/research/** — orchestration, four separate scores, human review and reproducible run commands.
- **frontend/** — React + Vite + TypeScript dashboard; all frontend code stays here.
- **src/api/** — loopback-only Python API adapting the existing research engine.
- **tests/** — offline automated tests and synthetic PDF fixtures.
- **data/** — local-only PDFs, caches, and database files (ignored by Git).
- **reports/** — local generated HTML and Excel outputs (ignored by Git).

## Development approach

Build locally on Windows with Python and VS Code. Implement and test one component at a time using feature branches; keep **main** stable. Live analysis requires explicit approval, provider-sharing authorization, and confirmation of provider-side free-tier settings.

The repository is currently **private**. Do not commit API keys, full-text PDFs, unpublished material, private notes, or generated datasets. Share public-facing results only after an explicit review of source rights and sensitive information.

See [project requirements](docs/project-requirements.md), [architecture](docs/architecture.md), [evaluation plan](docs/history/evaluation-plan.md), and [development plan](docs/history/development-plan.md).

For commands and installation, see [Phase 1 discovery](docs/history/phase-1-discovery.md) and
[Milestone 2 paper processing](docs/history/milestone-2-paper-processing.md). The
[complete research workflow](docs/history/research-intelligence.md) explains synthesis,
counterevidence, scoring, review and exports. Matching a quote to a page does not
verify its interpretation. Literature searches are bounded and never establish
global novelty. No OCR or hosted dashboard is required.

An entirely offline, clearly labeled synthetic demonstration:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m research demo --excel
```

Open `reports/research-intelligence-demo/research-report.html` locally. The optional
workbook is in the same folder; generated outputs and source PDFs stay ignored.

Saved paper segments can also be reviewed without a successful Gemini
consolidation request. The [offline researcher review guide](docs/history/offline-segment-review.md)
explains the local browser interface, evidence checks, explicit approval and
separate `researcher_reviewed_from_segment_results` status:

```powershell
python -m research.segment_review --data-dir data/technical-evaluation prepare --all --excel
```

Consolidation can be checked without credentials, network access or database writes:

```powershell
python -m research.consolidation diagnose --data-dir data/technical-evaluation --paper-id paper-1ca07cb506037b0818d0a270c5e80865
```

The [pipeline reliability guide](docs/history/pipeline-reliability.md) explains checkpoint
and cache recovery, current real-data status, the existing request ledger, and a
separately authorized one-attempt continuation. That live continuation has **not**
been executed. Diagnostic readiness does not mean completed research analysis.

The command prints the local review index path. Original segment interpretations
remain provisional until the researcher approves them; no API calls are made.
