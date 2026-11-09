"""Offline academic source resolution, versioned plans and conservative PDF identity.

This module never resolves DNS or contacts a provider. Network execution belongs
to the existing gated downloader. A metadata link is not proof of availability.
"""
from contextlib import closing
from copy import deepcopy
from io import BytesIO
import ipaddress
import json
from pathlib import Path
import re
import sqlite3
import time
import unicodedata
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from discovery.clients import openalex_paper, semantic_paper, unpaywall_paper
from discovery.models import normalize_doi, normalized_title
from processing.acquisition import validate_pdf
from processing.records import ProcessingError, digest, paper_from_dict, paper_id
from research.synthesis_quarantine import signature

PLAN_VERSION = "academic-fulltext-sources-v1"
IDENTITY_VERSION = "pdf-source-identity-v1"
SOURCE_TYPES = {"publisher", "institutional_repository", "author_repository", "licensed_mirror", "provider_metadata"}


def artifacts(store, kind):
    with closing(sqlite3.connect(Path(store.path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT payload FROM artifacts WHERE kind=? ORDER BY created,rowid", (kind,)).fetchall()
    return [json.loads(row[0]) for row in rows]


def url_identity(url):
    """Canonical request identity, including significant sorted query arguments."""
    p = urlsplit(url)
    return urlunsplit((p.scheme.lower(), (p.hostname or "").lower().rstrip("."),
        unquote(p.path) or "/", urlencode(sorted(parse_qsl(p.query,keep_blank_values=True))), ""))


def public_url_shape(url):
    """Syntax checks only; the downloader still validates/pins real DNS answers."""
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower().rstrip(".")
        if (not isinstance(url,str) or len(url)>4000 or p.scheme!="https" or not host
                or p.username or p.password or p.port not in {None,443} or "\\" in url
                or any(ord(c)<33 for c in url) or host=="ssrn.com" or host.endswith(".ssrn.com")
                or host=="localhost" or host.endswith((".local",".localhost",".internal"))
                or any(re.search(r"token|key|secret|signature|credential|auth|password",k,re.I) for k,_ in parse_qsl(p.query))):
            raise ValueError()
        try: ip = ipaddress.ip_address(host)
        except ValueError: pass
        else:
            if not ip.is_global: raise ValueError()
    except (TypeError,ValueError,AttributeError):
        raise ProcessingError("Source must be a credential-free public HTTPS URL; restrictions remain enforced by the downloader.") from None
    return url


def expected_identity(paper):
    return {"paper_id":paper_id(paper),"doi":normalize_doi(paper.doi),"title":paper.title,
        "authors":list(paper.authors),"year":paper.year}


def attempted_urls(store):
    """Include legacy root receipts without changing their historical contents."""
    result = {url_identity(r["url"]):r for r in artifacts(store,"pdf_url_intent")}
    receipts = artifacts(store,"pilot_request")
    by_pilot = {}
    for r in receipts:
        if r.get("stage")=="pdfs":by_pilot.setdefault(r["pilot_id"],set()).add(r["request_sha256"])
    for pilot in artifacts(store,"independent_pilot"):
        for pid,permission in pilot.get("pdf_permissions",{}).items():
            url = permission["url"]
            wire = {"paper_id":pid,"permitted_root":url,"url":url,"hop":0,"redirect_chain":[]}
            if signature(wire) in by_pilot.get(pilot["pilot_id"],set()):
                result.setdefault(url_identity(url),{"url":url,"paper_id":pid,"status":"historical_attempt_or_uncertain_intent"})
    return result


class SourceResolver:
    def __init__(self, store, *, confirmed=None):
        self.store, self.confirmed = store, confirmed or {}

    def resolve(self, paper, *, extra=()):
        expected = expected_identity(paper)
        attempted = attempted_urls(self.store)
        candidates = {}
        def add(url, provider, kind="provider_metadata", access="availability_unverified", version=None,
                link_type="pdf", provenance=None):
            try:public_url_shape(url)
            except ProcessingError:return
            key = url_identity(url)
            row = {**expected,"url":url,"provider":provider,"source_type":kind,"access_classification":access,
                "publication_version":version,"link_type":link_type,"provenance":provenance or {},
                "previously_attempted":key in attempted,"approved_scope_key":None}
            row["source_id"] = "source-"+signature({k:v for k,v in row.items() if k not in {"previously_attempted","approved_scope_key"}})
            # Prefer richer explicit provenance over the bare initial metadata.
            if key not in candidates or kind!="provider_metadata":candidates[key]=row
        for url in paper.pdf_urls:add(url,"saved_paper_metadata",provenance={"origin":"saved_discovery","events":paper.provenance})
        for url in paper.source_urls:
            add(url,"saved_paper_metadata",link_type="landing_page",provenance={"origin":"saved_discovery"})
        records=artifacts(self.store,"pilot_http_cache")
        # The ordinary discovery cache is also reusable, including richer OA
        # locations discarded by compact Paper metadata. Never fetch on a miss.
        with closing(sqlite3.connect(Path(self.store.path).resolve().as_uri()+"?mode=ro",uri=True)) as db:
            cached=db.execute("SELECT payload FROM cache WHERE expires>?",(time.time(),)).fetchall()
        for (payload,) in cached:
            try:response=json.loads(payload)
            except (ValueError,TypeError):continue
            records.append({"response":response,"response_sha256":signature(response),"ordinary_cache":True})
        for record in records:
            response = record.get("response")
            if record.get("response_sha256")!=signature(response) or not isinstance(response,dict):continue
            rows=[]
            for name in ("results","data"):
                if isinstance(response.get(name),list):rows.extend(response[name])
            if not rows and any(k in response for k in ("display_name", "oa_locations", "paperId")):
                rows.append(response)
            for raw in rows:
                if not isinstance(raw,dict):continue
                raw = raw.get("citingPaper",raw.get("citedPaper",raw))
                try:
                    if "oa_locations" in raw:
                        provider = "unpaywall"
                        parsed = unpaywall_paper(raw)
                    elif "display_name" in raw:
                        provider = "openalex"
                        parsed = openalex_paper(raw)
                    else:
                        provider = "semantic_scholar"
                        parsed = semantic_paper(raw)
                    if not same_publication(paper,parsed):continue
                except (ValueError,TypeError,KeyError,AttributeError):continue
                if provider=="openalex":
                    for location in [raw.get("primary_location"),raw.get("best_oa_location"),*(raw.get("locations") or [])]:
                        if not isinstance(location,dict):continue
                        source=location.get("source") or {}
                        kind="institutional_repository" if source.get("type")=="repository" else "publisher" if source.get("type")=="journal" else "provider_metadata"
                        if location.get("pdf_url"):
                            add(location["pdf_url"],provider,kind,"provider_reported_open_access" if location.get("is_oa") else "availability_unverified",
                                location.get("version"),provenance={"origin":"saved_discovery_cache" if record.get("ordinary_cache") else "validated_scoped_metadata_cache","source":source})
                    ident = str(raw.get("id") or "").rstrip("/").rsplit("/", 1)[-1]
                    has_content = raw.get("has_content") if isinstance(raw.get("has_content"), dict) else {}
                    content_urls = raw.get("content_urls") if isinstance(raw.get("content_urls"), dict) else {}
                    content_pdf = content_urls.get("pdf") or (f"https://content.openalex.org/works/{ident}.pdf" if (has_content.get("pdf") and ident) else None)
                    if content_pdf:
                        add(content_pdf, provider, "licensed_mirror", "provider_reported_open_access",
                            "openalex_content_cache", provenance={"origin": "openalex_content_cache", "work_id": ident})
                elif provider=="unpaywall":
                    for location in raw.get("oa_locations") or []:
                        if not isinstance(location, dict): continue
                        host_type = location.get("host_type")
                        kind = "institutional_repository" if host_type == "repository" else "publisher" if host_type == "publisher" else "provider_metadata"
                        pdf_url = location.get("url_for_pdf")
                        if pdf_url:
                            add(pdf_url, provider, kind, "provider_reported_open_access" if location.get("is_oa") else "availability_unverified",
                                location.get("version"), provenance={"origin": "unpaywall_api", "endpoint_id": location.get("endpoint_id")})
                        elif location.get("url"):
                            add(location["url"], provider, kind, "availability_unverified",
                                location.get("version"), link_type="landing_page", provenance={"origin": "unpaywall_api"})
                else:
                    oa=raw.get("openAccessPdf") or {}
                    if oa.get("url"):add(oa["url"],provider,access="provider_reported_open_access",provenance={"origin":"validated_scoped_metadata_cache","status":oa.get("status")})
        for supplied in extra:
            if supplied.get("paper_id")!=expected["paper_id"]:continue
            if supplied.get("source_type") not in SOURCE_TYPES or not supplied.get("reference_url") or not supplied.get("reason"):
                raise ProcessingError("Additional sources need a typed provider, reference record and explicit provenance reason.")
            public_url_shape(supplied["reference_url"])
            add(supplied["url"],supplied.get("provider","researcher_supplied_source"),supplied["source_type"],
                supplied.get("access_classification","availability_unverified"),supplied.get("publication_version"),
                supplied.get("link_type","pdf"),{"origin":"explicit_source_record","reference_url":supplied["reference_url"],"reason":supplied["reason"]})
        local = self.store.get("acquisition",expected["paper_id"])
        local_status = None
        if local and local.get("pdf_path"):
            path=self.store.local_path(local["pdf_path"])
            intact=path.is_file() and path.stat().st_size<=30*1024*1024 and digest(path.read_bytes())==local.get("content_hash")
            verified=intact and (self.confirmed.get(expected["paper_id"])==local["content_hash"] or verified_identity(self.store,paper,local["content_hash"]))
            local_status={"pdf_sha256":local["content_hash"],"intact":intact,"identity_verified":bool(verified),"path":local["pdf_path"]}
        priorities={"institutional_repository":0,"publisher":1,"author_repository":2,"licensed_mirror":3,"provider_metadata":4}
        ordered=sorted(candidates.values(),key=lambda r:(r["link_type"]!="pdf",r["previously_attempted"],priorities[r["source_type"]],r["url"]))
        return {"expected":expected,"local":local_status,"sources":ordered,"availability_tested":False}

    def expand_sources(self, paper, transport, *, email=None, openalex_api_key=""):
        """Live metadata expansion across OpenAlex, Unpaywall, and Semantic Scholar.

        Strictly optional: queries documented free APIs when transport is supplied,
        stores payloads in the local cache table, and returns updated resolve(paper).
        """
        from discovery.clients import OpenAlex, SemanticScholar, Unpaywall
        doi = normalize_doi(paper.doi)
        if not doi:
            return self.resolve(paper)
        try:
            oa_client = OpenAlex(transport, api_key=openalex_api_key)
            _, oa_data = oa_client.work(doi)
            self.store.cache(f"openalex:work:{doi}", oa_data)
        except Exception:
            pass
        try:
            up_client = Unpaywall(transport, email=email)
            _, up_data = up_client.paper(doi)
            self.store.cache(f"unpaywall:doi:{doi}", up_data)
        except Exception:
            pass
        try:
            s2_client = SemanticScholar(transport)
            _, s2_data = s2_client.paper(doi)
            self.store.cache(f"semantic_scholar:doi:{doi}", s2_data)
        except Exception:
            pass
        return self.resolve(paper)


def same_publication(a,b):
    if a.doi and b.doi:return normalize_doi(a.doi)==normalize_doi(b.doi)
    if any(v and b.source_ids.get(k)==v for k,v in a.source_ids.items()):return True
    return (normalized_title(a.title)==normalized_title(b.title) and a.year==b.year
        and bool(a.authors) and {normalized_title(x) for x in a.authors}=={normalized_title(x) for x in b.authors})


def make_plan(pilot, extra=(), *, max_redirects=3):
    if type(max_redirects) is not int or not 0<=max_redirects<=3:raise ProcessingError("Use 0–3 redirects.")
    r=pilot.record();resolver=SourceResolver(pilot.store,confirmed=r["identities"]);sources=[];unresolved=[];reused=[]
    for paper in pilot._papers():
        resolved=resolver.resolve(paper,extra=extra)
        if resolved["local"] and resolved["local"]["identity_verified"]:
            reused.append({"paper_id":paper_id(paper),**resolved["local"]});continue
        usable=[s for s in resolved["sources"] if s["link_type"]=="pdf" and not s["previously_attempted"]]
        sources.extend(usable[:5])
        if not usable:unresolved.append({"paper_id":paper_id(paper),"reason":"No unattempted PDF source; landing pages and access challenges are not original PDFs.","source_records":resolved["sources"]})
    return {"version":PLAN_VERSION,"pilot_id":pilot.ident,"selected":r["selected"],"sources":sources,
        "reused":reused,"unresolved":unresolved,"max_redirects":max_redirects,
        "failure_policy":"continue_distinct_approved_sources_and_independent_papers",
        "no_retries":True,"no_access_bypass":True,"requires_separate_authorization":True}


def read_plan(pilot):
    source=pilot.source_plan
    if isinstance(source,(str,Path)):
        path=Path(source)
        if path.stat().st_size>500_000:raise ProcessingError("Source plan is too large.")
        plan=json.loads(path.read_text(encoding="utf-8"))
    else:plan=deepcopy(source)
    r=pilot.record();papers={paper_id(p):p for p in pilot._papers()}
    if (not isinstance(plan,dict) or plan.get("version")!=PLAN_VERSION or plan.get("pilot_id")!=pilot.ident
            or plan.get("selected")!=r["selected"] or plan.get("no_retries") is not True
            or plan.get("no_access_bypass") is not True or plan.get("requires_separate_authorization") is not True
            or plan.get("failure_policy")!="continue_distinct_approved_sources_and_independent_papers"
            or type(plan.get("max_redirects")) is not int or not 0<=plan["max_redirects"]<=3
            or not isinstance(plan.get("sources"),list) or not 1<=len(plan["sources"])<=250):
        raise ProcessingError("Alternative source plan is invalid or belongs to a different frozen selection.")
    seen=set()
    for row in plan["sources"]:
        if not isinstance(row,dict) or row.get("paper_id") not in papers:raise ProcessingError("Source is outside selection.")
        expected=expected_identity(papers[row["paper_id"]])
        if any(row.get(k)!=v for k,v in expected.items()):raise ProcessingError("Alternative source paper identity changed.")
        if (row.get("source_type") not in SOURCE_TYPES or row.get("link_type")!="pdf" or not isinstance(row.get("provenance"),dict)
                or not row["provenance"] or not isinstance(row.get("source_id"),str)):
            raise ProcessingError("Only explicitly sourced PDF locations may be downloaded.")
        public_url_shape(row["url"]);key=url_identity(row["url"])
        if key in seen:raise ProcessingError("Duplicate source URLs are not additional authorized operations.")
        seen.add(key)
    return plan


def _normal(value):
    value=unicodedata.normalize("NFKD",value).replace("\u00ad","")
    return normalized_title("".join(c for c in value if not unicodedata.combining(c)))


def inspect_identity(content,paper, *, expected_version=None):
    """A located title is not sufficient; absent/ambiguous identifiers need review."""
    validate_pdf(content)
    from pypdf import PdfReader
    reader=PdfReader(BytesIO(content));first=reader.pages[0].extract_text() or ""
    prefix=re.split(r"\babstract\b",first,flags=re.I)[0][:3000]
    normalized=_normal(prefix)
    title=_normal(paper.title)
    title_match=bool(title and title in normalized)
    authors=[]
    for author in paper.authors:
        words=[w for w in _normal(author).split() if len(w)>1]
        authors.append(bool(words) and all(re.search(r"\b"+re.escape(w)+r"\b",normalized) for w in words))
    dois={normalize_doi(m.rstrip(".,;:")) for m in re.findall(r"10\.\d{4,9}/[^\s<>\]\)]+",first,re.I)}-{None}
    expected=normalize_doi(paper.doi)
    doi_match=bool(expected and expected in dois)
    conflict=bool(expected and dois and expected not in dois)
    observed_version="acceptedVersion" if re.search(r"accepted manuscript|author accepted manuscript",prefix,re.I) else "preprint" if re.search(r"\bpreprint\b",prefix,re.I) else None
    version_conflict=bool(expected_version in {"publishedVersion","acceptedVersion","preprint"} and observed_version and observed_version!=expected_version)
    verified=title_match and bool(authors) and all(authors) and doi_match and not conflict and not version_conflict
    return {"version":IDENTITY_VERSION,"expected":expected_identity(paper),"content_hash":digest(content),
        "title_match":title_match,"authors_match":bool(authors) and all(authors),"author_checks":authors,
        "doi_match":doi_match,"observed_dois":sorted(dois),"doi_conflict":conflict,"expected_version":expected_version,
        "observed_version":observed_version,"version_conflict":version_conflict,"year_present":bool(paper.year and str(paper.year) in first),
        "physical_pages":len(reader.pages),"status":"verified" if verified else "conflicting_identity" if conflict or version_conflict or not title_match or (authors and not all(authors)) else "researcher_identity_review_required",
        "meaning":"Source identity only; academic interpretations and literature verification remain unapproved."}


def verified_identity(store,paper,checksum):
    row=store.get("pdf_identity",paper_id(paper),content_hash=checksum)
    return bool(row and row.get("status")=="verified" and row.get("expected")==expected_identity(paper)
        and row.get("content_hash")==checksum and row.get("report_sha256")==signature({k:v for k,v in row.items() if k not in {"schema_version","paper_id","report_sha256"}}))
