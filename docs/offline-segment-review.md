# Offline review of saved real-paper segments

This workflow works without Gemini consolidation, API credentials, network
access, or additional dependencies. It displays saved interpretations for human
adjudication. Matching a quotation to a physical PDF page verifies its location,
not its meaning, author attribution, empirical validity, or literature novelty.

## Current real technical demonstration

The local `data/technical-evaluation` store has two acquired/extracted 2024 papers:

| Paper | DOI | Physical pages | Saved segments | Recovered question formulations |
| --- | --- | --- | --- | --- |
| AI-Driven Data Analytics Framework for Risk Assessment and Detection of Venture Capital and Private Equity Investment Fraud in U.S. Capital Markets | 10.32628/cseit2410787 | 42 | 4 | 5 |
| A Conceptual Framework for AI-Enhanced Investment Decision-Making in Venture Capital: Unlocking Opportunities in Emerging Markets | 10.32628/ijsrset241482 | 43 | 0 | 0 |

The five formulations are **provisional**, from one paper, and not five distinct
verified research gaps. Two have possible wording overlap. Their quoted passages
were located on the recorded pages. Several formulations concern empirical
validation of a proposed framework; the researcher must check whether these are
distinct, significant, genuinely unresolved in this paper, and correctly
attributed. In particular, a located passage is insufficient to establish an
explicit author-stated limitation. No researcher approvals were supplied during
implementation. Neither paper has a completed automated full-paper analysis.

These two papers are a technical demonstration, **not** replacements for the
original four-paper benchmark. The synthetic demonstration uses separate data.

## Prepare the browser review

Activate the existing external virtual environment. Run from the repository:

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m research.segment_review --data-dir data/technical-evaluation list
python -m research.segment_review --data-dir data/technical-evaluation prepare --all --excel
```

The command prints an `index` path in a new `reports/segment-review/<UUID>`
directory. Open that HTML file locally in Edge or Chrome. It links to the
interactive review, one consolidated technical report, and each paper's status.
The optional `research-workbook.xlsx` is in the same directory. Previous packets
are retained. The conceptual-framework paper has no analysis claims to review;
its report displays metadata, extraction status and limitations only.

For another store, supply its `--data-dir`. For a selected paper, use
`prepare --paper-id <ID>`. Segmentation must match the original analysis:
`--segment-chars` defaults to 48000 for this real batch; use 12000 for historical
default-size analyses. If several source versions match, choose the intended
`--source-version` from `list`. Wrong settings yield no matching results rather
than silently mixing checkpoints.

## Researcher decisions

1. Check paper identity, PDF hash/version, and the original PDF in your normal PDF
   reader. The review displays quoted extracted pages, original outputs and
   checkpoint/extraction lineage. Physical PDF page 1 means the first PDF page,
   regardless of its printed page label.
2. Choose **Questions only** to inspect the five formulations. Compare overlap
   hints yourself: they are conservative wording suggestions, not semantic
   equivalence decisions. Originals and explicit/inferred labels remain visible.
3. Select, leave pending, or reject each interpretation. Explain rejections.
   You may edit question text, explicit/inferred attribution, rationale and
   evidence JSON. Explain every edit. Evidence must be a short exact quotation
   from the stated physical page; an invalid passage cannot receive final approval.
4. To merge questions, select their source IDs in one card's multiple-selection
   control, write the consolidated question, and explain the combination. The
   evidence-copy button collects the selected originals' quotations. Choose at
   most three passages explicitly if needed; the tool never silently discards
   additional quotations. Leave the redundant cards pending or reject them with
   a reason. Selecting the same original twice is rejected by the importer.
5. Select exactly one objective and at most three final questions; findings,
   limitations and future-research claims are optional. Explicitly check approval
   on **every selected claim** after checking its context. Editing text,
   attribution, evidence or source IDs clears that card's approval checkbox.
6. Enter your reviewer name and confirm the three statements about PDF identity,
   evidence/attribution, and pending literature verification. Download a draft
   to pause, or an explicit approval request to finalize. Browser downloads do
   **not** change the database. Unsaved browser edits are lost when the file closes.

The browser is a static local file: it has no server, uploads, external assets,
or API calls. Source text is escaped and network connections are blocked by its
content security policy. Reviewer identity is self-supplied, not authenticated;
this is a local single-researcher workflow. It does not detect malicious manual
database changes or provide cryptographic signatures.

## Import a draft or approve a review

Use the actual downloaded filename; these examples assume it was saved to the
ignored local data directory:

```powershell
# Save a revision and its validation results, without publishing an analysis.
python -m research.segment_review --data-dir data/technical-evaluation apply --file data/technical-evaluation/my-review-draft.json

# Only the researcher should run this after checking the approval request.
python -m research.segment_review --data-dir data/technical-evaluation apply --file data/technical-evaluation/my-review-approval-request.json --approve-review --excel

