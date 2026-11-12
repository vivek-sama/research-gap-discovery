"""Reusable paper records and conservative identity matching."""

from dataclasses import asdict, dataclass, field
import re
import unicodedata
from urllib.parse import unquote, urlsplit


class DiscoveryError(Exception):
    """An actionable, credential-free discovery failure."""

    def __init__(self, message, *, code="provider_error", http_status=None):
        super().__init__(message)
        self.code, self.http_status = code, http_status


def normalize_doi(value):
    value = unquote(value or "").strip().lower()
    value = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", value)
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) else None


def normalized_title(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def web_url(value):
    if isinstance(value, str) and urlsplit(value).scheme in {"http", "https"}:
        return value
    return None


@dataclass
class Paper:
    title: str
    year: int | None
    authors: list[str] = field(default_factory=list)
    abstract: str | None = None
    doi: str | None = None
    source_ids: dict[str, str] = field(default_factory=dict)
    source_urls: list[str] = field(default_factory=list)
    pdf_urls: list[str] = field(default_factory=list)
    venues: list[str] = field(default_factory=list)
    publication_status: list[str] = field(default_factory=lambda: ["unknown"])
    referenced_ids: list[str] = field(default_factory=list)
    provenance: list[dict] = field(default_factory=list)
    relevance_score: float = 0.0
    matched_terms: list[str] = field(default_factory=list)
    relevance_category: str = "unclassified"
    relevance_reasons: list[str] = field(default_factory=list)
    relevance_assessment: dict | None = None

    @property
    def is_ssrn(self):
        return bool(self.doi and self.doi.startswith("10.2139/")) or any(
            "ssrn" in str(v).casefold() for v in self.venues
        ) or any(
            (urlsplit(u).hostname or "").lower() in {"ssrn.com", "www.ssrn.com", "papers.ssrn.com"}
            for u in self.source_urls
        )

    @property
    def access_status(self):
        # Provider-supplied links have not been downloaded or verified.
        return "pdf_link_available" if self.pdf_urls else "abstract_only" if self.abstract else "metadata_only"

    def to_dict(self):
        record = {**asdict(self), "is_ssrn": self.is_ssrn, "access_status": self.access_status}
        # Absent for legacy records, so existing paper digests and cache keys do not change.
        if record["relevance_assessment"] is None:
            del record["relevance_assessment"]
        return record


def deduplicate(papers):
    """Merge exact identifiers or title+year+author; preserve conflicting DOIs."""
    result = []
    for paper in papers:
        paper.doi = normalize_doi(paper.doi)
        match = None
        for old in result:
            if old.doi and paper.doi and old.doi != paper.doi:
                continue
            same_id = any(bool(v) and old.source_ids.get(k) == v for k, v in paper.source_ids.items())
            same_title = (
                normalized_title(old.title) == normalized_title(paper.title)
                and old.year is not None and old.year == paper.year
                and bool({normalized_title(a) for a in old.authors} & {normalized_title(a) for a in paper.authors})
            )
            if same_id or (old.doi and old.doi == paper.doi) or same_title:
                match = old
                break
        if match is None:
            result.append(paper)
            continue
        match.doi = match.doi or paper.doi
        match.year = match.year if match.year is not None else paper.year
        if len(paper.abstract or "") > len(match.abstract or ""):
            match.abstract = paper.abstract
        match.source_ids.update({k: v for k, v in paper.source_ids.items() if v})
        for name in ("authors", "source_urls", "pdf_urls", "venues", "publication_status", "referenced_ids", "provenance"):
            target = getattr(match, name)
            for item in getattr(paper, name):
                if item not in target:
                    target.append(item)
        if len(match.publication_status) > 1 and "unknown" in match.publication_status:
            match.publication_status.remove("unknown")
    return result
