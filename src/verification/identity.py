"""Whether a stored PDF is authenticated as the publication its metadata claims.

Analysis, extraction and located quotations show what a document says, not which
publication it is. Only two things count here, each bound to one exact content hash:
a valid identity record, or a researcher's confirmation of that hash.
"""
from processing.records import ProcessingError, digest, paper_id

VERIFIED_STATES = {"verified_identity_record", "researcher_confirmed_exact_hash"}


def document_identity(store, paper, content_hash, *, confirmed=None):
    """Return the identity state for one exact document. Anything unclear is unverified."""
    from research.fulltext import verified_identity
    ident = paper_id(paper)

    def result(state):
        return {"state": state, "content_hash": content_hash, "verified": state in VERIFIED_STATES}
    if not content_hash:
        return result("no_pdf_acquired")
    acquisition = store.get("acquisition", ident)
    if not acquisition or not acquisition.get("content_hash") or not acquisition.get("pdf_path"):
        return result("no_acquisition_record")
    if acquisition["content_hash"] != content_hash:
        return result("superseded_document_version")
    try:
        path = store.local_path(acquisition["pdf_path"])
        intact = path.is_file() and digest(path.read_bytes()) == content_hash
    except (OSError, ProcessingError):
        intact = False
    if not intact:
        return result("pdf_bytes_missing_or_changed")
    if (confirmed or {}).get(ident) == content_hash:
        return result("researcher_confirmed_exact_hash")
    if verified_identity(store, paper, content_hash):
        return result("verified_identity_record")
    record = store.get("pdf_identity", ident, content_hash=content_hash)
    if record:
        status = record.get("status")
        return result("conflicting_identity" if status == "conflicting_identity" else
                      "identity_review_required" if status == "researcher_identity_review_required" else
                      "identity_record_invalid_or_metadata_changed")
    return result("identity_record_for_different_document_version" if store.get("pdf_identity", ident) else "no_identity_record")
