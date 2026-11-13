"""Offline external-draft sources. No model checkpoints or academic approvals."""

from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

from .evidence import validate_claim, validate_gap
from .schema import validate_response
from extraction.reader import inspect_pdf
from processing.records import ProcessingError, digest, now, paper_from_dict, paper_id, stable_id

EXTERNAL_VERSION = "external-chatgpt-review-v1"
EXTERNAL_SCHEMA = "research_gap_discovery_external_review_drafts_v1"
ORIGIN = "External ChatGPT-assisted draft; not Gemini or automated pipeline analysis"


def read_document(path):
    path = Path(path)
    if path.stat().st_size > 2_000_000:
        raise ProcessingError("External draft JSON exceeds the 2 MB limit.")
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise ProcessingError("Duplicate JSON keys are not allowed.")
            result[key] = value
        return result
    def invalid(value):
        raise ProcessingError("Non-finite JSON numbers are not allowed.")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=pairs, parse_constant=invalid)
    except (ValueError, RecursionError):
        raise ProcessingError("External input must be valid, bounded JSON.") from None


def validate_import(store, document, manifest, *, quarantine_invalid=False):
    """Validate the entire batch before writing; retain rejected claims unchanged."""
    from .review import REVIEW_VERSION, duplicate_hints
    if (not isinstance(document, dict) or document.get("schema") != EXTERNAL_SCHEMA
            or not isinstance(document.get("analysis_origin"), str)
            or "chatgpt" not in document["analysis_origin"].casefold()
            or not isinstance(document.get("state"), str) or not document["state"].startswith("DRAFT")
            or not isinstance(document.get("papers"), dict) or not 1 <= len(document["papers"]) <= 50):
        raise ProcessingError("Expected a bounded external ChatGPT DRAFT document with the supported schema.")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("papers"), list):
        raise ProcessingError("Provide the imported paper metadata manifest.")
    metadata = {paper_id(paper_from_dict(p)): paper_from_dict(p).to_dict() for p in manifest["papers"]}
    if len(metadata) != len(manifest["papers"]):
        raise ProcessingError("The paper manifest repeats a paper identity.")
    bundles, seen = [], set()
    for label, record in document["papers"].items():
        if not isinstance(record, dict):
            raise ProcessingError("Each external paper entry must be an object.")
        ident = record.get("paper_id")
        if not isinstance(ident, str) or ident not in metadata or ident in seen:
            raise ProcessingError("External paper ID is missing, repeated or absent from the manifest.")
        seen.add(ident)
        acquired = store.get("acquisition", ident)
        if not acquired or acquired.get("status") not in {"downloaded", "manually_imported"}:
            raise ProcessingError(f"{label}: no successful PDF acquisition.")
        source = paper_from_dict(acquired["paper"]).to_dict()
        if paper_id(paper_from_dict(source)) != ident or any(source.get(k) != metadata[ident].get(k) for k in ("title", "authors", "year", "doi", "source_urls")):
            raise ProcessingError(f"{label}: imported paper identity differs from the manifest.")
        path = store.local_path(acquired["pdf_path"])
        if not path.is_file() or path.stat().st_size > 30 * 1024 * 1024:
            raise ProcessingError(f"{label}: PDF is missing or excessive.")
        content = path.read_bytes()
        checksum = digest(content)
        if checksum != acquired.get("content_hash") or checksum != record.get("pdf_sha256"):
            raise ProcessingError(f"{label}: PDF SHA-256 does not match the draft and acquisition.")
        count, encrypted = inspect_pdf(content)
        extraction = store.get("extraction", ident, content_hash=checksum)
        if (not extraction or extraction.get("status") not in {"extracted", "partial"}
                or extraction.get("paper_id") != ident or extraction.get("content_hash") != checksum
                or paper_id(paper_from_dict(extraction["paper"])) != ident):
            raise ProcessingError(f"{label}: no matching successful extraction.")
        if record.get("extraction_version", extraction["extraction_version"]) != extraction["extraction_version"]:
            raise ProcessingError(f"{label}: requested extraction version does not match the imported record.")
        if (encrypted or type(record.get("pdf_pages")) is not int or record["pdf_pages"] != count
                or any(type(p.get("page_number")) is not int for p in extraction["pages"])
                or [p["page_number"] for p in extraction["pages"]] != list(range(1, count + 1))
                or extraction.get("quality", {}).get("total_pages") != count):
            raise ProcessingError(f"{label}: physical PDF page counts or mappings differ.")
        analysis = validate_response(record.get("analysis"))
        provenance = {"kind": "external_chatgpt_draft", "label": ORIGIN,
                      "declared_origin": document["analysis_origin"], "declared_state": document["state"],
                      "document_digest": stable_id(document), "entry_label": label,
                      "literature_verification_status": "not_performed"}
        bundle_id = "external-review-" + stable_id(ident, checksum, extraction["extraction_version"],
                                                   stable_id(extraction["pages"]), record, provenance)
        claims, rejected = [], []
        for role, values in analysis.items():
            for index, value in enumerate([values] if role == "research_objective" else values):
                checked = (validate_gap if role == "gaps" else validate_claim)(value, extraction["pages"], ident, checksum)
                claim = {"claim_id": "external-claim-" + stable_id(bundle_id, role, index), "role": role,
                         "original": deepcopy(value), "source_segments": [], "checkpoint_keys": [],
                         "source_location": f"papers.{label}.analysis.{role}[{index}]",
                         "validated": checked, "review_status": "provisional"}
                if not checked["evidence"] or any(e["validation_status"] != "verified_quote" for e in checked["evidence"]):
                    if not quarantine_invalid or role == "research_objective":
                        raise ProcessingError(f"{label}: {role}[{index}] has missing or mismatched evidence. No drafts imported.")
                    claim.update(review_status="quarantined_invalid_evidence", reason="Supporting quotation missing or not located on its stated physical page; excluded from selectable claims.")
                    rejected.append(claim)
                else:
                    claims.append(claim)
        bundle = {"review_source_id": bundle_id, "paper_id": ident, "paper": source,
                  "status": "external_draft", "review_version": REVIEW_VERSION, "created_at": now(),
                  "content_hash": checksum, "pdf_path": acquired["pdf_path"], "pdf_pages": count,
                  "extraction_version": extraction["extraction_version"], "extraction_status": extraction["status"],
                  "extraction_quality": extraction.get("quality", {}), "extraction_text_digest": stable_id(extraction["pages"]),
                  "provenance": provenance, "original_external_record": deepcopy(record),
                  "quarantined_claims": rejected, "claims": claims, "duplicate_hints": duplicate_hints(claims),
                  "original_segments": [], "saved_segments": 0, "expected_segments": 0, "all_segments_present": False,
                  "original_ai_analysis_status": "external_draft_not_pipeline_analysis",
                  "evidence_pages": [p for p in extraction["pages"] if any(e["page_number"] == p["page_number"] for c in claims for e in c["original"]["evidence"])],
                  "warnings": [ORIGIN, "Quotation matching does not validate meaning, author attribution or literature-wide novelty.",
                               "External cross-paper directions are retained as unvalidated input only; excluded from synthesis.",
                               *([f"{len(rejected)} claim(s) quarantined for invalid evidence; originals preserved."] if rejected else []),
                               *extraction.get("warnings", [])]}
        bundles.append(bundle)
    if seen != set(metadata):
        raise ProcessingError("Draft paper IDs must match the complete selected paper manifest.")
    return bundles


