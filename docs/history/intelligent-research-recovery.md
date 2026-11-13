# Full-text recovery and linked research revisions

This backend extension reuses the independent pilot, processing SQLite store,
public HTTPS downloader, extractor, segmented PaperAnalyzer, exact-scope Gate,
V5 synthesis/citation validator, sessions and report exporters. It adds no provider,
dependency or frontend behavior. Research remains provisional and unapproved.

## Resolve, review and acquire sources

Use the existing external virtual environment (outside OneDrive):

```powershell
$python = "$env:LOCALAPPDATA/venvs/research-gap-discovery/Scripts/python.exe"
$env:PYTHONPATH = 'src'
$pilot = 'pilot-d5a6472d7ce14dd28f66a8659dda08af'
& $python -m research.pilot_cli recover --pilot-id $pilot
& $python -m research.pilot_cli sources --pilot-id $pilot --additional-sources data/intelligent-research-recovery/additional-sources.json --output data/new-source-plan.json
& $python -m research.pilot_cli preview --pilot-id $pilot --stage pdfs --source-plan data/new-source-plan.json
```

`sources`, `preview` and read-only `recover` open SQLite in read-only mode. Output
paths must be new: they never overwrite an existing plan. Inputs and generated
research belong in ignored `data/`, not Git. `additional-sources.json` is an array
of declared records, each with `paper_id`, `url`, `provider`, `source_type`,
`reference_url`, `reason`, `link_type` (`pdf` or `landing_page`),
`access_classification` and optional `publication_version`.

The resolver combines saved PDF/landing links, unexpired discovery caches,
hash-checked scoped metadata, OpenAlex OA locations, Semantic Scholar openAccessPdf,
declared institutional/author/publisher/mirror sources and intact local PDFs.
No lookup is performed on a cache miss. Metadata is matched by DOI, provider ID,
or exact title/full author set/year; different DOIs always stay distinct.
Unpaywall and fresh network source discovery are not implemented here.

Locations carry their source identity, provenance, reported access/version and
prior-attempt status. Availability is **not** inferred from an indexed link.
The plan prioritizes repositories/publishers, selects at most five PDF candidates
per paper, excludes landing pages and previously attempted roots, and lists missing
sources explicitly. Inspect/edit the proposed ordering before authorization.
`approved_scope_key: null` means it is only a proposal. Executed plan/outcome/URL
records record the actual approved scope without rewriting discovery provenance.

The source-plan version and every candidate are included in a new PDF scope key.
Old single-URL previews/permissions/receipts retain their exact original meaning.
An existing allowance cannot authorize a different URL or a changed plan.

Only **after separate explicit approval and provision of existing matching files**:

```powershell
& $python -m research.pilot_cli acquire --pilot-id $pilot --source-plan data/new-source-plan.json --approval data/new-pdf-approval/approval.json --ledger data/new-pdf-approval/allowance.json --execute
& $python -m research.pilot_cli recover --pilot-id $pilot --process-local
& $python -m research.pilot_cli preview --pilot-id $pilot --stage analysis --available-only
```

This extension never creates a live approval or allowance. Their strict existing
`independent-pilot-control-v1` contract remains documented in
[the pilot guide](independent-pilot-backend.md). The maximum is the source count
times one plus the chosen redirect ceiling (0–3). Every hop reserves durably before
DNS/TLS/HTTP. Requests have no retries, cookies, credentials, paid access or SSRN
automation. Redirect targets must pass the same public HTTPS/IP checks. Access
denials stop that host, including alternative paths on that host; a separately
approved different host may still be used. URL intents and outcomes persist across
restarts and approvals, including uncertain attempts. Do not delete them.

Failures preserve HTTP status when known: access denial/rate limits, unavailable
links, server failure, timeout, network/TLS, HTML/invalid/incomplete/encrypted PDF,
bad redirects and conflicting identities. Provider response bodies are not logged.
Independent approved sources/papers continue; depleted authority never sends HTTP.

Before acceptance, original PDF bytes are parsed, hashed and counted physically.
The first-page header must contain the normalized title and every author's name;
the expected DOI must be present. Conflicting identifiers/authors/versions reject
the copy; missing DOI/ambiguous identity needs researcher inspection. Year presence
and known version markers are recorded, never substituted into paper metadata.
These conservative checks may require manual confirmation for valid manuscripts,
initials, scanned first pages or complex layouts. They are not academic approval.
Unaccepted valid PDF bytes go into private `pdf-identity-review/`, outside trusted
acquisitions/evidence. Use existing explicit import/confirmation commands only
after inspecting source identity and permission. No inferred physical HTML pages.

## Resume without reconstructing progress

`recover` reports intact/verified PDFs, extraction readiness, complete/missing
segments, compatible completed analyses, remaining source candidates and immutable
request/outcome history. It does not mark missing work successful.
`recover --process-local` extracts only verified local PDFs, reusing existing
compatible extraction artifacts. Failed extraction leaves other papers available.

