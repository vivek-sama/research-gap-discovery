"""Adapters for documented OpenAlex Works and Semantic Scholar Graph APIs."""

from datetime import datetime, timezone
import re
from urllib.parse import quote

from .models import DiscoveryError, Paper, normalize_doi, web_url


def unique(values):
    return list(dict.fromkeys(v for v in values if v))


def abstract_from_index(index):
    if not index:
        return None
    words = sorted((position, word) for word, positions in index.items() for position in positions)
    return " ".join(word for _, word in words) or None


def openalex_paper(row):
    locations = [row.get("primary_location"), row.get("best_oa_location"), *(row.get("locations") or [])]
    locations = [v for v in locations if isinstance(v, dict)]
    venues = unique((v.get("source") or {}).get("display_name") for v in locations)
    doi = normalize_doi(row.get("doi"))
    preprint = row.get("type") == "preprint" or any("ssrn" in v.lower() for v in venues) or bool(doi and doi.startswith("10.2139/ssrn."))
    published = any(v.get("is_published") or v.get("version") == "publishedVersion" for v in locations)
    status = ["preprint_or_working_paper"] if preprint else []
    if published:
        status.append("published_version_reported_peer_review_unverified")
    return Paper(
        title=row["display_name"].strip(), year=row.get("publication_year"),
        authors=unique((v.get("author") or {}).get("display_name") for v in row.get("authorships") or []),
        abstract=abstract_from_index(row.get("abstract_inverted_index")), doi=doi,
        source_ids={"openalex": row["id"].rsplit("/", 1)[-1]},
        source_urls=unique([web_url(row["id"]), *[web_url(v.get("landing_page_url")) for v in locations]]),
        pdf_urls=unique(web_url(v.get("pdf_url")) for v in locations), venues=venues,
        publication_status=status or ["unknown"], referenced_ids=row.get("referenced_works") or [],
    )


def semantic_paper(row):
    external = row.get("externalIds") or {}
    doi = normalize_doi(external.get("DOI"))
    types = row.get("publicationTypes") or []
    venue = row.get("venue") or (row.get("journal") or {}).get("name")
    preprint = "Preprint" in types or "ssrn" in (venue or "").lower() or bool(doi and doi.startswith("10.2139/ssrn."))
    urls = [web_url(row.get("url"))]
    if doi:
        urls.append("https://doi.org/" + doi)
    return Paper(
        title=row["title"].strip(), year=row.get("year"),
        authors=unique(a.get("name") for a in row.get("authors") or []), abstract=row.get("abstract") or None,
        doi=doi, source_ids={"semantic_scholar": row["paperId"]}, source_urls=unique(urls),
        pdf_urls=unique([web_url((row.get("openAccessPdf") or {}).get("url"))]),
        venues=[venue] if venue else [],
        publication_status=["preprint_or_working_paper"] if preprint else ["publication_type:" + t for t in types] or ["unknown"],
    )


class Source:
    def __init__(self, transport, api_key="", *, start_year=2020, end_year=None, limit=20):
        self.transport, self.api_key = transport, api_key
        self.start_year, self.end_year, self.limit = start_year, end_year or datetime.now(timezone.utc).year, limit
        self.log = []

    def parse(self, payload, key, parser, event, nested=None):
        rows = payload.get(key)
        if not isinstance(rows, list):
            raise DiscoveryError(f"{self.name}: invalid results schema.")
        papers, invalid = [], 0
        for row in rows[:self.limit]:
            try:
                if nested:
                    row = row[nested]
                paper = parser(row)
                if not paper.title or type(paper.year) is not int:
                    raise ValueError("Missing title/year")
                paper.provenance.append({"source": self.name, **event})
                papers.append(paper)
            except (KeyError, TypeError, ValueError, AttributeError):
                invalid += 1
        self.log.append({"source": self.name, **event, "received": len(rows), "parsed": len(papers),
                         "invalid_records": invalid, "limit": self.limit,
                         "coverage": "bounded first page; additional results may exist"})
        return papers


class OpenAlex(Source):
    name = "openalex"
    BASE = "https://api.openalex.org/works"

    def fetch(self, params, event):
        params = {"per-page": self.limit, **params}
        payload = self.transport.request(self.BASE, params=params,
                                         headers={"Authorization": "Bearer " + self.api_key} if self.api_key else {})
        return self.parse(payload, "results", openalex_paper, event)

    @property
    def years(self):
        return f"from_publication_date:{self.start_year}-01-01,to_publication_date:{self.end_year}-12-31"

    def search(self, query):
        return self.fetch({"search": query, "filter": self.years}, {"kind": "search", "query": query})

    def search_ssrn(self, query):
        """Resolve SSRN's source IDs, then search its indexed copies explicitly."""
        if not hasattr(self, "ssrn_source_ids"):
            payload = self.transport.request(
                "https://api.openalex.org/sources", params={"search": "SSRN", "per-page": 10},
                headers={"Authorization": "Bearer " + self.api_key} if self.api_key else {})
            if not isinstance(payload.get("results"), list):
                raise DiscoveryError("openalex: invalid SSRN source lookup response.")
            self.ssrn_source_ids = []
            for row in payload["results"]:
                if not isinstance(row, dict):
                    continue
                ident = str(row.get("id", "")).rsplit("/", 1)[-1]
                if "ssrn" in str(row.get("display_name", "")).casefold() and re.fullmatch(r"S\d+", ident):
                    self.ssrn_source_ids.append(ident)
            self.log.append({"source": self.name, "kind": "ssrn_source_lookup", "source_ids": self.ssrn_source_ids})
        if not self.ssrn_source_ids:
            raise DiscoveryError("openalex: SSRN source not found; general discovery is still available.")
        # SSRN is a source constraint, not a term that must appear in an abstract.
        topical_query = re.sub(r"\bSSRN\b", "", query, flags=re.IGNORECASE).strip() or query
        return self.fetch({"search": topical_query,
                           "filter": self.years + ",locations.source.id:" + "|".join(self.ssrn_source_ids)},
                          {"kind": "ssrn_search", "query": topical_query})

    def related(self, paper, direction):
        ident = paper.source_ids.get(self.name)
        if not ident:
            return []
        if direction == "references":
            ids = [v.rsplit("/", 1)[-1] for v in paper.referenced_ids[:self.limit]]
            if not ids:
                return []
            relation = "openalex:" + "|".join(ids)
        else:
            relation = "cites:" + ident
        return self.fetch({"filter": self.years + "," + relation},
                          {"kind": direction, "seed_id": ident, "round": 1})


class SemanticScholar(Source):
    name = "semantic_scholar"
    BASE = "https://api.semanticscholar.org/graph/v1/paper"
    FIELDS = "paperId,title,authors,year,abstract,externalIds,url,openAccessPdf,publicationTypes,venue,journal"

    def fetch(self, path, params, event, nested=None):
        payload = self.transport.request(self.BASE + path, params={"fields": self.FIELDS, **params},
                                         headers={"x-api-key": self.api_key} if self.api_key else {})
        return self.parse(payload, "data", semantic_paper, event, nested)

    def search(self, query):
        return self.fetch("/search", {"query": query, "year": f"{self.start_year}-{self.end_year}", "limit": self.limit},
                          {"kind": "search", "query": query})

    def related(self, paper, direction):
        ident = paper.source_ids.get(self.name)
        if not ident:
            return []
        return self.fetch(f"/{quote(ident, safe='')}/{direction}", {"limit": self.limit},
                          {"kind": direction, "seed_id": ident, "round": 1},
                          "citingPaper" if direction == "citations" else "citedPaper")
