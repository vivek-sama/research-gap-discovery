# Repository cleanup report

Branch `cleanup/repository-organization`, from `80e3aa7` (the tip of
`fix/acquisition-tests-synthesis-versioning`). Local commits only; not merged or pushed.

The goal was a repository a new developer can understand, with identical behavior.
"Identical" is defined by `scripts/fingerprint.py`, whose output had to stay
byte-for-byte the same after every commit, and by the test suite.

**Result:** the fingerprint is identical at every commit, and the test IDs and results
are identical to the baseline. The only change to `src/` is the removal of 21 unused
imported names. No module, test or document was deleted, and no source module or test
file was moved.

No performance, accuracy or maintainability measurement was made, and none is claimed.

## Integration compatibility follow-up

The cleanup results below describe the original cleanup tip `75e2150`. A focused
integration follow-up restores loading of historical v5 partial-review snapshots:
their stored diagnostics predate the `validation_rules_version` metadata field.
`research/partial_review.py` compares the historical format only for original v5
records lacking that field. Every other diagnostic, citation, synthesis, provenance
and provisional-status check remains exact; v5.1 records still require their current
diagnostics. Stored records are never changed, and no migration is required.

`tests/test_partial_review_compatibility.py` adds nine regression tests. The historical
loading case fails on the preceding code and passes with the correction; the exact
record from the independent integration audit also loads unchanged. Negative controls
still reject missing or changed substantive diagnostics, incorrect quotations and
relationships, altered provenance, unknown contracts and incomplete v5.1 diagnostics.

Final validation after this correction: **1,123/1,123 Python tests passed**, with zero
failures, errors or skips and no outbound requests. The focused checks passed 94 tests.
Frontend tests passed **46/46**; typecheck and production build exited 0. The original
cleanup fingerprint remains byte-identical (`df314a0128ef13a7aa50efc849803eaddb28eed7e037202988a8da72545e0e02`),
including all 743 data files. A separate before/after manifest also confirms unchanged
file hashes, sizes and modification times, including the original SQLite database.
No model-facing schema, instruction, request body, cache key or authorization
signature changed. The full Python log SHA-256 is
`3d4640bee413c239fc7b29dab128d8b4091d77aa70fef4b99a4c6f8eeb5f2d72`;
the log and regression evidence are retained outside Git.

## Initial problems

- **Documentation described the past.** `docs/` held 33 files, mostly phase-by-phase
  reports. The README was a running history of phases. `docs/architecture.md` predated
  most of the system. No document listed what each module is for.
- **`research/` is a catch-all.** Its 38 files mix the pilot orchestrator, session
  execution, one-time evaluation commands, synthetic demos, recovery tools and shared
  helpers, with nothing marking which is which.
- **Packages import each other in both directions** (listed under deferred work).
- **The same names recur across packages**: `consolidation`, `exploratory`,
  `segment_review`, `span_replay`.
- **Constants are repeated**: the 180,000-byte request limit in five places, `MODEL` in
  three.
- **Tests are flat**: 49 modules and 9 fixture modules in one folder, importing each
  other as fixtures in about fifty places.
- **Developer commands were undocumented**: `PYTHONPATH=src` was mentioned in passing,
  and there was no single place listing test, typecheck and build commands.
- **Unused imports**: 21 names in non-protected source files.

## Changes

| Commit | Change |
|---|---|
| `a9b1d3e` | `scripts/fingerprint.py` (before any cleanup) |
| `a171ada` | 24 phase documents moved to `docs/history/`, unchanged (pure renames) |
| `4ce52bd` | Links updated to the new paths; `docs/history/README.md` index added |
| `e9a9dfa` | 21 unused imported names removed from 11 non-protected modules |
| `91e71bc` | `scripts/test.ps1`, `scripts/check.ps1` |
| `956a2c7` | `tests/README.md` |
| `8f2d7db` | README rewritten; `docs/architecture.md` rewritten; `docs/development.md` and `docs/compatibility.md` added; previous README kept in `docs/history/` |
| this commit | This report |

### Modules reorganized

