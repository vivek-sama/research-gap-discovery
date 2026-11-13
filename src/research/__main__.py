"""Practical local commands; network access and provider submission are explicit."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from uuid import UUID

from analysis.paper import PaperAnalyzer
from analysis.status import latest_analysis, usable_analysis
from discovery.clients import OpenAlex, SemanticScholar
from discovery.models import DiscoveryError
from discovery.pipeline import Options, discover
from discovery.queries import GeminiQueries
from discovery.ranking import rank
from discovery.transport import Transport
from extraction.reader import Extractor
from processing.__main__ import load_papers
from processing.acquisition import Acquirer, PublicPDFDownloader
from processing.config import data_directory
from processing.records import ProcessingError, ProcessingStore, paper_id
from .config import load_environment
from .model import JSONModel
from .ranking import review_candidate
from .workflow import build_run, current_conclusions, export_run


ROOT = Path(__file__).resolve().parents[2]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evidence-linked academic research questions and one local HTML report.")
    parser.add_argument("--env-file", help="Explicit private KEY=value file; never executed or printed")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--topic", default="Artificial Intelligence in Venture Capital Investment Decision-Making")
    run_parser.add_argument("--keyword", action="append", default=[])
    run_parser.add_argument("--input", help="Existing discovery export; otherwise use the configured data directory")
    run_parser.add_argument("--discover", action="store_true", help="Generate new queries and call academic metadata APIs")
    run_parser.add_argument("--paper-id", action="append", default=[])
    run_parser.add_argument("--max-papers", type=int, default=5)
    run_parser.add_argument("--max-verify", type=int, default=5)
    run_parser.add_argument("--approve-live", action="store_true", help="Approve bounded Gemini and verification metadata calls")
    run_parser.add_argument("--authorize-provider-submission", action="store_true")
    run_parser.add_argument("--approve-downloads", action="store_true")
    run_parser.add_argument("--confirm-paper-match", action="store_true")
    run_parser.add_argument("--allow-partial", action="store_true")
    run_parser.add_argument("--gemini-limit", type=int, default=30)
    run_parser.add_argument("--metadata-limit", type=int, default=60)
    run_parser.add_argument("--pdf-limit", type=int, default=20)
    run_parser.add_argument("--segment-chars", type=int, default=48000)
    run_parser.add_argument("--excel", action="store_true")
    run_parser.add_argument("--refresh-verification", action="store_true")
    demo = sub.add_parser("demo", help="Entirely synthetic PDF/model/search demonstration; zero network calls")
    demo.add_argument("--excel", action="store_true")
    report = sub.add_parser("report", help="Regenerate outputs from a saved run, without provider calls")
    report.add_argument("--run", required=True)
    report.add_argument("--excel", action="store_true")
    review = sub.add_parser("review")
    review.add_argument("--run", required=True)
    review.add_argument("--candidate-id", required=True)
    review.add_argument("--decision", required=True, choices=("approved", "rejected", "pending"))
    review.add_argument("--comment", default="")
    backup = sub.add_parser("backup")
    backup.add_argument("--destination", required=True)
    args = parser.parse_args(argv)
    command_started = time.perf_counter()
    try:
        if args.env_file:
            load_environment(args.env_file)
        data = data_directory(ROOT)
        store = ProcessingStore(data / "discovery.sqlite3", data)
        if args.command == "backup":
            store.backup(args.destination)
            print("Consistent SQLite backup written; source data unchanged.")
            return 0
        if args.command == "demo":
            from .demo import run_demo
            result = run_demo(data / "synthetic-demo", ROOT / "reports/research-intelligence-demo", excel=args.excel)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"report", "review"}:
            run = json.loads(Path(args.run).read_text(encoding="utf-8"))
            if args.command == "review":
                candidate = next((c for c in run["synthesis"]["candidates"] if c["candidate_id"] == args.candidate_id), None)
                if candidate is None:
                    raise ProcessingError("Candidate is not in the selected saved run.")
                review_candidate(store, candidate, args.decision, args.comment)
                print("Decision recorded; all prior decisions retained. Regenerate the report to display it.")
                return 0
            # A saved run is not re-exported as it was: identity and scope are re-checked first.
            current_conclusions(run, store)
            run_ident = str(UUID(run["run_id"]))
            directory = ROOT / "reports" / run_ident
            if directory.is_dir() and any(directory.iterdir()):
                # Earlier exports are preserved; a regenerated report gets its own new folder.
                directory = directory / ("regenerated-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
            print(json.dumps(export_run(run, directory, excel=args.excel), indent=2))
            return 0
        if not 1 <= args.max_papers <= 50 or not 0 <= args.max_verify <= 15:
            raise ProcessingError("Use 1-50 papers and 0-15 verified candidates; start with 4-5 papers.")
        if not 1 <= args.gemini_limit <= 120 or not 1 <= args.metadata_limit <= 120 or not 1 <= args.pdf_limit <= 120:
            raise ProcessingError("Each provider budget must be between 1 and 120 HTTP attempts.")
        free = os.getenv("FREE_TIER_CONFIRMED", "false").lower() == "true"
        if args.approve_live and (not free or not args.authorize_provider_submission):
            raise ProcessingError("Live calls require independently confirmed free-tier settings and explicit provider-sharing authorization.")
        if args.discover and not args.approve_live:
            raise ProcessingError("New discovery requires --approve-live; otherwise supply an existing export.")
        gemini = Transport(store, live=args.approve_live, max_requests=args.gemini_limit, timeout=60)
        metadata = Transport(store, live=args.approve_live, max_requests=args.metadata_limit)
        model_name = os.getenv("GEMINI_ANALYSIS_MODEL") or os.getenv("GEMINI_MODEL", "")
        api_key = os.getenv("GEMINI_API_KEY", "")
        model = JSONModel(gemini, api_key, model_name, approved=args.approve_live,
                          sharing_authorized=args.authorize_provider_submission, free_tier_confirmed=free) if args.approve_live else None
        sources = [OpenAlex(metadata, os.getenv("OPENALEX_API_KEY", ""), limit=10),
                   SemanticScholar(metadata, os.getenv("SEMANTIC_SCHOLAR_API_KEY", ""), limit=10)]
        if args.discover:
            if os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}:
                raise ProcessingError("Paid API usage is disabled.")
            generator = GeminiQueries(gemini, api_key, model_name, free_tier_confirmed=free)
            discovery = discover(args.topic, args.keyword, generator, sources, store, Options(max_papers=min(args.max_papers, 50), expansion_seeds=1))
            store.export(discovery, data / "discovery.json")
            input_path = data / "discovery.json"
        else:
            input_path = Path(args.input) if args.input else data / "discovery.json"
            discovery = json.loads(input_path.read_text(encoding="utf-8"))
        available = load_papers(input_path)
        if args.paper_id and not set(args.paper_id) <= set(available):
            raise ProcessingError("One or more selected paper identifiers are absent from the input export.")
        selected = rank([p for ident, p in available.items() if not args.paper_id or ident in args.paper_id], args.topic, args.keyword)[:args.max_papers]
        analyses, processing, confirmed = [], [], {}
        downloader = PublicPDFDownloader(max_requests=args.pdf_limit)
        for paper in selected:
            acquired = Acquirer(store, downloader).acquire(paper, approved=args.approve_downloads)
            extraction = Extractor(store).extract(paper, acquired)
            old = latest_analysis(store, paper_id(paper))
            if old and old.get("content_hash") == extraction.get("content_hash") and old.get("extraction_version") == extraction.get("extraction_version"):
                analysis = {**old, "cache_hit": True}
            elif args.approve_live and args.confirm_paper_match and extraction.get("status") in {"extracted", "partial"}:
                analysis = PaperAnalyzer(store, gemini, api_key, model_name, segment_chars=args.segment_chars).analyze(paper, extraction,
                    approved=True, free_tier_confirmed=free, submission_authorized=args.authorize_provider_submission, allow_partial=args.allow_partial)
            else:
                analysis = {"status": "not_analyzed", "errors": ["Requires an authorized extracted PDF, source identity confirmation and live approval."]}
            processing.append({"paper_id": paper_id(paper), "acquisition": acquired["status"], "extraction": extraction["status"], "analysis": analysis["status"], "errors": analysis.get("errors", [])})
            if usable_analysis(analysis):
                analyses.append(analysis)
                if args.confirm_paper_match:
                    # The researcher's confirmation applies to these exact acquired bytes only.
                    confirmed[paper_id(paper)] = analysis["content_hash"]
        run = build_run(args.topic, store, analyses, discovery=discovery, model=model, sources=sources,
                        verification_approved=args.approve_live, max_verify=args.max_verify, refresh=args.refresh_verification, confirmed_identities=confirmed)
        run["processing"] = processing
        run["metrics"]["total_processing_seconds"] = round(time.perf_counter() - command_started, 3)
        run["api_usage"] = {"gemini_http_attempts": gemini.requests, "metadata_http_attempts": metadata.requests,
                            "pdf_http_attempts": downloader.requests, "gemini_cache_hits": gemini.cache_hits, "metadata_cache_hits": metadata.cache_hits}
        store.update_run(run)
        location = store.local_path("research-runs/" + run["run_id"] + ".json")
        store.export(run, location)
        output = export_run(run, ROOT / "reports" / run["run_id"], excel=args.excel)
        print(json.dumps({"run": str(location), "outputs": output, "metrics": run["metrics"], "api_usage": run["api_usage"]}, indent=2))
        return 0
    except (ProcessingError, DiscoveryError) as exc:
        print("Research workflow stopped: " + str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        print("Research workflow stopped: invalid input, missing local files or inaccessible storage. Existing results were preserved.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
