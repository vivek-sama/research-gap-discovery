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
