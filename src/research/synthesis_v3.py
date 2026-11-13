"""Claim-only v3 synthesis with deterministic source citations and bounded execution."""

from analysis import exploratory_claims
from research.exploratory import ROOT, main as exploratory_main


def main(argv=None):
    return exploratory_main(argv, contract=exploratory_claims, root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
