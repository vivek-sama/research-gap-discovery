"""Opt-in corrected sources, with immutable image-review and pilot bindings.

Image checks are reviewer declarations, not academic approval or authenticated
identity. They must cover every physical page and bind the exact source text.
Staging does not change the extraction selected by any existing pilot.
"""
from copy import deepcopy
from pathlib import Path
import re
import struct

from analysis.review import artifact_rows
from analysis.schema import SPAN_CONTRACT
from analysis.source_eligibility import validate_pages
from processing.records import ProcessingError, digest, paper_id
from research.fulltext_acquisition import immutable
from research.synthesis_quarantine import signature


def _review_regions(extraction, review):
    """Prevent allowed ranges from overriding already precisely flagged defects.

    Qualitative notes supply no usable offsets. Only independently established
    positive prose/table ranges may be declared around those unknown regions.
    """
    if not isinstance(review,dict):
        raise ProcessingError('Evidence eligibility requires an intact page-review manifest.')
    pages={p['page_number']:p for p in extraction['pages']}
    notes=review.get('unreliable_regions',[])
    if not isinstance(notes,list):
        raise ProcessingError('Unreliable-region review notes must be a list.')
    for note in notes:
        if not isinstance(note,dict):
            raise ProcessingError('Unreliable-region review note is invalid.')
        if note.get('must_not_support_verified_claims') is not True:continue
        number=note.get('physical_page')
        if type(number) is not int or number not in pages:
            raise ProcessingError('Unreliable-region review note has no physical page.')
        if 'start_offset' not in note and 'end_offset' not in note:continue
        a,b=note.get('start_offset'),note.get('end_offset')
        page=pages[number]
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(page['text'])
                or not any(r['start'] <= a < b <= r['end']
                           for r in page['evidence_eligibility'].get('excluded',[]))):
            raise ProcessingError('A precisely flagged source defect needs an explicit excluded range.')


