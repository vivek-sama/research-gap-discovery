"""Bounded private failure artifacts, isolated from caches, reports and approvals."""

from copy import deepcopy
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from analysis.external import read_document
from processing.records import ProcessingError, digest, now
from research.synthesis_diagnostics import empty_diagnostics

MAX_BYTES = 256_000
STATUS = "quarantined_unvalidated_research_draft"


def signature(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False).encode())


def excludes_credentials(text, api_key=""):
    return (not api_key or api_key not in text) and not re.search(
        r"AIza[A-Za-z0-9_-]{30,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", text)


def write_private(path, value):
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_BYTES:
        raise ProcessingError("Private draft exceeds its storage bound.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(encoded)
        file.flush()
        os.fsync(file.fileno())


class QuarantineStore:
    def __init__(self, directory, catalog, contract, input_key, api_key=""):
        self.directory, self.catalog, self.contract = Path(directory), catalog, contract
        self.input_key, self.api_key = input_key, api_key

    def path(self, ident):
        if not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9]{64}", ident):
            raise ProcessingError("Quarantine identity must be an exact request digest.")
        return self.directory / (ident + ".json")

    def capture(self, value, diagnostics):
        """Called only after valid JSON/schema and failed academic validation."""
        safe = {k: deepcopy(diagnostics[k]) for k in empty_diagnostics() if k in diagnostics}
        record = {"schema_version": 1, "status": STATUS, "researcher_approved": False,
            "request_version": self.contract.VERSION, "input_key": self.input_key, "created_at": now(),
            "source_catalog_sha256": signature(self.catalog), "source_catalog": deepcopy(self.catalog),
            "response_sha256": signature(value), "structured_response": deepcopy(value), "diagnostics": safe}
        if hasattr(self.contract, "VALIDATION_RULES_VERSION"):
            record["validation_rules_version"] = self.contract.VALIDATION_RULES_VERSION
        encoded = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        if not excludes_credentials(encoded, self.api_key):
            diagnostics["quarantine_status"] = "credential_excluded"
            return
        if len(encoded.encode()) > MAX_BYTES:
            diagnostics["quarantine_status"] = "size_exceeded"
            return
        try:
            write_private(self.path(self.input_key), record)
            diagnostics.update(quarantine_status="saved", quarantine_id=self.input_key)
        except FileExistsError:
            diagnostics.update(quarantine_status="already_exists", quarantine_id=self.input_key)
        except (OSError, ProcessingError):
            diagnostics["quarantine_status"] = "storage_failed"

    def load(self, ident):
        path = self.path(ident)
        if path.stat().st_size > MAX_BYTES:
            raise ProcessingError("Private quarantine file exceeds its bound.")
        record = read_document(path)
        if (not isinstance(record, dict) or record.get("schema_version") != 1 or record.get("status") != STATUS
                or record.get("researcher_approved") is not False or record.get("input_key") != ident
                # A record saved under an earlier version of this contract stays readable; capture always writes the current one.
                or record.get("request_version") not in getattr(self.contract, "READABLE_VERSIONS", (self.contract.VERSION,))
                or record.get("source_catalog_sha256") != signature(record.get("source_catalog"))
                or record.get("response_sha256") != signature(record.get("structured_response"))
                or not excludes_credentials(json.dumps(record, ensure_ascii=False), self.api_key)):
            raise ProcessingError("Private quarantine identity, integrity or credential checks failed.")
        return record

    def inspect(self, ident, *, private=False):
        record = self.load(ident)
        if record["source_catalog_sha256"] != signature(self.catalog):
            raise ProcessingError("Current validated sources differ from the quarantined snapshot; inspection stopped.")
        diagnosis = self.contract.diagnose(record["structured_response"], self.catalog)
        summary = {**diagnosis, "quarantine_id": ident, "request_version": self.contract.VERSION,
            "http_attempts": 0, "cache_promoted": False, "source_snapshot_matches_current": True}
        if private:
            # Content is written to ignored local storage only, never printed in diagnostics.
            path = self.directory.parent / "inspections" / (ident + "-" + str(uuid4()) + ".json")
            value = {"status": STATUS, "warning": "Private inspection only. Portions passing local checks remain unapproved quarantined drafts.",
                "diagnosis": summary, "structured_response": record["structured_response"], "source_catalog": self.catalog}
            write_private(path, value)
            summary["private_inspection_file"] = str(path)
        return summary
