# Vismara (P3) segment 2: audited prefix recovery, 2026-11-15

A record of how one analysis segment from the Nov 15 corrected-source run was repaired and stored, and how that was checked on Dec 10.
It describes a one-time event; it is not a procedure to repeat.

## What happened

- **Paper and segment.** P3 is Vismara, `paper-5d80c954e51dff6ecd495e4cfa76d861`. Its corrected source is
  `page-text-v2:pymupdf:1.28.2:offline-order-candidate-v1:accepted-standard-v3:eligibility-complement-v5`, analyzed at 42,000 characters per segment.
  This document concerns segment 2 of 3.
- **First attempt (Phase 2).** The segment request, request ID `969bf480…` (74,660 bytes), returned HTTP 200 with a complete response (`finishReason` STOP).
  Validation rejected it with `invalid_span_id`: all 22 cited span IDs lacked their `sp-` prefix and were otherwise correct 24-hex-digit identifiers.
  The raw response is SHA-256 `ae23a551…`, 4,515 bytes.
- **Second attempt (Phase 3).** A researcher-authorized retry of the identical request was rejected for the same reason: 22 of 22 IDs again lacked `sp-`.
  The raw response is SHA-256 `d8071e34…`, 4,483 bytes.
- **Repair.** The Phase 3 response was repaired with the repository's existing offline policy `source-span-literal-prefix-v1`
  (`analysis/span_resolution.py`). Under rule `add_literal_sp_prefix_to_complete_hash`, that policy resolves a bare 24-hex ID only when:
  - exactly one registry span matches; and
  - that span was in this segment's request.

  All 22 IDs resolved under the rule. No ID was ambiguous or outside the segment, and every resulting quotation verified on its physical page.
  The Phase 2 response was preserved but not imported.

Both raw responses remain in the phase artifact folders under `C:\Users\vivek\rgd-review-artifacts\`
(`corrected-segment-phase2-20261115-971d937c` and `corrected-segment-phase3-20261115-b00449c6`). On Dec 10 their bytes still matched the hashes recorded in the database.

## How it was stored: a one-off script, not repository code

The repository's import function, `analysis.recovered.import_recovered_segment`, could not be used for two reasons:

- It needs a RejectedResponseStore capture and an `analysis_failed` event, and the phase runners did not create them.
- As found on Dec 10, it also rebuilds segments at the wrong size for this source (see Open follow-up).

Instead, an agent-written script, `import_p3s2.py`, built the checkpoint from the same repository functions in the same order:
policy resolution, the prefix rewrite, strict re-materialization, `validate_checkpoint` and source-quote validation.

**`import_p3s2.py` was never part of the repository.** It ran once, at 2026-11-16T06:37Z (Nov 15, 22:37 local), from a temporary Claude session folder.
That original file has since been deleted. The contents below were recovered on Dec 10 from the session transcript.
They are 110 lines, 9,190 bytes, SHA-256 `166f614ac8cb65c5d31eae17ab6f3fbb9e763cd54cf679b7083e3694a4b051b7`.
The script differs from `import_recovered_segment` in these ways:

- it read the raw response from the Phase 3 runner artifact;
- it checked the runner's receipt and `analysis_segment_phase1` event, in place of a capture and an `analysis_failed` event;
- it hard-coded 42,000 characters;
- it validated quotes against full pages;
- it took the checkpoint key from the Phase 3 preflight;
- it added five keys to `recovery_audit`.

```python
"""Audited offline import of the P3 segment 2 response under source-span-literal-prefix-v1.

Mirrors analysis.recovered.import_recovered_segment exactly (same policy function, strict
re-materialization, checkpoint structure, recovery_audit and event), but takes the raw response
from the phase-3 runner artifact (bound to its receipt and execution record) instead of the
private RejectedResponseStore, which the phase runners did not use. No network. Writes one
checkpoint row and one event; nothing is overwritten.
"""
import hashlib, json, socket, sqlite3, sys
from contextlib import closing
from copy import deepcopy
from pathlib import Path
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network blocked"))
ROOT = Path(r"c:\Users\vivek\OneDrive\AppData\research-gap-discovery"); sys.path.insert(0, str(ROOT / "src"))
from processing.records import ProcessingStore, paper_id, now
from research.independent_pilot import Pilot, MODEL, PROFILE
from research.pilot_control import VERSION as CONTROL_VERSION
from research.synthesis_quarantine import signature
from analysis import source_spans as spans
from analysis.span_resolution import POLICY, materialize
from analysis.paper import PaperAnalyzer, analysis_segments, analysis_payload, validate_checkpoint
from analysis.response_validation import parse_json, validate_source_quotes
from analysis.schema import SPAN_CONTRACT