`analyze --available-only` has its own versioned exact scope: it includes the
**entire** frozen selection and explicitly lists unavailable papers, while its
requests include only ready extractions. It continues independent papers after
an individual failure. Partial text also needs the existing two-part approval and
`--allow-partial`. A failed/uncertain segment never replays under the same approval.

For one continuation command with separately supplied stage approvals:

```powershell
& $python -m research.pilot_cli recover --pilot-id $pilot --source-plan data/new-source-plan.json --approval-dir data/separately-approved-stages --env-file .env --execute
```

The directory must already contain matching `pdfs`, `analysis` and/or `synthesis`
approval/allowance pairs. Missing grants pause that stage. Prepare the analysis
preview **after** extraction, using `--available-only` to match recovery's batch.
Synthesis always requires all frozen papers and exact compatible analyses, even
when an available-only batch processed a subset. Review a linked selection change
explicitly if a reduced collection is needed. Existing validated synthesis/cache
and report-failure recovery are reused. No automatic citation repair or promotion.

## Incremental research

Import metadata as a Paper-format JSON array. Review the collection before
applying a linked revision; pass every desired selected ID, including retained
papers. The new pilot may explicitly select 2–50 papers. It shares the local cache
store but not the parent's frozen record, permissions, stage grants or session.

```powershell
& $python -m research.pilot_cli candidates --pilot-id $pilot
& $python -m research.pilot_cli update-plan --pilot-id $pilot --additional-papers data/additional-papers.json --paper-id paper-RETAINED1 --paper-id paper-RETAINED2 --paper-id paper-NEW --output data/update-plan.json
& $python -m research.pilot_cli apply-update --pilot-id $pilot --plan data/update-plan.json --reviewer 'Your name' --confirm-selection
# Use the returned child ID for subsequent sources/recover/analyze/synthesize/report.
& $python -m research.pilot_cli history --pilot-id pilot-CHILD
& $python -m research.pilot_cli report --pilot-id pilot-CHILD
& $python -m research.pilot_cli snapshot-export --pilot-id $pilot --snapshot-key PARENT_SNAPSHOT_KEY
```

Selection confirmation approves the **collection**, never research interpretations
or external requests. Apply rejects tampering, stale parent records and unsupported
models/profiles. An identical reviewed proposal reopens its previously created
child. DOI/provider/exact bibliographic duplicates retain the original stable
metadata/ID and add only source/provenance links. Similar titles alone never merge.

Compatible PDF hashes/extraction versions reuse existing artifacts. Analysis reuse
requires the paper ID, source hash, exact extracted pages, title/scope, segmentation,
model, prompt/consolidation versions and request profile. Unchanged compatible
papers never resend text merely because other papers were added. Model/profile
changes have distinct cache namespaces; this pilot stays pinned to its supported
Flash-Lite profile and rejects unsupported configuration rather than falling back.

An intentionally revised local PDF requires a reviewed child and the explicit
command below. It verifies identity before saving a new hash-keyed artifact;
original PDF/artifacts stay retained. Re-extraction invalidates only dependent
analysis. `history` records additions, removals, revisions, reused/new analyses,
questions/evidence changes and the model requests avoided through compatible reuse.

```powershell
& $python -m research.pilot_cli import-revision --pilot-id pilot-CHILD --paper-id paper-SELECTED --file 'C:/Authorized/Revised.pdf' --confirm-revision
& $python -m research.pilot_cli recover --pilot-id pilot-CHILD --process-local
```

The parent's immutable snapshot retains exact dependencies and hashes of its
validated HTML/Excel/JSON exports. `snapshot-export` checks and returns those
original files even after a newer source becomes current; it never revalidates
old findings against different bytes or overwrites old exports. New synthesis
identities depend on the selected analyses, topic/specifications, V5 contract and
model configuration. Added/revised sources require a fresh synthesis scope;
unchanged compatible synthesis and reports reuse existing results. History remains
provisional; literature verification is pending. Missing/tampered historical
exports are reported rather than silently reconstructed from newer sources.

## Offline validation and limits

```powershell
$env:PYTHONPATH = 'src;tests'
& $python -m unittest test_intelligent_recovery -v
& $python -m unittest discover -s tests -v
```

The mocked integration discovers ten synthetic papers, analyzes five, exports a
V5 snapshot, imports three new papers, reopens the child, reuses five analyses,
sends only three new paper requests and one new synthesis request, and checks
both versions' exports. Other tests cover source fallback, restrictions, wrong
identities, interruptions, depleted allowances, missing text and invalidation.
Acquisition/fallback measurements from these fixtures are software assertions,
not evidence of 90% real-world OA acquisition. No fresh source availability or
research quality has been established by these offline tests.