python -m research.segment_review --data-dir data/technical-evaluation history --paper-id paper-1ca07cb506037b0818d0a270c5e80865
```

The importer requires **both** `--approve-review` and `finalize: true`, a reviewer
name, all three explicit attestations, per-selected-claim approvals, one
objective, bounded lists, and located supporting passages. `finalize: true`
without the CLI flag saves a provisional draft. It checks the original PDF hash
and the precise stored extraction again, then rechecks each quotation/page.
Missing or changed sources block approval. Unsupported field-wide absence or
novelty assertions cannot be published as established conclusions.

Each import creates a separate immutable revision ID and append-only history
entry. Model checkpoints, source snapshots, prior drafts, approvals and reports
are retained. Later drafts do not revoke a previously approved analysis. To
replace an approved interpretation, explicitly approve a new revision. A fresh
packet opens the latest draft for the selected source bundle; you can also load
an earlier saved JSON in the browser. Approval is a separate local action from
any future decision to accept a synthesized research opportunity.

## Status and downstream use

Final approval saves an `analysis_reviewed` artifact with status
`researcher_reviewed_from_segment_results` and scope
`researcher_reviewed_segments`. It retains original AI completion status, PDF
hash, extraction version, segment outputs, source IDs, edits, automated warnings,
reviewer name, timestamps and revision ID. Original automated `analysis` records
are kept separately. Partial source coverage remains explicitly recorded.

Downstream orchestration chooses the latest usable automated or approved
researcher-reviewed analysis per paper. Synthesis rechecks evidence and retains
source analysis status and reviewer provenance. Two reviewed papers, or mixed
automated/reviewed papers, can be compared. Offline synthesis groups **exact
question wording only**; semantic comparisons still need a separately approved
Gemini request. Bounded answering-study checks retain conservative scope for
reviewed segments rather than claiming an automated full-paper assessment.

To regenerate a packet for **all** available papers after importing a review,
repeat `prepare --all --excel`. Its `review-run.json` and workbook include any
usable approved analyses and local exact-question comparisons; the segment
technical report remains focused on source claims and decisions. Provisional
claims never enter downstream synthesis as approved analyses. Literature
verification stays pending unless separately performed. The original four-paper
benchmark and independent human annotations are still required for accuracy.

## Model configuration audit and future tests

On November 3, 2026, both configured model names were `gemini-3.5-flash`.
`GEMINI_API_KEY`, `GEMINI_MODEL` and `GEMINI_ANALYSIS_MODEL` were present; no key
was displayed. The private `.env` was left unchanged. Account billing cannot be
verified from environment flags: future calls still require independently
confirmed provider-side free access and explicit approval.

Google documents automatic routing from `gemini-3.5-flash` to
`gemini-3.6-flash`; the alias endpoint is not scheduled to shut down in that
entry. All four saved successful raw responses actually report
`modelVersion: gemini-3.6-flash`. Older checkpoint names record the requested
alias; the offline loader recovers observed versions by matching response
fingerprints against the raw cache. Missing observations remain unknown.
New individual-paper checkpoints and consolidation audit records separate
requested and provider-reported model identifiers. Historical records are not
rewritten. [Official deprecation documentation](https://ai.google.dev/gemini-api/docs/deprecations).

| Future candidate | Evaluation rationale |
| --- | --- |
| `gemini-3.5-flash-lite` | Documented for document extraction and structured JSON; worth testing compact source-ID selection, with manual checks for omitted evidence and weak attribution. |
| `gemini-3.6-flash` | Explicitly names the model observed behind the current alias; useful for clearer provenance, but another successful response is not assured. |

Both model pages list structured output support. The migration guide says to
remove deprecated sampling controls; they are ignored for these generations.
Any future implementation should account for that without attributing the 503
to sampling settings or alias routing. No causal explanation for this batch's
503 responses has been established.
[Flash-Lite model](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
[Flash model](https://ai.google.dev/gemini-api/docs/models/gemini-3.6-flash),
[migration guide](https://ai.google.dev/gemini-api/docs/generate-content/whats-new-gemini-3.6).

The [pricing table](https://ai.google.dev/gemini-api/docs/pricing) lists free-tier
standard input/output tokens for both candidates, subject to access and quotas.
This does not verify the configured account's billing state.

**No model switch or live request is authorized by this guide.** A possible
future proposal is one compact selection request to **one** named candidate,
with retries disabled and no PDF, metadata, synthesis or verification requests.
It would reuse the four original segment outputs as explicitly labeled source
inputs, preserving requested alias and observed model provenance; a new
selection-model-specific cache key prevents reuse across selectors. This does
not make old segment checkpoints compatible with newly generated segments under
a different model name: a normal model change needs distinct segment keys.
Successful selection would still require researcher review.

The ledger remains **12/18 Gemini attempts used, 6 remaining**, PDF **5/8**, and
metadata **0/8**. A future single approved attempt would leave at most five
Gemini attempts if sent, and fewer only if separately authorized. The proposal
must state the model, maximum HTTP attempts, retry policy, sharing scope,
checkpoint handling and unchanged total allowance, then obtain approval before
changing configuration or calling any service. Public pricing is not proof of
this account's billing state. No paid service is enabled.

## Tests

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -m unittest discover -s tests -v
```

The new tests use synthetic PDFs, mocked provider responses and temporary
stores. They block socket connections during review tests. They cover saved and
partial checkpoints, model provenance, source immutability, edited quotes/pages,
duplicate hints, approval gates, history, mixed and two-reviewed-paper synthesis,
honest HTML/workbook labels and offline CLI exports. No real researcher approval
or provider request is generated by the tests.