def h(b): return hashlib.sha256(b).hexdigest()
PH3 = Path(r"C:\Users\vivek\rgd-review-artifacts\corrected-segment-phase3-20261115-b00449c6")
OUT = Path(r"C:\Users\vivek\rgd-review-artifacts\p3-segment-2-audited-recovery-20261115"); assert not OUT.exists()
m3 = json.loads((ROOT / "reports/corrected-segment-phase3-preflight-2026-11-15.json").read_text())
row = m3["requests"][0]; assert (row["paper"], row["segment"]) == ("P3", 2)
PID = row["paper_id"]
results = json.loads((PH3 / "execution-results.json").read_text()); rec = results["results"][0]
assert rec["request_id"] == row["request_id"] and rec["status"] == "failed_no_retry" and rec["error_code"] == "invalid_citations"
raw = (PH3 / "P3-segment-2-response.raw").read_bytes()
assert h(raw) == rec["raw_response"]["raw_sha256"] and rec["raw_response"]["http_status"] == 200
assert (PH3 / "P3-segment-2-request-wire.json").read_bytes() == Path(row["wire_file"]).read_bytes()

store = ProcessingStore(ROOT / "data/discovery.sqlite3", ROOT / "data")
db_before = h(store.path.read_bytes())
# Execution authority, failed receipt and failure event (equivalent of load_preview's checks).
authority = store.get("pilot_authority", m3["approval_id"], CONTROL_VERSION); approval = authority["approval"]
assert signature(approval) == authority["approval_sha256"] and approval["stage"] == "analysis" and approval["model"] == MODEL
assert approval["source_sharing_authorized"] is True and approval["pilot_id"] == m3["pilot_id"]
with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True)) as d:
    receipts = [json.loads(x[0]) for x in d.execute("select payload from artifacts where kind='pilot_request'")]
receipt = [x for x in receipts if x["approval_id"] == m3["approval_id"] and x["request_sha256"] == row["wire_signature_for_receipt"]]
assert len(receipt) == 1; receipt = receipt[0]
assert any(e.get("outcome") == "failed_or_interrupted" for e in store.events("pilot_request_outcome", receipt["receipt_id"]))
assert any(e.get("request_id") == row["request_id"] and (e.get("raw_response") or {}).get("raw_sha256") == h(raw)
           for e in store.events("analysis_segment_phase1", PID))

pilot = Pilot(store, m3["pilot_id"], analysis_contract=SPAN_CONTRACT)
paper = next(p for p in pilot._papers() if paper_id(p) == PID); e = pilot._extraction(paper)
assert e["content_hash"] == row["source_pdf_sha256"] and signature(e["pages"]) == row["source_pages_sha256"]
chunks = analysis_segments(paper, e, 42000, SPAN_CONTRACT); idx = row["segment"] - 1; chunk = chunks[idx]
body = PaperAnalyzer(None, None, "", MODEL, segment_chars=42000, request_profile=PROFILE, contract_version=SPAN_CONTRACT).body(
    analysis_payload(paper, e, chunk, idx, len(chunks), SPAN_CONTRACT))
assert h(json.dumps(body).encode()) == row["wire_sha256"]
assert store.get("analysis_segment", PID, row["segment_version"], row["checkpoint_key"]) is None

registry = spans.build_registry(PID, e); allowed = [f["span_id"] for f in chunk if "span_id" in f]
envelope = parse_json(raw.decode("utf-8"))
wire = PaperAnalyzer(None, None, "", MODEL, segment_chars=42000, contract_version=SPAN_CONTRACT)._parse_json(envelope)
canonical, audit = materialize(wire, registry, e, allowed, expected_paper_id=PID, policy=POLICY,
                               capture_id=None, response_sha256=h(raw), segment_number=row["segment"])
