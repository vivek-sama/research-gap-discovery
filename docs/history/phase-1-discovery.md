# Phase 1: paper discovery

This module implements discovery only. The original requirements, architecture,
development plan, and evaluation plan remain the governing project documents.
No PDFs are downloaded, processed, or analyzed. No research gaps or HTML reports
are generated.

Milestone 2 adds a separate [paper-processing workflow](milestone-2-paper-processing.md).
Discovery now also labels metadata as `core`, `related`, or `unrelated` for the
AI/VC topic. Core AI-assisted investor tasks sort ahead of financing/innovation
of AI companies, regardless of lexical score ties. `relevance_reasons` and
`classification_version` make this auditable. Existing lexical scores and year
filters remain; background records excluded from the final selection are retained
in `background_papers`, including records below the selection threshold. These
heuristics use metadata only and add no model calls.

## Environment and offline tests

The implementation has **no third-party dependencies** and needs no installation.
This applies to discovery alone. The full repository test suite now also tests
paper processing and requires `requirements.txt` in the external virtual
environment; see the Milestone 2 guide. To run only discovery's tests without
third-party dependencies, use `python -m unittest discover -s tests -p test_discovery.py -v`.
It uses Python's `urllib`, `sqlite3`, `dataclasses`, and `unittest`. The offline test
suite has been run with the locally installed Python **3.15.2** on Windows. Keep
using your existing virtual environment outside OneDrive; select its interpreter
in VS Code. The following commands assume that interpreter is activated:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m unittest discover -s tests -v
python -m discovery --help
```

Run commands from the repository root. If Windows' `python` alias fails, use
the full path to your environment's `Scripts\python.exe`, or the verified local
interpreter:

```powershell
$pythonExe = 'C:\Users\vivek\AppData\Local\Python\pythoncore-3.15-64\python.exe'
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
& $pythonExe -m unittest discover -s tests -v
```

Tests use synthetic metadata and mocked responses, including an end-to-end
discovery run, both sources' API contracts, Gemini validation, cache reuse and
expiry, credential redaction, rate limiting, network failures, partial failures,
deduplication, year filtering, ranking, and the one-round expansion boundary.
Tests use temporary storage and never call provider APIs.

## Credentials, cost controls, and an approved live run

No live integrations were exercised during implementation. **Do not run the live
example until you approve the calls and verify the provider account settings.**

Use a Gemini API project with billing disabled and choose a model currently
offering free-tier text generation. Keep any OpenAlex account on free access
without purchased credits or prepaid/paid usage. The application cannot inspect
or prove these provider-side billing settings. `FREE_TIER_CONFIRMED=true` is your
explicit attestation, not an automatic billing check. A key by itself does not
prove free-tier use. Review current pricing and quotas before the first live run.

The CLI requires `--approve-live-calls` on each invocation, checks the free-tier
attestation, and rejects `ENABLE_PAID_API=true`. There is no paid execution path,
billing setup, model fallback, purchase, web grounding, or automatic account
creation. The $10 allowance remains unused by this phase. The legacy
`MAX_TOTAL_API_SPEND_USD` setting is reserved for future work, not a provider-side
spending cap. Quota errors stop requests; the module never upgrades service.

Set actual keys privately in environment variables. `.env.example` documents
names only; `.env` is **not automatically loaded**. Do not paste actual keys into
tracked scripts, documentation, shared terminal transcripts, or Git. Optional
OpenAlex and Semantic Scholar keys improve access/quotas; anonymous requests are
supported but may be limited or rejected by provider policy.

After approval, configure the environment privately, including `GEMINI_API_KEY`,
`GEMINI_MODEL`, optional `OPENALEX_API_KEY` / `SEMANTIC_SCHOLAR_API_KEY`, then run:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
# Only after verifying billing is disabled for the provider accounts:
$env:FREE_TIER_CONFIRMED = 'true'
$env:ENABLE_PAID_API = 'false'
python -m discovery --approve-live-calls `
  --topic 'Artificial Intelligence in Venture Capital' `
  --keyword 'investment decision making' `
  --max-papers 5 --expansion-seeds 1
```

The topic has the above default; keywords are optional and repeatable. Gemini
receives the topic and keywords, not local papers. Its validated plan contains
4–6 unique academic queries, with terminology expansion and an SSRN-oriented
query. Invalid, blocked, or truncated model responses fail before metadata search.
There is no silent fallback pretending that handwritten queries were AI generated.

If Gemini is unavailable or its free-tier quota is exhausted, manual queries
may be explicitly provided via `--manual-query` (repeatable) or
`--manual-query-file <path>`. Manual mode bypasses Gemini query generation and does
not require `GEMINI_API_KEY` or `GEMINI_MODEL`, while preserving `--approve-live-calls`
authorization and all security, validation, and cost controls.

```powershell
python -m discovery --approve-live-calls `
  --manual-query 'AI venture capital' `
  --manual-query 'machine learning startup screening' `
  --max-papers 5 --expansion-seeds 1
```

For the independent discovery evaluation, omit `--keyword` and use only the broad
topic. Do not seed the four known paper titles. Review relevance manually and
record precision as a count and denominator; no accuracy claim is made here.

## Bounds, ranking, and coverage

- Years: 2020 through the current year, inclusive; `--start-year` and `--end-year`
  may narrow the range. Unknown years are excluded and logged as invalid records.
- Each query searches both OpenAlex and Semantic Scholar, with the first 20
  results per source by default (`--per-source-limit`, maximum 100). Search logs
  explicitly describe this bounded first-page coverage; there is no exhaustive crawl.
