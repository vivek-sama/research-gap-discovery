"""Offline, versioned review of actual saved segment outputs; no API clients."""

from contextlib import closing
from copy import deepcopy
from difflib import SequenceMatcher
import json
import re
import sqlite3
from uuid import uuid4

from .consolidation import ROLES, make_catalog, restore_claim
from .evidence import FIELD_CLAIM, compact, validate_claim, validate_gap
from .model_provenance import response_model
from .paper import MAX_SEGMENTS, segments, analysis_segments, analysis_keys, validate_checkpoint, checkpoint_version_parts
from .schema import validate_response, source_contract, QUOTATION_CONTRACT, LONG_QUOTE_CONTRACTS, SPAN_CONTRACT
from .status import REVIEWED_STATUS, EXTERNAL_REVIEWED_STATUS
from processing.records import ProcessingError, digest, now, stable_id, paper_from_dict


REVIEW_VERSION = "segment-researcher-review-v1"
STOP = set("a an the how does do is are to of in on for and or with using proposed framework ai artificial intelligence venture capital private equity investment investments study paper".split())


def artifact_rows(store, kind, ident):
    with closing(sqlite3.connect(store.path)) as db:
        rows = db.execute("SELECT version,content_hash,created,payload FROM artifacts WHERE kind=? AND paper_id=? ORDER BY created, rowid", (kind, ident)).fetchall()
    return [{"version": v, "key": k, "created_at": created, "record": json.loads(raw)} for v, k, created, raw in rows]


def cached_models(store):
    """Match successful cached responses to checkpoints without changing either."""
    result = {}
    with closing(sqlite3.connect(store.path)) as db:
        rows = db.execute("SELECT payload FROM cache").fetchall()
    for (raw,) in rows:
        try:
            response = json.loads(raw)
            model = response_model(response)
            candidate = response["candidates"][0]
            if not model or candidate.get("finishReason") != "STOP":
                continue
            value = json.loads("".join(p["text"] for p in candidate["content"]["parts"] if "text" in p and not p.get("thought")))
            validate_response(value)
            result.setdefault(stable_id(value), set()).add(model)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, ProcessingError):
            continue
    return result


def duplicate_hints(claims):
    """Conservative wording hints; never merge or approve questions automatically."""
    gaps = [c for c in claims if c["role"] == "gaps"]
    hints = []
    for index, a in enumerate(gaps):
        for b in gaps[index + 1:]:
            left = " ".join(re.findall(r"\w+", a["original"]["question"].casefold()))
            right = " ".join(re.findall(r"\w+", b["original"]["question"].casefold()))
            la, lb = set(left.split()) - STOP, set(right.split()) - STOP
            overlap = len(la & lb) / max(1, len(la | lb))
            similarity = SequenceMatcher(None, left, right, autojunk=False).ratio()
            if left == right or (len(la & lb) >= 4 and (similarity >= 0.78 or overlap >= 0.65)):
                hints.append({"claim_ids": [a["claim_id"], b["claim_id"]],
                              "type": "exact_wording" if left == right else "possible_wording_overlap",
                              "action": "Researcher comparison required; original attributions remain separate."})
    return hints