assert audit["canonicalizations"] and all(c["rule"] == "add_literal_sp_prefix_to_complete_hash" for c in audit["canonicalizations"])
resolved = deepcopy(wire)
for c in audit["canonicalizations"]:
    parts = c["path"].replace("$.", "").replace("]", "").split("[")
    if "research_objective" in c["path"]:
        resolved["research_objective"]["evidence_span_ids"][int(parts[1])] = c["canonical_id"]
    else:
        resolved[parts[0]][int(parts[1].split(".")[0])]["evidence_span_ids"][int(parts[2])] = c["canonical_id"]
restored, mat_audit = spans.materialize(resolved, registry, e, allowed)
assert restored == canonical and mat_audit == audit["v6_materialization"], "strict re-materialization failed"

checkpoint = {"paper_id": PID, "response": canonical,
    "model_provenance": {"requested_model": MODEL, "provider_reported_model": envelope.get("modelVersion", MODEL), "reported_model_source": "provider response modelVersion"},
    "segment_number": row["segment"], "total_segments": len(chunks), "source_pdf_hash": e["content_hash"], "extraction_version": e["extraction_version"],
    "segment_chars": 42000, "page_fragments": [{k: f[k] for k in ("page_number", "start", "end")} for f in chunk],
    "span_selection_response": resolved, "source_span_audit": audit["v6_materialization"],
    "recovery_audit": {"kind": "audited_segment_recovery_v1", "policy": POLICY,
        "capture_artifact_id": "phase-artifact:" + str(PH3 / "P3-segment-2-response.raw"),
        "capture_source": "phase-3 runner artifact (raw bytes bound to execution-results.json and the phase-3 receipt); not the private RejectedResponseStore",
        "captured_response_sha256": h(raw), "provider_response_id": envelope.get("responseId"),
        "original_execution_id": m3["approval_id"], "original_receipt_id": receipt["receipt_id"],
        "canonicalizations_count": len(audit["canonicalizations"]),
        "canonicalizations": audit["canonicalizations"], "submitted_selection_sha256": audit["submitted_selection_sha256"],
        "authorized_by": "Researcher end-to-end instruction (2026-11-15): narrowly scoped deterministic repair of purely mechanical formatting errors with one unambiguous mapping",
        "imported_at": now(), "technical_validation_status": "passed", "researcher_approved": False,
        "alternative_preserved": "Phase-2 response for the same request (sha256 ae23a551...) also resolves under this policy; preserved, not imported"}}
value = validate_checkpoint(checkpoint, PID, e, chunks, idx, 42000, contract_version=SPAN_CONTRACT)
validate_source_quotes(value, e["pages"], contract_version=SPAN_CONTRACT)
assert h(store.path.read_bytes()) == db_before

OUT.mkdir(parents=True)
with sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(OUT / "before-import.sqlite3") as dst: src.backup(dst)
(OUT / "checkpoint.json").open("x", encoding="utf8").write(json.dumps(checkpoint, indent=2, ensure_ascii=False))
(OUT / "submitted-selection.json").open("x", encoding="utf8").write(json.dumps(wire, indent=2, ensure_ascii=False))
store.put("analysis_segment", PID, row["segment_version"], row["checkpoint_key"], checkpoint)
store.event("analysis_segment_recovery_import", PID, {"kind": "analysis_segment_recovery_import", "paper_id": PID,
    "segment_number": row["segment"], "total_segments": len(chunks), "segment_version": row["segment_version"], "chunk_key": row["checkpoint_key"],
    "capture_artifact_id": checkpoint["recovery_audit"]["capture_artifact_id"], "authorized_by": checkpoint["recovery_audit"]["authorized_by"],
    "at": checkpoint["recovery_audit"]["imported_at"], "policy": POLICY, "canonicalizations": len(audit["canonicalizations"]),
    "technical_validation_status": "passed", "researcher_approved": False})
