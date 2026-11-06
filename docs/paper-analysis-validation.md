# Individual-paper validation repair

The two November 6 live paper requests returned HTTP 200 and parseable JSON, then
failed the v2 local string checks. No completed analysis or checkpoint was saved.
The generic historical error can mean an empty/whitespace-only string, wrong text
type, or excessive character count. The rejected bodies and field paths were not
retained. We cannot reconstruct their findings, quotations, provider model version
or exact offending fields. Their exhausted allowance and receipts stay unchanged.

The v2 generation schema required shapes/types but omitted array and text bounds.
Its prompt gave quote limits, but only asked for concise claim summaries. Python
also required nonempty strings, claim text/reasons <=2,000 characters, questions
<=1,500, quotes <=300 characters **and** <=50 words, <=8 claims per optional role,
<=3 evidence passages and <=3 gaps. Valid JSON alone does not meet these rules.
Empty or overlong strings are plausible historical causes; no particular field
or cause is established. An output-token ceiling does not bound each string.

## V3 generation and evidence checks

`individual-paper-v3` is an explicit new generation contract, separate from V5
cross-paper synthesis. It uses the existing Flash-Lite model, transport and
`flash-lite-minimal-v1` profile. It changes neither credentials nor global model
defaults, and introduces no thinking/sampling overrides or dependencies.

The v3 prompt specifies every local bound, exact explicit/inferred labels,
physical page numbering and honest missing-information behavior. Unsupported
optional findings may be omitted; empty claim/evidence arrays are valid. The
required uncertainty wording is `Not established from the supplied paper text.`
There is no minimum number of questions and no pressure to invent support.

