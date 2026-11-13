"""Adapters for documented OpenAlex Works and Semantic Scholar Graph APIs."""

from datetime import datetime, timezone
import re
from urllib.parse import quote

from .models import DiscoveryError, Paper, normalize_doi, web_url


def unique(values):
    return list(dict.fromkeys(v.strip() if isinstance(v, str) else v for v in values if v and (not isinstance(v, str) or v.strip())))


def abstract_from_index(index):
    if not isinstance(index, dict) or not index:
        return None
    words = []
    for word, positions in index.items():
        if isinstance(positions, (list, tuple)):
            for pos in positions:
                if isinstance(pos, int):
                    words.append((pos, str(word)))
    if not words:
        return None
    words.sort()
    return " ".join(word for _, word in words) or None


def openalex_paper(row):
    if not isinstance(row, dict):
        raise ValueError("Row is not a dictionary")
    locations = [row.get("primary_location"), row.get("best_oa_location"), *(row.get("locations") or [])]
    locations = [v for v in locations if isinstance(v, dict)]
    venues = unique((v.get("source") or {}).get("display_name") for v in locations if isinstance(v.get("source"), dict))
    doi = normalize_doi(row.get("doi"))
    preprint = row.get("type") == "preprint" or any("ssrn" in str(v).lower() for v in venues) or bool(doi and doi.startswith("10.2139/"))
    published = any(v.get("is_published") or v.get("version") == "publishedVersion" for v in locations)
    status = ["preprint_or_working_paper"] if preprint else []
    if published:
        status.append("published_version_reported_peer_review_unverified")
    raw_title = row.get("display_name")
    title = str(raw_title).strip() if raw_title else ""
    ident = str(row.get("id") or "").rstrip("/").rsplit("/", 1)[-1]
    authorships = [v for v in row.get("authorships") or [] if isinstance(v, dict)]
    authors = unique(
        (v.get("author") or {}).get("display_name")
        for v in authorships
        if isinstance(v.get("author"), dict)
    )
    ref_works = [str(w) for w in row.get("referenced_works") or [] if w]
    has_content = row.get("has_content") if isinstance(row.get("has_content"), dict) else {}
    content_urls = row.get("content_urls") if isinstance(row.get("content_urls"), dict) else {}
    content_pdf = web_url(content_urls.get("pdf")) or (f"https://content.openalex.org/works/{ident}.pdf" if (has_content.get("pdf") and ident) else None)
    all_pdf_urls = [web_url(v.get("pdf_url")) for v in locations]
    if content_pdf:
        all_pdf_urls.append(content_pdf)
    return Paper(
        title=title, year=row.get("publication_year"),
        authors=authors,
        abstract=abstract_from_index(row.get("abstract_inverted_index")), doi=doi,
        source_ids={"openalex": ident} if ident else {},
        source_urls=unique([web_url(row.get("id")), *[web_url(v.get("landing_page_url")) for v in locations]]),
        pdf_urls=unique(all_pdf_urls), venues=venues,
        publication_status=status or ["unknown"], referenced_ids=ref_works,
    )


def semantic_paper(row):
    if not isinstance(row, dict):
        raise ValueError("Row is not a dictionary")
    external = row.get("externalIds") if isinstance(row.get("externalIds"), dict) else {}
    doi = normalize_doi(external.get("DOI"))
    types = row.get("publicationTypes") if isinstance(row.get("publicationTypes"), list) else []
    journal = row.get("journal")
    journal_name = journal.get("name") if isinstance(journal, dict) else journal if isinstance(journal, str) else None
    venue = row.get("venue") or journal_name
    preprint = "Preprint" in types or "ssrn" in str(venue or "").lower() or bool(doi and doi.startswith("10.2139/"))
    raw_url = web_url(row.get("url"))
    urls = [raw_url] if raw_url else []
    if doi:
        urls.append("https://doi.org/" + doi)
    raw_title = row.get("title")
    title = str(raw_title).strip() if raw_title else ""
    paper_id = str(row.get("paperId") or "").strip()
    authors_list = [a for a in row.get("authors") or [] if isinstance(a, dict)]
    authors = unique(a.get("name") for a in authors_list)
    open_access = row.get("openAccessPdf") if isinstance(row.get("openAccessPdf"), dict) else {}
    pdf_urls = unique([web_url(open_access.get("url"))])
    return Paper(
        title=title, year=row.get("year"),
        authors=authors, abstract=row.get("abstract") or None,
        doi=doi, source_ids={"semantic_scholar": paper_id} if paper_id else {}, source_urls=unique(urls),
        pdf_urls=pdf_urls,
        venues=[venue] if venue else [],
        publication_status=["preprint_or_working_paper"] if preprint else ["publication_type:" + str(t) for t in types] or ["unknown"],
    )


