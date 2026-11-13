"""V4 cross-paper inference, deterministic paper sections, and private draft diagnosis."""

import argparse
import json
import os
from pathlib import Path
import sys

from analysis import exploratory_crosspaper as contract
from analysis.exploratory import build_catalog
from analysis.external import read_document
from discovery.models import DiscoveryError
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError, digest
from research.exploratory import ROOT, main as exploratory_main, request_body
from research.model_test import FLASH_LITE_PROFILE, wire_body
from research.synthesis_quarantine import QuarantineStore


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in {"diagnose", "inspect"}:
        return exploratory_main(args, contract=contract, root=ROOT)
    parser = argparse.ArgumentParser(description="Offline diagnosis; private inspection files are never research reports.")
    parser.add_argument("command", choices=("diagnose", "inspect"))
    parser.add_argument("--quarantine-id", required=True)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--papers", type=Path, default=ROOT / "data/benchmark-papers.json")
    selected = parser.parse_args(args)
    try:
        catalog = build_catalog(ReadOnlyStore(selected.data_dir), read_document(selected.papers))
        key = digest(json.dumps(wire_body(request_body(catalog, contract=contract), FLASH_LITE_PROFILE)).encode())
        if selected.quarantine_id != key:
            raise ProcessingError("Quarantine request differs from current validated sources or contract.")
        store = QuarantineStore(ROOT / "data/synthesis-v4/quarantine", catalog, contract, key, os.getenv("GEMINI_API_KEY", ""))
        summary = store.inspect(key, private=selected.command == "inspect")
        print(json.dumps(summary, indent=2))
        return 0
    except (ProcessingError, DiscoveryError, OSError, ValueError, KeyError, TypeError, RecursionError):
        print(json.dumps({"status": "inspection_stopped", "http_attempts": 0,
            "error_category": "missing_corrupt_incompatible_or_changed_private_draft"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
