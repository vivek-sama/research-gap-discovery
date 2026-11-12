# Offline literal-prefix recovery

`source-span-literal-prefix-v1` is an explicitly selected offline validation
policy for preserved `individual-paper-v6` failures. It never runs during normal
analysis and is not registered as a new live analysis contract. Historical
v2-v6 schemas, requests, receipts, caches and rejection behavior are unchanged.

## Exact rule and integrity checks

An existing full `sp-` identifier passes unchanged. A submitted **complete,
lowercase 24-character hexadecimal hash** may gain only the literal `sp-` prefix,
provided that this produces one exact identifier in the verified current paper's
registry and in the original request's allowed segment. No trimming, case
folding, Unicode normalization, partial hashes, other prefixes, edit distance,
semantic inference or replacement passages are permitted. Ambiguity fails.
Two submitted IDs that resolve to the same canonical ID still fail the unchanged
duplicate-reference check.

The registry is rebuilt and compared to the original extraction, including source
text, page map, offsets, PDF hash, extraction/page/content hashes and registry
digest. The original request is rebuilt from the source and original profile;
its digest must match capture metadata. The CLI additionally checks the original
execution authority, exact failed request receipt, saved analysis failure,
confirmed PDF identity/content hash and complete physical page count. A stale
extraction, changed source, unrelated paper or wrong segment cannot be resolved.

Canonicalization changes only an in-memory copy of the selected identifier.
Original claims, gap labels/reasons and evidence choices are untouched. The audit
records each original and canonical ID, JSON field path, literal-prefix rule,
source paper/page/content hash, registry/extraction hashes, original and resolved
selection digests, original response digest, capture ID and execution receipt.
The existing strict v6 materializer and schema/source/page/400-character/50-word
validators check the result. The original v6 response remains rejected when
submitted to its historical validator.

## Run a read-only replay

With the existing virtual environment active, from the repository root:

```powershell
$env:PYTHONPATH = 'src'
python -m research.span_replay --data-dir data `
  --capture-id failure-82bb3802f3614393a1cc15b690b59105 `
  --policy source-span-literal-prefix-v1
```

The policy flag is required. There is no execution, retry, approval or import
option. No credentials are loaded. SQLite uses `mode=ro` and `query_only`.
The command reads the existing private LocalAppData capture, validates its file,
manifest and raw-response hashes, and does not edit or clean up captures. An
expired capture is refused without deletion; the existing retention policy is
not bypassed. Original PDF/extraction/receipt/ledger files are not modified.

Output goes to a new deterministic directory:

```text
data/source-span-replays/span-replay-<id>/
  validation-preview.json
  review-preview.html
```

The ID binds policy, original response, registry, execution and request. Existing
output is never overwritten. The HTML is standalone, escapes model/source text,
loads no external resources and links to original local PDF physical pages.
It displays the original interpretations and reconstructed evidence. No trusted
research report or analysis artifact is generated. Separate preliminary academic
comments may accompany the preview; they do not alter the model response.

These private previews are Git-ignored with `data/`, contain research text, and
inherit that folder's OneDrive/backup behavior. They are not an additional private
diagnostic capture store. The original raw response stays in the bounded private
LocalAppData store. Do not upload or commit either type of artifact.

## Review and later promotion

The replay has status `offline_span_replay_pending_review_and_promotion`,
`trusted: false`, `researcher_approved: false` and pending substantive/literature
review. It is rejected as a usable analysis by existing downstream loading.
Authentic quotations do not establish claim relevance, consensus, causality,
explicit gap attribution or a question's remaining unanswered status.

Persistence preflight reports existing original-v6 analysis/checkpoint/cache
presence and validates the source/execution identity. It grants **no** permission
to write those keys. No accepted analysis, checkpoint, raw cache, review approval
or research-database entry is created. This command provides no promotion path.
A later separately authorized audited import must use a distinct recovery identity,
retain the original rejection/capture and resolution audit, recheck source identity,
and enter the existing researcher-review safeguards. It must not fabricate a
successful v6 provider response or silently replace the original wire selections.
The separately authorized [recovered-paper import](recovered-paper-import.md)
now provides that technical import while preserving pending academic approval.

## Testing and future request efficiency

```powershell
$env:PYTHONPATH = 'src;tests'
python -m unittest test_span_resolution test_source_spans -v
python -m unittest discover -s tests -v
```

Synthetic regressions cover exact resolution, canonical IDs, ambiguity, unknown
or modified hashes, stale/cross-paper sources, changed text/pages, duplicate
canonical references, unchanged v6 rejection, policy isolation, audit lineage,
preserved response replay, expiration/manifest/receipt checks and no promotion.

Short aliases are an optional future wire-contract improvement, not implemented
by this policy. Deterministic aliases can bind to full source-span IDs in Python
and allow a compact exact-value enum in structured output. Bind any mapping to
the registry hash and a separate request/cache version. Alias stability applies
to an unchanged registry, not across unrelated papers or changed extractions.
Unknown/duplicate/out-of-scope aliases must fail; historical IDs must remain.

An offline size experiment on the same 632-span request measured 132,420 bytes
for original v6, 118,516 with hypothetical short aliases, 230,430 with full-ID
enums, and 147,006 with short aliases plus enums. The latter fits the existing
180,000-byte backend ceiling; full-ID enums do not. These are serialized-byte
measurements, **not** new provider token counts. Token savings remain unmeasured;
source text still dominates the request. Provider enum-cardinality and schema-
complexity limits would also need verification before any future deployment.
No alias redesign or new model call is
needed to investigate this preserved response.
