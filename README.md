# Research Gap Discovery

A local Python application that looks for candidate research gaps in a small set of
academic papers and keeps every statement tied to located source text.

It searches academic metadata, acquires and extracts PDFs, analyzes each paper with a
Gemini model, compares papers, and then tries to disprove its own candidate questions.
The researcher approves each provider request individually and reviews every result.
Model output is always provisional: the software checks where a quotation is, which
document it came from and whether stated scope matches; it does not establish that an
interpretation is right or that a question is new.

- [Architecture](docs/architecture.md): the pipeline, where state lives, approvals, and
  a map of every module
- [Development](docs/development.md): setup, tests, the behavior fingerprint, adding a
  component
- [Caches, quarantine and compatibility](docs/compatibility.md): contract versions and
  what each is still used for
- [Tests](tests/README.md)

Reference guides: [pilot commands](docs/independent-pilot-backend.md),
[dashboard](docs/research-dashboard.md), [synthesis checks](docs/citation-reliability.md),
[paper-analysis validation](docs/paper-analysis-validation.md),
[source spans](docs/source-span-evidence.md),
[saved-draft workflow](docs/end-to-end-research.md),
[project requirements](docs/project-requirements.md). Past phase reports are in
[docs/history](docs/history/README.md).

## Research workflow

```
topic -> queries -> discovery -> relevance* -> selection (you) -> PDF acquisition
      -> extraction -> paper analysis -> cross-paper synthesis
      -> statement support* -> novelty challenge* -> report -> dashboard
```

`*` optional evidence stages, enabled per pilot.

1. **Discovery** finds papers in OpenAlex and Semantic Scholar. No PDFs are downloaded.
2. **Relevance** (optional) asks a model whether each paper fits the topic. You select
   the papers either way.
3. **Acquisition and extraction** store each PDF by content hash and extract text page
   by page. A PDF counts as the named publication only after an identity check or your
   confirmation of that exact file.
4. **Paper analysis** extracts objectives, findings, limitations and gaps. Every
   quotation must be found on its physical page.
5. **Synthesis** proposes cross-paper relationships and candidate questions that cite
   those source claims. A response that fails validation is quarantined, not reported.
6. **Statement support** (optional) checks each generated statement against its cited
   quotations.
7. **Novelty challenge** (optional) searches for studies that already answer a
   question. The strongest outcome is "potentially underexplored within the searched
   literature", never "novel".
8. **Reports** (HTML, Excel, JSON) and the **dashboard** show saved results. Saved
   verification is re-checked against the current sources each time it is shown.

Each provider request needs an approval bound to its exact inputs and an existing
allowance, is recorded before it is sent, and is never retried automatically.
Researcher approval of a result is a separate, recorded decision that no stage makes.

## What is where

| Path | Contents |
|---|---|
| `src/` | Application code: `discovery`, `processing`, `extraction`, `analysis`, `verification`, `research`, `reporting`, `api` |
| `frontend/` | React dashboard |
| `tests/`, `benchmarks/` | Offline tests and synthetic fixtures |
| `scripts/` | Test wrapper and behavior fingerprint |
| `docs/` | Documentation; `docs/history/` for past phases |
| `data/` | Private research data (database, PDFs, approvals, ledgers, receipts). Not in Git |
| `reports/` | Generated reports. Not in Git |

## Setup (Windows, PowerShell)

Requires CPython 3.15 and, for the dashboard, Node.js.

```powershell
py -3.15 -m venv "$env:LOCALAPPDATA\venvs\research-gap-discovery"
& "$env:LOCALAPPDATA\venvs\research-gap-discovery\Scripts\python.exe" -m pip install -r requirements.txt
npm.cmd --prefix frontend ci          # needs the npm registry
```

With the environment activated, or with `python` replaced by the full path above:

```powershell
$env:PYTHONPATH = "src"
```

