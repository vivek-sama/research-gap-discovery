"""Acquirer.acquire returns a failure record when every download attempt fails, whatever the status.

Regression: a DownloadError("timeout") was absent from the status priority list, so when every
attempt timed out, next() raised an uncaught StopIteration instead of returning a failure record.
"""
from pathlib import Path
import tempfile
import unittest

from discovery.models import Paper
from processing.acquisition import Acquirer, DownloadError
from processing.records import ProcessingStore


class ScriptedDownloader:
    """Raises one scripted DownloadError status per URL; never touches the network."""

    def __init__(self, statuses):
        self.statuses, self.calls = list(statuses), []

    def download(self, url):
        self.calls.append(url)
        status = self.statuses[len(self.calls) - 1]
        raise DownloadError(status, f"SYNTHETIC {status} for {url}")


class AcquisitionTimeoutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.store = ProcessingStore(root / "discovery.sqlite3", root)

    def acquire(self, statuses):
        urls = [f"https://example.org/synthetic-{i}.pdf" for i in range(len(statuses))]
        paper = Paper("SYNTHETIC acquisition timeout paper", 2025, ["Synthetic Author"], pdf_urls=urls)
        downloader = ScriptedDownloader(statuses)
        record = Acquirer(self.store, downloader).acquire(paper, approved=True)
        self.assertEqual(len(downloader.calls), len(statuses))
        self.assertNotIn("content_hash", record)  # a failure record, never a saved PDF
        self.assertEqual([a["status"] for a in record["attempts"]], statuses)
        return record

    def test_single_timeout_returns_a_timeout_failure(self):
        self.assertEqual(self.acquire(["timeout"])["status"], "timeout")

    def test_every_attempt_timing_out_returns_a_timeout_failure(self):
        self.assertEqual(self.acquire(["timeout", "timeout"])["status"], "timeout")

    def test_existing_priority_still_wins_over_timeout(self):
        self.assertEqual(self.acquire(["timeout", "access_restricted"])["status"], "access_restricted")

    def test_unexpected_status_falls_back_to_download_failed(self):
        self.assertEqual(self.acquire(["synthetic_unexpected_status"])["status"], "download_failed")


if __name__ == "__main__":
    unittest.main()
