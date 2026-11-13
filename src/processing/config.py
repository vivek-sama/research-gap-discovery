"""Optional local storage override; never moves or deletes existing data."""

import os
from pathlib import Path
from .records import ProcessingError


def data_directory(root):
    configured = os.getenv("RESEARCH_DATA_DIR", "").strip()
    if not configured:
        return Path(root) / "data"
    path, project = Path(configured).expanduser().resolve(), Path(root).resolve()
    if path.is_relative_to(project) and not path.is_relative_to(project / "data"):
        raise ProcessingError("Configured data must be inside ignored data/ or outside the repository.")
    return path