def prepare_review(store, ident, *, segment_chars=48000, source_version=None):
    from .recovered import load_source,VERSION as RECOVERED_VERSION
    if source_version is None or source_version==RECOVERED_VERSION:
        recovered=load_source(store,ident)
        if recovered:return recovered
    from .external import external_source
    external = external_source(store, ident)
    if external and source_version is None:
        return external
    if type(segment_chars) is not int or not 1000 <= segment_chars <= 96000:
        raise ProcessingError("Segment size must match the saved analysis and be between 1,000 and 96,000 characters.")
    acquired = store.get("acquisition", ident)
    if not acquired:
        raise ProcessingError("No acquired PDF metadata exists for this paper.")
    path = store.local_path(acquired["pdf_path"])
    if not path.is_file() or path.stat().st_size > 30 * 1024 * 1024 or digest(path.read_bytes()) != acquired["content_hash"]:
        raise ProcessingError("PDF is missing or changed; reimport it before reviewing its segment results.")
    rows = artifact_rows(store, "analysis_segment", ident)
    versions = list(dict.fromkeys(row["version"] for row in reversed(rows)))
    matches = []
    model_lookup = cached_models(store)
    for version in versions:
        if source_version and source_version != version:
            continue
        try:
            prompt, requested, extraction_version, request_profile = checkpoint_version_parts(version)
        except ProcessingError:
            continue
        extraction = store.get("extraction", ident, version=extraction_version, content_hash=acquired["content_hash"])
        if not extraction:
            continue
        chunks = analysis_segments(paper_from_dict(acquired["paper"]),extraction,segment_chars,prompt)
        source_text = [{"page_number": p["page_number"], "text": p["text"]} for p in extraction["pages"]]
        key = stable_id(acquired["content_hash"], source_text, acquired["paper"]["title"], extraction["analysis_scope"], segment_chars, MAX_SEGMENTS)
        if prompt==SPAN_CONTRACT:
            _,_,key=analysis_keys(paper_from_dict(acquired["paper"]),extraction,chunks,segment_chars,requested,request_profile,contract_version=prompt)
        by_key = {row["key"]: row for row in rows if row["version"] == version}
        selected = []
        for index, chunk in enumerate(chunks):
            checkpoint_key = stable_id(key, index, chunk)
            if checkpoint_key not in by_key:
                continue
            row = by_key[checkpoint_key]
            original = (validate_checkpoint(row["record"],ident,extraction,chunks,index,segment_chars,contract_version=prompt) if prompt==SPAN_CONTRACT else
                validate_response(row["record"]["response"],contract_version=source_contract({"prompt_version":prompt})))
            reported = set(model_lookup.get(stable_id(original), set()))
            recorded_model = row["record"].get("model_provenance", {}).get("provider_reported_model")
            if recorded_model:
                reported.add(recorded_model)
            selected.append({"segment_number": index + 1, "checkpoint_key": checkpoint_key,
                "checkpoint_version": version, "checkpoint_created_at": row["created_at"],
                "response_digest": stable_id(original), "original_response": deepcopy(original),
                "page_fragments": [{k: f[k] for k in ("page_number", "start", "end")} for f in chunk],
                "requested_model": requested, "provider_reported_models": sorted(reported),
                "prompt_version": prompt, "extraction_version": extraction_version,
                **({"span_selection_response":deepcopy(row["record"]["span_selection_response"]),"source_span_audit":deepcopy(row["record"]["source_span_audit"])} if prompt==SPAN_CONTRACT else {})})
        if selected:
            matches.append((version, extraction, selected, len(chunks)))
    if len(matches) > 1:
        raise ProcessingError("Several checkpoint versions match this PDF; select --source-version explicitly.")
    if not matches:
        extraction = store.get("extraction", ident, content_hash=acquired["content_hash"]) or {}
        return {"paper_id": ident, "paper": acquired["paper"], "status": "no_segment_results", "claims": [],
                "original_segments": [], "warnings": ["No matching segment checkpoints. No findings were manufactured."],
                "extraction_version": extraction.get("extraction_version"), "extraction_status": extraction.get("status"),
                "extraction_quality": extraction.get("quality", {}), "original_ai_analysis_status": "no_matching_segment_results",
                "extraction_warnings": extraction.get("warnings", []),
                "content_hash": acquired["content_hash"], "pdf_path": acquired["pdf_path"]}
    version, extraction, saved, total = matches[0]
    contract = source_contract({"source_checkpoint_version":version})
    bundle_id = "segment-review-" + stable_id(ident, acquired["content_hash"], version, segment_chars,
                                                [(s["checkpoint_key"], s["response_digest"]) for s in saved])
    # Keep complete original claims separate when a union would exceed the paper
    # schema's three-passage bound. The review must remain available in that case.
    catalog = make_catalog([s["original_response"] for s in saved],contract_version=contract)
    for cid, value in list(catalog["claims"].items()):
        if len(value["evidence_ids"]) <= 3:
            continue
        del catalog["claims"][cid]
        for number in value["segments"]:
            one = make_catalog([saved[number - 1]["original_response"]],contract_version=contract)
            for single_id, single in one["claims"].items():
                if single["role"] != value["role"] or any(single.get(k) != v for k, v in value.items() if k not in {"evidence_ids", "segments"}):
                    continue
                single = deepcopy(single)
                single["evidence_ids"] = ["split-" + stable_id(number, e) for e in single["evidence_ids"]]
                catalog["evidence"].update({"split-" + stable_id(number, eid): e for eid, e in one["evidence"].items()})
                single["segments"] = [number]
                catalog["claims"][cid + "-" + str(number) + "-" + single_id] = single
    claims = []
    for cid, value in catalog["claims"].items():
        original = restore_claim(cid, value["role"], catalog)
        checked = validate_gap(original, extraction["pages"], ident, acquired["content_hash"],contract_version=contract) if value["role"] == "gaps" else validate_claim(original, extraction["pages"], ident, acquired["content_hash"],contract_version=contract)
        sources = [saved[n - 1] for n in value["segments"]]
        claims.append({"claim_id": "claim-" + stable_id(bundle_id, cid), "role": value["role"],
            "original": original, "source_segments": [s["segment_number"] for s in sources],
            "checkpoint_keys": [s["checkpoint_key"] for s in sources], "validated": checked,
            "review_status": "provisional"})
    evidence_pages = sorted({e["page_number"] for claim in claims for e in claim["original"]["evidence"]})
    analysis_key = stable_id(acquired["content_hash"], [{"page_number": p["page_number"], "text": p["text"]} for p in extraction["pages"]],
                             acquired["paper"]["title"], extraction["analysis_scope"], segment_chars, MAX_SEGMENTS)
    if contract==SPAN_CONTRACT:
        _,_,analysis_key=analysis_keys(paper_from_dict(acquired["paper"]),extraction,
            analysis_segments(paper_from_dict(acquired["paper"]),extraction,segment_chars,contract),segment_chars,
            saved[0]["requested_model"],checkpoint_version_parts(version)[3],contract_version=contract)
    completed = any(row["key"] == analysis_key and row["record"].get("status") == "analyzed"
                    and row["record"].get("content_hash") == acquired["content_hash"]
                    and row["record"].get("extraction_version") == extraction["extraction_version"]
                    and row["record"].get("model") == saved[0]["requested_model"]
                    and row["record"].get("segments") == total
                    for row in artifact_rows(store, "analysis", ident))
    bundle = {"review_source_id": bundle_id, "paper_id": ident, "paper": acquired["paper"], "status": "provisional_segment_results",
        "review_version": REVIEW_VERSION, "created_at": now(), "content_hash": acquired["content_hash"], "pdf_path": acquired["pdf_path"],
        "extraction_version": extraction["extraction_version"], "extraction_status": extraction["status"], "extraction_quality": extraction.get("quality", {}),
        "extraction_text_digest": stable_id(extraction["pages"]),
        "source_checkpoint_version": version, "segment_chars": segment_chars, "expected_segments": total,
        "saved_segments": len(saved), "all_segments_present": len(saved) == total,
        "original_segments": saved, "claims": claims, "duplicate_hints": duplicate_hints(claims),
        "evidence_pages": [p for p in extraction["pages"] if p["page_number"] in evidence_pages],
        "original_ai_analysis_status": "completed" if completed else "consolidation_incomplete",
        "warnings": ["Segment-derived interpretations are provisional until explicitly reviewed.",
                     "Quote-location checks do not establish author attribution, semantic validity or literature novelty.",
                     "A mechanical combination of segments is not a completed AI full-paper analysis.", *extraction.get("warnings", [])]}
    existing = store.get("segment_review_source", ident, REVIEW_VERSION, bundle_id)
    if existing:
        if existing["extraction_text_digest"] != bundle["extraction_text_digest"]:
            raise ProcessingError("Saved extraction changed since this source bundle was created; reimport it with a new extraction version.")
        return existing
    else:
        bundle = store.put("segment_review_source", ident, REVIEW_VERSION, bundle_id, bundle)
    return bundle