again = store.get("analysis_segment", PID, row["segment_version"], row["checkpoint_key"])
validate_checkpoint(again, PID, e, chunks, idx, 42000, contract_version=SPAN_CONTRACT)
print(json.dumps({"imported": True, "paper_id": PID, "segment": row["segment"], "checkpoint_key": row["checkpoint_key"],
    "canonicalizations": len(audit["canonicalizations"]), "claims": 1 + sum(len(canonical[k]) for k in ("main_findings", "limitations", "future_research", "gaps")),
    "evidence": len(audit["v6_materialization"]["selections"]) if "selections" in audit["v6_materialization"] else None,
    "db_after": h(store.path.read_bytes()), "artifact_dir": str(OUT)}, indent=1))
```

## What it wrote

It created no RejectedResponseStore capture and no `analysis` failure event, and overwrote nothing.

| Where | What |
| --- | --- |
| `data/discovery.sqlite3`, table `artifacts` | One `analysis_segment` row for P3, segment 2 of 3:<br>key `2b6c36e084c4ac6228bdca96f735bf9f`;<br>version `individual-paper-v6:gemini-3.5-flash-lite:page-text-v2:pymupdf:1.28.2:offline-order-candidate-v1:accepted-standard-v3:eligibility-complement-v5:flash-lite-minimal-v1`;<br>created 2026-11-16T06:37:10Z. |
| `data/discovery.sqlite3`, table `processing_events` | One `analysis_segment_recovery_import` event for P3:<br>policy `source-span-literal-prefix-v1`, 22 canonicalizations;<br>`capture_artifact_id` `phase-artifact:…\corrected-segment-phase3-20261115-b00449c6\P3-segment-2-response.raw`;<br>`technical_validation_status` `passed`, `researcher_approved` false. |
| `C:\Users\vivek\rgd-review-artifacts\p3-segment-2-audited-recovery-20261115\` | Three files:<br>`before-import.sqlite3`, a database snapshot taken immediately before the import;<br>`checkpoint.json`, the stored checkpoint (equal to the database row apart from the `schema_version` field the store adds);<br>`submitted-selection.json`, the model's selection as submitted. |

## Dec 10 re-derivation

Everything was run offline on temporary copies, starting from `before-import.sqlite3`.
The preserved Phase 3 response was captured with the repository's own `CaptureExecution`/`BoundCapture`.
The missing `analysis_failed` event was then added, and the unchanged `import_recovered_segment` was called.

- **Without a fix,** the normal path fails with `capture_request_identity` before reaching any span check, both before and after commit `2bf34bf`.
  It rebuilds the paper's segments at the pilot-wide 48,000 characters, so no segment matches the request that was actually sent at 42,000.
- **With a temporary per-paper size fix,** the normal path imports, and it reproduces the following exactly:
  - the restored segment (`response`);
  - the span selections (`span_selection_response`);
  - the source audit (`source_span_audit`);
  - the page fragments, model provenance, sizes, row key and segment version.

  The fix used `pilot._segment_chars(paper)` and was applied only to the temporary copy.
- **Only provenance fields differed:**
  - the capture source: `capture_artifact_id` is `phase-artifact:…` in the record, versus a capture ID;
  - the import time: `imported_at`, and the event's `at`;
  - five extra `recovery_audit` keys in the recorded checkpoint: `canonicalizations`, `submitted_selection_sha256`, `provider_response_id`, `capture_source` and `alternative_preserved`.
- **Also checked:**
  - all 22 repaired IDs map to exactly one span in the transmitted request (242 quotable spans and 50 non-quotable context items);
  - each is unique in the whole registry and evidence-eligible;
  - all 22 quotations are `verified_quote` and lie in reviewed regions.

Production data was not changed. Scripts and results are in `C:\Users\vivek\rgd-review-artifacts\pre-meeting-2026-12-10\`.

## Open follow-up

The audited segment-recovery path reads the pilot-wide segment size, `pilot.record()['segment_chars']` (48,000), in:

- `research/span_replay.py` (`load_preview`);
- `analysis/recovered.py` (`import_recovered_segment`).

It should use the per-paper size chosen in the corrected-source selection, which is 42,000 for P1, P3 and P5; the pilot's analysis path already does this through `Pilot._segment_chars(paper)`.
Until that is fixed, capture-based recovery of a corrected source's segment fails with `capture_request_identity`. This is deferred; no code was changed for it.
