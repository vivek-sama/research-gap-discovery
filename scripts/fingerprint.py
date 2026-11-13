"""Behavior fingerprints: one line per item, each with a SHA-256. Offline and read-only.

Usage, from the repository root (PowerShell):

    python scripts/fingerprint.py > ..\\fingerprint.txt

"Behavior preserved" during repository cleanup means the output of this script is
byte-identical before and after a change. It covers:

1. version       every VERSION / *_VERSION string constant defined in src, with its value
2. constant      every model-facing instruction and response schema (all module-level
                 UPPERCASE constants defined in src), plus location-free digests of every
                 version constant and every long string literal in src
3. synthesis     the exact v5.1 synthesis wire body for the frozen five-paper pilot, with
                 its request/cache keys and the approval scope it is authorized under
4. paper         the same for one v6 paper-analysis segment request
5. phase4        diagnose() and partial_synthesis() on the Phase 4 quarantined response
6. data          a manifest of every file under data/ (path, size, SHA-256)

Sections 3-5 and 6 need the researcher's local, gitignored data/ and print SKIPPED lines
without it. Nothing is sent anywhere: sockets are blocked. data/ is only read; the pilot
database is opened on a temporary copy, never in place.

Module names below are the import paths as of the baseline. A module that later moves
must stay importable at its old path, so its lines keep their labels.
"""
import ast
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import socket
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SRC, DATA = ROOT / "src", ROOT / "data"
PILOT_ID = "pilot-d5a6472d7ce14dd28f66a8659dda08af"
QUARANTINE = DATA / "research-sessions/source-0e1176f31119a2d05382fe27e5b92ecf/q/d680587ae69d08b70841d3ac6041c1b29347518c8aab4dc6702b74848c87b790.json"
LONG_LITERAL = 120

# Import paths as of the baseline commit (80e3aa7). __main__ modules are read, not imported.
BASELINE_MODULES = """
analysis.citation_synthesis analysis.consolidation analysis.diagnostics analysis.evidence analysis.exploratory
analysis.exploratory_claims analysis.exploratory_compact analysis.exploratory_crosspaper analysis.external
analysis.model_provenance analysis.paper analysis.quote_recovery analysis.recovered analysis.rejected_capture
analysis.response_validation analysis.review analysis.schema analysis.source_spans analysis.span_resolution
analysis.status analysis.synthesis
api.server api.service api.sessions
discovery.budget discovery.clients discovery.models discovery.pipeline discovery.queries discovery.ranking
discovery.relevance discovery.storage discovery.transport
extraction.reader
processing.acquisition processing.config processing.readonly processing.records
reporting.excel reporting.exploratory reporting.html reporting.research_report reporting.segment_review reporting.span_replay
research.config research.consolidation research.contracts research.demo research.end_to_end research.end_to_end_demo
research.evidence_demo research.evidence_stages research.exploratory research.external_review research.flash_lite_test
research.fulltext research.fulltext_acquisition research.incremental research.independent_pilot research.model
research.model_test research.partial_review research.pilot_cli research.pilot_control research.pilot_demo
research.quality_benchmark research.ranking research.recovered_import research.segment_review research.session_execution
research.session_recovery research.span_replay research.synthesis_diagnostics research.synthesis_quarantine
research.synthesis_recovery research.synthesis_reliability research.synthesis_v3 research.synthesis_v4
research.v4_evaluation research.workflow
verification.challenge verification.engine verification.identity verification.reuse verification.scope verification.support
""".split()


