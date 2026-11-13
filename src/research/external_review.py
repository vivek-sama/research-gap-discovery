"""Validate/import external ChatGPT drafts offline; no credentials or API clients."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

from analysis.external import persist_import, read_document, validate_import
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "import"))
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--papers", type=Path, required=True)
    parser.add_argument("--drafts", type=Path, required=True)
    parser.add_argument("--quarantine-invalid-claims", action="store_true", help="Preserve invalid non-objective claims separately; never make them selectable")
    args = parser.parse_args(argv)
    try:
        store = ReadOnlyStore(args.data_dir)
        document, manifest = read_document(args.drafts), read_document(args.papers)
        bundles = (persist_import if args.command == "import" else validate_import)(store, document, manifest, quarantine_invalid=args.quarantine_invalid_claims)
        print(json.dumps({"status": "imported_external_drafts" if args.command == "import" else "validated",
                          "api_requests": 0, "approved": False, "papers": [{"paper_id": b["paper_id"],
                          "physical_pages": b["pdf_pages"], "extraction_status": b["extraction_status"],
                          "reviewable_claims": len(b["claims"]), "candidate_questions": sum(c["role"] == "gaps" for c in b["claims"]),
                          "quarantined": [{"location": c["source_location"], "reason": c["reason"]} for c in b["quarantined_claims"]]} for b in bundles]}, indent=2))
        return 0
    except ProcessingError as exc:
        print("External draft import stopped: " + str(exc), file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
        print("External draft import stopped: invalid local input or unavailable database. No approval was recorded.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