def _review_images(store, extraction, review, *, saved=False):
    import pymupdf
    if (not isinstance(review, dict) or review.get("pdf_sha256") != extraction["content_hash"]
            or review.get("extraction_sha256") != signature(extraction["pages"])
            or not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip()
            or len(review["reviewer"]) > 200 or not isinstance(review.get("pages"), list)):
        raise ProcessingError("Image review must identify the reviewer, exact PDF and corrected page digest.")
    numbers = list(range(1, len(extraction["pages"]) + 1))
    if (any(not isinstance(p, dict) or type(p.get("page_number")) is not int for p in review["pages"])
            or [p["page_number"] for p in review["pages"]] != numbers):
        raise ProcessingError("Image review must cover every physical page, in order, without duplicates.")
    images = []
    acquired=store.get("acquisition",extraction["paper_id"])
    if not acquired or acquired["content_hash"]!=extraction["content_hash"]:
        raise ProcessingError("Image review belongs to a different acquired PDF.")
    pdf=store.local_path(acquired["pdf_path"]).read_bytes()
    if digest(pdf)!=extraction["content_hash"]:
        raise ProcessingError("The PDF for this image review changed.")
    with pymupdf.open(stream=pdf,filetype="pdf") as document:
        dimensions=[(page.rect.width,page.rect.height) for page in document]
    for page in review["pages"]:
        if (page.get("checked") is not True or type(page.get("dpi")) is not int or page["dpi"] < 150
                or not isinstance(page.get("image_path"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", page.get("image_sha256", ""))):
            raise ProcessingError("Every page needs an explicit image check at 150 dpi or higher.")
        path = store.local_path(page["image_path"]) if saved else Path(page["image_path"])
        if not path.is_file() or path.stat().st_size > 20_000_000:
            raise ProcessingError("A checked page image is missing or exceeds the local size bound.")
        content = path.read_bytes()
        if len(content)<24 or not content.startswith(b"\x89PNG\r\n\x1a\n") or digest(content) != page["image_sha256"]:
            raise ProcessingError("A checked page image changed or is not a PNG rendering.")
        pixels=struct.unpack(">II",content[16:24])
        expected=dimensions[page["page_number"]-1]
        if any(abs(actual-points*page["dpi"]/72)>2 for actual,points in zip(pixels,expected)):
            raise ProcessingError("Image dimensions do not match the declared PDF page and resolution.")
        images.append(content)
    return images


def stage(pilot, extraction, review):
    """Stage a reviewed candidate without changing the global extraction history."""
    from extraction.reader import inspect_pdf
    from analysis.source_spans import build_registry
    if not isinstance(extraction, dict):
        raise ProcessingError("Choose a complete corrected extraction object.")
    extraction={"schema_version":1,**deepcopy(extraction)}
    pid = extraction.get("paper_id")
    paper = next((p for p in pilot._papers() if paper_id(p) == pid), None)
    acquired = pilot.store.get("acquisition", pid) if paper else None
    if (not acquired or extraction.get("content_hash") != acquired["content_hash"]
            or extraction.get("paper") != acquired["paper"]
            or extraction.get("engine") != "pymupdf"
            or extraction.get("status") != "extracted"
            or not isinstance(extraction.get("extraction_version"), str)
            or not 1 <= len(extraction["extraction_version"]) <= 160):
        raise ProcessingError("Corrected text must retain this selected paper, PDF hash and PyMuPDF provenance.")
    path = pilot.store.local_path(acquired["pdf_path"])
    content = path.read_bytes()
    count, encrypted = inspect_pdf(content)
    pages = extraction.get("pages", [])
    if (digest(content) != acquired["content_hash"] or encrypted
            or [p.get("page_number") for p in pages] != list(range(1, count + 1))):
        raise ProcessingError("Corrected text must preserve the intact PDF and every physical page.")
    validate_pages(pages,required=True)
    _review_regions(extraction,review)
    extraction['evidence_eligibility_required']=True
    build_registry(pid, extraction)
    version = extraction["extraction_version"]
    if pilot.store.get("extraction", pid, version, acquired["content_hash"]):
        raise ProcessingError("Use a distinct corrected extraction version; existing records cannot be relabelled.")
    images = _review_images(pilot.store, extraction, review)
    checked = deepcopy(review)
    key = signature([extraction, review])
    for page, image in zip(checked["pages"], images):
        relative = f"corrected-sources/{pid}/{key}/{page['page_number']}.png"
        target = pilot.store.local_path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.read_bytes() != image:
                raise ProcessingError("An immutable corrected-source image already differs.")
        else:
            with target.open("xb") as output:
                output.write(image)
        page["image_path"] = relative
    record = {"extraction": deepcopy(extraction), "page_review": checked,
              "original_review": deepcopy(review), "review_sha256": signature(checked),
              "extraction_sha256": signature(pages)}
    return immutable(pilot.store, "corrected_source", pid, version, acquired["content_hash"], record)


def ready(store, pid, version, checksum):
    record = store.get("corrected_source", pid, version, checksum)
    if (not record or record.get("review_sha256") != signature(record.get("page_review"))
            or record.get("extraction_sha256") != signature(record["extraction"]["pages"])
            or record["extraction"].get("paper_id") != pid
            or record["extraction"].get("content_hash") != checksum
            or record["extraction"].get("extraction_version") != version):
        raise ProcessingError("Corrected extraction has no intact, complete image-review record.")
    validate_pages(record['extraction']['pages'],required=True)
    _review_regions(record['extraction'],record['page_review'])
    _review_images(store, record["extraction"], record["page_review"], saved=True)
    return record


def bindings(pilot):
    from research.independent_pilot import VERSION
    record = pilot.record()
    if "source_selections" in record:
        return record["source_selections"]
    frozen = pilot.store.get("pilot_source_bindings", pilot.ident, VERSION, pilot.ident)
    if frozen:
        if frozen.get("sources_sha256") != signature(frozen.get("sources")):
            raise ProcessingError("Frozen pilot source bindings changed.")
        return frozen["sources"]
    return {}


def selected_extraction(pilot, paper):
    entry = bindings(pilot).get(paper_id(paper))
    if entry is None:
        return None
    e = pilot.store.get("extraction", paper_id(paper), entry["extraction_version"], entry["content_hash"])
    if not e or signature(e["pages"]) != entry["extraction_sha256"]:
        raise ProcessingError("The selected extraction is absent or changed.")
    if entry.get("corrected"):
        source = ready(pilot.store, paper_id(paper), entry["extraction_version"], entry["content_hash"])
        if source["extraction_sha256"] != entry["extraction_sha256"] or source["extraction"] != e:
            raise ProcessingError("Selected corrected text differs from its immutable image-reviewed source.")
    return e


def _analysis_reference(store, analysis):
    if not analysis:
        return None
    for row in artifact_rows(store, "analysis", analysis["paper_id"]):
        if row["record"] == analysis:
            return {"version": row["version"], "key": row["key"], "sha256": signature(analysis)}
    raise ProcessingError("The completed analysis has no original stored identity.")


def current_bindings(pilot):
    from research.independent_pilot import Pilot
    original = Pilot(pilot.store, pilot.ident, analysis_contract=SPAN_CONTRACT, reports_dir=pilot.reports_dir)
    papers = {paper_id(p): p for p in original._papers()}
    result = {}
    previous = bindings(pilot)
    for item in original._analysis_plan():
        pid = item["paper_id"]
        entry = {"extraction_version": item["extraction_version"], "content_hash": item["content_hash"],
                 "extraction_sha256": item["extraction_sha256"], "segment_chars": original._segment_chars(papers[pid]),
                 "corrected": previous.get(pid, {}).get("corrected", False)}
        reference = _analysis_reference(pilot.store, original._completed_analysis(item, papers[pid]))
        if reference:
            entry["analysis_reference"] = reference
        result[pid] = entry
    return result


def proposed_bindings(pilot, requested, selected, segment_chars):
    if not isinstance(requested, dict) or not requested:
        raise ProcessingError("Provide an explicit per-paper corrected-source selection.")
    result = {pid: value for pid, value in current_bindings(pilot).items() if pid in selected}
    if segment_chars != pilot.record()["segment_chars"]:
        for entry in result.values():
            entry["segment_chars"] = segment_chars
            entry.pop("analysis_reference", None)
    for pid, choice in requested.items():
        if (pid not in selected or not isinstance(choice, dict)
                or set(choice) != {"extraction_version", "segment_chars"}
                or type(choice["segment_chars"]) is not int or not 1000 <= choice["segment_chars"] <= 96000):
            raise ProcessingError("Select a known paper, corrected version and bounded segment size.")
        acquired = pilot.store.get("acquisition", pid)
        if not acquired:
            raise ProcessingError("Corrected source selection requires an acquired PDF.")
        source = ready(pilot.store, pid, choice["extraction_version"], acquired["content_hash"])
        result[pid] = {**choice, "content_hash": acquired["content_hash"],
                       "extraction_sha256": source["extraction_sha256"], "corrected": True}
    return result


def bind_session(pilot, session_id):
    from research.independent_pilot import VERSION
    sources = bindings(pilot)
    if sources:
        immutable(pilot.store, "pilot_session_sources", session_id, VERSION, session_id,
                  {"pilot_id": pilot.ident, "sources_sha256": signature(sources)})


def publish(pilot, sources):
    """Freeze the parent before new extraction rows can affect latest lookups."""
    from research.independent_pilot import VERSION
    original = current_bindings(pilot)
    immutable(pilot.store, "pilot_source_bindings", pilot.ident, VERSION, pilot.ident,
              {"sources": original, "sources_sha256": signature(original)})
    if pilot.record().get("session_id"):
        bind_session(pilot, pilot.record()["session_id"])
    for pid, entry in sources.items():
        if entry.get("corrected"):
            source = ready(pilot.store, pid, entry["extraction_version"], entry["content_hash"])
            immutable(pilot.store, "extraction", pid, entry["extraction_version"], entry["content_hash"],
                      source["extraction"])


def pinned_analysis(pilot, item, paper):
    """Read an unchanged paper's exact completion, never a newer global result."""
    from analysis.paper import validate_completion
    from analysis.recovered import load_source
    reference = bindings(pilot).get(item["paper_id"], {}).get("analysis_reference")
    if not reference:
        return None
    value = pilot.store.get("analysis", item["paper_id"], reference["version"], reference["key"])
    if not value or signature(value) != reference["sha256"]:
        raise ProcessingError("The pinned original analysis changed or disappeared.")
    if value.get("provenance", {}).get("kind") == "audited_gemini_recovery":
        load_source(pilot.store, item["paper_id"], value["source_review_id"])
        plan = value["recovery_snapshot"]["original_v6_plan"]
        if plan["original_v6_input_key"] != item["input_key"]:
            return None
        if plan["original_v6_analysis_version"] != item["analysis_version"]:
            return None
        return value
    if reference["version"]!=item["analysis_version"] or reference["key"]!=item["input_key"]:
        return None
    return validate_completion(value, item["paper_id"], pilot._extraction(paper), item.get("model", value["model"]),
                               True, expected_contract=pilot.analysis_contract)


def resolved_sources(service, session):
    """Resolve a pilot-bound session without extending its public request schema."""
    from research.independent_pilot import Pilot, VERSION
    ident = getattr(service, "pilot_source_id", None)
    saved = service.store.get("pilot_session_sources", session.get("session_id", ""), VERSION)
    if saved:
        if ident is not None and ident != saved["pilot_id"]:
            raise ProcessingError("Session and pilot source bindings differ.")
        ident = saved["pilot_id"]
    if ident is None:
        return {}
    pilot = Pilot(service.store, ident, analysis_contract=SPAN_CONTRACT)
    sources = bindings(pilot)
    if saved and saved["sources_sha256"] != signature(sources):
        raise ProcessingError("Session source selection changed.")
    if sorted(pilot.record()["selected"]) != sorted(session["specifications"]["paper_ids"]):
        raise ProcessingError("Session papers differ from the explicitly selected pilot.")
    papers = {paper_id(p): p for p in pilot._papers()}
    return {item["paper_id"]: (pilot._extraction(papers[item["paper_id"]]),
                              pilot._completed_analysis(item, papers[item["paper_id"]]))
            for item in pilot._analysis_plan()}
