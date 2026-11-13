# Citation reliability: V5 and partial review

V5 strengthens deterministic citation consistency for **new research sessions and
explicitly edited research scopes**. Reopening an unchanged older session retains
its original contract. V1–V4 schemas, prompts and request identities are unchanged;
the recovered Test 1 remains a V4 offline-corrected draft. No provider requests or
allowances are required to open, inspect or export saved research.

## Audit and execution flow

The existing flow is reused:

1. `prepare_sources` resolves stable paper IDs, verifies PDF hashes and physical
   extraction mappings, and selects compatible saved interpretations.
2. Four provisional external drafts retain the existing source-catalog builder.
   Other selections with at least two usable individual-paper analyses use the
   existing general catalog, adapted to V5 without changing its claim/evidence IDs.
   Missing/invalid evidence remains excluded with identities and warnings retained.
3. `JSONModel` and `ExploratoryTransport` send one exact, versioned structured
   request after the existing server-side budget and explicit sharing gates.
4. V5 resolves only exact sorted C/P aliases, checks roles and declared paper
   boundaries, and attaches original quotations/pages/hash provenance in Python.
5. The transport validates before trusted-cache insertion. Immutable cache entries
   verify the version, request/context key and source-catalog identity.
6. Successful provisional results use the existing SQLite execution store,
   workflow materialization, question cards, evidence tabs and HTML/Excel exporters.
7. Invalid responses stay in the existing private quarantine. V5 can additionally
   create a separate `partial_review` artifact in the same session database.

V4 already checked known identities, duplicate claims, evidence ownership, physical
locations, multi-paper relationships and discussion scope. It did **not** compare
source roles against an explicit statement classification. A located quote and a
valid paper boundary could therefore coexist with an unrelated interpretation.
The historical failures also confused objectives with results, future proposals
with empirical counterevidence, trust with behavior, accuracy with robustness,
and nonsignificant findings with equivalence. Those latter distinctions require
interpretation, not just string or identity checks.

## V5 contract and checks

The source-aware contract is `source-aware-synthesis-v5.1` (see the next section). New requests have a
distinct system instruction/schema and a persisted `synthesis_contract`; changed
scope clears prior result reuse and requires a fresh matching authorization.
Old records without this field retain their historical V4/general dispatch.
Historical fixtures explicitly pin the old contract rather than weakening old tests.

The prompt asks for an internal progression from relevant findings and related
questions to study limitations, unanswered issues, focused questions, direct
support selection and consistency checking. Only final structured JSON is returned;
there are no reasoning traces, intermediary prose, repair requests or model probes.

Each relationship/opportunity declares supporting P aliases. A relationship must
cite exactly those papers, with at least two distinct papers. Every discussion or
counterargument citation must remain inside that boundary. Unknown, duplicate,
empty, excluded, incorrectly owned or unavailable references fail rather than being
replaced. Shared passages are attached once while all per-claim associations remain.

Each cited statement declares a basis:

| Basis | Eligible source roles |
| --- | --- |
| Empirical finding | Main findings only |
| Source limitation | Limitations or source gap interpretations |
| Author proposal | Future research or explicitly attributed gaps; inferred gaps fail |
| Research objective | Research objectives only |
| Methodological context | Objectives, findings or limitations, clearly labeled as context |
| Hypothesis | Eligible source interpretations, explicitly unreviewed inference |

The established field permits empirical findings or methodological context, not
future work/hypotheses presented as completed research. An opportunity cannot use
an objective alone as a second paper's substantive support. A semantic comparison
of the objectives themselves is legitimate when labeled as objectives. Hypothetical
counterarguments retain the hypothesis label rather than becoming observed evidence.

These are consistency checks between **declared basis and structured source role**.
They do not infer whether the prose truly follows from a source. An unrelated
main-finding citation from an eligible paper can still pass. Causal extrapolation,
robustness, scientific meaning and genuine novelty require researcher review.
V5 preserves the conservative novelty guard while distinguishing a bounded
operational statement such as “No literature search was performed” from claiming
that the literature contains no research. The original returned text is preserved.

### V5.1: the current rules, versioned, and the two-paper schema constraint

**Why a new version.** Commit `a745f88` (2026-11-08 23:32 PST) rewrote the V5 instruction and narrowed
`BASES["hypothesis"]` (`research_objective` removed; `established`/`unanswered` now reject it), but kept
`VERSION = "source-aware-synthesis-v5"`. The Phase 4 request (execution `validation_failed`, request key
`d680587a…b790`, 178,431 bytes, quarantined 2026-11-08 20:38 UTC) was made under the earlier v5 instruction and
rules, so a re-check under the rewritten rules was still being labelled "v5". The original v5 validation rules
are those at git commit `1742604`; the only later change before Phase 4, `d3905fd`, merged recovery provenance
into the source catalog and did not touch the instruction, schema or rules.

**What v5.1 is.** `source-aware-synthesis-v5.1` is the instruction and rules in force since `a745f88`, plus
`"minItems": 2` on `supporting_paper_ids` in both the relationship and the opportunity schema. Nothing else in the
schema or instruction changed. Phase 4 failed partly because `semantic_relationships[2].supporting_paper_ids` cited
one paper: the local validator already requires two (`_refs(..., minimum=2)` in `_portion`), but the schema sent to
Gemini did not say so. The local check stays: `check_schema` ignores `minItems`, so a single-paper relationship is
still rejected by `_portion` whatever the model returns.

