"""One small OOXML workbook using stdlib; all text is literal, never a formula."""

import json
from pathlib import Path
import re
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile


NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def column(number):
    result = ""
    while number:
        number, digit = divmod(number - 1, 26)
        result = chr(65 + digit) + result
    return result


def literal(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value if value is not None else ""))
    return cleaned if len(cleaned) <= 32767 else cleaned[:32700] + " [CELL LIMIT: see canonical run JSON for complete content]"


def worksheet(rows):
    root = Element("worksheet", xmlns=NS)
    views = SubElement(root, "sheetViews")
    view = SubElement(views, "sheetView", workbookViewId="0")
    SubElement(view, "pane", ySplit="1", topLeftCell="A2", activePane="bottomLeft", state="frozen")
    data = SubElement(root, "sheetData")
    for number, values in enumerate(rows, 1):
        row = SubElement(data, "row", r=str(number))
        for index, value in enumerate(values, 1):
            cell = SubElement(row, "c", r=f"{column(index)}{number}")
            if type(value) in {int, float}:
                SubElement(cell, "v").text = str(value)
            else:
                cell.set("t", "inlineStr")
                text = SubElement(SubElement(cell, "is"), "t")
                text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                text.text = literal(value)
    if rows:
        SubElement(root, "autoFilter", ref=f"A1:{column(len(rows[0]))}{len(rows)}")
    return tostring(root, encoding="utf-8", xml_declaration=True)