Credentials go in environment variables listed in `.env.example`. `.env` is not loaded
automatically. See [development](docs/development.md#configuration).

## Commands

All commands below run offline unless marked **LIVE**. They were run on Windows
PowerShell; exit codes are recorded in the
[cleanup report](docs/repository-cleanup-report.md#commands-run).

### Tests and checks

```powershell
.\scripts\test.ps1                              # Python suite, about 20 minutes
.\scripts\test.ps1 test_acquisition_timeout     # one module
python -m unittest discover -s tests            # the same suite, directly
python scripts\fingerprint.py                   # behavior fingerprint (offline, read-only)
.\scripts\check.ps1 <baseline-file>             # compare the fingerprint with a saved baseline
```

From `frontend/`:

```powershell
npm.cmd test
npm.cmd run typecheck
npm.cmd run build
```

### Dashboard

```powershell
.\start-dashboard.cmd                # opens http://127.0.0.1:<port>; runs until Ctrl+C
.\start-dashboard.cmd --help
```

The dashboard reads saved data and makes no provider request unless started with
`--enable-authorized-research` and given a recorded approval. It needs a built frontend
(`npm.cmd run build`). `start-dashboard.cmd` uses the virtual environment path shown
under Setup; set `RESEARCH_PYTHON` to use another interpreter.

### Synthetic demonstrations

These use invented papers and scripted provider replies. Nothing they produce is a
research finding.

```powershell
python -m research.evidence_demo --output-root $env:TEMP\rgd-evidence-demo
python -m research.evidence_demo --output-root $env:TEMP\rgd-evidence-demo --integrity
python -m research.pilot_cli demo --output-root $env:TEMP\rgd-pilot-demo
python -m research.quality_benchmark
python -m research demo              # writes data\synthetic-demo and reports\research-intelligence-demo
```

### Research pilot

The pilot is the main workflow. Preparation, previews, selection, extraction and
reports are offline; each stage that contacts a provider is **LIVE** and needs
`--approval` and `--ledger` files that you create and review yourself.

```powershell
python -m research.pilot_cli --help
python -m research.pilot_cli prepare --help
```

Stage commands: `prepare`, `queries` (**LIVE**), `discover` (**LIVE**),
`assess-relevance` (**LIVE**), `candidates`, `select`, `permit-pdf`, `acquire`
(**LIVE**: downloads PDFs), `import-pdf`, `confirm-pdf`, `extract`, `analyze`
(**LIVE**), `synthesize` (**LIVE**), `check-statements` (**LIVE**), `plan-challenges`
(**LIVE**), `search-challenges` (**LIVE**), `assess-challenges` (**LIVE**),
`acquire-challenge-fulltext` (**LIVE**), `record-reading`, `preview`, `status`,
`report`, `advance`. See [pilot commands](docs/independent-pilot-backend.md).

### Other commands

Each prints its options with `--help`.

| Command | Purpose | Network |
|---|---|---|
| `python -m discovery` | Metadata discovery | **LIVE** with `--approve-live-calls` |
| `python -m processing` | Acquire, import, extract or analyze one paper | `acquire` and `analyze` are **LIVE** |
| `python -m research` | Older single-command workflow: `run`, `demo`, `report`, `review`, `backup` | `run` is **LIVE** with `--approve-live` |
| `python -m research.end_to_end` | Report from saved benchmark drafts | offline |
| `python -m research.segment_review` | Offline review of saved paper segments | offline |
| `python -m research.consolidation` | Consolidation diagnosis | `resume-once` is **LIVE** |
| `python -m research.span_replay` | Replay a rejected v6 response under a recovery policy | offline |
| `python -m research.recovered_import` | Import an audited replay | offline |
| `python -m research.session_recovery` | Correct a quarantined session response | offline |
| `python -m research.external_review` | Validate or import external drafts | offline |
| `python -m analysis.rejected_capture` | Locate or clean private rejected-response captures | offline |
| `python -m api` | Dashboard server (what `start-dashboard.cmd` runs) | offline |

One-time commands that have already run and refuse to run again
(`research.model_test`, `research.flash_lite_test`, `research.synthesis_reliability`,
`research.synthesis_v3`, `research.synthesis_v4`, `research.v4_evaluation`) are listed
in [compatibility](docs/compatibility.md#one-time-commands).

## Current limits

- A synthesis request must fit in 180,000 bytes. The five-paper pilot's request is
  166,866 bytes. Larger paper sets need batched synthesis, which is not implemented.
- Whether the provider accepts the `minItems` schema constraint added in synthesis v5.1
  is unverified until the next authorized request.
- Scope checks rely on what the model declares about a study. They do not detect a
  dimension the model leaves out.
- Benchmarks use scripted replies and do not measure model accuracy.