def canonical(value):
    """A JSON-serializable form that does not depend on hash order or memory addresses."""
    if isinstance(value, dict):
        return {k if isinstance(k, str) else repr(canonical(k)): canonical(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((canonical(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True))
    if isinstance(value, (list, tuple)):
        return [canonical(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "pattern"):
        return {"regex": value.pattern, "flags": value.flags}
    return f"<{type(value).__module__}.{type(value).__qualname__}>"


def sha(value):
    if not isinstance(value, (bytes, bytearray)):
        value = json.dumps(canonical(value), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def emit(section, label, digest, note=""):
    print(f"{section}\t{label}\t{digest}" + (f"\t{note}" if note else ""))


def defined_names(path, seen=()):
    """Module-level names assigned in a file. A pure re-export shim is followed to its target."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    names = []
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
        for target in targets:
            for item in ast.walk(target):
                if isinstance(item, ast.Name):
                    names.append(item.id)
    stars = [n.module for n in tree.body if isinstance(n, ast.ImportFrom) and n.module and any(a.name == "*" for a in n.names)]
    if not names and len(stars) == 1 and stars[0] not in seen:
        target = importlib.import_module(stars[0])
        return defined_names(target.__file__, (*seen, stars[0]))
    return list(dict.fromkeys(names))


def is_version(name):
    return name == "VERSION" or name.endswith("_VERSION")


def constants():
    """Sections 1 and 2: per-module constants under baseline import paths, then location-free digests."""
    versions, others = [], []
    for name in BASELINE_MODULES:
        module = importlib.import_module(name)
        for attr in defined_names(module.__file__):
            if not attr.isupper() or attr.startswith("_") or not hasattr(module, attr):
                continue
            value = getattr(module, attr)
            if not isinstance(value, (str, int, float, bool, dict, list, tuple, set, frozenset)):
                continue
            if is_version(attr) and isinstance(value, str):
                versions.append((f"{name}.{attr}", value))
            else:
                others.append((f"{name}.{attr}", value))
    for label, value in versions:
        emit("version", label, sha(value), value)
    for label, value in others:
        emit("constant", label, sha(value), type(value).__name__)
    # Location-free: catches a constant or prompt that changes anywhere in src, including inside
    # functions and __main__ modules, while staying identical when a module only moves.
    pairs, literals = set(), set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    docstrings.add(id(first.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) >= LONG_LITERAL and id(node) not in docstrings:
                literals.add(sha(node.value.encode("utf-8")))
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                for target in node.targets:
                    if isinstance(target, ast.Name) and is_version(target.id):
                        pairs.add((target.id, node.value.value))
    emit("version", "ALL-SRC literal version assignments (location-free set)", sha(sorted(pairs)), f"{len(pairs)} distinct")
    emit("constant", f"ALL-SRC string literals >= {LONG_LITERAL} chars, excluding docstrings (location-free set)", sha(sorted(literals)), f"{len(literals)} distinct")


def pilot_copy(folder):
    """The frozen pilot on a temporary copy: the database (with sidecars), discovery.json and its five PDFs."""
    from processing.records import ProcessingStore
    from research.independent_pilot import Pilot
    copy = Path(folder)
    for name in ("discovery.sqlite3", "discovery.sqlite3-wal", "discovery.sqlite3-shm", "discovery.json"):
        if (DATA / name).is_file():
            shutil.copy2(DATA / name, copy / name)
    store = ProcessingStore(copy / "discovery.sqlite3", copy)
    pilot = Pilot(store, PILOT_ID, analysis_contract="individual-paper-v6")
    for pid in pilot.record()["selected"]:
        relative = store.get("acquisition", pid)["pdf_path"]
        (copy / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(DATA / relative, copy / relative)
    return pilot


def requests():
    """Sections 3 and 4: exact request bodies and the identities they are cached and authorized under."""
    from analysis import citation_synthesis as v5
    from analysis.paper import PaperAnalyzer, analysis_keys, analysis_payload, analysis_segments
    from discovery.transport import request_cache_key
    from processing.records import paper_id
    from research import independent_pilot
    from research.exploratory import URL
    from research.session_execution import prepare_sources
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        pilot = pilot_copy(folder)
        record = pilot.record()
        plan = prepare_sources(pilot._service(), {**pilot._session_fields(), "synthesis_contract": v5.VERSION})
        wire = json.dumps(plan["body"]).encode()
        emit("synthesis", "v5.1 wire body (json.dumps as transmitted)", sha(wire), f"{len(wire)} bytes")
        emit("synthesis", "v5.1 wire body (sort_keys)", sha(plan["body"]))
        emit("synthesis", "request_key (input key)", sha(plan["request_key"]), plan["request_key"])
        emit("synthesis", "source_key", sha(plan["source_key"]), plan["source_key"])
        emit("synthesis", "cache key", sha(request_cache_key(URL, body=plan["body"])), request_cache_key(URL, body=plan["body"]))
        emit("synthesis", "request context", sha(plan["context"]))
        emit("synthesis", "source catalog", sha(plan["catalog"]), f"{len(plan['catalog']['papers'])} papers, {len(plan['catalog']['claims'])} claims, {len(plan['catalog']['evidence'])} evidence")
        preview = pilot.preview("synthesis")
        emit("synthesis", "approval scope_key (authorization signature)", sha(preview["scope_key"]), preview["scope_key"])
        emit("synthesis", "approval signature input [VERSION, pilot, stage, inputs]", sha([independent_pilot.VERSION, pilot.ident, "synthesis", preview["inputs"]]))
        # One v6 paper-analysis segment: the first selected paper, first segment.
        paper = next(p for p in pilot._papers() if paper_id(p) == sorted(record["selected"])[0])
        extraction = pilot._extraction(paper)
        chunks = analysis_segments(paper, extraction, record["segment_chars"], pilot.analysis_contract)
        version, final, key = analysis_keys(paper, extraction, chunks, record["segment_chars"], independent_pilot.MODEL, independent_pilot.PROFILE, contract_version=pilot.analysis_contract)
        analyzer = PaperAnalyzer(pilot.store, None, "preview", independent_pilot.MODEL, segment_chars=record["segment_chars"],
                                 request_profile=independent_pilot.PROFILE, contract_version=pilot.analysis_contract)
        body = analyzer.body(analysis_payload(paper, extraction, chunks[0], 0, len(chunks), pilot.analysis_contract))
        wire = json.dumps(body).encode()
        emit("paper", f"v6 segment 1/{len(chunks)} wire body for {paper_id(paper)} (json.dumps as transmitted)", sha(wire), f"{len(wire)} bytes")
        emit("paper", "v6 segment wire body (sort_keys)", sha(body))
        emit("paper", "segment_version / analysis_version / input_key", sha([version, final, key]), f"{version} {final} {key}")
        plan = pilot.preview("analysis")
        item = next(p for p in plan["inputs"]["papers"] if p["paper_id"] == paper_id(paper))
        emit("paper", "segment request signature (approved-plan entry)", sha(item["segment_request_sha256"][0]), item["segment_request_sha256"][0])
        emit("paper", "analysis approval scope_key (authorization signature)", sha(plan["scope_key"]), plan["scope_key"])
        emit("paper", "analysis approval signature input [VERSION, pilot, stage, inputs]", sha([independent_pilot.VERSION, pilot.ident, "analysis", plan["inputs"]]))


def phase4():
    from analysis import citation_synthesis as v5
    record = json.loads(QUARANTINE.read_text(encoding="utf-8"))
    catalog, response = record["source_catalog"], record["structured_response"]
    diagnosis = v5.diagnose(response, catalog)
    emit("phase4", "diagnose()", sha(diagnosis), f"{len(diagnosis['issues'])} issues")
    partial, portions = v5.partial_synthesis(response, catalog)
    emit("phase4", "partial_synthesis() synthesis", sha(partial), f"{len(partial['semantic_relationships'])} relationships, {len(partial['opportunities'])} opportunities")
    emit("phase4", "partial_synthesis() diagnostics", sha(portions))


def manifest():
    for path in sorted(p for p in DATA.rglob("*") if p.is_file()):
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        emit("data", path.relative_to(DATA).as_posix(), digest.hexdigest(), f"{path.stat().st_size} bytes")


def main():
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SRC))
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")

    def blocked(*args, **kwargs):
        raise OSError("fingerprint.py is offline: network access is blocked")
    socket.socket.connect = blocked
    socket.getaddrinfo = blocked
    constants()
    if (DATA / "discovery.sqlite3").is_file():
        requests()
    else:
        emit("synthesis", "SKIPPED: data/discovery.sqlite3 is absent", "-")
        emit("paper", "SKIPPED: data/discovery.sqlite3 is absent", "-")
    if QUARANTINE.is_file():
        phase4()
    else:
        emit("phase4", "SKIPPED: the Phase 4 quarantine record is absent", "-")
    manifest()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
