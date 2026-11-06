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

The source-aware contract is `source-aware-synthesis-v5`. New requests have a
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

See [the independent-pilot readiness assessment](independent-pilot-readiness.md)
for the next experiment's source-access, integration and authorization blockers.