def persist_import(store, document, manifest, *, quarantine_invalid=False):
    """All-or-nothing, idempotent insertion; never replace existing artifacts."""
    # Revalidate at write time, including file identities. A single transaction
    # covers all immutable sources plus the original whole-document snapshot.
    bundles = validate_import(store, document, manifest, quarantine_invalid=quarantine_invalid)
    batch_id = "external-batch-" + stable_id(document, [(b["review_source_id"], len(b["quarantined_claims"])) for b in bundles])
    records = [("external_review_source", b["paper_id"], b["review_source_id"], b) for b in bundles]
    records.append(("external_review_import", batch_id, batch_id, {"paper_id": batch_id, "document": document, "manifest": manifest,
                    "source_ids": [b["review_source_id"] for b in bundles], "status": "external_draft", "created_at": now()}))
    with closing(sqlite3.connect(store.path)) as db, db:
        for kind, ident, key, payload in records:
            db.execute("INSERT OR IGNORE INTO artifacts VALUES (?,?,?,?,?,?)",
                       (kind, ident, EXTERNAL_VERSION, key, now(), json.dumps({"schema_version": 1, **payload}, ensure_ascii=False)))
    return bundles


def external_source(store, ident, source_id=None):
    bundle = store.get("external_review_source", ident, EXTERNAL_VERSION, source_id)
    if bundle:
        from .review import _source_extraction
        _source_extraction(store, bundle)
        acquired = store.get("acquisition", ident)
        if not acquired or acquired["content_hash"] != bundle["content_hash"] or acquired["paper"] != bundle["paper"]:
            raise ProcessingError("External review source no longer matches the current acquisition.")
    return bundle
