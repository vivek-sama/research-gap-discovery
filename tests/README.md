# Tests

1,114 offline tests in 49 modules, run with the standard library `unittest`. No test
makes a live API call: providers are scripted, and sockets are blocked or limited to
loopback. Tests build synthetic PDFs and stores in temporary directories.

```powershell
.\scripts\test.ps1                           # whole suite, about 20 minutes
.\scripts\test.ps1 test_acquisition_timeout  # one module
python tests\run_full_suite.py --log ..\full-suite.log   # whole suite with a checksummed log, outbound network blocked
```

The underlying command is `python -m unittest discover -s tests` with `PYTHONPATH=src`.
Discovery puts `tests/` on the import path, which the modules rely on (see below).

Five tests use the researcher's private pilot data and skip when `data/` is absent:
`test_synthesis_reliability_audit` tests 12, 13, 15, 16 and
`test_synthesis_provenance_regressions.test_p_original_quarantined_synthesis_remains_rejected`.
They copy what they need to a temporary directory and never open the original database.

## The files are flat on purpose

Test modules import each other as fixtures in about fifty places. For example,
`test_processing`, `test_analysis_validation`, `test_exploratory` and `test_model_test`
are each imported by several other test modules, and `execution_fixtures` imports four
test modules. All of these imports use top-level names (`from test_processing import
gemini`). Moving files into packages would load some modules under two names, which
changes test IDs or runs tests twice. So the files have not been moved. The categories
below are the recommended layout if the shared helpers are first extracted into fixture
modules.

## Modules by category

Counts are tests per module.

### Unit tests: one component, no pipeline

| Module | Tests | Covers |
|---|---|---|
| `test_acquisition_timeout` | 4 | Failure record when every download attempt fails |
| `test_discovery` | 41 | Clients, queries, ranking, pipeline, transport |
| `test_processing` | 62 | PDF download safety, extraction, paper analysis |
| `test_relevance` | 31 | Relevance checks around a mocked judgment |
| `test_challenge_verification` | 60 | Challenge queries, evidence tiers, statuses |
| `test_statement_support` | 41 | Statement-to-evidence checks |
| `test_report_presentation` | 10 | Report document projection |
| `test_model_test` | 12 | One-shot connectivity command (mocked HTTP) |
| `test_flash_lite_test` | 9 | Flash-Lite connectivity command (mocked HTTP) |

### Integration tests: several stages through real orchestration

| Module | Tests | Covers |
|---|---|---|
| `test_independent_pilot` | 33 | Pilot workflow, approvals, restart |
| `test_relevance_stage` | 14 | Relevance stage inside the pilot |
| `test_challenge_stage` | 23 | Challenge stage inside the pilot |
| `test_support_stage` | 23 | Statement-support stage inside the pilot |
| `test_intelligent_recovery` | 27 | Full-text recovery and linked revisions |
| `test_acquisition_fallback` | 8 | Multi-source PDF acquisition |
| `test_pipeline_reliability` | 25 | Checkpoints and fail-closed continuation |
| `test_consolidation` | 14 | Checkpoint resumption, approved-call accounting |
| `test_segment_review` | 33 | Offline researcher review |
| `test_external_review` | 18 | External draft import and review |
| `test_session_execution` | 19 | Session synthesis execution |
| `test_session_recovery` | 8 | Session quarantine correction |
| `test_research_sessions` | 11 | Sessions API |
| `test_dashboard_api` | 36 | Local HTTP API |
| `test_research` | 54 | `python -m research` workflow, ranking, export |

### Evidence-integrity regressions: rules that must not weaken

