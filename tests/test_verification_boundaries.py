"""Saved verification results and the older verify() route meet current identity and scope requirements.

Regressions for the two blockers in reports/codex-release-blocker-final-reaudit.md:
B1, a saved verification promoted an unconfirmed or changed PDF to verified answering evidence;
B2, the older verify() workflow reported an adult-only study as answering an infant question.
Every provider reply here is scripted and SYNTHETIC. No network access is permitted.
"""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from analysis.paper import PaperAnalyzer
from analysis.synthesis import synthesize
from discovery.models import Paper
from extraction.reader import Extractor
from processing.acquisition import Acquirer
from processing.records import ProcessingStore, paper_id
from research.demo import FixturePaperTransport, synthetic_pdf
from research.fulltext import inspect_identity
from research.fulltext_acquisition import save_identity
from research.workflow import build_run, current_conclusions, export_run
from verification import challenge as chal
from verification import engine
from verification.reuse import current_result

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "SYNTHETIC Does treatment reduce relapse in infants?"
ADULT = "The treatment reduced relapse in adult trial participants."
INFANT = "The treatment reduced relapse in infant trial participants."
GAP_QUOTE = "Future research should test whether treatment reduces relapse in infants."
FILLER = " SYNTHETIC filler text so that extraction reports a complete page of readable material for this fixture document." * 3
OUTCOME = {"dimension": "outcome", "question_constraint": "relapse", "study_scope": "relapse", "alignment": "same"}
INFANTS = {"dimension": "population", "question_constraint": "infants", "study_scope": "infants", "alignment": "same"}
ADDRESSED = {"already_addressed", "substantially_addressed"}


def judgment(population="yes", outcome="yes", checks=(OUTCOME, INFANTS)):
    return {"same_outcome": outcome, "same_population_or_setting": population, "scope_checks": list(checks)}


EXACT = judgment()
ADULT_ONLY = judgment("no", checks=(OUTCOME, {**INFANTS, "study_scope": "adults", "alignment": "different"}))


class Scripted:
    """Scripted provider. Every call is counted; a reused result must add none."""
    model = "synthetic-scripted-verifier"

    def __init__(self, quote=INFANT, scope=EXACT, page=1):
        self.calls, self.quote, self.scope, self.page = [], quote, scope, page

    def generate(self, version, instruction, payload, schema, **kw):
        self.calls.append(version)
        if version.startswith("cross-paper"):
            claims = [c for c in payload["claims"].values() if c["type"] == "gap" and c["text"] == QUESTION]
            return {"candidates": [{"question": QUESTION, "relationship": "recurring", "claim_ids": [c["claim_id"] for c in claims], "counter_claim_ids": [],
                    "evidence_ids": [e for c in claims for e in c["evidence_ids"]], "rationale": "SYNTHETIC recurring gap.", "uncertainty": "SYNTHETIC.",
                    "comparability": "unknown", "methodology_suggestions": "SYNTHETIC.", "importance_basis": "adjacent", "importance_reason": "SYNTHETIC.",
                    "feasibility_basis": "unknown", "feasibility_reason": "SYNTHETIC."}]}
        if version.endswith(":queries"):
            return {"queries": ["synthetic relapse treatment trial", "synthetic relapse outcome study"]}
        if version.startswith("challenge-queries"):
            return {"queries": [{"facet": f, "query": f"synthetic relapse {f}"} for f in ("exact_conceptual_match", "alternative_terminology", "same_outcome")]}
        base = {"relationship": "direct_answer", "rationale": "SYNTHETIC: the trial measured relapse after treatment and states its participants.",
                "evidence": [{"quote": self.quote, "page_number": self.page}], **self.scope}
        if version.startswith("challenge-assessment"):
            return {"assessments": [{"ref": s["ref"], **base} for s in payload["studies"]]}
        wanted = set(schema["properties"]["assessments"]["items"]["required"])  # older engines ask for fewer fields
        return {"assessments": [{k: v for k, v in {"paper_id": s["paper_id"], **base}.items() if k in wanted} for s in payload["studies"]]}


class Forbidden:
    model = "synthetic-scripted-verifier"

    def generate(self, *a, **k):
        raise AssertionError("A reused verification must not call a model.")


class Search:
    def __init__(self, name, paper):
        self.name, self.paper, self.log = name, paper, []

    def search(self, query):
        return [self.paper]

    def search_ssrn(self, query):
        return [self.paper]


