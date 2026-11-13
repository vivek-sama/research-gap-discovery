"""Small explicit commands for processing one paper at a time."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from analysis.paper import PaperAnalyzer
from discovery.transport import Transport
from extraction.reader import Extractor
from .acquisition import Acquirer
from .records import ProcessingError, ProcessingStore, paper_from_dict, paper_id
from .config import data_directory


ROOT = Path(__file__).resolve().parents[2]


def load_papers(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ProcessingError("Input must be a discovery export or a metadata object.")
    records = value.get("papers", [value])
    if "papers" in value:
        records = [*records, *value.get("background_papers", [])]
    if not isinstance(records, list):
        raise ProcessingError("Input papers must be an array.")
    return {paper_id(p): p for p in (paper_from_dict(item) for item in records)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local PDF acquisition, page extraction and individual-paper analysis.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "acquire", "import", "extract", "analyze", "show"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--input", default=str(ROOT / "data/discovery.json"), help="Discovery export or local paper metadata JSON")
        if name != "list":
            cmd.add_argument("--paper-id", required=True)
        if name == "acquire":
            cmd.add_argument("--approve-downloads", action="store_true")
        if name == "import":
            cmd.add_argument("--pdf", required=True, help="Authorized local PDF to copy into ignored data storage")
        if name == "extract":
            cmd.add_argument("--engine", choices=("auto", "pymupdf", "pypdf"), default="auto")
        if name == "analyze":
            cmd.add_argument("--approve-live-analysis", action="store_true")
            cmd.add_argument("--authorize-provider-submission", action="store_true",
                             help="Explicit authorization to send this paper, including any unpublished/confidential material, to Gemini")
            cmd.add_argument("--confirm-paper-match", action="store_true", help="Confirm the acquired PDF is the intended paper")
            cmd.add_argument("--allow-partial", action="store_true")
        if name == "show":
            cmd.add_argument("--kind", choices=("acquisition", "extraction", "analysis"), default="analysis")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            papers = load_papers(args.input)
            print(json.dumps([{"paper_id": ident, "title": p.title, "year": p.year} for ident, p in papers.items()], indent=2))
            return 0
        data = data_directory(ROOT)
        store = ProcessingStore(data / "discovery.sqlite3", data)
        if args.command == "show":
            record = store.get(args.kind, args.paper_id)
            if record is None:
                raise ProcessingError("No successful artifact found for this paper and stage.")
        else:
            papers = load_papers(args.input)
            if args.paper_id not in papers:
                raise ProcessingError("Paper ID is not in the input metadata; use the list command first.")
            paper = papers[args.paper_id]
            if args.command == "import":
                record = Acquirer(store).import_pdf(paper, args.pdf)
            elif args.command == "acquire":
                record = Acquirer(store).acquire(paper, approved=args.approve_downloads)
            elif args.command == "extract":
                record = Extractor(store, engine=args.engine).extract(paper, store.get("acquisition", args.paper_id) or {})
            else:
                if not args.confirm_paper_match:
                    raise ProcessingError("Confirm PDF identity with --confirm-paper-match after inspecting the acquired paper.")
                transport = Transport(store, live=args.approve_live_analysis, max_requests=60)
                analyzer = PaperAnalyzer(store, transport, os.getenv("GEMINI_API_KEY", ""),
                                         os.getenv("GEMINI_ANALYSIS_MODEL") or os.getenv("GEMINI_MODEL", ""))
                extraction = store.get("extraction", args.paper_id) or {}
                acquisition = store.get("acquisition", args.paper_id) or {}
                if extraction.get("content_hash") != acquisition.get("content_hash"):
                    raise ProcessingError("PDF version changed; run extract for the current acquired PDF first.")
                record = analyzer.analyze(paper, extraction,
                                          approved=args.approve_live_analysis,
                                          free_tier_confirmed=os.getenv("FREE_TIER_CONFIRMED", "false").lower() == "true",
                                          submission_authorized=args.authorize_provider_submission, allow_partial=args.allow_partial)
                print(json.dumps({"network_attempts": transport.requests, "cache_hits": transport.cache_hits}), file=sys.stderr)
        if args.command != "show":
            kind = "acquisition" if args.command in {"import", "acquire"} else "extraction" if args.command == "extract" else "analysis"
            output = store.local_path(f"processed/{args.paper_id}/{kind}.json")
            # Failure exports are separate; do not replace an earlier successful analysis.
            if record.get("status") not in {"downloaded", "manually_imported", "extracted", "partial", "analyzed"}:
                output = output.with_name(kind + "-last-failure.json")
            store.export(record, output)
        print(json.dumps(record, indent=2, ensure_ascii=False))
        return 0 if args.command == "show" or record.get("status") in {"downloaded", "manually_imported", "extracted", "analyzed"} else 2
    except ProcessingError as exc:
        print("Processing stopped: " + str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, sqlite3.Error):
        print("Processing stopped: invalid input, inaccessible local storage, or missing configuration. Review command options and local stage records.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