None. By decision, no source module moved, so there are no old-to-new paths and no
shims. Every candidate for a move is a documented command or is imported by tests, and
each move would have needed a shim file at the old path. The module map in
[architecture](architecture.md#module-map) labels every module instead: active,
historical compatibility, one-time command, demo or tool, with its stage and command.

### Documents moved

From `docs/` to `docs/history/`, content unchanged: `automated-research`,
`benchmark-integration`, `development-plan`, `evaluation-plan`,
`functional-research-execution`, `gemini-flash-lite-test`, `gemini-model-test`,
`independent-pilot-readiness`, `intelligent-research-recovery`,
`milestone-2-paper-processing`, `minimal-research-ui`, `offline-segment-review`,
`offline-span-recovery`, `phase-1-discovery`, `phase-1-evaluation`,
`pipeline-reliability`, `recovered-paper-import`, `rejected-paper-diagnostics`,
`research-intelligence-evaluation`, `research-intelligence`, `synthesis-architecture`,
`synthesis-reliability`, `synthesis-review-recovery`, `synthesis-v3` (all `.md`).

Three of them link to documents that stayed in `docs/`; those links now resolve one
level up, as the history index explains. The files themselves were not edited.

### Unused imports removed

`analysis/consolidation.py`, `analysis/diagnostics.py`, `analysis/review.py`,
`analysis/synthesis.py`, `research/exploratory.py`, `research/fulltext.py`,
`research/incremental.py`, `research/independent_pilot.py`,
`research/recovered_import.py`, `research/segment_review.py`,
`research/span_replay.py`. Each name was checked for use through the importing module
(re-exports, aliases and `mock.patch` targets) in `src`, `tests` and `scripts` before
removal. Protected files, `__init__.py` files and tests were not touched.

### Duplicate code consolidated

None. The only identical function bodies are `local_path` in `processing/readonly.py`
and `processing/records.py`, and `records.py` is protected. No simplification pass was
made: the large functions outside protected files build reports, command-line
interfaces and review records that tests compare as whole values, and splitting them
could not be shown to preserve behavior without new tests.

### Developer experience

- `scripts/test.ps1` runs the suite or named modules with `PYTHONPATH` set.
- `scripts/fingerprint.py` and `scripts/check.ps1` give a mechanical check that a
  change preserved contracts, requests and data.
- The README lists every command, marks the ones that contact a provider, and each
  offline one was run.

### Documentation

- `README.md`: purpose, workflow, layout, setup, commands, current limits.
- `docs/architecture.md`: actual execution flow (statement support runs before the
  novelty challenge), state, model calls and approvals, evidence checks, protected
  boundaries, module map.
- `docs/development.md`: repository contents, setup, configuration (including that
  `.env` is not auto-loaded, the fixed interpreter path in `start-dashboard.cmd`, and
  the repeated constants), tests, fingerprint, adding a component.
- `docs/compatibility.md`: paper-analysis contracts v2–v6, synthesis contracts v1–v5.1,
  verification contracts, caches, revalidation, quarantine, one-time commands, and the
  synthesis request size.
- `tests/README.md`: every test module by category, fixture dependencies, and the
  recommended layout.
- `docs/history/`: past phase documents and the previous README.

## Test results

Command: `python -m unittest discover -s tests -v` with `PYTHONPATH=src`, in the
repository with `data/` present.

| Run | Source state | Tests | Passed | Failed | Errors | Skipped | Exit |
|---|---|---|---|---|---|---|---|
| Baseline | `80e3aa7` | 1,114 | 1,114 | 0 | 0 | 0 | 0 |
| Final | `91e71bc` (no file in `src/`, `tests/*.py`, `scripts/`, `frontend/` or `benchmarks/` changed after it) | 1,114 | 1,114 | 0 | 0 | 0 | 0 |

The five data-dependent tests (`test_synthesis_reliability_audit` tests 12, 13, 15, 16
and `test_synthesis_provenance_regressions` test P) ran and passed in both runs.

**Test-ID mapping.** No test file moved, so the mapping is the identity: every one of
the 1,114 baseline IDs has the same ID afterwards. The ID list and per-test results of the final run were compared with the baseline list and are identical.

Frontend, in `frontend/`: `npm.cmd test` exit 0 (46 tests in 9 files passed);
`npm.cmd run typecheck` exit 0; `npm.cmd run build` exit 0.

## Fingerprint comparison

Baseline taken at `80e3aa7` before the first cleanup commit: 1,019 lines, SHA-256
`df314a0128ef13a7aa50efc849803eaddb28eed7e037202988a8da72545e0e02`.

The script was rerun after each commit and compared byte for byte:

| Commit | Result |
|---|---|
| `a9b1d3e` | identical |
| `a171ada`, `4ce52bd` | identical |
| `e9a9dfa` | identical |
| `91e71bc` | identical |
| `956a2c7` | identical |
| `8f2d7db` | identical |
| final, after the full suite | identical |

It covers 36 version constants, 220 module constants (every instruction and schema),
digests of all version literals and long string literals in `src`, the v5.1 synthesis
request for the frozen pilot (166,866 bytes) with its request, source, cache and
approval-scope keys, one v6 paper-analysis segment request (120,398 bytes) with its
keys, the diagnosis of the Phase 4 quarantined response (8 issues; 3 relationships and
0 opportunities pass), and 743 files under `data/`.

## Data comparison

The `data` section of the fingerprint is a manifest of every file under `data/` (path,
size, SHA-256). All 743 lines are identical between the baseline and the final run, taken after the full suite and every command below. `data/discovery.sqlite3` has SHA-256
`37fe8491d0a55cb66a4c50a4ae863fbddce456f16e5930be7ae6bb13161a61b9` and modification
time `2026-11-08 12:38:41 -0800`, as before.

`git diff --stat 80e3aa7..HEAD` lists nothing under `data/` or `reports/` and no
`.sqlite3`, `.pdf`, `.env`, receipt or key file. No provider request was made, and no
allowance or receipt was created or used.

## Commands run

Windows PowerShell, from the repository root unless noted, with `PYTHONPATH=src`.
Commands that write files wrote to a temporary folder or, where the output path is
fixed, were run in a clean export of the branch so that `data/` and `reports/` were not
touched.

| Command | Exit |
|---|---|
| `py -3.15 -m venv <temporary folder>` | 0 |
| `python -m pip install -r requirements.txt` (run with `--no-index`; already satisfied) | 0 |
| `.\scripts\test.ps1 test_acquisition_timeout` | 0 |
| `python scripts\fingerprint.py` | 0 |
| `.\scripts\check.ps1 <baseline>` | 0 |
| `npm.cmd test` (in `frontend/`) | 0 |
| `npm.cmd run typecheck` (in `frontend/`) | 0 |
| `npm.cmd run build` (in `frontend/`) | 0 |
| `.\start-dashboard.cmd --help` | 0 |
| `python -m research.evidence_demo --output-root <temp>` | 0 |
| `python -m research.evidence_demo --output-root <temp> --integrity` | 0 |
| `python -m research.pilot_cli demo --output-root <temp>` | 0 |
| `python -m research.quality_benchmark` | 0 |
| `python -m research demo` (in a clean export) | 0 |
| `--help` for `research.pilot_cli`, `research.pilot_cli prepare`, `discovery`, `processing`, `research`, `research.end_to_end`, `research.segment_review`, `research.consolidation`, `research.span_replay`, `research.recovered_import`, `research.session_recovery`, `research.external_review`, `analysis.rejected_capture`, `api`, `research.model_test`, `research.flash_lite_test`, `research.synthesis_reliability`, `research.synthesis_v3`, `research.synthesis_v4`, `research.v4_evaluation` | 0 each |
| `python -m unittest discover -s tests -v` | see Test results |

Not run:
- `npm.cmd --prefix frontend ci` (needs the npm registry).
- `.\start-dashboard.cmd` without `--help` (a server that runs until stopped and opens
  the real data directory).
- Every command marked LIVE in the README.
- `npm.cmd run test:browser` (needs Playwright browsers).

## Compatibility limitations

- Documents that linked to the moved files from outside the repository need the
  `docs/history/` path.
- Three history documents contain a relative link that now resolves one level up.
- `scripts/fingerprint.py` lists modules by their import paths at the baseline. A
  module added later must be added to its list, and a new baseline taken.
- Reading the fingerprint's request sections needs the private `data/`; without it
  those sections print `SKIPPED`.

## Deferred work

Nothing here was changed. Each item needs a decision, and several would change a
research contract or a protected file.

### Deletion candidates

| Candidate | Evidence |
|---|---|
| `research/flash_lite_test.py`, `research/model_test.py` | One-time connectivity commands, each documented and with its own test module. `model_test` is imported by `research/exploratory.py` and by test fixtures (`HTTPResponse`). |
| `research/synthesis_reliability.py`, `synthesis_v3.py`, `synthesis_v4.py` | One-attempt commands whose receipts exist, so they refuse to rerun. Their test modules are imported as fixtures by six others. |
| `research/v4_evaluation.py` | No documented command. Imported only by `test_end_to_end`. |
| `research/external_review.py` | No documented command before this cleanup. One test module. |
| `processing/readonly.py:local_path` | Identical to `records.local_path`, which is in a protected file. |
| 13 unused imports in 6 protected files | For example `Path` in `citation_synthesis.py`; five names in `verification/challenge.py` are kept as re-exports. |
| 75 unused imports in 30 test files | Left by decision; some are imported for side effects or as fixtures. |
| `tests/dashboard_browser_server.py` | Used only by `npm run test:browser`. |
| Keyword rules in `discovery/ranking.py` | Needed only by the frozen pilot ID; removing them changes its saved preview. |
| `scratch/` | Untracked and gitignored; not part of the repository. |

### Cross-package imports

- `analysis` and `verification` import `research.contracts` (schema builders):
  `analysis/citation_synthesis.py`, `exploratory.py`, `exploratory_compact.py`,
  `exploratory_crosspaper.py`, `synthesis.py`; `verification/challenge.py`, `engine.py`,
  `scope.py`, `support.py`.
- `verification` imports `research.fulltext` (`identity.py`, `challenge.py`).
- `analysis/recovered.py` imports `research.independent_pilot`, `research.pilot_control`
  and `research.span_replay`.
- `reporting/exploratory.py` imports `research.partial_review` and
  `research.synthesis_recovery`.
- `research` imports `api.service` (`independent_pilot.py`, `pilot_cli.py`,
  `session_execution.py`, `session_recovery.py`).
- `processing/records.py` imports `discovery.models` and `discovery.storage`.

Most of the files involved are protected, where only import-path edits are allowed.
Moving `research/contracts.py` to a neutral package would remove the largest group.

### Functions of 80 lines or more

`reporting/research_report.py:report_document` (176),
`analysis/citation_synthesis.py:from_analyses` (165, protected),
`research/pilot_cli.py:main` (158), `analysis/paper.py:analyze` (138, protected),
`research/__main__.py:main` (137), `analysis/diagnostics.py:diagnose` (134),
`analysis/review.py:prepare_review` (131), `analysis/review.py:apply_review` (130),
`research/exploratory.py:main` (126), `discovery/pipeline.py:discover` (123),
`research/workflow.py:build_run` (117),
`analysis/recovered.py:import_recovered_segment` (115),
`reporting/excel.py:export_workbook` (99), `api/__main__.py:main` (99),
`research/fulltext.py:resolve` (98), `verification/engine.py:verify` (97, protected),
`api/server.py:_route` (96, protected),
`research/session_execution.py:prepare_sources` (92),
`research/fulltext_acquisition.py:acquire` (92),
`analysis/external.py:validate_import` (88),
`reporting/exploratory.py:export_result` (87),
`analysis/recovered.py:import_capture` (87),
`discovery/transport.py:request` (84, protected),
`processing/acquisition.py:download` (81, protected),
`analysis/exploratory_crosspaper.py:diagnose` (80).

### Configuration

- Centralize `MODEL` (`research/pilot_control.py`, `analysis/exploratory.py`; separately
  `research/model_test.py` for the one-time test).
- Centralize the 180,000-byte limit (`research/exploratory.py`,
  `research/independent_pilot.py`, `research/pilot_control.py`,
  `analysis/diagnostics.py`, `analysis/paper.py`). Three of these files are protected.

### Design work

- **Batched synthesis.** The five-paper v5.1 request is 166,866 bytes against the
  180,000-byte limit, about 13 KB of headroom. Twenty to fifty papers cannot be sent in
  one request. This needs a design for batching and for combining batch results, and it
  changes a research contract.
- **Test layout.** Extract the helpers that test modules import from each other into
  fixture modules; the files can then move into the folders listed in
  `tests/README.md`.
- **Module layout.** Group one-time commands and demos under `research/` once the
  deletion candidates are decided, so that shims are not needed.
- Whether the provider accepts `minItems` in the v5.1 schema remains unverified.

## Commits

```
8f2d7db Rewrite the README and architecture guide; add development and compatibility guides
956a2c7 Document the test suite layout and fixture dependencies
91e71bc Add PowerShell wrappers for the test suite and the fingerprint check
e9a9dfa Remove unused imports from eleven non-protected modules
4ce52bd Point links at docs/history and add an index for it
a171ada Move superseded phase documents to docs/history unchanged
a9b1d3e Add an offline behavior-fingerprint script for repository cleanup
(this report is the next commit)
```
