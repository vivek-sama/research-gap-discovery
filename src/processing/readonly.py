"""Read existing artifacts through SQLite's read-only mode, without schema setup."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from .records import ProcessingError


class ReadOnlyStore:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).resolve()
        self.path = self.data_dir / "discovery.sqlite3"
        if not self.path.is_file():
            raise ProcessingError("Existing research database is missing; no database was created.")

    def _rows(self, query, params=()):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            return db.execute(query, params).fetchall()

    def artifacts(self, kind, ident):
        return [{"version": v, "key": k, "record": json.loads(raw)} for v, k, raw in self._rows(
            "SELECT version,content_hash,payload FROM artifacts WHERE kind=? AND paper_id=? ORDER BY created,rowid", (kind, ident))]

    def get(self, kind, ident, version=None, content_hash=None):
        matches = [row for row in self.artifacts(kind, ident) if (version is None or row["version"] == version)
                   and (content_hash is None or row["key"] == content_hash)]
        return matches[-1]["record"] if matches else None

    def cached(self, key):
        rows = self._rows("SELECT payload FROM cache WHERE key=? AND expires>?", (key, time.time()))
        return json.loads(rows[0][0]) if rows else None

    def events(self, kind, ident):
        return [json.loads(raw) for (raw,) in self._rows(
            "SELECT payload FROM processing_events WHERE kind=? AND paper_id=? ORDER BY id", (kind, ident))]

    def local_path(self, relative):
        path = (self.data_dir / relative).resolve()
        if not path.is_relative_to(self.data_dir):
            raise ProcessingError("Artifact path must stay inside the local data directory.")
        return path