- Each query also gets an SSRN-specific OpenAlex search. A cached `/sources`
  lookup resolves SSRN source identifiers, then `locations.source.id` restricts
  the search to papers with an SSRN copy. The literal SSRN token is removed from
  that search phrase so it need not appear in a paper's title or abstract.
  General discovery remains available when this extra search fails.
- Up to three highest-ranked relevant initial hits become expansion seeds
  (`--expansion-seeds`, 0 disables, maximum 5). Their references and citations
  are requested from sources for which the seed has an identifier. Reference
  lists and citation responses use the same per-source bound. Newly discovered
  papers never become seeds. There is only one expansion round.
- A run permits at most 60 HTTP attempts, including retries. Cache hits are free
  of network activity. Requests are spaced at least 1.1 seconds apart per host.
  Retryable failures allow three attempts, exponential delays, and `Retry-After`
  seconds or HTTP dates. Cooldowns longer than 60 seconds stop that provider for
  the run. Exhausted 429 responses and authentication/permission errors also
  stop further calls to that provider, while cached results remain usable.
- Metadata failures preserve results from other queries/providers and produce
  `partial` or `failed` status. The CLI returns exit code 2 for those states and
  configuration/query-generation failures; successful bounded runs return 0.
- DOI and source-ID matches merge metadata. Exact normalized title, year, and an
  overlapping author can also merge records. Different known DOIs remain distinct
  to avoid collapsing separately published versions. Merging retains source IDs,
  links, the longest available abstract, and discovery provenance.
- Ranking is deterministic and lexical. For the initial topic, both an AI concept
  and a venture/startup/investment-decision concept must match to meet the default
  relevance threshold of 0.6. Scoring encompasses closely related research
  including startup evaluation and prediction, investor behavior, information asymmetry,
  and financial decision-making. Single-domain papers (e.g. AI in healthcare, or
  traditional VC governance without AI) are strictly capped below 0.60 to eliminate
  false positives, even when keywords match. SSRN preference breaks relevance ties.
  Scores are heuristics, not probabilities; synonyms and missing abstracts can
  cause false negatives. Other topics use token overlap and need their own human evaluation.
- Select up to 20 papers by default (maximum 50). No minimum yield is promised;
  zero selected papers is a possible, visible outcome, not evidence of novelty.

## Metadata and local results

The canonical store is `data/discovery.sqlite3`. Each run stores a versioned JSON
record with timestamp, topic, keywords, model/prompt version, query plan, search
logs, bounds, counts, errors, selected papers, and excluded in-range candidates
with reasons. The CLI also exports `data/discovery.json`; use
`--output another-name.json` for an additional export. Output paths must stay
inside `data/`. SQLite retains earlier runs when the default JSON is overwritten.
Network/cache counts are printed in the CLI summary.

Paper records include title, authors, year, abstract when supplied, normalized
DOI, source identifiers/URLs, venues, publication status, provider-reported PDF
URLs, provenance, matched terms, and relevance score. OpenAlex inverted abstracts
are reconstructed in token order. Missing abstracts and links remain missing.
Publication status never asserts peer review. `pdf_link_available` means the
provider supplied a link; it does not claim the PDF was retrieved or accessible.
Otherwise access is `abstract_only` or `metadata_only`.

Successful JSON responses are cached for seven days, including Gemini plans.
Cache identities include endpoint, parameters, body, model, and prompt version;
credentials are sent only in headers and are excluded from keys and outputs.
The cache and run history use separate tables. To force a refresh without losing
run history, execute `DELETE FROM cache` using a local SQLite tool while the
pipeline is stopped. SQLite transactions and explicitly closed connections reduce
Windows file-lock problems. Run one process at a time; OneDrive syncing is not a
database backup strategy. Close SQLite tools before moving or syncing the DB.

`data/`, databases, PDFs, environment secrets, and generated reports remain Git
ignored. Avoid putting generated outputs elsewhere or force-adding ignored files.
No HTTP requests go to SSRN or PDF/landing-page links; provider URLs are recorded
only. Redirects are rejected, so credentials cannot be forwarded to other sites.
SSRN restrictions, authentication and CAPTCHAs are never bypassed.

## API contracts and remaining verification

Implementation follows the providers' documented REST interfaces:

- [OpenAlex authentication](https://help.openalex.org/api/authentication/): optional
  bearer header; [API recipes](https://help.openalex.org/how-to/api-recipes/) and
  [Works attributes](https://help.openalex.org/data/works/attributes/): `/works`
  search, publication-date filters, `cites`, batched referenced IDs, and inverted
  abstract metadata. The [Locations reference](https://help.openalex.org/data/locations/)
  documents the source filter used for SSRN-specific discovery.
- [Semantic Scholar Graph reference](https://api.semanticscholar.org/api-docs/graphs)
  and [official tutorial](https://webflow.semanticscholar.org/product/api/tutorial):
  `/paper/search`, year ranges, selected metadata fields, and
  `/paper/{id}/references` / `/paper/{id}/citations`. Relevance search is used for
  this small, first-page pilot; no bulk dataset downloads are needed.
- [Gemini generateContent migration examples](https://ai.google.dev/gemini-api/docs/migrate-to-interactions)
  and [structured outputs](https://ai.google.dev/gemini-api/docs/structured-output):
  `generateContent`, API-key header, JSON response schema, and candidate validation.
  Check [current pricing](https://ai.google.dev/gemini-api/docs/pricing) before
  choosing a free-tier model; no default model is pinned to a potentially retired
  or paid model.

Mocks validate the expected contracts, not live provider availability. Credentials,
quota, account billing, model availability, metadata quality, SSRN indexing
coverage, real search precision, and the four-known-paper recovery rate still
need an explicitly approved live evaluation. PDF processing, evidence extraction,
gap identification, gap verification, and reporting are outside Phase 1.
