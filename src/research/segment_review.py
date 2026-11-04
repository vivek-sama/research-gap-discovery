"""Offline review commands; no model client, downloader or credential loading."""

import argparse
from copy import deepcopy
import json
import sqlite3
from pathlib import Path
import sys
from uuid import uuid4

from analysis.review import REVIEW_VERSION, apply_review, draft_document, prepare_review, review_source
from analysis.status import latest_analysis, usable_analysis
from processing.config import data_directory
from processing.records import ProcessingError, ProcessingStore
from reporting.html import h
from reporting.segment_review import render_combined_segment_report, render_review_interface
from reporting.excel import export_workbook
from .workflow import build_run


ROOT = Path(__file__).resolve().parents[2]


def export_review_packet(store, paper_ids, output, *, segment_chars=48000, source_version=None, excel=False):
    bundles, revisions, analyses, links = [], {}, [], []
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    for ident in paper_ids:
        bundle = prepare_review(store, ident, segment_chars=segment_chars, source_version=source_version)
        bundles.append(bundle)
        revision = store.get("segment_review_draft", ident)
        if revision and revision["review_source_id"] == bundle.get("review_source_id"):
            revisions[ident] = revision
            # Edited evidence can cite additional original pages. Include them in
            # this presentation without changing the persisted source snapshot.
            wanted = {e["page_number"] for i in revision["items"] for e in i["validated"]["evidence"]}
            wanted.update(p["page_number"] for p in bundle.get("evidence_pages", []))
            extraction = store.get("extraction", ident, bundle["extraction_version"], bundle["content_hash"])
            bundle = deepcopy(bundle)
            bundle["evidence_pages"] = [p for p in extraction["pages"] if p["page_number"] in wanted]
            bundles[-1] = bundle
        else:
            revision = None
        if bundle.get("review_source_id"):
            document = revision["original_request"] if revision else draft_document(bundle)
            template = store.local_path(f'segment-review/{ident}/{bundle["review_source_id"]}-draft-template.json')
            if not template.exists():
                store.export(draft_document(bundle), template)
            store.export(bundle, output / (ident + "-source.json"))
            review_path = (None if bundle.get("status") == "external_draft" else
                           render_review_interface(bundle, document, output / (ident + "-review.html")))
            links.append({"paper_id": ident, "review_html": str(review_path) if review_path else None, "draft_template": str(template),
                          "provisional_questions": sum(c["role"] == "gaps" for c in bundle["claims"]),
                          "saved_segments": bundle["saved_segments"]})
        else:
            links.append({"paper_id": ident, "review_html": None, "provisional_questions": 0, "saved_segments": 0,
                          "reason": "No matching saved segment results; no findings manufactured."})
        existing = latest_analysis(store, ident)
        if usable_analysis(existing):
            analyses.append(existing)
    discovery = {"papers": [b["paper"] for b in bundles], "counts": {"raw_hits": len(bundles)},
                 "coverage_note": "Offline review of previously acquired papers, not a new literature search."}
    has_external = any(b.get("status") == "external_draft" for b in bundles)
    topic = "Offline researcher review of external ChatGPT-assisted drafts" if has_external else "Offline researcher review of saved paper segments"
    run = build_run(topic, store, analyses, discovery=discovery, max_verify=0)
    run["segment_reviews"] = [b for b in bundles if b.get("status") != "external_draft"]
    run["external_reviews"] = [b for b in bundles if b.get("status") == "external_draft"]
    run["segment_review_revisions"] = list(revisions.values())
    run["api_usage"] = {"gemini_requests": 0, "metadata_requests": 0, "pdf_requests": 0}
    run["metrics"]["provisional_segment_questions"] = sum(c["role"] == "gaps" for b in run["segment_reviews"] for c in b["claims"])
    run["metrics"]["provisional_external_questions"] = sum(c["role"] == "gaps" for b in run["external_reviews"] for c in b["claims"])
    store.update_run(run)
    store.export(run, output / "review-run.json")
    if run["external_reviews"]:
        from reporting.research_report import report_document, standalone_html
        report = output / "research-report.html"
        report.write_text(standalone_html(report_document(run)), encoding="utf-8")
    else:
        report = render_combined_segment_report(bundles, output / "research-report.html", revisions)
    workbook = export_workbook(run, output / "research-workbook.xlsx") if excel else None
    index = '<!doctype html><html lang="en"><meta charset="utf-8"><title>Offline paper review</title><h1>Offline paper review</h1><p>Nothing has been automatically approved. No API calls are required.</p><ul>'
    for bundle, link in zip(bundles, links):
        filename = Path(link["review_html"]).name if link["review_html"] else "research-report.html"
        source_label = "external ChatGPT-assisted draft" if bundle.get("status") == "external_draft" else f'{link["saved_segments"]} saved segments'
        index += f'<li><a href="{h(filename)}">{h(bundle["paper"]["title"])}</a> — {link["provisional_questions"]} provisional question formulations, {h(source_label)}.</li>'
    index += '</ul><p><a href="research-report.html">Consolidated technical report</a></p></html>'
    (output / "index.html").write_text(index, encoding="utf-8")
    return {"index": str(output / "index.html"), "report": str(report), "excel": str(workbook) if workbook else None,
            "papers": links, "api_requests": 0, "reviewed_analyses": len(analyses)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline researcher review of saved segment results; no API access.")
    parser.add_argument("--data-dir", help="Existing local data directory, for example data/technical-evaluation")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    prepare = sub.add_parser("prepare")
    group = prepare.add_mutually_exclusive_group(required=True)
    group.add_argument("--paper-id")
    group.add_argument("--all", action="store_true")
    prepare.add_argument("--source-version")
    prepare.add_argument("--segment-chars", type=int, default=48000)
    prepare.add_argument("--excel", action="store_true")
    apply = sub.add_parser("apply")
    apply.add_argument("--file", required=True)
    apply.add_argument("--approve-review", action="store_true", help="Explicitly authorize publication of the named reviewer's approved selections")
    apply.add_argument("--excel", action="store_true")
    history = sub.add_parser("history")
    history.add_argument("--paper-id", required=True)
    args = parser.parse_args(argv)
    try:
        data = Path(args.data_dir).resolve() if args.data_dir else data_directory(ROOT)
        store = ProcessingStore(data / "discovery.sqlite3", data)
        if args.command == "list":
            result = []
            for a in store.list_artifacts("acquisition"):
                from analysis.review import artifact_rows
                rows = artifact_rows(store, "analysis_segment", a["paper_id"])
                result.append({"paper_id": a["paper_id"], "title": a["paper"]["title"], "saved_checkpoints": len(rows),
                               "source_versions": sorted({r["version"] for r in rows})})
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "history":
            print(json.dumps(store.events("segment_review_history", args.paper_id), indent=2, ensure_ascii=False))
            return 0
        if args.command == "apply":
            document = json.loads(Path(args.file).read_text(encoding="utf-8-sig"))
            applied = apply_review(store, document, approve=args.approve_review)
            paper_ids = [document["paper_id"]]
            source = review_source(store, document["paper_id"], document["review_source_id"])
            size, version = source.get("segment_chars", 48000), source.get("source_checkpoint_version")
        else:
            if not 1000 <= args.segment_chars <= 96000:
                raise ProcessingError("Segment size must match original analysis, between 1,000 and 96,000 characters.")
            paper_ids = [a["paper_id"] for a in store.list_artifacts("acquisition")] if args.all else [args.paper_id]
            size, version = args.segment_chars, args.source_version
            applied = None
        output = ROOT / "reports" / "segment-review" / str(uuid4())
        result = export_review_packet(store, paper_ids, output, segment_chars=size, source_version=version, excel=args.excel)
        if applied:
            result["import_status"] = applied["status"]
            result["revision_id"] = applied["revision"]["revision_id"]
        print(json.dumps(result, indent=2))
        return 0
    except ProcessingError as exc:
        print("Offline review stopped: " + str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        print("Offline review stopped: invalid local input or unavailable source files. Existing results were preserved.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
