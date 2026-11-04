"""Read-only compact-request preflight. This milestone exposes no live retry command."""

import argparse
import json
from pathlib import Path

from analysis import exploratory_compact
from discovery.models import DiscoveryError
from processing.records import ProcessingError
from research.exploratory import ROOT, prepare


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("preflight",))
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--papers", type=Path, default=ROOT / "data/benchmark-papers.json")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--confirm-free-tier-and-billing-disabled", action="store_true")
    args = parser.parse_args(argv)
    try:
        catalog, cache, ledger, receipt, report, wire = prepare(ROOT, args.data_dir, args.papers,
            args.env_file, free_confirmed=args.confirm_free_tier_and_billing_disabled,
            contract=exploratory_compact)
        report.update(status="prepared_offline_pending_separate_authorization", execution_enabled=False,
            original_one_shot_receipt_present=(ROOT / "data/automated-research/attempt.json").exists(),
            revised_receipt_available=not receipt.exists(),
            output_target_tokens=[2500, 4500], output_estimate_note=
                "Prompt target including JSON/references, not a measured or guaranteed provider output. The 8192 cap retains headroom; no token-count probe was made.",
            alias_counts={k: len(v) for k, v in exploratory_compact.aliases(catalog).items()},
            source_catalog_sha256=exploratory_compact.request_catalog(catalog)["source_catalog_sha256"],
            source_catalog_lossless=True)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (ProcessingError, DiscoveryError, OSError, ValueError, KeyError, TypeError):
        # Do not print unexpected local input values or confidential source content.
        print(json.dumps({"status": "preflight_failed", "http_attempts": 0,
                          "error_category": "configuration_budget_or_source_validation"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
