"""Run every offline test and write a durable, checksummed log. Outbound network is blocked.

Usage, from the repository root with the project's virtual environment:

    python -I tests/run_full_suite.py --log reports/general-purpose-full-suite.log

The -I flag and explicit paths keep imports confined to this checkout.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path
import platform
import socket
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    args = parser.parse_args()
    original = socket.socket.connect
    blocked = []

    def guard(self, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            blocked.append(str(address))
            raise OSError(f"Outbound connection blocked during tests: {address}")
        return original(self, address)
    socket.socket.connect = guard
    stream = io.StringIO()
    started = datetime.now(timezone.utc)
    begin = time.perf_counter()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT / "tests"))
    discovered = suite.countTestCases()
    result = unittest.TextTestRunner(stream=stream, verbosity=1, buffer=True).run(suite)
    code = 0 if result.wasSuccessful() else 1
    lines = ["Research Gap Discovery: full offline regression log",
             f"Command: {' '.join([Path(sys.executable).name, '-I', *sys.argv])}",
             f"Working directory: {ROOT}",
             f"Python: {sys.version}",
             f"Interpreter: {sys.executable}",
             f"Platform: {platform.platform()}",
             f"Source revision: {git('rev-parse', 'HEAD')}",
             f"Branch: {git('rev-parse', '--abbrev-ref', 'HEAD')}",
             f"Tracked changes at run time: {git('status', '--porcelain', '--untracked-files=no') or 'none'}",
             f"Started (UTC): {started.isoformat()}",
             f"Duration (seconds): {time.perf_counter() - begin:.1f}",
             "Outbound network: blocked by a socket guard; loopback permitted",
             f"Outbound connection attempts blocked: {len(blocked)}",
             f"Tests discovered: {discovered}",
             f"Tests executed: {result.testsRun}",
             f"Passed: {result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped)}",
             f"Failures: {len(result.failures)}",
             f"Errors: {len(result.errors)}",
             f"Skipped: {len(result.skipped)}",
             f"Process exit status: {code}", ""]
    for label, items in (("FAILURE", result.failures), ("ERROR", result.errors), ("SKIPPED", result.skipped)):
        for test, detail in items:
            lines.extend([f"{label}: {test}", detail, ""])
    lines.extend(["--- unittest output ---", stream.getvalue()])
    path = Path(args.log)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    Path(str(path) + ".sha256").write_text(f"{checksum}  {path.name}\n", encoding="utf-8")
    print("\n".join(lines[:20]))
    print("Log SHA-256:", checksum)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
