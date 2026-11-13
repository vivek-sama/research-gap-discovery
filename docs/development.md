# Development

Windows, PowerShell, CPython 3.15. Commands run from the repository root unless stated.
For what the code does, see [architecture](architecture.md).

## What is in the repository

| Path | What it is | In Git |
|---|---|---|
| `src/` | Application code (eight packages; see the module map in [architecture](architecture.md)) | yes |
| `frontend/` | React dashboard (Vite, TypeScript) | yes, except `node_modules/` and `dist/` |
| `tests/` | Offline Python tests and their synthetic fixtures | yes |
| `benchmarks/` | Synthetic benchmark fixtures for `research.quality_benchmark` | yes |
| `scripts/` | Developer scripts: test wrapper, behavior fingerprint | yes |
| `docs/` | Current documentation; `docs/history/` holds past phase reports | yes |
| `data/` | **Private research data**: database, PDFs, approvals, ledgers, receipts, quarantine | no (only `.gitkeep`) |
| `reports/` | **Generated outputs**: exported HTML, Excel and JSON | no (only `.gitkeep`) |
| `scratch/` | Personal scratch files | no |
| `.env` | Local credentials | no (`.env.example` is the template) |

Synthetic fixtures are always labelled `SYNTHETIC` and never touch `data/`. Never
commit anything from `data/` or `reports/`, a database, a PDF, a receipt or a key.

## Setup

```powershell
py -3.15 -m venv "$env:LOCALAPPDATA\venvs\research-gap-discovery"
& "$env:LOCALAPPDATA\venvs\research-gap-discovery\Scripts\python.exe" -m pip install -r requirements.txt
```

`requirements.txt` has one dependency, `pypdf`. `requirements-pymupdf.txt` adds the
optional PyMuPDF reader. The virtual environment lives outside the repository because
the repository is under OneDrive.

Frontend dependencies (needs the npm registry):

```powershell
npm.cmd --prefix frontend ci
```

### Configuration

- **`.env` is not loaded automatically.** Set variables in your shell, or pass
  `--env-file <path>` to the commands that accept it (`research/config.py` reads only
  known names). VS Code loads `.env` into its terminals because
  `.vscode/settings.json` sets `python.terminal.useEnvFile`.
- Variables are listed in `.env.example`: `GEMINI_API_KEY`, `GEMINI_MODEL`,
  `GEMINI_ANALYSIS_MODEL`, `OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`,
  `FREE_TIER_CONFIRMED`, `ENABLE_PAID_API`, `MAX_TOTAL_API_SPEND_USD`,
  `RESEARCH_DATA_DIR`.
- **`PYTHONPATH` must include `src`.** There is no installed package.
  `$env:PYTHONPATH = "src"` for commands; the test wrapper sets it.
- **`start-dashboard.cmd` uses a fixed interpreter path**,
  `%LOCALAPPDATA%\venvs\research-gap-discovery\Scripts\python.exe`. Set
  `RESEARCH_PYTHON` to the full path of another `python.exe` to override it. The scripts
  in `scripts/` follow the same rule and fall back to `python` on `PATH`.

### Constants defined in more than one place

These are documented, not centralized; changing them is deferred work because they feed
request construction.

- **The 180,000-byte request limit** appears five times:
  `research/exploratory.py` (`MAX_REQUEST_BYTES = 180_000`),
  `research/independent_pilot.py` (analysis plan),
  `research/pilot_control.py` (`BoundedTransport`),
  `analysis/diagnostics.py` and `analysis/paper.py` (literal `180000`).
- **`MODEL`** is defined in `research/pilot_control.py` and `analysis/exploratory.py`
  (both `gemini-3.5-flash-lite`), and separately in `research/model_test.py`
  (`gemini-2.5-flash`, the one-time connectivity test).

## Tests

No test makes a live API call; tests block or mock the network.

```powershell
.\scripts\test.ps1                           # whole suite, about 20 minutes
.\scripts\test.ps1 test_acquisition_timeout  # one module
```

The wrapper runs the underlying command, which you can also run directly:

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

Five tests use the private pilot data in `data/` (`test_synthesis_reliability_audit`
tests 12, 13, 15, 16 and `test_synthesis_provenance_regressions` test P). They work on a
temporary copy and are skipped when `data/` is absent. The layout of the test suite is
described in [tests/README.md](../tests/README.md).

Frontend, from `frontend/`:

```powershell
npm.cmd test            # vitest
npm.cmd run typecheck   # tsc --noEmit
npm.cmd run build       # typecheck, then vite build into frontend/dist
```

`npm.cmd run test:browser` runs Playwright against `tests/dashboard_browser_server.py`
and needs installed browsers.

## Behavior fingerprint

`scripts/fingerprint.py` prints one hashed line for every version constant, every
model-facing instruction and schema, the exact request bodies and approval scopes for
the frozen five-paper pilot, the diagnosis of the quarantined Phase 4 response, and
every file under `data/`. It is offline and read-only.

Use it for any change that is meant to preserve behavior:

```powershell
python scripts\fingerprint.py > ..\fingerprint-baseline.txt   # before
.\scripts\check.ps1 ..\fingerprint-baseline.txt               # after each change
```

`check.ps1` exits 0 when the output is identical. If a line changes, the change altered
a contract, a request or the data. Keep baselines outside the repository; never update
a baseline to make a check pass.

## Adding a research component

A component here means a new stage or check that may call a model, such as the
relevance, challenge and statement-support stages.

1. **Put the logic in a package by subject**: `discovery/`, `analysis/` or
   `verification/`. Orchestration goes in `research/`.
2. **Define the contract as module constants**: a `VERSION`, a `PROMPT_VERSION` if the
   prompt can change separately, an `INSTRUCTION` string and a response `SCHEMA` built
   with `research/contracts.py`. Changing either the instruction or the schema later
   requires a new version; stored records keep the version they were made under.
3. **Validate the response in Python.** The schema sent to the provider is a hint;
   every rule must also be checked locally, and a failing response must not be cached
   or reported as research.
4. **Call the model only through `research/model.py`.** For a pilot stage, add an
   offline preview that returns the exact request inputs, and run it through
   `Pilot._run_model_stage` so it needs a scope-bound approval and an existing ledger
   (`research/evidence_stages.py` shows the pattern).
5. **Bind stored results to their inputs.** Record what each result was judged against
   (see `engine.source_binding`) and re-check it when the result is used
   (`verification/reuse.py`), so a changed source cannot keep an old conclusion.
6. **Keep model output provisional.** Never set researcher approval in code.
7. **Test offline.** Use scripted providers and temporary stores; cover the negative
   cases (malformed reply, wrong source, changed input, missing approval).
8. **Add it to the documentation**: the stage table and module map in
   [architecture](architecture.md), and the version table in
   [compatibility](compatibility.md). Add the module to `BASELINE_MODULES` in
   `scripts/fingerprint.py` and take a new fingerprint baseline, since a new component
   legitimately adds lines.

## Conventions

- Much of the code uses dense one-line statements. Protected modules (the integrity
  boundaries listed in the [cleanup report](repository-cleanup-report.md)) are not
  reformatted.
- Working-tree files use CRLF line endings; Git normalizes them (`core.autocrlf`).
- Do not delete or rewrite records under `data/`; history is append-only.