def unpaywall_paper(row):
    if not isinstance(row, dict):
        raise ValueError("Row is not a dictionary")
    doi = normalize_doi(row.get("doi"))
    raw_title = row.get("title")
    title = str(raw_title).strip() if raw_title else ""
    year = row.get("year")
    if not isinstance(year, int):
        pub_date = row.get("published_date") or ""
        if isinstance(pub_date, str) and len(pub_date) >= 4 and pub_date[:4].isdecimal():
            year = int(pub_date[:4])
        else:
            year = None
    locations = list(row.get("oa_locations") or [])
    best = row.get("best_oa_location")
    if isinstance(best, dict) and best not in locations:
        locations.insert(0, best)
    locations = [v for v in locations if isinstance(v, dict)]
    pdf_urls = unique(web_url(v.get("url_for_pdf")) for v in locations)
    source_urls = unique([web_url(v.get("url")) for v in locations if v.get("url")])
    if doi:
        source_urls.append("https://doi.org/" + doi)
    venues = unique([row.get("journal_name")] if row.get("journal_name") else [])
    for loc in locations:
        endpoint = loc.get("repository_institution")
        if endpoint:
            venues.append(endpoint)
    is_oa = bool(row.get("is_oa"))
    status = ["open_access"] if is_oa else ["closed_access"]
    return Paper(
        title=title, year=year, authors=[], abstract=None, doi=doi,
        source_ids={"unpaywall": doi} if doi else {},
        source_urls=unique(source_urls),
        pdf_urls=pdf_urls,
        venues=venues,
        publication_status=status,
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
            except (KeyError, TypeError, ValueError, AttributeError, IndexError):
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
        # start_year=None means no lower bound; novelty checks must reach older literature.
        lower = f"from_publication_date:{self.start_year}-01-01," if self.start_year else ""
        return f"{lower}to_publication_date:{self.end_year}-12-31"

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
                ident = str(row.get("id", "")).rstrip("/").rsplit("/", 1)[-1]
                if "ssrn" in str(row.get("display_name", "")).casefold() and re.fullmatch(r"[sS]\d+", ident):
                    self.ssrn_source_ids.append(ident.upper())
            self.log.append({"source": self.name, "kind": "ssrn_source_lookup", "source_ids": self.ssrn_source_ids})
        if not self.ssrn_source_ids:
            raise DiscoveryError("openalex: SSRN source not found; general discovery is still available.")
        # SSRN is a source constraint, not a term that must appear in an abstract.
        topical_query = re.sub(r"\bSSRN\b", "", query, flags=re.IGNORECASE).strip() or query
        topical_query = " ".join(topical_query.split())
        return self.fetch({"search": topical_query,
                           "filter": self.years + ",locations.source.id:" + "|".join(self.ssrn_source_ids)},
                          {"kind": "ssrn_search", "query": topical_query})

    def related(self, paper, direction):
        ident = paper.source_ids.get(self.name)
        if not ident:
            return []
        if direction == "references":
            raw_ids = [str(v).rstrip("/").rsplit("/", 1)[-1] for v in paper.referenced_ids[:self.limit] if v]
            ids = [v for v in raw_ids if re.fullmatch(r"[wW]\d+", v)]
            if not ids:
                return []
            relation = "openalex:" + "|".join(ids)
        else:
            relation = "cites:" + ident
        return self.fetch({"filter": self.years + "," + relation},
                          {"kind": direction, "seed_id": ident, "round": 1})

    def work(self, work_id_or_doi):
        raw = str(work_id_or_doi).strip()
        doi = normalize_doi(raw)
        target = f"https://doi.org/{doi}" if doi else raw.rstrip("/").rsplit("/", 1)[-1]
        payload = self.transport.request(
            f"https://api.openalex.org/works/{quote(target, safe=':')}",
            headers={"Authorization": "Bearer " + self.api_key} if self.api_key else {}
        )
        if not isinstance(payload, dict):
            raise DiscoveryError("openalex: invalid work response.")
        paper = openalex_paper(payload)
        paper.provenance.append({"source": self.name, "kind": "work_lookup", "target": target})
        self.log.append({"source": self.name, "kind": "work_lookup", "target": target, "received": 1, "parsed": 1})
        return paper, payload


class SemanticScholar(Source):
    name = "semantic_scholar"
    BASE = "https://api.semanticscholar.org/graph/v1/paper"
    FIELDS = "paperId,title,authors,year,abstract,externalIds,url,openAccessPdf,publicationTypes,venue,journal"

    def fetch(self, path, params, event, nested=None):
        payload = self.transport.request(self.BASE + path, params={"fields": self.FIELDS, **params},
                                         headers={"x-api-key": self.api_key} if self.api_key else {})
        return self.parse(payload, "data", semantic_paper, event, nested)

    def search(self, query):
        return self.fetch("/search", {"query": query, "year": f"{self.start_year or ''}-{self.end_year}", "limit": self.limit},
                          {"kind": "search", "query": query})

    def related(self, paper, direction):
        ident = paper.source_ids.get(self.name)
        if not ident:
            return []
        return self.fetch(f"/{quote(ident, safe=':')}/{direction}", {"limit": self.limit},
                          {"kind": direction, "seed_id": ident, "round": 1},
                          "citingPaper" if direction == "citations" else "citedPaper")

    def paper(self, paper_id_or_doi):
        raw = str(paper_id_or_doi).strip()
        doi = normalize_doi(raw)
        ident = f"DOI:{doi}" if doi else raw
        payload = self.transport.request(
            f"{self.BASE}/{quote(ident, safe=':')}",
            params={"fields": self.FIELDS},
            headers={"x-api-key": self.api_key} if self.api_key else {}
        )
        if not isinstance(payload, dict):
            raise DiscoveryError("semantic_scholar: invalid paper response.")
        paper = semantic_paper(payload)
        paper.provenance.append({"source": self.name, "kind": "paper_lookup", "ident": ident})
        self.log.append({"source": self.name, "kind": "paper_lookup", "ident": ident, "received": 1, "parsed": 1})
        return paper, payload


class Unpaywall(Source):
    name = "unpaywall"
    BASE = "https://api.unpaywall.org/v2"

    def __init__(self, transport, email=None, **kw):
        super().__init__(transport, **kw)
        import os
        self.email = email or os.getenv("UNPAYWALL_EMAIL", "research-gap-discovery@users.noreply.github.com")

    def paper(self, doi):
        clean = normalize_doi(doi)
        if not clean:
            raise DiscoveryError("unpaywall: valid DOI required.")
        payload = self.transport.request(
            f"{self.BASE}/{quote(clean, safe='')}",
            params={"email": self.email}
        )
        if not isinstance(payload, dict):
            raise DiscoveryError("unpaywall: invalid response schema.")
        paper = unpaywall_paper(payload)
        paper.provenance.append({"source": self.name, "kind": "doi_lookup", "doi": clean})
        self.log.append({"source": self.name, "kind": "doi_lookup", "doi": clean, "is_oa": payload.get("is_oa")})
        return paper, payload


