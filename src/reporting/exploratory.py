"""Standalone provisional research report; reuse escaped HTML and literal-cell Excel."""

import json
from pathlib import Path

from analysis.exploratory import LABEL, STATUS, validate_synthesis
from processing.records import ProcessingError
from reporting.excel import write_workbook
from reporting.html import h, link


def validate_result(result):
    if (result.get("status") != STATUS or result.get("researcher_approved") is not False
            or result.get("literature_verification_status") != "not_performed"
            or result.get("execution_mode") not in {"live", "mocked", "cached"}
            or validate_synthesis(result["model_response"], result["source_catalog"]) != result["synthesis"]):
        raise ProcessingError("Exploratory exports require a validated provisional result with preserved model response.")


def html_report(result):
    validate_result(result)
    catalog, output = result["source_catalog"], result["synthesis"]
    papers, evidence = catalog["papers"], catalog["evidence"]
    def statement(value):
        refs = " ".join(f'<a href="#{h(eid)}">Source passage {index + 1}</a>' for index, eid in enumerate(value["evidence_ids"]))
        return f'<p>{h(value["text"])}</p><p class="small">{refs}</p>'
    def bullets(values):
        return '<ul>' + ''.join(f'<li>{h(v)}</li>' for v in values) + '</ul>' if values else '<p>None recorded. This does not establish absence of evidence.</p>'
    comparisons = ''
    for comparison in output["paper_comparison"]:
        paper = papers[comparison["paper_id"]]
        comparisons += f'<article><h3>{h(paper["title"])}</h3><p>{h(", ".join(paper["authors"]))} · {h(paper["year"])}</p>'
        comparisons += f'<p>{link("https://doi.org/" + paper["doi"], "DOI " + paper["doi"]) if paper.get("doi") else "No DOI recorded"}</p>'
        comparisons += f'<p><strong>External ChatGPT-assisted draft</strong> · Extraction: {h(paper["extraction_status"])} · {paper["physical_pdf_pages"]} physical PDF pages · {paper["quarantined_claim_count"]} quarantined claims excluded.</p>'
        for field, label in (("summary", "Provisional findings"), ("methods_and_data", "Methods and data"), ("ai_approach", "AI approach"), ("limitations", "Limitations")):
            comparisons += f'<h4>{label}</h4>{statement(comparison[field])}'
        comparisons += '</article>'
    opportunities = ''
    for index, opportunity in enumerate(output["opportunities"], 1):
        opportunities += f'<article><span class="badge">Provisional opportunity {index} · literature verification pending</span><h3>{h(opportunity["question"])}</h3>'
        opportunities += '<p><strong>Supporting papers:</strong> ' + '; '.join(h(papers[p]["title"]) for p in opportunity["supporting_paper_ids"]) + '</p>'
        for field, label in (("relationship", "Why these papers connect"), ("established", "What the papers appear to establish"), ("unanswered", "What remains unanswered")):
            opportunities += f'<h4>{label}</h4>{statement(opportunity[field])}'
        opportunities += '<h4>Potential counterevidence within these sources</h4>'
        opportunities += ''.join(statement(s) for s in opportunity["potential_counterevidence"]) or '<p>No source-backed counterevidence identified in this response. No answering-study search has been performed.</p>'
        opportunities += f'<p>{h(opportunity["counterevidence_limitations"])}</p>'
        for field, label in (("methodology", "Proposed methodology"), ("data_requirements", "Required data — access unverified"), ("feasibility_reason", "Feasibility rationale"), ("uncertainty", "Uncertainty")):
            opportunities += f'<h4>{label}</h4><p>{h(opportunity[field])}</p>'
        opportunities += f'<p><strong>Feasibility:</strong> {h(opportunity["feasibility"])} · provisional assessment</p><h4>Suggested verification searches — not executed</h4>{bullets(opportunity["verification_searches"])}</article>'
    relationships = ''.join(f'<article><h3>{h(r["kind"].replace("_", " "))}</h3>{statement(r["explanation"])}<p>Comparability: {h(r["comparability"])}. {h(r["uncertainty"])}</p></article>' for r in output["semantic_relationships"])
    passages = ''.join(f'<article id="{h(eid)}"><h3>{h(papers[p["paper_id"]]["title"])}</h3><blockquote>{h(p["quote"])}</blockquote><p>Physical PDF page {p["page_number"]} · quotation located in saved extraction; meaning and attribution require review.</p><details><summary>Evidence identity</summary><p>{h(eid)}</p><p>PDF SHA-256: {h(p["source_content_hash"])}</p></details></article>' for eid, p in evidence.items())
    mock_notice = '<p class="notice"><strong>SYNTHETIC MOCKED software integration result. This is not successful live AI research.</strong></p>' if result["synthetic"] or result["execution_mode"] == "mocked" else ''
    appendix = json.dumps({"requested_model": result["requested_model"], "provider_reported_model": result["provider_reported_model"],
        "input_key": result["input_key"], "version": result["version"], "execution_mode": result["execution_mode"],
        "http_attempts_in_generation": result["http_attempts"], "cache_hit": result["cache_hit"],
        "source_provenance": {p: {k: v[k] for k in ("content_hash", "extraction_version", "source_review_id", "provenance")} for p, v in papers.items()}}, ensure_ascii=False, indent=2)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Exploratory research — pending review</title><style>body{{font:16px/1.65 system-ui,sans-serif;color:#183048;background:#f4f7fb;margin:0}}main{{max-width:1100px;margin:auto;padding:36px 24px}}article{{background:white;padding:24px;border:1px solid #dbe4f0;border-radius:12px;margin:18px 0}}h1,h2,h3{{line-height:1.3}}h2{{margin-top:42px}}h4{{margin-bottom:0}}a{{color:#245ab5}}.badge,.notice{{background:#fff1d6;padding:10px;border-radius:6px}}.small{{font-size:.88rem}}blockquote{{border-left:3px solid #6590ce;padding-left:18px}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}@media print{{body{{background:white}}article{{break-inside:avoid}}}}</style></head><body><main>
<h1>Four-paper exploratory research</h1><p class="notice"><strong>{h(LABEL)}</strong></p>{mock_notice}
<p>Generated {h(result["created_at"])}. {len(papers)} source papers, {len(output["opportunities"])} provisional opportunities. Order reflects model suggestions, not verified novelty or calibrated rankings.</p>
<p>External ChatGPT-assisted paper drafts are the source material. Gemini cross-paper interpretations do not approve those drafts or establish correct attribution, causality or literature-wide novelty. No literature verification search has been run.</p>
<h2>Four-paper comparison</h2>{comparisons}<h2>Main themes</h2>{''.join(statement(s) for s in output["main_themes"]) or '<p>No supported themes proposed.</p>'}
<h2>Semantic relationships</h2>{relationships or '<p>No supported relationships proposed.</p>'}<h2>Overlapping research questions</h2>{''.join(statement(s) for s in output["overlapping_questions"]) or '<p>No supported overlaps proposed. No equivalence was inferred from keywords.</p>'}
<h2>Potential research opportunities</h2>{opportunities or '<p>The response did not identify sufficiently supported opportunities. Nothing was manufactured to reach a target count.</p>'}
<h2>Unverified claims</h2>{bullets(output["unverified_claims"])}<h2>Limitations</h2>{bullets([*output["limitations"], *result["warnings"]])}
<h2>Recommended verification searches — not executed</h2>{bullets(output["recommended_verification_searches"])}<h2>Original source evidence</h2>{passages}
<details><summary>Technical provenance</summary><pre>{h(appendix)}</pre></details></main></body></html>'''


def export_result(result, directory, *, excel=False):
    validate_result(result)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    data, output = result["source_catalog"], result["synthesis"]
    canonical = directory / "exploratory-result.json"
    canonical.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    html = directory / "exploratory-report.html"
    html.write_text(html_report(result), encoding="utf-8")
    workbook = None
    if excel:
        sheets = {"Research state": [["Field", "Value"], ["Label", LABEL], ["Status", STATUS],
            ["Researcher approved", False], ["Literature verification", "Not performed"], ["Execution", result["execution_mode"]],
            ["Synthetic", result["synthetic"]], ["Requested model", result["requested_model"]], ["Observed model", result["provider_reported_model"]],
            ["Input key", result["input_key"]], ["Canonical result", canonical.name]],
            "Papers": [["Paper ID", "Title", "External AI provenance", "Extraction", "Pages", "Quarantine excluded", "Source review ID"]],
            "Comparison": [["Paper ID", "Comparison with source IDs"]], "Themes": [["Theme and source IDs"]],
            "Relationships": [["Relationship and source IDs"]], "Question overlaps": [["Overlap and source IDs"]],
            "Opportunities": [["Order", "Question", "Supporting papers", "Feasibility", "Provisional research proposal"]],
            "Source evidence": [["Evidence ID", "Paper ID", "Physical PDF page", "Original quote", "PDF SHA-256"]],
            "Source claims": [["Original claim ID", "Paper ID", "Role", "Original interpretation", "Evidence IDs", "Warnings"]],
            "Limits and searches": [["Kind", "Text"]]}
        for ident, paper in data["papers"].items():
            sheets["Papers"].append([ident, paper["title"], paper["provenance"], paper["extraction_status"], paper["physical_pdf_pages"], paper["quarantined_claim_count"], paper["source_review_id"]])
        for comparison in output["paper_comparison"]:
            sheets["Comparison"].append([comparison["paper_id"], comparison])
        for field, sheet in (("main_themes", "Themes"), ("semantic_relationships", "Relationships"), ("overlapping_questions", "Question overlaps")):
            sheets[sheet].extend([[value] for value in output[field]])
        for index, opportunity in enumerate(output["opportunities"], 1):
            sheets["Opportunities"].append([index, opportunity["question"], opportunity["supporting_paper_ids"], opportunity["feasibility"], opportunity])
        for eid, passage in data["evidence"].items():
            sheets["Source evidence"].append([eid, passage["paper_id"], passage["page_number"], passage["quote"], passage["source_content_hash"]])
        for cid, claim in data["claims"].items():
            sheets["Source claims"].append([cid, claim["paper_id"], claim["role"], claim["interpretation"], claim["evidence_ids"], claim["warnings"]])
        for field in ("unverified_claims", "limitations", "recommended_verification_searches"):
            sheets["Limits and searches"].extend([[field, value] for value in output[field]])
        sheets["Limits and searches"].extend([["Source warning", value] for value in result["warnings"]])
        workbook = write_workbook(sheets, directory / "exploratory-workbook.xlsx")
    return {"html": str(html), "json": str(canonical), "excel": str(workbook) if workbook else None}