def export_workbook(run, path):
    sheets = {
        "Papers": [["Paper ID", "Title", "Authors", "Year", "DOI", "Source URLs", "Publication status", "Coverage", "Analysis status", "Original AI analysis status", "Researcher approval provenance"]],
        "Individual gaps": [["Paper ID", "Gap ID", "Question", "Kind", "Reason unresolved", "Validation", "Evidence", "Source analysis status", "Researcher review revision"]],
        "Candidates": [["Candidate ID", "Question", "Relationship", "Origin", "Source papers", "Rationale", "Uncertainty", "Method suggestions"]],
        "Verification": [["Candidate ID", "Status", "Reason", "Search coverage", "Answering studies", "Errors"]],
        "Rankings": [["Candidate ID", "Criterion", "Score 1-5", "Reason", "Review status", "Priority eligible"]],
        "Evidence": [["Evidence ID", "Paper ID", "Page", "Quote", "Validation", "Content hash"]],
        "Review history": [["Candidate ID", "Decision", "Comment", "Timestamp"]],
        "Search audit": [["Candidate ID", "Query", "Provider", "Kind", "Timestamp", "Status", "Results", "Error"]],
        "Run metadata": [["Field", "Value"], ["Synthetic demonstration", run["synthetic"]], ["Run ID", run["run_id"]],
                         ["Topic", run["topic"]], ["Created", run["created_at"]], ["Metrics", run["metrics"]],
                         ["Methods", run["method_versions"]], ["Warnings", run["warnings"]]]}
    for p in run["papers"]:
        sheets["Papers"].append([p["paper_id"], p["title"], p.get("authors", []), p.get("year"), p.get("doi"), p.get("source_urls", []), p.get("publication_status", []), p.get("analysis_scope"), p.get("analysis_status"), p.get("original_ai_analysis_status"), p.get("researcher_review")])
    external = run.get("external_reviews", [])
    if external or any(a.get("provenance") for a in run["analyses"]):
        sheets["External AI provenance"] = [["Paper ID", "AI assistance", "Human review", "Literature verification", "Original input digest"]]
        approved = {a["paper_id"]: a for a in run["analyses"] if a.get("provenance")}
        sources = {b["paper_id"]: b for b in external}
        for ident in sorted(set(sources) | set(approved)):
            source = sources.get(ident, approved.get(ident))
            sheets["External AI provenance"].append([ident, source["provenance"], approved.get(ident, {}).get("researcher_review", "Pending; no approval"), "Pending; literature verification not performed", source["provenance"]["document_digest"]])
        sheets["External draft claims"] = [["Paper ID", "Source claim ID", "Role", "Original interpretation", "Evidence validation", "State"]]
        for bundle in external:
            for claim in [*bundle["claims"], *bundle["quarantined_claims"]]:
                sheets["External draft claims"].append([bundle["paper_id"], claim["claim_id"], claim["role"], claim["original"], claim["validated"], claim["review_status"]])
        sheets["External review decisions"] = [["Paper ID", "Revision", "Reviewer", "Approved", "Timestamp", "Decisions"]]
        for revision in run.get("segment_review_revisions", []):
            if revision["paper_id"] in sources:
                sheets["External review decisions"].append([revision["paper_id"], revision["revision_id"], revision["reviewer"], revision["approved"], revision["created_at"], revision["original_request"]])
    for a in run["analyses"]:
        for gap in a.get("gaps", []):
            sheets["Individual gaps"].append([a["paper_id"], gap["gap_id"], gap["question"], gap["kind"], gap["reason_unanswered"], gap["validation_status"], gap["evidence"], a["status"], gap.get("review_revision_id")])
    for c in run["synthesis"]["candidates"]:
        sheets["Candidates"].append([c["candidate_id"], c["question"], c["relationship"], c["origin"], c["source_paper_ids"], c["rationale"], c["uncertainty"], c["methodology_suggestions"]])
    if run.get("exploratory_result"):
        sheets["Exploratory context"] = [["Candidate ID", "Established / unanswered / methods / data / counterevidence / original citations"]]
        sheets["Exploratory context"].extend([[c["candidate_id"], c["exploratory_context"]] for c in run["synthesis"]["candidates"]])
        sheets["Semantic comparisons"] = [["Relationship and original source citations"]]
        sheets["Semantic comparisons"].extend([[r] for r in run["exploratory_result"]["synthesis"]["semantic_relationships"]])
    if run.get("execution_provenance"):
        sheets["Run metadata"].extend([["Execution notice", run["execution_notice"]], ["Execution provenance", run["execution_provenance"]],
            ["Contains simulated results", run.get("contains_simulated_results", False)]])
    if run.get("partial_review"):
        sheets["Partial citation review"] = [["Status","Partial review only; original synthesis failed; academic interpretation not reviewed"],
            ["Full synthesis validated",False],["Diagnostics",run["partial_review"]]]
        sheets["Original unvalidated response"] = [["Field","Original quarantined content — not validated findings"]]
        original = run["exploratory_result"]["original_response"]
        sheets["Original unvalidated response"].extend([[k,v] for k,v in (original.items() if isinstance(original,dict) else [("$",original)])])
    if run.get("pilot"):
        sheets["Independent pilot"]=[["Field","Recorded methodology"],
            ["Pilot ID",run["pilot"]["pilot_id"]],["Selected papers",run["pilot"]["selected"]],
            ["Selection reason",run["pilot"]["selection_reason"]],["Discovery plan",run.get("discovery",{})],
            ["Request profile",run["pilot"]["request_profile"]],["Citation checks",run["synthesis"]["status"]],
            ["Academic interpretation and literature verification","Pending"]]
    if run.get("correction_review"):
        audit = run["correction_review"]
        sheets["Correction history"] = [["Source field", "Original", "Replacement", "Rationale"]]
        sheets["Correction history"].extend([[c["path"], c["original"], c["replacement"], c["rationale"]] for c in audit["changes"]])
        sheets["Original Gemini draft"] = [["Section", "Index", "Original quarantined content (not validated)"]]
        for field, values in audit["original_response"].items():
            sheets["Original Gemini draft"].extend([[field, i, v] for i, v in enumerate(values)])
        sheets["External verification leads"] = [["Title", "Year", "Publication", "DOI", "Source", "Relevance", "Opportunity indexes (zero based)", "Status"]]
        sheets["External verification leads"].extend([[x[f] for f in ("title", "year", "publication", "doi", "url", "relevance", "opportunity_indexes", "status")] for x in run.get("external_verification_leads", [])])
        sheets["Run metadata"].extend([["Original quarantine request", audit["original_input_key"]], ["Original response digest", audit["original_response_sha256"]],
            ["Source catalog digest", audit["source_catalog_sha256"]], ["Correction origin", audit["origin"]],
            ["Correction acceptance", audit["correction_acceptance"]], ["Final approval", False],
            ["Derived identity", run["exploratory_result"]["derived_id"]]])
    for ident, v in run["verification"].items():
        sheets["Verification"].append([ident, v["status"], v["reason"], v["coverage"], v["assessments"], v.get("errors", [])])
    if run.get("statement_support"):
        sheets["Statement support"] = [["Statement ID", "Opportunity", "Statement", "Classification", "Verifier reported", "Disposition", "Explanation", "Not established", "Automatic checks", "Reviewer model", "Human approval"]]
        for row in run["statement_support"]["results"]:
            sheets["Statement support"].append([row["statement_id"], row["owner_id"], row["statement_text"], row["support_classification"], row["verifier_reported_classification"], row["review_disposition"], row["explanation"], row["unsupported_elements"], [f["check"] for f in row["deterministic_flags"]], row["reviewer_model"], row["human_academic_approval"]])
        for event in v["coverage"]["operations"]:
            sheets["Search audit"].append([ident, event["query"], event["provider"], event["kind"], event["timestamp"], event["status"], event.get("results"), event.get("error")])
        for assessment in v["assessments"]:
            for passage in assessment["evidence"]:
                sheets["Evidence"].append(["verification-" + ident, passage["paper_id"], passage["page_number"], passage["quote"], passage["validation_status"], "See verification source record"])
    for ranking in run["rankings"]:
        for name, value in ranking["scores"].items():
            sheets["Rankings"].append([ranking["candidate_id"], name, value["value"], value["reason"], ranking["human_review_status"], ranking["priority_eligible"]])
        for review in ranking["review_history"]:
            sheets["Review history"].append([review["candidate_id"], review["decision"], review["comment"], review["created_at"]])
    for e in run["synthesis"]["catalog"]["evidence"].values():
        sheets["Evidence"].append([e["evidence_id"], e["paper_id"], e["page_number"], e["quote"], e["validation_status"], e["source_content_hash"]])
    if run.get("segment_reviews"):
        sheets["Provisional segment claims"] = [["Paper ID", "Claim ID", "Role", "Original wording", "Attribution", "Segments", "Evidence and location checks", "Review status"]]
        sheets["Segment provenance"] = [["Paper ID", "Segment", "Checkpoint key", "Checkpoint version", "Requested model", "Provider reported models", "Original response"]]
        for bundle in run["segment_reviews"]:
            for claim in bundle["claims"]:
                sheets["Provisional segment claims"].append([bundle["paper_id"], claim["claim_id"], claim["role"], claim["original"].get("question", claim["original"].get("text")), claim["original"].get("kind"), claim["source_segments"], claim["validated"]["evidence"], "provisional; not approved"])
            for segment in bundle.get("original_segments", []):
                sheets["Segment provenance"].append([bundle["paper_id"], segment["segment_number"], segment["checkpoint_key"], segment["checkpoint_version"], segment["requested_model"], segment["provider_reported_models"], segment["original_response"]])
        sheets["Segment review decisions"] = [["Paper ID", "Revision ID", "Reviewer", "Finalized", "Timestamp", "Original request and edits"]]
        for revision in run.get("segment_review_revisions", []):
            sheets["Segment review decisions"].append([revision["paper_id"], revision["revision_id"], revision["reviewer"], revision["approved"], revision["created_at"], revision["original_request"]])
    return write_workbook(sheets, path)


