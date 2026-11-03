"""Explicit dotenv loading for known credential/config names; never executes shell text."""

import os
from pathlib import Path

from processing.records import ProcessingError


def load_environment(path):
    allowed = {"GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_ANALYSIS_MODEL", "OPENALEX_API_KEY",
               "SEMANTIC_SCHOLAR_API_KEY", "ENABLE_PAID_API", "FREE_TIER_CONFIRMED", "RESEARCH_DATA_DIR"}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip()
        if not separator or key not in allowed:
            raise ProcessingError("Environment file must contain only supported KEY=value settings.")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(key, value)
