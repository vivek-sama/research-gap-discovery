"""Extract text and physical page mappings, with conservative quality flags."""

from io import BytesIO
import re

from processing.records import ProcessingError, digest, now, paper_id


EXTRACTION_VERSION = "page-text-v2"
MAX_PAGES = 250
MAX_TEXT = 2_000_000
SECTION = re.compile(r"^(?:\d+(?:\.\d+)*[. ]+)?(abstract|introduction|background|literature review|method(?:s|ology)?|data|results|discussion|limitations|conclusion(?:s)?|future research|references|appendix)\s*[:.]?$", re.I)


def audit_page_layout(pages):
    """Flag observed recurring margins and ambiguous layouts; never delete evidence."""
    margin_lines = {}
    for page in pages:
        lines = [line.strip() for line in page["text"].splitlines() if line.strip()]
        for line in set(lines[:2] + lines[-2:]):
            if len(line) >= 15:
                margin_lines.setdefault(line, set()).add(page["page_number"])
    repeated = {line: sorted(numbers) for line, numbers in margin_lines.items() if len(numbers) >= max(2, len(pages) // 2)}
    review_pages = []
    for page in pages:
        notes = page["warnings"]
        if any(page["page_number"] in numbers for numbers in repeated.values()):
            notes.append("Recurring header/footer retained verbatim; distinguish it from substantive evidence.")
        lines = page["text"].splitlines()
        if sum(bool(re.search(r"\S {12,}\S", line)) for line in lines) >= 2:
            notes.append("Large intra-line gaps may indicate columns, a table or justified layout; inspect reading order.")
        if re.search(r"\b(?:table|figure)\s+\d|[=\u2211\u2264\u2265]", page["text"], re.I):
            notes.append("Table, figure or equation content may need visual interpretation; text alone is incomplete evidence.")
        if notes:
            review_pages.append(page["page_number"])
    return {"layout_review_pages": review_pages, "repeated_margin_lines": repeated}


def pdf_engine(preference="auto"):
    if preference not in {"auto", "pymupdf", "pypdf"}:
        raise ProcessingError("Unknown PDF extraction engine.")
    if preference != "pypdf":
        try:
            import pymupdf
            return "pymupdf", pymupdf, []
        except (ImportError, OSError):
            if preference == "pymupdf":
                raise ProcessingError("PyMuPDF could not load; check installation/Windows policy or select pypdf.") from None
    try:
        import pypdf
        return "pypdf", pypdf, ["PyMuPDF unavailable or pypdf explicitly selected; using the pure-Python fallback."]
    except ImportError:
        raise ProcessingError("Install requirements.txt in the external virtual environment.") from None


def inspect_pdf(content, preference="auto"):
    name, module, _ = pdf_engine(preference)
    if name == "pymupdf":
        with module.open(stream=content, filetype="pdf") as doc:
            return doc.page_count, bool(doc.needs_pass)
    doc = module.PdfReader(BytesIO(content), strict=True)
    if doc.is_encrypted:
        return 0, True
    return len(doc.pages), False


def column_order(blocks, width):
    """Handle a clear two-column gutter; keep ambiguous blocks and warn."""
    middle = width / 2
    left = [b for b in blocks if b[2] < middle + 10]
    right = [b for b in blocks if b[0] > middle - 10]
    spanning = [b for b in blocks if b not in left and b not in right]
    if len(left) < 2 or len(right) < 2:
        return sorted(blocks, key=lambda b: (b[1], b[0])), False
    # Spanning headings partition the page so they cannot be moved past text.
    result, remaining = [], [b for b in blocks if b not in spanning]
    for heading in sorted(spanning, key=lambda b: b[1]):
        before = [b for b in remaining if b[1] < heading[1]]
        result.extend(sorted(before, key=lambda b: (b[0] >= middle, b[1], b[0])))
        remaining = [b for b in remaining if b not in before]
        result.append(heading)
    result.extend(sorted(remaining, key=lambda b: (b[0] >= middle, b[1], b[0])))
    return result, True


class Extractor:
    def __init__(self, store, *, engine="auto"):
        self.store, self.engine = store, engine

    def extract(self, paper, acquisition):
        ident = paper_id(paper)
        base = {"paper_id": ident, "paper": paper.to_dict(), "created_at": now(),
                "full_text_available": False, "analysis_scope": "none", "pages": [], "warnings": [], "cache_hit": False}
        try:
            if acquisition.get("status") not in {"downloaded", "manually_imported"}:
                base.update(status="pdf_unavailable", warnings=["No acquired full-text PDF; abstract is not full text."])
                return self.store.event("extraction", ident, base)
            path = self.store.local_path(acquisition["pdf_path"])
            if not path.is_file() or path.stat().st_size > 30 * 1024 * 1024:
                raise ProcessingError("PDF is missing or exceeds the file-size limit.")
            content = path.read_bytes()
            checksum = digest(content)
            if checksum != acquisition["content_hash"]:
                raise ProcessingError("PDF changed since acquisition; reimport it before extraction.")
            name, module, engine_warnings = pdf_engine(self.engine)
            engine_version = str(getattr(module, "VersionBind", getattr(module, "__version__", "unknown")))
            version = EXTRACTION_VERSION + ":" + name + ":" + engine_version
            cached = self.store.get("extraction", ident, version, checksum)
            if cached:
                return {**cached, "cache_hit": True}
            base.update(content_hash=checksum, extraction_version=version, engine=name, engine_version=engine_version,
                        pdf_path=acquisition["pdf_path"],
                        warnings=engine_warnings + ["Reading order, tables, footnotes and section boundaries require human inspection; no OCR was performed."])
            if name == "pymupdf":
                pages, repaired = self._pymupdf(module, content)
                if repaired:
                    base["warnings"].append("PDF parser repaired document structure; completeness needs review.")
            else:
                pages = self._pypdf(module, content)
                repaired = False
                base["warnings"].append("pypdf layout text may interleave columns; positional interpretation is unverified.")
            base["pages"] = pages
            empty = [p["page_number"] for p in pages if not p["text"].strip()]
            sparse = [p["page_number"] for p in pages if len(p["text"].strip()) < 80]
            suspicious = [p["page_number"] for p in pages if p["text"].count("\ufffd") > 2 or p["text"].count("\x00") > 0]
            base["quality"] = {"total_pages": len(pages), "empty_pages": empty, "sparse_pages": sparse,
                               "suspect_encoding_pages": suspicious,
                               "characters": sum(len(p["text"]) for p in pages)}
            base["quality"].update(audit_page_layout(pages))
            if len(empty) == len(pages):
                base.update(status="scanned_or_no_text", analysis_scope="none")
            elif empty or sparse or suspicious or repaired:
                base.update(status="partial", analysis_scope="partial_pdf_text")
                base["warnings"].append("Missing, sparse, repaired or suspect text; do not claim full-paper coverage.")
            else:
                base.update(status="extracted", analysis_scope="full_pdf_text", full_text_available=True)
            # Every physical page is represented, including missing-text pages.
            base["page_numbering"] = "one-based physical PDF pages; printed labels stored separately"
            base["document_completeness"] = "Physical PDF pages mapped; identity and completeness of the original publication require human confirmation."
            base["extracted_text_path"] = f"text/{ident}-{checksum[:16]}-{name}.json"
            self.store.export(base, self.store.local_path(base["extracted_text_path"]))
            if base["status"] in {"extracted", "partial"}:
                return self.store.put("extraction", ident, version, checksum, base)
            return self.store.event("extraction", ident, base)
        except Exception as exc:
            # Native parser errors can contain paths/content; retain only controlled messages.
            message = str(exc) if isinstance(exc, ProcessingError) else "PDF parsing failed; corrupt, encrypted, restricted or unsupported document."
            base.update(status="extraction_failed", warnings=[message], full_text_available=False, analysis_scope="none")
            return self.store.event("extraction", ident, base)

    @staticmethod
    def _page(number, text, blocks, label=None, warnings=None):
        headings = [line.strip() for line in text.splitlines() if SECTION.fullmatch(line.strip())]
        return {"page_number": number, "printed_label": label, "text": text,
                "sections": headings, "blocks": blocks, "warnings": warnings or []}

    def _pymupdf(self, module, content):
        result, total = [], 0
        with module.open(stream=content, filetype="pdf") as doc:
            if doc.needs_pass or not 1 <= doc.page_count <= MAX_PAGES:
                raise ProcessingError("Encrypted, empty or over-250-page PDF; extraction stopped without truncation.")
            repaired = bool(doc.is_repaired)
            for number, page in enumerate(doc, 1):
                blocks = [b for b in page.get_text("blocks", sort=False) if b[6] == 0 and b[4].strip()]
                ordered, columns = column_order(blocks, page.rect.width)
                text = "\n\n".join(b[4].strip() for b in ordered)
                total += len(text)
                if total > MAX_TEXT:
                    raise ProcessingError("Extracted text exceeds the safety limit; no text was silently truncated.")
                result.append(self._page(number, text, [{"bbox": list(b[:4]), "text": b[4]} for b in ordered],
                                         page.get_label() or None, ["Heuristic two-column ordering; inspect visually."] if columns else []))
        return result, repaired

    def _pypdf(self, module, content):
        result, total = [], 0
        doc = module.PdfReader(BytesIO(content), strict=True)
        if doc.is_encrypted or not 1 <= len(doc.pages) <= MAX_PAGES:
            raise ProcessingError("Encrypted, empty or over-250-page PDF; extraction stopped without truncation.")
        labels = doc.page_labels if "/PageLabels" in doc.trailer["/Root"] else None
        for number, page in enumerate(doc.pages, 1):
            stream = page.get_contents()
            if stream is not None and len(stream.get_data()) > 10_000_000:
                raise ProcessingError("Page content exceeds extraction safety limit.")
            text = page.extract_text(extraction_mode="layout", layout_mode_strip_rotated=False) or ""
            total += len(text)
            if total > MAX_TEXT:
                raise ProcessingError("Extracted text exceeds the safety limit; no text was silently truncated.")
            result.append(self._page(number, text, [], labels[number - 1] if labels else None))
        return result
