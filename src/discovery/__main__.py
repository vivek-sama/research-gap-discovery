"""Run with python -m discovery after putting src on PYTHONPATH."""

import argparse
import json
import os
from pathlib import Path
import sys

from .clients import OpenAlex, SemanticScholar
from .models import DiscoveryError
from .pipeline import Options, discover
from .queries import GeminiQueries, ManualQueries
from .storage import Store
from .transport import Transport
from processing.config import data_directory


def main(argv=None):
    parser = argparse.ArgumentParser(description="Phase 1 academic metadata discovery; no PDF downloads.")
    parser.add_argument("--topic", default="Artificial Intelligence in Venture Capital")
    parser.add_argument("--keyword", action="append", default=[])
    parser.add_argument("--manual-query", "--query", dest="manual_queries", action="append", default=[],
                        help="Manual search query (repeatable; explicitly bypasses Gemini query generation)")
    parser.add_argument("--manual-query-file", default=None,
                        help="Text file containing manual search queries (one per line; explicitly bypasses Gemini)")
    parser.add_argument("--approve-live-calls", action="store_true", help="Explicitly authorize this run's API requests")
    parser.add_argument("--max-papers", type=int, default=20)
    parser.add_argument("--expansion-seeds", type=int, default=3)
    parser.add_argument("--per-source-limit", type=int, default=20)
    parser.add_argument("--start-year", type=int, default=2020)
    parser.add_argument("--end-year", type=int, default=Options().end_year)
    parser.add_argument("--output", default="discovery.json", help="JSON filename inside the ignored data directory")
    args = parser.parse_args(argv)
    try:
        # This phase intentionally has no paid execution path, even if the legacy flag is set.
        if os.getenv("ENABLE_PAID_API", "false").lower() not in {"false", "0", ""}:
            raise DiscoveryError("Paid API usage is unsupported in Phase 1; set ENABLE_PAID_API=false.")
        if not args.approve_live_calls:
            raise DiscoveryError("Live API calls are disabled. Use --approve-live-calls only after approving provider calls.")

        manual_mode = bool(args.manual_queries or args.manual_query_file)
        if manual_mode:
            queries_list = list(args.manual_queries)
            if args.manual_query_file:
                qfile = Path(args.manual_query_file)
                if not qfile.is_file():
                    raise DiscoveryError(f"Manual query file does not exist: {qfile}")
                queries_list.extend(line.strip() for line in qfile.read_text(encoding="utf-8").splitlines() if line.strip())
            generator = ManualQueries(queries_list)
        else:
            if os.getenv("FREE_TIER_CONFIRMED", "false").lower() != "true":
                raise DiscoveryError("Set FREE_TIER_CONFIRMED=true only after verifying billing is disabled for these provider accounts.")
            api_key, model = os.getenv("GEMINI_API_KEY", ""), os.getenv("GEMINI_MODEL", "")
            if not api_key or not model:
                raise DiscoveryError("Set GEMINI_API_KEY and GEMINI_MODEL before running discovery.")

        if not 1 <= args.per_source_limit <= 100:
            raise ValueError("Per-source limit must be between 1 and 100.")
        options = Options(args.start_year, args.end_year, args.max_papers, args.expansion_seeds)
        root = Path(__file__).resolve().parents[2]
        data = data_directory(root)
        output = (data / args.output).resolve()
        if not output.is_relative_to(data.resolve()) or output.suffix.lower() != ".json":
            raise ValueError("Output must be a .json file inside the ignored data directory.")
        store = Store(data / "discovery.sqlite3")
        transport = Transport(store, live=True)

        if not manual_mode:
            generator = GeminiQueries(transport, api_key, model, free_tier_confirmed=True)

        common = {"start_year": options.start_year, "end_year": options.end_year, "limit": args.per_source_limit}
        sources = [OpenAlex(transport, os.getenv("OPENALEX_API_KEY", ""), **common),
                   SemanticScholar(transport, os.getenv("SEMANTIC_SCHOLAR_API_KEY", ""), **common)]
        record = discover(args.topic, args.keyword, generator, sources, store, options)
        net_attempts = transport.requests if isinstance(transport.requests, int) else 0
        c_hits = transport.cache_hits if isinstance(transport.cache_hits, int) else 0
        metrics = {"network_attempts": net_attempts, "cache_hits": c_hits}
        Store.export(record, output)
        print(json.dumps({"status": record["status"], "papers": len(record["papers"]),
                          "output": str(output), **metrics}, indent=2))
        for error in record["errors"]:
            print(error["source"] + ": " + error["message"], file=sys.stderr)
        return 0 if record["status"] == "complete_within_bounds" else 2
    except (DiscoveryError, ValueError, OSError) as exc:
        print(f"Discovery stopped: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