The schema uses documented `type`, `properties`, `required`, `description`,
`enum`, `maxItems`, `minimum` and `maximum` fields. Array bounds are encoded;
page bounds are derived from supplied source fragments. String/word limits are
stated in descriptions/instructions and remain authoritative Python checks.
We use the conservative shared supported subset rather than depending on
model-specific enforcement of string-length keywords. See Google's
[Schema reference](https://ai.google.dev/api/generate-content?hl=en#Schema) and
[structured-output guide](https://ai.google.dev/gemini-api/docs/structured-output).

V3 validates supplied quotes against the original physical page fragments before
the transport can cache a response or the analyzer can save a checkpoint.
Incorrect pages and unlocated quotes fail; nothing is truncated, paraphrased,
renumbered or silently repaired. Empty evidence is retained as explicit uncertainty
with the existing unverified/human-review status. Quote-location checks do not
verify the meaning of an interpretation or establish literature-wide novelty.

## Precise diagnostics without response contents

Failures save bounded `validation_diagnostics` and `validation_context` metadata:

```json
{
  "path": "$.limitations[1].evidence[0].quote",
  "category": "max_length",
  "expected": {"type": "string", "nonempty": true, "max_characters": 300},
  "actual_type": "string",
  "character_count": 351
}
```

Other categories identify missing/unexpected fields, empty strings, wrong types,
array/word bounds, duplicate keys, invalid classifications, malformed JSON,
incomplete provider finishes, bad pages and unlocated quotes. Paths use only known
schema field names and indices; unexpected provider key names are not echoed.
At most 64 diagnostics are retained. Context records requested model, request
profile, contract and an allowlisted provider finish reason. Counts/types never
include the offending string, quotation, complete PDF text or API key. Historical
events keep their original diagnostics; no speculative paths are added to them.

Raw rejected response preservation is **not enabled**. A future opt-in mechanism
could retain at most one bounded private untrusted response for an explicitly
approved diagnostic run, with credential-echo rejection, a hash manifest and a
researcher-selected retention/deletion policy. That would require separate consent
and implementation. It must never promote an invalid response into trusted caches
or reports. Existing successful-response research caches are unchanged.

## Versioning and use

V2 remains the compatibility default for historical scope/key reconstruction and
explicit resumption. V3 must be selected for the repaired live test:

```powershell
$python = "$env:LOCALAPPDATA/venvs/research-gap-discovery/Scripts/python.exe"
$env:PYTHONPATH = 'src'
$pilot = 'pilot-d5a6472d7ce14dd28f66a8659dda08af'
& $python -m research.pilot_cli preview --pilot-id $pilot --stage analysis --available-only --analysis-contract individual-paper-v3
```

The preview is read-only. V3 prompt/schema changes produce new checkpoint version
names, HTTP request hashes and approval fingerprints. V2/V3 caches never substitute
for each other; compatible saved work within either version remains reusable.
No existing pilot record, result, ledger or receipt is migrated or rewritten.

The frozen five-paper pilot currently has two available verified papers. Its
existing analysis workflow has no separately scoped single-paper selector. The
smallest compatible new preview therefore contains Perazzo/Dameri and Bai/Zhao:
two segments, no consolidation and a ceiling of two HTTP attempts. No selection
change or new source-filter mechanism was introduced just to reduce this test.

After separate consent to submit these source texts and provision of a **new**
matching approval/allowance, execution uses:

```powershell
& $python -m research.pilot_cli analyze --pilot-id $pilot --available-only --analysis-contract individual-paper-v3 --approval data/NEW-APPROVAL/approval.json --ledger data/NEW-APPROVAL/allowance.json --env-file .env --execute
```

The first paper is fully parsed and source-validated before a second request.
Any provider, field or citation failure stops the v3 batch before the next paper.
Its receipt remains spent; no retry or fallback occurs. Successful analyses remain
provisional and reusable. Missing papers still block V5 synthesis. Continue using
the same explicit v3 flag for subsequent compatible pilot previews and operations.

Offline tests:

```powershell
$env:PYTHONPATH = 'src;tests'
& $python -m unittest test_analysis_validation -v
& $python -m unittest discover -s tests -v
```

The new fixtures cover the historical failure conditions, private-content/credential
protection, strict source citations, no invalid cache promotion, batch stop rules,
read-only previews, version separation and compatible checkpoint recovery. They
do not establish real model reliability; the next separately authorized run is
needed to evaluate that. No live request is part of this repair.

## V4: concise quotations and conservative local recovery

The subsequent v3 Perazzo request returned HTTP 200 / STOP but failed at
`$.main_findings[1].evidence[0].quote`: 307 characters against the unchanged
300-character limit. The batch stopped before Bai/Zhao. The original receipt and
1/2 allowance remain unchanged; the unused balance does not authorize a changed
request. The rejected body was not retained and cannot be recovered retrospectively.

`individual-paper-v4` is a **new individual-paper contract**, distinct from the
historical V4 cross-paper synthesis. V2/v3 prompts, request bodies and namespaces
remain intact. Its prompt targets 100–180 characters per quotation, shorter where
appropriate, with a hard maximum of 300 characters and 50 words. It asks for short,
complete verbatim support, intact qualifications and original physical pages,
without paraphrasing, invented support, joined passages or inserted ellipses.
Unsupported interpretations must use empty evidence arrays.

`analysis.quote_recovery` runs before rejecting a v4 response solely for overlong
quotations. It first requires every structural error to be a quotation's character
limit, then checks the **entire original quote as a literal substring of the cited
page fragment**. It never searches other pages or joins separate fragments.
Automatic shortening is limited to:

- Removing surrounding whitespace, retaining every word and punctuation mark.
- Keeping one copy of an exactly repeated complete sentence, retaining all distinct
  wording and qualifications. The entire quote must consist of 2–4 identical
  sentences; approximate repetitions or additional sentences are rejected.

These rules deliberately do not attempt general semantic entailment. Python
cannot reliably decide whether deleting a distinct sentence or clause preserves
support for a claim. Such cuts, arbitrary word truncation, qualifiers near the
end, unknown wording, wrong pages, other schema errors, >50-word quotations and
originals over 1,200 characters remain failures for researcher review. The historical
307-character response is unavailable; we cannot assert this rule would accept it.

Both original and shortened text must match the same supplied fragment literally;
the retained version then passes the unchanged response and citation validators.
Ordinary citations retain the existing whitespace-normalized location checks.
Any remaining failure discards all proposed corrections, prevents trusted caching
and checkpoint creation, and stops the batch. No retry or new provider call is
introduced. Neither claim wording nor page references change.

Accepted checkpoints and analyses retain a bounded `quote_recovery_audit` with
method, rationale, original/retained character counts and SHA-256 digests, physical
page and extraction offsets. Parent checkpoint lineage and analysis audits bind
these to the exact PDF hash and extraction version. Original wording is retrievable
from the immutable extraction using these offsets; the audit logs no quotations,
full documents, rejected response bodies or credentials. Corrections produce a
visible analysis warning. Existing successful-response caches preserve provider
wording and are revalidated through the same recovery rules on reuse. No historical
cache, source record or finding is rewritten.

All results remain provisional, with researcher approval and literature verification
pending. Literal matching proves text location, not academic truth or semantic
support; human review remains necessary even for unchanged quotations.

Prepare the new exact scope offline:

```powershell
& $python -m research.pilot_cli preview --pilot-id $pilot --stage analysis --available-only --analysis-contract individual-paper-v4
```

The existing available-only workflow still has two ready papers and no separately
scoped single-paper selector. Its smallest compatible preview therefore includes
Perazzo/Dameri and Bai/Zhao, one segment each and no consolidation: at most two
attempts, stopping on the first failure. A new matching approval/allowance and source
sharing consent are required. This repair creates neither and executes no requests.
The full frozen five-paper selection remains required for V5 synthesis.

Run the synthetic recovery fixtures with
`python -m unittest test_quote_recovery test_analysis_validation -v`, followed by
the complete Python regression suite above. Fixtures cover 180/299/300 characters,
recoverable/unrecoverable 307-character quotes, qualifications, source/page errors,
immutable originals, audited checkpoint/cache reuse, strict version separation,
and failure-before-second-request behavior. No real model reliability is claimed.
