"""Validate quote locations, without claiming semantic or literature verification."""

import re
from .source_eligibility import quote_allowed

from processing.records import stable_id
from .schema import LEGACY_CONTRACT, QUOTATION_CONTRACT, LONG_QUOTE_CONTRACTS, SPAN_CONTRACT, quote_limit


FIELD_CLAIM = re.compile(r"\b(no (?:prior |previous |other )?(?:research|studies|study|literature)|never (?:been )?(?:studied|researched|addressed)|first (?:ever |study|paper)|entire (?:field|literature)|nobody has|no one has|globally novel)\b", re.I)
AUTHOR_LIMIT = re.compile(r"\b(limitations?|future|further research|cannot|unable|lack|restricted|uncertain|unanswered|remain|not (?:address|examine|consider|establish)|outside (?:the |our )?scope)\b", re.I)


def compact(text):
    return " ".join(text.split())


def _relevance_state(value,contract):
    if contract==SPAN_CONTRACT:
        value.update(source_authenticity='quote_locations_verified' if value['evidence'] and all(
            e['validation_status']=='verified_quote' for e in value['evidence']) else 'unverified',
            evidentiary_relevance='pending_researcher_review')
    return value


def validate_evidence(evidence, pages, ident, content_hash, *, contract_version=LEGACY_CONTRACT):
    maximum_quote = quote_limit(contract_version)
    source = {page["page_number"]: page["text"] for page in pages}
    result = []
    for item in evidence:
        page, quote = item["page_number"], item["quote"]
        valid_page = type(page) is int and page in source
        valid_quote = (isinstance(quote, str) and bool(quote.strip()) and len(quote) <= maximum_quote
                       and (contract_version not in LONG_QUOTE_CONTRACTS or len(quote.split()) <= 50))
        status = "verified_quote" if valid_page and valid_quote and compact(quote) in compact(source[page]) else "invalid_page" if not valid_page else "quote_not_found"
        if status == 'verified_quote' and not quote_allowed(pages, page, quote):
            status = 'source_region_ineligible'
        result.append({"evidence_id": "evidence-" + stable_id(ident, content_hash, page, compact(quote)),
                       "page_number": page, "quote": quote, "validation_status": status,
                       "page_numbering": "physical PDF page", "source_content_hash": content_hash})
    return result


def validate_claim(claim, pages, ident, checksum, *, contract_version=LEGACY_CONTRACT):
    evidence = validate_evidence(claim["evidence"], pages, ident, checksum, contract_version=contract_version)
    warnings = []
    if not evidence or any(e['validation_status'] not in ('verified_quote','source_region_ineligible') for e in evidence):
        warnings.append("Supporting passage missing or not located on the claimed page.")
    if any(e['validation_status'] == 'source_region_ineligible' for e in evidence):
        warnings.append('Supporting passage is outside intact reviewed prose/table ranges.')
    if FIELD_CLAIM.search(claim["text"]):
        warnings.append("Unsupported field-wide novelty/absence claim; literature verification has not been performed.")
    return _relevance_state({"text": claim["text"], "evidence": evidence, "warnings": warnings,
            "validation_status": "unverified" if warnings else "quote_locations_verified",
            "human_review_required": True},contract_version)


def validate_gap(gap, pages, ident, checksum, *, contract_version=LEGACY_CONTRACT):
    claim = validate_claim({"text": gap["question"], "evidence": gap["evidence"]}, pages, ident, checksum, contract_version=contract_version)
    if gap["kind"] == "explicit" and not any(AUTHOR_LIMIT.search(e["quote"]) for e in claim["evidence"]):
        claim["warnings"].append("Explicit author attribution is not established by a recognizable limitation/future-research passage.")
    if FIELD_CLAIM.search(gap["reason_unanswered"]):
        claim["warnings"].append("Reason contains an unsupported field-wide claim.")
    return _relevance_state({"gap_id": "gap-" + stable_id(ident, checksum, gap["kind"], compact(gap["question"])),
            "question": gap["question"], "kind": gap["kind"], "reason_unanswered": gap["reason_unanswered"],
            "evidence": claim["evidence"], "warnings": claim["warnings"],
            "validation_status": "unverified" if claim["warnings"] else "quote_locations_verified",
            "attribution": "author_stated_candidate" if gap["kind"] == "explicit" else "AI_inference_not_attributed_to_authors",
            "literature_verification_status": "not_performed", "human_review_required": True},contract_version)
