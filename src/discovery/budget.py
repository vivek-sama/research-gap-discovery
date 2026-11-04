"""Reserve approved HTTP attempts durably before sending; never resets a ledger."""

import json
import os
from pathlib import Path
from datetime import datetime, timezone

from .models import DiscoveryError


class AttemptLedger:
    def __init__(self, path, limits):
        self.path = Path(path).resolve()
        self.limits = dict(limits)
        self.snapshot()  # Existing authorization/counters are mandatory.

    def snapshot(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or not isinstance(data.get("attempt_history", []), list)
                    or any(not isinstance(row, dict) for row in data.get("attempt_history", []))):
                raise ValueError()
            for field, limit in self.limits.items():
                value = data[field]
                if type(value) is not int or type(limit) is not int or not 0 <= value <= limit:
                    raise ValueError()
            return data
        except (OSError, ValueError, TypeError, KeyError):
            raise DiscoveryError("Approved request ledger is missing or invalid; no network call was made.", code="request_budget") from None

    def consume(self, field):
        if field not in self.limits:
            raise DiscoveryError("Provider has no allowance in the approved request ledger.")
        lock_path = self.path.with_name(self.path.name + ".lock")
        try:
            lock = lock_path.open("x", encoding="utf-8")
        except FileExistsError:
            raise DiscoveryError("Request ledger is locked; inspect the prior run before resuming.", code="request_budget") from None
        try:
            with lock:
                data = self.snapshot()
                if data[field] >= self.limits[field]:
                    raise DiscoveryError("Approved request allowance exhausted; additional approval is required.", code="request_budget")
                data[field] += 1
                data.setdefault("attempt_history", []).append({"counter": field, "used": data[field],
                    "reserved_at": datetime.now(timezone.utc).isoformat()})
                temporary = self.path.with_name(self.path.name + ".tmp")
                with temporary.open("w", encoding="utf-8") as file:
                    json.dump(data, file, indent=2)
                    file.flush()
                    os.fsync(file.fileno())
                temporary.replace(self.path)
        finally:
            lock_path.unlink()
