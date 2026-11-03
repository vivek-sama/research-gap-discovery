"""Stable IDs and local artifact storage, extending discovery's SQLite store."""

from contextlib import closing
from dataclasses import fields
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from discovery.models import Paper, normalize_doi, normalized_title
from discovery.storage import Store


class ProcessingError(Exception):
    """A sanitized processing failure suitable for local status records."""


def digest(value):
    return hashlib.sha256(value).hexdigest()


def stable_id(*values):
    return digest(json.dumps(values, sort_keys=True, ensure_ascii=False).encode())[:32]


def paper_id(paper):
    if doi := normalize_doi(paper.doi):
        return "paper-" + stable_id("doi", doi)
    for source in ("openalex", "semantic_scholar"):
        if paper.source_ids.get(source):
            return "paper-" + stable_id(source, paper.source_ids[source])
    return "paper-" + stable_id(normalized_title(paper.title), paper.year, sorted(normalized_title(a) for a in paper.authors))


def paper_from_dict(record):
    if not isinstance(record, dict) or not isinstance(record.get("title"), str) or not record["title"].strip():
        raise ProcessingError("Paper metadata must include a nonempty title.")
    names = {f.name for f in fields(Paper)}
    values = {"year": None, **{k: v for k, v in record.items() if k in names}}
    for name in ("authors", "source_urls", "pdf_urls", "publication_status"):
        if name in values and (not isinstance(values[name], list) or any(not isinstance(v, str) for v in values[name])):
            raise ProcessingError(f"Paper {name} must be an array of strings.")
    return Paper(**values)


def now():
    return datetime.now(timezone.utc).isoformat()


class ProcessingStore(Store):
    def __init__(self, path, data_dir):
        super().__init__(path)
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS artifacts (
                kind TEXT, paper_id TEXT, version TEXT, content_hash TEXT, created TEXT, payload TEXT,
                PRIMARY KEY(kind, paper_id, version, content_hash))""")
            db.execute("""CREATE TABLE IF NOT EXISTS processing_events (
                id INTEGER PRIMARY KEY, kind TEXT, paper_id TEXT, created TEXT, payload TEXT)""")

    def put(self, kind, ident, version, content_hash, record):
        payload = {"schema_version": 1, **record, "paper_id": ident}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO artifacts VALUES (?, ?, ?, ?, ?, ?)",
                       (kind, ident, version, content_hash, now(), json.dumps(payload, ensure_ascii=False)))
        return payload

    def get(self, kind, ident, version=None, content_hash=None):
        query, params = "SELECT payload FROM artifacts WHERE kind=? AND paper_id=?", [kind, ident]
        for column, value in (("version", version), ("content_hash", content_hash)):
            if value is not None:
                query += f" AND {column}=?"
                params.append(value)
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(query + " ORDER BY created DESC LIMIT 1", params).fetchone()
        return json.loads(row[0]) if row else None

    def event(self, kind, ident, record):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO processing_events(kind,paper_id,created,payload) VALUES (?,?,?,?)",
                       (kind, ident, now(), json.dumps(record, ensure_ascii=False)))
        return record

    def local_path(self, relative):
        path = (self.data_dir / relative).resolve()
        if not path.is_relative_to(self.data_dir):
            raise ProcessingError("Artifact path must stay inside the local data directory.")
        return path