class World:
    """Two source studies sharing the infant question, and one answering study."""

    def __init__(self, root, sentence=INFANT, certify=True, abstract_only=False, status=None):
        marked = {"publication_status": list(status)} if status else {}  # e.g. the dashboard's synthetic_fixture marker
        self.root = Path(root)
        self.store = ProcessingStore(self.root / "data/discovery.sqlite3", self.root / "data")
        self.analyses = []
        for i in (1, 2):
            paper = Paper(f"SYNTHETIC source study {i}", 2024, ["Synthetic Author"], doi=f"10.9999/boundary-source-{i}", abstract="SYNTHETIC source abstract.", **marked)
            ev = [{"quote": GAP_QUOTE, "page_number": 1}]
            self.analyses.append(self.ingest(paper, f"SYNTHETIC source document. {GAP_QUOTE}", {"research_objective": {"text": "SYNTHETIC", "evidence": ev},
                "main_findings": [{"text": GAP_QUOTE, "evidence": ev}], "limitations": [], "future_research": [],
                "gaps": [{"question": QUESTION, "kind": "explicit", "reason_unanswered": "SYNTHETIC.", "evidence": ev}]}))
        self.paper = Paper("SYNTHETIC relapse treatment trial", 2021, ["Synthetic Clinician"], doi="10.9999/boundary-trial",
                           abstract=f"SYNTHETIC abstract. {sentence}" if abstract_only else "SYNTHETIC abstract of a relapse trial.", **marked)
        self.sentence, self.content = sentence, None
        if not abstract_only:
            self.analysis = self.ingest(self.paper, self.text(sentence), self.answer_analysis(sentence))
            if certify:
                save_identity(self.store, self.paper, inspect_identity(self.content, self.paper))

    def text(self, sentence):
        return f"{self.paper.title} Synthetic Clinician {self.paper.doi} {sentence}"

    @staticmethod
    def answer_analysis(sentence):
        ev = [{"quote": sentence, "page_number": 1}]
        return {"research_objective": {"text": "SYNTHETIC", "evidence": ev}, "main_findings": [{"text": sentence, "evidence": ev}], "limitations": [], "future_research": [], "gaps": []}

    def ingest(self, paper, text, value, name=None):
        content = synthetic_pdf(text + FILLER)
        if paper.title.startswith("SYNTHETIC relapse"):
            self.content = content
        path = self.root / (name or f"in-{paper_id(paper)[:14]}.pdf")
        path.write_bytes(content)
        acquired = Acquirer(self.store).import_pdf(paper, path)
        extraction = Extractor(self.store, engine="pypdf").extract(paper, acquired)
        result = PaperAnalyzer(self.store, FixturePaperTransport([value]), "synthetic-key", "gemini-synthetic-fixture").analyze(
            paper, extraction, approved=True, free_tier_confirmed=True, submission_authorized=True)
        assert result["status"] == "analyzed", result.get("errors")
        return result

    def sources(self):
        return [Search("openalex", self.paper), Search("semantic_scholar", self.paper)]

    def confirmed(self):
        return {paper_id(self.paper): self.analysis["content_hash"]}

    def change_bytes(self):
        path = self.store.local_path(self.store.get("acquisition", paper_id(self.paper))["pdf_path"])
        path.write_bytes(path.read_bytes() + b"\n%SYNTHETIC byte change\n")

    def replace_pdf(self, certify):
        """A different, genuine-looking version of the same publication. Its own identity may be verified."""
        sentence = self.sentence + " A SYNTHETIC revised edition."
        self.analysis = self.ingest(self.paper, self.text(sentence), self.answer_analysis(self.sentence), name="replacement.pdf")
        if certify:
            save_identity(self.store, self.paper, inspect_identity(self.content, self.paper))

    def candidate(self):
        return {"candidate_id": "boundary-candidate", "question": QUESTION, "rationale": "SYNTHETIC.", "adequately_supported": True, "verification_queries": []}


def html_statuses(path):
    """Every candidate's verification status as the HTML coverage section states it (one line per candidate)."""
    return re.findall(r"<details><summary>[^<]*: ([a-z_]+)</summary>", Path(path).read_text(encoding="utf-8"))


def workbook_statuses(path):
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(path) as archive:
        for name in sorted(n for n in archive.namelist() if n.startswith("xl/worksheets/")):
            rows = [["".join(t.text or "" for t in c.iter("{%s}t" % ns["m"])) for c in row.findall("m:c", ns)] for row in ET.fromstring(archive.read(name)).iter("{%s}row" % ns["m"])]
            if rows and rows[0][:3] == ["Candidate ID", "Status", "Reason"]:
                return [r[1] for r in rows[1:]]
    raise AssertionError("Verification sheet missing")