**Which rules judged an artifact.** `VALIDATION_RULES_VERSION = "source-aware-synthesis-v5.1-rules"` is recorded as
`validation_rules_version` in new synthesis results, quarantine captures and `diagnose()` output, and as
`method_versions.synthesis_validation_rules` in research runs.

**Historical v5 records.** Records saved as `source-aware-synthesis-v5` are not rewritten. They load, display and
report through the current module, labelled `source-aware-synthesis-v5 original rules (git commit 1742604)`, and keep
their own version in reports (`method_versions.synthesis`); they are never relabelled v5.1. Where a stored result is
re-validated (`reporting.exploratory.validate_result`, partial reviews), it is still re-checked under the current
rules; no check is skipped for history. A session saved with `synthesis_contract` v5 stays visible but builds no
request: `prepare_sources` returns an explicit blocker, so nothing can be authorized, reused or relabelled for it.

**No reuse across versions.** New sessions and pilots use v5.1. The wire body changes (schema and version), so every
v5.1 request has a new request key. Approvals are bound to that key, `compatible()` matches stored execution results
only by request and source key (and finds none for a legacy v5 session, which has no request key), and the validated
cache is keyed by request key and refuses any entry whose `requestVersion` differs.

**Whether Gemini accepts `minItems` is unverified.** No request containing `minItems` has been sent. A read-only search
of local receipts, ledgers and caches (2026-11-12) found no stored request body containing `minItems`, `maxItems`,
`minimum` or `maximum`; receipts keep only `request_sha256` and the outcome, so request bodies are not on disk. The
nearest evidence is by code inspection: eight recorded live paper-analysis requests to `gemini-3.5-flash-lite` on
2026-11-06/07 (v3, v4, v5 and v6 validations) returned HTTP 200 after commit `1742604`, and their contracts build the
response schema with `analysis.schema.bounded_schema`, which adds `maxItems` and page-number `minimum`/`maximum` (v6
adds `maxItems` on span IDs). Their request hashes were not recomputed, and the synthesis schema has never contained
any of these keywords. Acceptance of `minItems` therefore stays unverified until the next separately authorized
synthesis request. A schema rejection would return HTTP 400 and consume that authorized attempt; there is no
automatic retry.

## Partial responses and diagnostics

A failed original remains failed and never enters the validated response cache.
V5 checks each opportunity/relationship separately and can retain passing portions
as **partial review only**, with academic interpretation and verification pending.
Document-level integrity errors block partial extraction. Invalid portions are
not rewritten or included in the passing question list, and the full original
response and its quarantine lineage remain intact.

The existing UI displays passing question cards as “Passed local citation checks”
and the invalid directions under “Needs citation correction.” Detailed diagnostics
are expandable. They identify the opportunity, field, selected aliases, owning
paper IDs, roles, violated boundaries, original evidence availability and other
fields that passed local checks. They contain no quoted passages or model prose.
Schema failures are distinguished from scope/identity and role failures. Every
portion retains `academic_interpretation_not_reviewed`.

Partial artifacts bind the original quarantine bytes, source/context/request
keys and session identity. Reopening and exporting recheck those bindings. They
are excluded from successful-cache reuse and cannot be automatically promoted to
fully validated synthesis. HTML/Excel mark the snapshot as partial; JSON and the
workbook retain the complete unvalidated original. Report failures do not discard
passing questions, and Export can be retried offline. No retry calls are made.

## Offline evaluation and limits

Synthetic regression cases cover role confusion, outside-paper and single-paper
support, duplicate/unknown references, ownership/hash/page failures, legitimate
proposals/objective comparisons, hypothetical counterarguments, schema errors,
one failing question among passing questions, wholly unsupported output, partial
sources, tampered caches and five newly analyzed non-VC soil-sensor papers.

Both real historical V4 failures were inspected read-only against their immutable
source catalogs. A **schema-only evaluation projection** adds explicit paper lists
and stated basis assumptions without changing their text/citations. It reproduces
scope failures and flags additional role inconsistencies. It is not a new Gemini
response, not an automatic correction, and not a retrospective V5 production result.
Semantic examples come from the researcher's supplied manual audit and recorded
assistant-proposed corrections; independent acceptance remains pending. No semantic
accuracy percentage is claimed. All evaluation outputs stay in ignored local data.

Offline tests establish implementation behavior, **not that the new prompt is
empirically more reliable**. A separately authorized provider test is still needed.
The synthesis remains one bounded HTTP attempt, zero retries/fallback, with paid
usage disabled. Existing 18/18, 1/1 and 1/1 allowances cannot be reused.

Validation commands, using the existing external virtual environment:

```powershell
$env:PYTHONPATH = 'src;tests'
& "$env:LOCALAPPDATA\venvs\research-gap-discovery\Scripts\python.exe" -m unittest discover -s tests -v
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test:browser
```

See [the independent-pilot readiness assessment](history/independent-pilot-readiness.md)
for the next experiment's source-access, integration and authorization blockers.