| Module | Tests | Covers |
|---|---|---|
| `test_analysis_validation` | 28 | Paper-analysis validation (v3) |
| `test_quotation_contract` | 15 | 400-character quotation contract (v5) |
| `test_quote_recovery` | 21 | Quotation recovery (v4) |
| `test_source_spans` | 27 | Source-span selection (v6) |
| `test_span_resolution` | 21 | Offline span replay policies |
| `test_recovered_import` | 11 | Audited recovery import |
| `test_rejected_capture` | 31 | Private capture of rejected responses |
| `test_citation_forensics` | 11 | Citation diagnostics |
| `test_citation_reliability` | 23 | Synthesis v5.1 checks and partial review |
| `test_synthesis_reliability_audit` | 16 | Synthesis audit, including the frozen pilot |
| `test_synthesis_provenance_regressions` | 18 | Checkpoint binding, provenance, Phase 4 response |
| `test_unrelated_synthesis_generality` | 7 | Synthesis rules on an unrelated topic |
| `test_release_blockers` | 67 | Identity, relevance freshness, legacy routing, scope |
| `test_verification_boundaries` | 34 | Saved verification re-checked; legacy scope |
| `test_dashboard_report_history` | 13 | Historical reports not shown as current |
| `test_session_source_freshness` | 9 | Session exports re-checked per source |

### Historical compatibility: older contracts and one-time commands

| Module | Tests | Covers |
|---|---|---|
| `test_exploratory` | 20 | Synthesis v1 |
| `test_synthesis_reliability` | 16 | Synthesis v2 diagnostics |
| `test_synthesis_v2_execution` | 20 | Synthesis v2 commands |
| `test_synthesis_v3` | 20 | Synthesis v3 |
| `test_synthesis_v4` | 17 | Synthesis v4 and its quarantine |
| `test_synthesis_recovery` | 10 | v4 correction replay |
| `test_synthesis_versioning` | 9 | v5 records readable under v5.1 |

### Synthetic end-to-end

| Module | Tests | Covers |
|---|---|---|
| `test_end_to_end` | 11 | Benchmark drafts through verification, ranking and reports |

Several integration modules above also run a full synthetic workflow
(`test_independent_pilot`, `test_research`).

### Offline research-quality benchmarks

| Module | Tests | Covers |
|---|---|---|
| `test_quality_benchmarks` | 23 | Integrity and reproducibility of the fixtures in `benchmarks/` |

Benchmark results measure the software against scripted replies. They are not
measurements of model accuracy.

## Fixture modules

| Module | Provides | Imports |
|---|---|---|
| `pdf_fixtures` | Synthetic PDFs built in memory | — |
| `dashboard_fixtures` | Two synthetic papers with saved formulations | `pdf_fixtures` |
| `external_fixtures` | Synthetic external analysis documents | `pdf_fixtures` |
| `minimal_fixtures` | Four papers and corrected V4 data for API tests | `external_fixtures`, `test_synthesis_reliability`, `test_synthesis_v3` |
| `citation_fixtures` | Synthetic v5 synthesis response | — |
| `execution_fixtures` | Synthetic approval and provider for session execution | `test_exploratory`, `test_model_test`, `test_synthesis_reliability`, `test_synthesis_v3` |
| `session_recovery_fixtures` | Failed session with corrections | `execution_fixtures` |
| `session_source_fixtures` | Session answered by two verified sources | `external_fixtures`, `minimal_fixtures` |
| `dashboard_browser_server` | Synthetic backend for Playwright (`npm run test:browser`) | fixture modules above |
| `run_full_suite` | Full-suite runner with a checksummed log | — |

Test modules used as fixtures by other test modules: `test_model_test` (9 importers), `test_processing` (8), `test_exploratory` (7),
`test_analysis_validation` (6),
`test_consolidation` (4), `test_synthesis_reliability`, `test_synthesis_v3`,
`test_synthesis_v4`, `test_synthesis_v2_execution`, `test_independent_pilot`,
`test_source_spans`, `test_span_resolution`, `test_citation_reliability`,
`test_dashboard_api`, `test_verification_boundaries`.

## Writing a test

- Use a `tempfile.TemporaryDirectory()` store; never point a test at `data/`.
- Script the provider; assert that an unexpected model or network call fails the test.
- Label every fixture paper and reply `SYNTHETIC`.
- If a test needs the private data, resolve it from the repository root, copy it to a
  temporary directory, and use `unittest.skipUnless` with a reason.