def write_workbook(sheets, path):
    """Write reusable literal-cell sheets for trusted or explicitly exploratory exports."""
    types = Element("Types", xmlns="http://schemas.openxmlformats.org/package/2006/content-types")
    SubElement(types, "Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    SubElement(types, "Default", Extension="xml", ContentType="application/xml")
    SubElement(types, "Override", PartName="/xl/workbook.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
    workbook = Element("workbook", {"xmlns": NS, "xmlns:r": REL})
    listing = SubElement(workbook, "sheets")
    relationships = Element("Relationships", xmlns="http://schemas.openxmlformats.org/package/2006/relationships")
    package = Element("Relationships", xmlns="http://schemas.openxmlformats.org/package/2006/relationships")
    SubElement(package, "Relationship", Id="rId1", Type=REL + "/officeDocument", Target="xl/workbook.xml")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".xlsx.tmp")
    with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
        for index, (name, rows) in enumerate(sheets.items(), 1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", worksheet(rows))
            SubElement(listing, "sheet", name=name, sheetId=str(index), **{"r:id": f"rId{index}"})
            SubElement(relationships, "Relationship", Id=f"rId{index}", Type=REL + "/worksheet", Target=f"worksheets/sheet{index}.xml")
            SubElement(types, "Override", PartName=f"/xl/worksheets/sheet{index}.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml")
        for name, element in (("[Content_Types].xml", types), ("_rels/.rels", package), ("xl/workbook.xml", workbook), ("xl/_rels/workbook.xml.rels", relationships)):
            archive.writestr(name, tostring(element, encoding="utf-8", xml_declaration=True))
    temporary.replace(path)
    return path
