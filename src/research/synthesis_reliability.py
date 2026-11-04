"""Compact v2 preflight, separately authorized one-shot execution, and offline reports."""

from analysis import exploratory_compact
from research.exploratory import ROOT, main as exploratory_main


def main(argv=None):
    # Contract, model, separate receipt and cache are fixed; no fallback/version switch.
    return exploratory_main(argv, contract=exploratory_compact, root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