def draft_document(bundle):
    return {"review_source_id": bundle["review_source_id"], "paper_id": bundle["paper_id"], "reviewer": "",
        "finalize": False, "attestations": {"checked_pdf_identity": False, "checked_evidence_and_attribution": False,
                                            "understood_literature_verification_pending": False},
        "items": [{"source_claim_ids": [c["claim_id"]], "role": c["role"], "decision": "pending",
                   "approved": False, "proposed": deepcopy(c["original"]), "comment": ""} for c in bundle["claims"]]}


def _source_extraction(store, bundle):
    extraction = store.get("extraction", bundle["paper_id"], version=bundle["extraction_version"], content_hash=bundle["content_hash"])
    path = store.local_path(bundle["pdf_path"])
    if (not extraction or stable_id(extraction["pages"]) != bundle["extraction_text_digest"] or not path.is_file()
            or path.stat().st_size > 30 * 1024 * 1024 or digest(path.read_bytes()) != bundle["content_hash"]):
        raise ProcessingError("Original reviewed PDF/extraction is unavailable or changed; approval was not recorded.")
    return extraction


def apply_review(store, document, *, approve=False):
    """Import a draft; publication additionally requires explicit CLI and reviewer approval."""
    if type(approve) is not bool or not isinstance(document, dict) or not isinstance(document.get("paper_id"), str):
        raise ProcessingError("Review document is invalid.")
    ident, source_id = document["paper_id"], document.get("review_source_id")
    bundle = review_source(store, ident, source_id) if isinstance(source_id, str) else None
    if not bundle or bundle.get("review_source_id") != source_id:
        raise ProcessingError("Review does not match an original persisted source bundle.")
    extraction = _source_extraction(store, bundle)
    sources = {c["claim_id"]: c for c in bundle["claims"]}
    if not isinstance(document.get("items"), list) or len(document["items"]) > 100:
        raise ProcessingError("Review needs a bounded list of claim decisions.")
    validated_items, selected_ids = [], set()
    for item in document["items"]:
        if not isinstance(item, dict) or item.get("role") not in ROLES or item.get("decision") not in {"pending", "select", "reject"} or type(item.get("approved")) is not bool:
            raise ProcessingError("Claim role, decision or explicit approval is invalid.")
        ids = item.get("source_claim_ids")
        if not isinstance(ids, list) or not ids or len(ids) > 30 or any(not isinstance(cid, str) or cid not in sources for cid in ids):
            raise ProcessingError("Review cites an unknown original claim.")
        if len(ids) != len(set(ids)):
            raise ProcessingError("Original claim IDs must not be repeated within one consolidated item.")
        if any(sources[cid]["role"] != item["role"] for cid in ids):
            raise ProcessingError("Only claims with the same role can be consolidated.")
        comment = item.get("comment", "")
        if not isinstance(comment, str) or len(comment) > 3000 or (item["decision"] == "reject" and not comment.strip()):
            raise ProcessingError("Rejections require a reason; comments must be bounded text.")
        proposed = item.get("proposed")
        # Reuse the strict paper schema to validate each editable claim.
        validation_shape = {"research_objective": {"text": "not selected", "evidence": []},
                            "main_findings": [], "limitations": [], "future_research": [], "gaps": []}
        if item["role"] == "research_objective":
            validation_shape["research_objective"] = proposed
        else:
            validation_shape[item["role"]] = [proposed]
        validate_response(validation_shape,contract_version=source_contract(bundle))
        changed = len(ids) > 1 or proposed != sources[ids[0]]["original"]
        if changed and not comment.strip():
            raise ProcessingError("Edits, attribution changes and merged questions require a reviewer explanation.")
        checked = validate_gap(proposed, extraction["pages"], ident, bundle["content_hash"],contract_version=source_contract(bundle)) if item["role"] == "gaps" else validate_claim(proposed, extraction["pages"], ident, bundle["content_hash"],contract_version=source_contract(bundle))
        if bundle.get('provenance',{}).get('kind')=='audited_gemini_recovery':
            notes=[note for cid in ids for note in sources[cid].get('review_concerns',[])]
            checked['warnings']=list(dict.fromkeys([*checked['warnings'],*notes]))
        if item["decision"] == "select":
            if selected_ids.intersection(ids):
                raise ProcessingError("An original claim is selected twice; explicitly consolidate or deselect duplicates.")
            selected_ids.update(ids)
        validated_items.append({**deepcopy(item), "changed_from_model": changed, "validated": checked,
            "review_status": "approved_by_researcher" if approve and item["decision"] == "select" and item["approved"] else "provisional"})
    finalizing = approve and document.get("finalize") is True
    reviewer = document.get("reviewer", "")
    if not isinstance(reviewer, str) or len(reviewer) > 200:
        raise ProcessingError("Reviewer must be a bounded, self-identified name.")
    if approve and not finalizing:
        raise ProcessingError("Explicit approval also requires finalize=true in the review request.")
    chosen = {role: [i for i in validated_items if i["role"] == role and i["decision"] == "select"] for role in ROLES}
    if finalizing:
        if (not reviewer.strip() or not isinstance(document.get("attestations"), dict)
                or set(document["attestations"]) != set(draft_document(bundle)["attestations"])
                or not all(v is True for v in document["attestations"].values())):
            raise ProcessingError("Provide reviewer identity and explicitly confirm PDF identity, evidence/attribution and pending literature verification.")
        if len(chosen["research_objective"]) != 1 or len(chosen["gaps"]) > 3 or any(len(chosen[r]) > 8 for r in ROLES if r != "research_objective"):
            raise ProcessingError("Approval requires one objective, at most three gaps and bounded findings/limitations/future research.")
        questions = [compact(i["proposed"]["question"]).casefold() for i in chosen["gaps"]]
        if len(questions) != len(set(questions)):
            raise ProcessingError("Consolidate duplicate question wording before final approval.")
        for group in chosen.values():
            for item in group:
                passages = item["validated"]["evidence"]
                if not item["approved"] or not passages or any(e["validation_status"] != "verified_quote" for e in passages):
                    raise ProcessingError("Every selected claim requires explicit approval and passages located on the original PDF pages.")
                if FIELD_CLAIM.search(json.dumps(item["proposed"], ensure_ascii=False)):
                    raise ProcessingError("Unsupported field-wide absence/novelty claims cannot be approved as established conclusions.")
    revision_id = "review-revision-" + str(uuid4())
    timestamp = now()
    revision = {"revision_id": revision_id, "paper_id": ident, "review_source_id": source_id, "reviewer": reviewer.strip(),
                "created_at": timestamp, "approved": finalizing, "original_request": deepcopy(document), "items": validated_items}
    # Immutable per-import artifacts and append-only history; original model outputs are untouched.
    store.put("segment_review_draft", ident, REVIEW_VERSION, revision_id, revision)
    store.event("segment_review_history", ident, revision)
    if not finalizing:
        return {"status": "draft_saved", "revision": revision, "analysis": None}
    analysis = {"status": REVIEWED_STATUS, "analysis_id": "reviewed-analysis-" + stable_id(revision_id),
        "paper_id": ident, "paper": bundle["paper"], "content_hash": bundle["content_hash"],
        "extraction_version": bundle["extraction_version"], "extraction_status": bundle["extraction_status"],
        "extraction_quality": bundle["extraction_quality"], "analysis_scope": "researcher_reviewed_segments",
        "segment_coverage": {"saved": bundle["saved_segments"], "expected": bundle["expected_segments"], "all_present": bundle["all_segments_present"]},
        "full_text_available": bundle["extraction_status"] == "extracted", "source_review_id": source_id,
        "original_ai_analysis_status": bundle["original_ai_analysis_status"], "original_segments": bundle["original_segments"],
        "model": "researcher-reviewed saved segment outputs", "prompt_version": REVIEW_VERSION, "analysis_timestamp": timestamp,
        "researcher_review": {"approved": True, "reviewer": reviewer.strip(), "approved_at": timestamp,
                              "revision_id": revision_id, "attestations": deepcopy(document["attestations"]),
                              "identity_assurance": "Reviewer-supplied identity; no account authentication"},
        "literature_verification_status": "not_performed", "validation_status": "researcher_approved_quote_locations_rechecked",
        "warnings": ["Researcher-reviewed segment interpretations; not automatically completed AI full-paper consolidation.",
                     "Researcher approval does not establish literature novelty or independent benchmark accuracy."], "errors": []}
    if source_contract(bundle) in LONG_QUOTE_CONTRACTS:
        analysis["source_analysis_contract"] = source_contract(bundle)
    if bundle.get('provenance',{}).get('kind')=='audited_gemini_recovery':
        analysis.update(provenance=deepcopy(bundle['provenance']),review_concerns=deepcopy(bundle['review_concerns']),
            recovery_import_id=bundle['recovery_import_id'],analysis_scope='researcher_reviewed_recovered_analysis',
            model='researcher-reviewed recovered Gemini analysis',warnings=[*analysis['warnings'],*bundle['warnings']])
    if bundle.get("provenance", {}).get("kind") == "external_chatgpt_draft":
        analysis.update(status=EXTERNAL_REVIEWED_STATUS, analysis_scope="researcher_reviewed_external_draft",
                        model="external ChatGPT assistance; model identity not independently verified",
                        provenance=deepcopy(bundle["provenance"]),
                        original_external_record=deepcopy(bundle["original_external_record"]),
                        quarantined_claims=deepcopy(bundle["quarantined_claims"]),
                        warnings=["Human-reviewed external ChatGPT-assisted draft; not Gemini or completed automated analysis.",
                                  "Literature verification remains pending; researcher review does not establish novelty.",
                                  *bundle["warnings"]])
        analysis.pop("segment_coverage")
    for role, group in chosen.items():
        values = []
        for item in group:
            value = deepcopy(item["validated"])
            value["automated_validation_status"] = value["validation_status"]
            value["validation_status"] = "researcher_approved_quote_locations_rechecked"
            value["human_review_required"] = False
            value["researcher_approved"] = True
            if source_contract(bundle)==SPAN_CONTRACT:
                value["evidentiary_relevance"]="researcher_attested_support_not_independently_verified"
            value["source_claim_ids"] = item["source_claim_ids"]
            value["review_revision_id"] = revision_id
            value["review_notes"] = item["comment"]
            values.append(value)
        analysis[role] = values[0] if role == "research_objective" else values
    analysis["explicit_unanswered_questions"] = [g for g in analysis["gaps"] if g["kind"] == "explicit"]
    analysis["inferred_potential_questions"] = [g for g in analysis["gaps"] if g["kind"] == "inferred"]
    analysis = store.put("analysis_reviewed", ident, REVIEW_VERSION, revision_id, analysis)
    return {"status": analysis["status"], "revision": revision, "analysis": analysis}


def review_source(store, ident, source_id):
    """Resolve explicit external lineage or legacy checkpoints through one gate."""
    from .external import external_source
    if source_id.startswith('recovered-review-'):
        from .recovered import load_source
        return load_source(store,ident,source_id)
    if source_id.startswith("external-review-"):
        return external_source(store, ident, source_id)
    return store.get("segment_review_source", ident, REVIEW_VERSION, source_id)