class Boundary(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        for target in ("socket.socket.connect", "socket.getaddrinfo"):
            guard = patch(target, side_effect=AssertionError("ZERO network permitted")); guard.start(); self.addCleanup(guard.stop)
        env = patch.dict(os.environ, {"ENABLE_PAID_API": "false", "FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "synthetic-provider-key"}); env.start(); self.addCleanup(env.stop)
        self.worlds = 0

    def world(self, **kw):
        self.worlds += 1
        return World(self.root / f"w{self.worlds}", **kw)

    def challenge(self, world, model=None, **kw):
        return chal.run_challenge(world.candidate(), world.store, world.sources(), model or Scripted(), approved=True, **kw)

    def legacy(self, world, model=None, confirmed=None, **kw):
        return engine.verify(world.candidate(), world.store, world.sources(), model=model or Scripted(), queries=["q1", "q2"], approved=True, confirmed_identities=confirmed, **kw)

    def run_record(self, world, model, **kw):
        return build_run("SYNTHETIC infant relapse", world.store, world.analyses, model=model, sources=world.sources(), max_verify=1, synthetic=True, **kw)

    def exported(self, run):
        files = export_run(run, self.root / ("report-" + run["run_id"]), excel=True)
        return {"html": html_statuses(files["html"]), "excel": workbook_statuses(files["excel"]),
                "json": [v["status"] for v in json.loads(json.dumps(run))["verification"].values()], "count": run["metrics"]["already_addressed_candidates"]}

    def assertDemoted(self, result, historical):
        self.assertNotIn(result["status"], ADDRESSED)
        self.assertEqual(result["reuse_validation"]["historical"]["status"], historical)
        self.assertFalse(result["reuse_validation"]["current"])
        self.assertTrue(all(a.get("evidence_tier") != "verified_source_passage" and (a.get("provisional", True) or a["relationship"] != "direct_answer") for a in result["assessments"]))


class CachedVerificationIdentityTests(Boundary):
    """B1: a saved verdict holds only while its exact source and requirements still hold."""

    def test_00_codex_reproduction_prefix_cache_of_unconfirmed_pdf_is_not_exported_as_answered(self):
        world = self.world(certify=False)
        code = subprocess.run(["git", "show", "3d4e1e8:src/verification/engine.py"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        path = self.root / "engine_3d4e1e8.py"; path.write_text(code, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("engine_3d4e1e8", path); old = importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
        topic = "SYNTHETIC infant relapse"
        candidate = synthesize(world.analyses, world.store, topic=topic)["candidates"][0]
        saved = old.verify(candidate, world.store, world.sources(), model=Scripted(), queries=["q1", "q2"], approved=True)
        self.assertEqual(saved["status"], "already_addressed")  # the genuine pre-fix record
        run = build_run(topic, world.store, world.analyses, model=None, verification_approved=False, max_verify=0, synthetic=True)
        result = run["verification"][candidate["candidate_id"]]
        self.assertDemoted(result, "already_addressed")
        self.assertEqual(result["assessments"][0]["scope"], "unconfirmed_pdf_text")
        self.assertTrue(result["assessments"][0]["provisional"])
        report = self.exported(run)
        self.assertEqual((report["html"], report["excel"], report["json"], report["count"]), ([result["status"]], [result["status"]], [result["status"]], 0))
        self.assertEqual(world.store.get("verification", candidate["candidate_id"])["status"], "already_addressed")  # history is not rewritten

    def test_01_unchanged_verified_source_is_reused_without_a_model_request(self):
        world = self.world()
        first = self.challenge(world)
        self.assertEqual(first["status"], "substantially_addressed")
        again = chal.run_challenge(world.candidate(), world.store, world.sources(), Forbidden(), approved=True)
        self.assertTrue(again["cache_hit"])
        self.assertEqual(again["status"], "substantially_addressed")
        self.assertTrue(again["reuse_validation"]["current"])
        self.assertEqual(again["assessments"][0]["evidence_tier"], "verified_source_passage")
        legacy = self.legacy(world)
        self.assertEqual(legacy["status"], "already_addressed")
        reused = self.legacy(world, model=Forbidden())
        self.assertTrue(reused["cache_hit"])
        self.assertEqual(reused["status"], "already_addressed")

    def test_02_missing_identity_evidence_at_use_removes_verified_standing(self):
        world = self.world(certify=False)
        saved = self.legacy(world, confirmed=world.confirmed())
        self.assertEqual(saved["status"], "already_addressed")
        # The same saved record, used where the hash-bound confirmation is no longer supplied.
        result = current_result(saved, world.store, candidate=world.candidate())
        self.assertDemoted(result, "already_addressed")
        self.assertIn("source_changed_since_assessment", " ".join(result["reuse_validation"]["issues"]))

    def test_03_changed_pdf_bytes(self):
        world = self.world()
        self.assertEqual(self.challenge(world)["status"], "substantially_addressed")
        legacy = self.legacy(world)
        self.assertEqual(legacy["status"], "already_addressed")
        world.change_bytes()
        result = chal.run_challenge(world.candidate(), world.store, world.sources(), Forbidden(), approved=True)
        self.assertTrue(result["cache_hit"])
        self.assertDemoted(result, "substantially_addressed")
        self.assertEqual(result["assessments"][0]["evidence_tier"], "unconfirmed_document")
        self.assertEqual(result["assessments"][0]["evidence_states"]["pdf_identity"], "saved_judgment_not_bound_to_current_document")
        self.assertEqual(result["assessments"][0]["evidence_states"]["novelty_assessment"], "visible_but_not_counted")
        self.assertEqual(result["assessments"][0]["evidence"][0]["quote"], INFANT)  # kept for review
        self.assertDemoted(self.legacy(world, model=Forbidden()), "already_addressed")

    def test_04_result_bound_to_a_different_pdf_hash_is_not_inherited_by_a_verified_replacement(self):
        world = self.world()
        self.assertEqual(self.challenge(world)["status"], "substantially_addressed")
        world.replace_pdf(certify=True)
        from verification.identity import document_identity
        self.assertTrue(document_identity(world.store, world.paper, world.analysis["content_hash"])["verified"])  # the new version is genuine
        result = chal.run_challenge(world.candidate(), world.store, world.sources(), Forbidden(), approved=True)
        self.assertDemoted(result, "substantially_addressed")
        self.assertIn("content_hash", " ".join(result["reuse_validation"]["issues"]))

    def test_05_identity_record_no_longer_applicable(self):
        world = self.world()
        self.assertEqual(self.challenge(world)["status"], "substantially_addressed")
        world.replace_pdf(certify=False)  # the only identity record now belongs to the superseded version
        result = chal.run_challenge(world.candidate(), world.store, world.sources(), Forbidden(), approved=True)
        self.assertDemoted(result, "substantially_addressed")
        self.assertEqual(result["assessments"][0]["evidence_states"]["pdf_identity"], "saved_judgment_not_bound_to_current_document")

    def test_06_source_metadata_changes(self):
        world = self.world()
        saved = self.challenge(world)
        self.assertEqual(saved["status"], "substantially_addressed")
        changed = deepcopy(saved)
        changed["papers"][0]["title"] = "SYNTHETIC relapse treatment trial, corrected record"  # same DOI, different publication record
        result = current_result(changed, world.store, question=QUESTION)
        self.assertDemoted(result, "substantially_addressed")
        legacy = self.legacy(world)
        changed = deepcopy(legacy); changed["papers"][0]["year"] = 1999
        self.assertDemoted(current_result(changed, world.store, candidate=world.candidate()), "already_addressed")

    def test_07_changed_research_question_constraints(self):
        world = self.world()
        saved = self.legacy(world)
        self.assertEqual(saved["status"], "already_addressed")
        wider = {**world.candidate(), "question": "SYNTHETIC Does treatment reduce relapse?"}
        result = current_result(saved, world.store, candidate=wider)
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(result["reuse_validation"]["issues"], ["research_question_changed"])
        self.assertEqual(result["assessments"], [])
        self.assertEqual(result["reuse_validation"]["historical"]["assessments"], saved["assessments"])
        challenge = current_result(self.challenge(world), world.store, question=wider["question"])
        self.assertEqual(challenge["status"], "insufficient_evidence")

    def test_08_corrupted_or_incomplete_provenance(self):
        world = self.world()
        saved = self.challenge(world)
        unbound = deepcopy(saved); unbound["assessments"][0].pop("source_binding")
        self.assertDemoted(current_result(unbound, world.store), "substantially_addressed")
        orphan = deepcopy(saved); orphan["papers"] = []
        result = current_result(orphan, world.store)
        self.assertDemoted(result, "substantially_addressed")
        self.assertEqual(len(result["reuse_validation"]["unrevalidated_assessments"]), 1)
        self.assertEqual(result["coverage"]["malformed_assessments"], 1)
        broken = deepcopy(saved); del broken["assessments"][0]["model_relationship"]
        self.assertDemoted(current_result(broken, world.store), "substantially_addressed")
        for value in ({**saved, "methodology_version": "unknown-contract"}, {**saved, "assessments": None}, {"status": "substantially_addressed"}, "corrupt"):
            result = current_result(value, world.store)
            self.assertIn(result["status"], {"insufficient_evidence", "uncertain"})
            self.assertEqual(result["assessments"], [])
            self.assertFalse(result["reuse_validation"]["current"])
        # Re-checking is stable: the same inputs give the same answer, and the first history is kept.
        once = current_result(orphan, world.store); twice = current_result(once, world.store)
        self.assertEqual(once, twice)

    def test_09_abstract_evidence_cannot_be_presented_as_verified_full_text(self):
        world = self.world(abstract_only=True)
        saved = self.challenge(world, Scripted(quote=INFANT, page=0))
        self.assertEqual(saved["status"], "likely_addressed_fulltext_required")
        forged = deepcopy(saved)
        forged["status"] = "substantially_addressed"
        forged["assessments"][0].update(evidence_tier="verified_source_passage", scope="full_pdf_text", provisional=False)
        result = current_result(forged, world.store)
        self.assertEqual(result["status"], "likely_addressed_fulltext_required")
        self.assertEqual(result["assessments"][0]["evidence_tier"], "abstract_level")
        legacy = self.legacy(world, Scripted(quote=INFANT, page=0))
        forged = deepcopy(legacy); forged["status"] = "already_addressed"
        forged["assessments"][0].update(scope="full_pdf_text", provisional=False)
        self.assertEqual(current_result(forged, world.store, candidate=world.candidate())["status"], "uncertain")

    def test_10_consolidated_report_uses_current_standing(self):
        world = self.world()
        model = Scripted()
        run = self.run_record(world, model, verification_approved=True)
        self.assertEqual(self.exported(run)["json"], ["already_addressed"])
        world.change_bytes()
        rerun = build_run("SYNTHETIC infant relapse", world.store, world.analyses, model=model, verification_approved=False, max_verify=1, synthetic=True)
        report = self.exported(rerun)
        status = next(iter(rerun["verification"].values()))["status"]
        self.assertNotIn(status, ADDRESSED)
        self.assertEqual((report["html"], report["excel"], report["json"], report["count"]), ([status], [status], [status], 0))
        self.assertTrue(rerun["rankings"][0]["priority_eligible"])
        self.assertIn("kept as history only", next(iter(rerun["verification"].values()))["reason"])

    def test_10b_precomputed_challenge_results_are_rechecked_inside_build_run(self):
        world = self.world()
        saved = self.challenge(world)
        candidate = synthesize(world.analyses, world.store, topic="SYNTHETIC infant relapse")["candidates"][0]
        saved = {**saved, "candidate_id": candidate["candidate_id"]}
        world.change_bytes()
        run = build_run("SYNTHETIC infant relapse", world.store, world.analyses, max_verify=0, synthetic=True, precomputed_verification={candidate["candidate_id"]: saved})
        self.assertDemoted(run["verification"][candidate["candidate_id"]], "substantially_addressed")
        self.assertEqual(run["review_statuses"][candidate["candidate_id"]]["novelty_verification"], run["verification"][candidate["candidate_id"]]["status"])
        self.assertEqual(run["metrics"]["already_addressed_candidates"], 0)

    def test_10c_cli_report_regeneration_rechecks_a_saved_run(self):
        world = self.world(certify=False)
        run = self.run_record(world, Scripted(), verification_approved=True, confirmed_identities=world.confirmed())
        self.assertEqual(run["metrics"]["already_addressed_candidates"], 1)
        path = self.root / "saved-run.json"; path.write_text(json.dumps(run), encoding="utf-8")
        from research.__main__ import main
        with patch("research.__main__.ROOT", self.root), patch("research.__main__.ProcessingStore", return_value=world.store), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(["report", "--run", str(path), "--excel"]), 0)  # unchanged: the persisted confirmation still holds
            folder = self.root / "reports" / run["run_id"]
            self.assertEqual(html_statuses(folder / "research-report.html"), ["already_addressed"])
            earlier = {f.name: f.read_bytes() for f in folder.iterdir() if f.is_file()}
            world.change_bytes()
            self.assertEqual(main(["report", "--run", str(path), "--excel"]), 0)
        # Regeneration writes a new folder; the earlier export is preserved exactly as written.
        regenerated = list(folder.glob("regenerated-*"))
        self.assertEqual(len(regenerated), 1)
        self.assertNotIn(html_statuses(regenerated[0] / "research-report.html")[0], ADDRESSED)
        self.assertNotIn(workbook_statuses(regenerated[0] / "research-workbook.xlsx")[0], ADDRESSED)
        self.assertEqual({f.name: f.read_bytes() for f in folder.iterdir() if f.is_file()}, earlier)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["metrics"]["already_addressed_candidates"], 1)  # saved run untouched

    def test_10d_pilot_report_is_regenerated_when_a_verified_source_changes(self):
        from research import evidence_demo
        from research.independent_pilot import Pilot
        captured, create = [], Pilot.create.__func__
        def capture(cls, *a, **k):
            captured.append(create(cls, *a, **k)); return captured[-1]
        with patch.object(Pilot, "create", classmethod(capture)):
            summary = evidence_demo.run_integrity_demo(self.root)
        pilot = captured[0]
        self.assertEqual(summary["positive_control_exact_scope"]["status"], "substantially_addressed")
        from discovery.clients import openalex_paper
        exact = pilot.store.get("acquisition", paper_id(openalex_paper(evidence_demo.IntegrityProviders().challenge_rows()[2])))
        def statuses(files):
            run = json.loads(Path(files["json"]).read_text(encoding="utf-8"))
            return sorted(v["status"] for v in run["verification"].values()), run["metrics"]["already_addressed_candidates"]
        before = statuses(summary["report_files"])
        self.assertIn("substantially_addressed", before[0])
        same = pilot.report()  # unchanged inputs: the saved report stays current and is not regenerated
        self.assertEqual(same, summary["report_files"])
        path = pilot.store.local_path(exact["pdf_path"]); path.write_bytes(path.read_bytes() + b"\n%SYNTHETIC byte change\n")
        files = pilot.report()
        self.assertNotEqual(files["html"], same["html"])
        after = statuses(files)
        self.assertNotIn("substantially_addressed", after[0])
        self.assertEqual(after[1], before[1] - 1)
        html = Path(files["html"]).read_text(encoding="utf-8")
        self.assertNotIn("Substantially addressed: located full-text passage", html)
        self.assertEqual(statuses(summary["report_files"]), before)  # the earlier report remains as it was

    def test_11_after_process_restart(self):
        world = self.world()
        self.assertEqual(self.challenge(world)["status"], "substantially_addressed")
        self.assertEqual(self.legacy(world)["status"], "already_addressed")
        unchanged = self.in_new_process(world)
        self.assertEqual(unchanged, {"challenge": ["substantially_addressed", True, True], "legacy": ["already_addressed", True, True]})
        world.change_bytes()
        changed = self.in_new_process(world)
        self.assertEqual(changed, {"challenge": ["insufficient_evidence", True, False], "legacy": ["uncertain", True, False]})

    def in_new_process(self, world):
        script = self.root / "restart.py"
        script.write_text(RESTART_SCRIPT, encoding="utf-8")
        payload = json.dumps({"store": str(world.store.path), "data": str(world.store.data_dir), "paper": world.paper.to_dict(), "candidate": world.candidate()})
        done = subprocess.run([sys.executable, "-I", str(script), str(ROOT / "src"), payload], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_12_correct_reuse_makes_no_model_request(self):
        world = self.world()
        model = Scripted()
        run = self.run_record(world, model, verification_approved=True)
        calls = len(model.calls)
        again = self.run_record(world, model, verification_approved=True)
        self.assertEqual(model.calls[calls:], [])  # synthesis and verification are both reused
        self.assertEqual([v["status"] for v in again["verification"].values()], [v["status"] for v in run["verification"].values()])
        self.assertTrue(all(v["cache_hit"] and v["reuse_validation"]["current"] for v in again["verification"].values()))


RESTART_SCRIPT = r'''
import json, socket, sys
sys.path.insert(0, sys.argv[1])
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network blocked"))
from discovery.models import Paper
from processing.records import ProcessingStore, paper_from_dict
from verification import challenge as chal, engine
args = json.loads(sys.argv[2])
store = ProcessingStore(args["store"], args["data"])
paper = paper_from_dict(args["paper"])
class Search:
    def __init__(self, name): self.name, self.log = name, []
    def search(self, q): return [paper]
    def search_ssrn(self, q): return [paper]
class Forbidden:
    model = "synthetic-scripted-verifier"
    def generate(self, *a, **k): raise AssertionError("no model call permitted")
sources = [Search("openalex"), Search("semantic_scholar")]
c = chal.run_challenge(args["candidate"], store, sources, Forbidden(), approved=True)
l = engine.verify(args["candidate"], store, sources, model=Forbidden(), queries=["q1", "q2"], approved=True)
print(json.dumps({"challenge": [c["status"], c["cache_hit"], c["reuse_validation"]["current"]], "legacy": [l["status"], l["cache_hit"], l["reuse_validation"]["current"]]}))
'''


class LegacyScopeTests(Boundary):
    """B2: the older verify() route applies the same scope rules as the challenge stage."""

    def outcome(self, scope, sentence=INFANT, **kw):
        world = self.world(sentence=sentence, **kw)
        result = self.legacy(world, Scripted(quote=sentence, scope=scope, page=0 if kw.get("abstract_only") else 1))
        self.assertFalse(result["errors"])
        return result, result["assessments"][0]

    def check(self, dimension, alignment, constraint, study):
        return {"dimension": dimension, "question_constraint": constraint, "study_scope": study, "alignment": alignment}

    def test_00_codex_reproduction_cli_build_and_report_of_adult_only_evidence(self):
        world = self.world(sentence=ADULT)
        run = self.run_record(world, Scripted(quote=ADULT, scope=ADULT_ONLY), verification_approved=True)
        result = next(iter(run["verification"].values()))
        self.assertEqual(result["status"], "partially_addressed")
        item = result["assessments"][0]
        self.assertEqual((item["model_relationship"], item["relationship"], item["provisional"]), ("direct_answer", "partial_answer", False))
        self.assertIn("direct_answer_downgraded_scope_mismatch:population", item["flags"])
        report = self.exported(run)
        self.assertEqual((report["html"], report["excel"], report["json"], report["count"]), (["partially_addressed"], ["partially_addressed"], ["partially_addressed"], 0))
        # Same evidence through the scope-aware challenge stage: the two routes agree.
        self.assertEqual(self.challenge(world, Scripted(quote=ADULT, scope=ADULT_ONLY))["status"], "partially_addressed")

    def test_00b_cli_run_command(self):
        world = self.world(sentence=ADULT)
        from discovery.models import Paper as _P  # noqa: F401  (discovery export below uses the fixture papers)
        papers = [a["paper"] for a in world.analyses]
        path = self.root / "discovery.json"
        path.write_text(json.dumps({"papers": papers, "counts": {"raw_hits": 2, "unique_in_year_range": 2}}), encoding="utf-8")
        model = Scripted(quote=ADULT, scope=ADULT_ONLY)
        from research.__main__ import main
        env = {"GEMINI_API_KEY": "fake", "GEMINI_MODEL": "gemini-test", "FREE_TIER_CONFIRMED": "true", "ENABLE_PAID_API": "false"}
        with patch.dict(os.environ, env), patch("research.__main__.ROOT", self.root), patch("research.__main__.ProcessingStore", return_value=world.store), \
             patch("research.__main__.Extractor", return_value=Extractor(world.store, engine="pypdf")), patch("research.__main__.JSONModel", return_value=model), \
             patch("research.__main__.OpenAlex", return_value=world.sources()[0]), patch("research.__main__.SemanticScholar", return_value=world.sources()[1]), \
             patch("research.__main__.Transport", return_value=Mock(requests=0, cache_hits=0)), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            code = main(["run", "--input", str(path), "--max-verify", "1", "--approve-live", "--authorize-provider-submission", "--confirm-paper-match", "--excel"])
        self.assertEqual(code, 0)
        run = json.loads(next(world.store.local_path("research-runs").glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual([v["status"] for v in run["verification"].values()], ["partially_addressed"])
        self.assertEqual(run["metrics"]["already_addressed_candidates"], 0)
        folder = self.root / "reports" / run["run_id"]
        self.assertEqual(html_statuses(folder / "research-report.html"), ["partially_addressed"])
        self.assertEqual(workbook_statuses(folder / "research-workbook.xlsx"), ["partially_addressed"])

    def test_01_adult_only_evidence_for_an_infant_question(self):
        result, item = self.outcome(ADULT_ONLY, sentence=ADULT)
        self.assertEqual((result["status"], item["relationship"], item["model_relationship"]), ("partially_addressed", "partial_answer", "direct_answer"))

    def test_02_matching_population_and_outcome(self):
        result, item = self.outcome(EXACT)
        self.assertEqual((result["status"], item["relationship"], item["scope_confirmation_required"]), ("already_addressed", "direct_answer", False))

    def test_03_different_outcome(self):
        result, item = self.outcome(judgment(outcome="no", checks=(self.check("outcome", "different", "relapse", "symptom score"), INFANTS)))
        self.assertEqual((result["status"], item["relationship"]), ("uncertain", "related"))

    def test_04_material_geography_mismatch(self):
        result, item = self.outcome(judgment(checks=(OUTCOME, INFANTS, self.check("geography", "different", "rural clinics in one country", "urban hospitals elsewhere"))))
        self.assertEqual((result["status"], item["relationship"]), ("partially_addressed", "partial_answer"))

    def test_05_material_setting_mismatch(self):
        setting = self.check("setting", "different", "home care", "intensive care units")
        result, item = self.outcome(judgment("no", checks=(OUTCOME, INFANTS, setting)))
        self.assertEqual((result["status"], item["relationship"]), ("partially_addressed", "partial_answer"))
        # Declaring the setting the same while listing a setting difference is contradictory: still not a full answer.
        result, item = self.outcome(judgment("yes", checks=(OUTCOME, INFANTS, setting)))
        self.assertEqual((result["status"], item["scope_confirmation_required"]), ("likely_addressed_scope_confirmation_required", True))
        self.assertIn("contradictory_scope_judgment", item["flags"])

    def test_05b_wording_difference_alone_is_not_a_mismatch(self):
        result, _ = self.outcome(judgment(checks=(OUTCOME, self.check("population", "same", "infants", "children under twelve months"))))
        self.assertEqual(result["status"], "already_addressed")

    def test_06_missing_population_information(self):
        result, item = self.outcome(judgment("unclear", checks=(OUTCOME, {**INFANTS, "study_scope": "not reported", "alignment": "unclear"})))
        self.assertEqual((result["status"], item["scope_confirmation_required"]), ("likely_addressed_scope_confirmation_required", True))

    def test_06b_omitted_scope_review_is_not_a_full_answer(self):
        result, _ = self.outcome(judgment(checks=()))
        self.assertEqual(result["status"], "likely_addressed_scope_confirmation_required")

    def test_06c_reply_without_scope_fields_is_refused(self):
        world = self.world()
        model = Scripted(); model.scope = {}
        result = self.legacy(world, model)
        self.assertEqual(result["status"], "uncertain")
        self.assertTrue(result["errors"])

    def test_07_abstract_only_evidence(self):
        result, item = self.outcome(EXACT, abstract_only=True)
        self.assertEqual((result["status"], item["provisional"], item["scope"]), ("uncertain", True, "abstract_only"))

    def test_08_properly_verified_full_text(self):
        result, item = self.outcome(EXACT)
        self.assertEqual(item["source_binding"]["identity_state"], "verified_identity_record")
        self.assertEqual(result["status"], "already_addressed")
        unverified, _ = self.outcome(EXACT, certify=False)
        self.assertEqual(unverified["status"], "uncertain")

    def test_09_cached_legacy_results(self):
        world = self.world(sentence=ADULT)
        saved = self.legacy(world, Scripted(quote=ADULT, scope=ADULT_ONLY))
        reused = self.legacy(world, model=Forbidden())
        self.assertEqual((reused["status"], reused["cache_hit"]), ("partially_addressed", True))
        # A saved judgment made before scope was assessed, against this same verified source.
        pre_scope = deepcopy(saved); pre_scope["methodology_version"] = "counterevidence-v1"; pre_scope["status"] = "already_addressed"
        for item in pre_scope["assessments"]:
            for key in ("model_relationship", "same_outcome", "same_population_or_setting", "scope_checks", "scope_confirmation_required", "flags"):
                item.pop(key)
            item["relationship"] = "direct_answer"
        result = current_result(pre_scope, world.store, candidate=world.candidate())
        self.assertEqual(result["status"], "likely_addressed_scope_confirmation_required")
        self.assertIn("direct_answer_without_scope_review", result["assessments"][0]["flags"])
        self.assertEqual(result["reuse_validation"]["historical"]["status"], "already_addressed")

    def test_10_legacy_results_after_restart(self):
        world = self.world(sentence=ADULT)
        self.legacy(world, Scripted(quote=ADULT, scope=ADULT_ONLY))
        self.challenge(world, Scripted(quote=ADULT, scope=ADULT_ONLY))
        self.assertEqual(self.in_new_process(world), {"challenge": ["partially_addressed", True, True], "legacy": ["partially_addressed", True, True]})

    in_new_process = CachedVerificationIdentityTests.in_new_process

    def test_11_13_exports_agree_with_internal_classification(self):
        world = self.world(sentence=ADULT)
        run = self.run_record(world, Scripted(quote=ADULT, scope=ADULT_ONLY), verification_approved=True)
        report = self.exported(run)
        self.assertEqual(report["html"], ["partially_addressed"])
        self.assertEqual(report["excel"], ["partially_addressed"])
        self.assertEqual(report["json"], ["partially_addressed"])
        self.assertEqual(report["count"], 0)
        self.assertTrue(run["rankings"][0]["priority_eligible"])
        self.assertEqual(run["rankings"][0]["scores"]["apparent_novelty"]["value"], 2)
        from reporting.research_report import report_document, standalone_html
        academic = standalone_html(report_document(run))
        self.assertIn("Partially addressed", academic)
        self.assertNotIn("An answering study was found", academic)

    def test_14_valid_exact_scope_study_still_qualifies(self):
        world = self.world()
        run = self.run_record(world, Scripted(), verification_approved=True)
        report = self.exported(run)
        self.assertEqual((report["html"], report["excel"], report["json"], report["count"]), (["already_addressed"], ["already_addressed"], ["already_addressed"], 1))
        self.assertFalse(run["rankings"][0]["priority_eligible"])

    def test_shared_scope_rules_are_the_same_function(self):
        from verification import scope
        self.assertIs(chal.review_scope, scope.review_scope)
        for value in (EXACT, ADULT_ONLY, judgment("unclear"), judgment(outcome="no"), judgment(checks=())):
            raw = {"relationship": "direct_answer", **value}
            world = self.world() if not hasattr(self, "_w") else self._w
            self._w = world
            source = chal.challenge_source(world.paper, world.store)
            new = chal.assess_study({"ref": "S1", "rationale": "SYNTHETIC.", "evidence": [{"quote": INFANT, "page_number": 1}], **raw}, source)
            old = engine.assess_with_scope({"paper_id": paper_id(world.paper), "rationale": "SYNTHETIC.", "evidence": [{"quote": INFANT, "page_number": 1}], **raw},
                                           engine.answering_source(world.paper, world.store))
            self.assertEqual((new["relationship"], new["scope_confirmation_required"], new["flags"]), (old["relationship"], old["scope_confirmation_required"], old["flags"]))


if __name__ == "__main__":
    unittest.main()
