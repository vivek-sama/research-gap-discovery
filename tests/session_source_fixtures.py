"""A real research session whose saved run has one question answered by two verified sources. SYNTHETIC only.

Built on the existing four-paper session fixture. Its synthetic papers are given DOIs, and each PDF's
first page carries the title, author and DOI, so real identity inspection verifies them. Production
challenge assessment is applied to a located page quotation from two of them. The saved run is
written before the session is bootstrapped, so the session's immutable reference covers it.
"""
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

import external_fixtures
from discovery.models import Paper
from minimal_fixtures import minimal_fixture
from processing.records import paper_from_dict
from research.fulltext import inspect_identity
from research.fulltext_acquisition import save_identity
from verification import challenge as chal

QUOTE = external_fixtures.QUOTE
OUTCOME = {"dimension": "outcome", "question_constraint": "investment decisions", "study_scope": "investment decisions", "alignment": "same"}


def _paper(title, year, authors, **kw):
    index = int(title.rsplit(" ", 1)[1])
    return Paper(title, year, authors, doi=f"10.9999/session-source-{index}", **kw)


def _pdf(make):
    def build(texts):
        index = int(texts[0].split("TEST ONLY ")[1].split(".")[0]) + 1
        return make([f"SYNTHETIC external benchmark {index} Fixture Author 10.9999/session-source-{index} " + texts[0], *texts[1:]])
    return build


def two_source_session(root):
    root = Path(root)
    with patch.object(external_fixtures, "Paper", _paper), patch.object(external_fixtures, "make_pdf", _pdf(external_fixtures.make_pdf)):
        service = minimal_fixture(root)
    store = service.store
    metadata = service.metadata()
    for pid, record in metadata.items():
        paper = paper_from_dict(record)
        report = inspect_identity(store.local_path(store.get("acquisition", pid)["pdf_path"]).read_bytes(), paper)
        assert report["status"] == "verified", report
        save_identity(store, paper, report)
    run_path = Path(json.loads((root / "data/synthesis-review-recovery/recovery-summary.json").read_text(encoding="utf-8"))["files"]["json"])
    run = json.loads(run_path.read_text(encoding="utf-8"))
    candidate = run["synthesis"]["candidates"][0]
    pids = sorted(metadata)[:2]
    sources = [chal.challenge_source(paper_from_dict(metadata[pid]), store) for pid in pids]
    assessments = [chal.assess_study({"ref": "S1", "relationship": "direct_answer", "same_outcome": "yes", "same_population_or_setting": "yes",
                                      "rationale": "SYNTHETIC scripted judgment that this study answers the question.", "scope_checks": [OUTCOME],
                                      "evidence": [{"quote": QUOTE, "page_number": 1}]}, source) for source in sources]
    assert [a["evidence_tier"] for a in assessments] == ["verified_source_passage"] * 2, [a["evidence_tier"] for a in assessments]
    coverage = {"planned_queries": ["q1", "q2", "q3"], "queries_executed": ["q1", "q2", "q3"], "operations": [], "completed": 3, "failed": 0,
                "facets_executed": ["exact_conceptual_match", "alternative_terminology", "same_outcome"], "databases": ["synthetic"], "date_constraint": None}
    search = {"coverage": coverage, "papers": [{"paper_id": pid, **metadata[pid]} for pid in pids], "found_by": {}}
    plan = {"queries": [], "independence": {}, "facets_covered": coverage["facets_executed"]}
    result = chal.finalize(candidate, plan, search, sources, assessments, model="synthetic-scripted-verifier")
    assert result["status"] == "substantially_addressed", result["status"]
    run["verification"][candidate["candidate_id"]] = result
    run_path.write_text(json.dumps(run), encoding="utf-8")
    return service, {"candidate_id": candidate["candidate_id"], "paper_ids": pids, "run_path": run_path}


def set_identity_status(service, pid, status):
    """Change one synthetic identity record's status in place, as when a source's identity is withdrawn for review."""
    with sqlite3.connect(service.store.path) as db:
        rows = db.execute("SELECT rowid, payload FROM artifacts WHERE kind='pdf_identity' AND paper_id=?", (pid,)).fetchall()
        assert rows
        for rowid, payload in rows:
            db.execute("UPDATE artifacts SET payload=? WHERE rowid=?", (json.dumps({**json.loads(payload), "status": status}), rowid))
    db.close()


def remove_identity(service, pid):
    with sqlite3.connect(service.store.path) as db:
        db.execute("DELETE FROM artifacts WHERE kind='pdf_identity' AND paper_id=?", (pid,))
    db.close()


def pdf_path(service, pid):
    return service.store.local_path(service.store.get("acquisition", pid)["pdf_path"])
