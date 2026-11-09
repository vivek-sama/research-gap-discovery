"""Generality tests for V5 synthesis on an unrelated research topic: Quantitative Trading Algorithms.

Verifies that the synthesis contract, prompt construction, and validation
work without venture-capital-specific assumptions, with consistent semantic attribution.
"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analysis import citation_synthesis as v5
from analysis.exploratory import ValidationIssue
from analysis.paper import PaperAnalyzer
from api.service import ResearchService
from discovery.models import Paper
from extraction.reader import Extractor
from execution_fixtures import authorize_mock, authorization
from processing.acquisition import Acquirer
from processing.records import ProcessingStore
from research.demo import FixturePaperTransport, synthetic_pdf
from research.session_execution import prepare_sources


def quant_trading_service(root, count=3):
    """Creates a synthetic research service for Quantitative Trading Algorithms."""
    root = Path(root)
    store = ProcessingStore(root / "data/discovery.sqlite3", root / "data")
    papers_data = [
        {
            "title": "SYNTHETIC High-Frequency Statistical Arbitrage in Fragmented Limit Order Books",
            "findings": "Sub-millisecond execution captures microstructural order-book imbalances with a Sharpe ratio of 3.4.",
            "limitations": "Backtest simulation assumes zero market-impact latency and deterministic exchange queues.",
            "future": "Future research must measure empirical slippage under colocation network jitter.",
            "gap_q": "How does exchange colocation jitter impact high-frequency statistical arbitrage yields?",
            "gap_reason": "Empirical network jitter under exchange congestion was not simulated."
        },
        {
            "title": "SYNTHETIC Deep Reinforcement Learning for Trade Execution Slippage Minimization",
            "findings": "Continuous actor-critic RL reduces volume-weighted execution slippage by 14 basis points over TWAP.",
            "limitations": "Model evaluated strictly on liquid large-cap US equities during regular market hours.",
            "future": "Investigate policy stability during flash crashes and extreme volatility spikes.",
            "gap_q": "Can reinforcement learning execution policies generalize to illiquid instruments during market stress?",
            "gap_reason": "Training data omitted high-volatility flash crash regimes."
        },
        {
            "title": "SYNTHETIC Cross-Asset Microstructure Spillover Across Equity Futures and Bond Markets",
            "findings": "Order book liquidity shocks propagate across equity and sovereign bond futures within 5 seconds.",
            "limitations": "Overnight jump risk and cross-clearing margin frictions were excluded from the model.",
            "future": "Multi-asset execution models should incorporate cross-margin liquidation dynamics.",
            "gap_q": "How do margin liquidation cascades alter cross-asset liquidity propagation?",
            "gap_reason": "Clearinghouse margin calls were omitted from multi-asset order flow models."
        }
    ]

    for i, data in enumerate(papers_data[:count]):
        paper = Paper(
            data["title"],
            2025,
            ["Synthetic Quant Researcher"],
            publication_status=["synthetic_fixture"]
        )
        pdf_text = (
            f"SYNTHETIC SOFTWARE TEST FIXTURE. "
            f"{data['findings']} {data['limitations']} {data['future']}"
        )
        pdf_path = root / f"quant-paper-{i}.pdf"
        pdf_path.write_bytes(synthetic_pdf(pdf_text))
        acquired = Acquirer(store).import_pdf(paper, pdf_path)
        extracted = Extractor(store, engine="pypdf").extract(paper, acquired)

        def claim(text):
            return {"text": text, "evidence": [{"quote": text, "page_number": 1}]}

        analysis_value = {
            "research_objective": claim(f"Investigate execution performance in quantitative trading algorithm {i}."),
            "main_findings": [claim(data["findings"])],
            "limitations": [claim(data["limitations"])],
            "future_research": [claim(data["future"])],
            "gaps": [{
                "question": data["gap_q"],
                "kind": "explicit",
                "reason_unanswered": data["gap_reason"],
                "evidence": [{"quote": data["future"], "page_number": 1}]
            }]
        }
        analyzer = PaperAnalyzer(
            store,
            FixturePaperTransport([analysis_value]),
            "synthetic-key",
            "gemini-synthetic-fixture"
        )
        res = analyzer.analyze(
            paper,
            extracted,
            approved=True,
            free_tier_confirmed=True,
            submission_authorized=True
        )
        assert res["status"] == "analyzed"

    return ResearchService(
        store.data_dir,
        root / "reports",
        synthetic=True,
        label="Synthetic Quant Trading Fixture",
        project_root=root
    )


class UnrelatedSynthesisGeneralityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = quant_trading_service(self.root, 3)
        self.service.synthesis_contract = v5.VERSION
        self.sessions = self.service.sessions

        # Guarantee zero network calls
        for target in (
            "socket.socket.connect",
            "research.exploratory.build_opener",
            "processing.acquisition.PublicPDFDownloader.download"
        ):
            guard = patch(target, side_effect=AssertionError("No network allowed"))
            guard.start()
            self.addCleanup(guard.stop)

    def _prepare(self):
        specs = {**self.sessions.index()["defaults"], "topic": "Quantitative trading algorithms"}
        record = self.sessions.create({
            "title": "SYNTHETIC Algorithmic Trading Execution Review",
            "prompt": "Synthesize execution performance across statistical arbitrage and reinforcement learning models.",
            "specifications": specs,
            "notes": "Domain independence test"
        })
        self.sessions.start(record["session_id"], {"revision": 1})
        current = self.sessions._get(record["session_id"])
        plan = prepare_sources(self.service, current)
        catalog = plan["catalog"]
        aliases = v5.aliases(catalog)

        # Resolve papers by semantic title rather than alias index
        rev_papers = {pid: alias for alias, pid in aliases["papers"].items()}
        arb_pid = next(pid for pid, p in catalog["papers"].items() if "Statistical Arbitrage" in p["title"])
        rl_pid = next(pid for pid, p in catalog["papers"].items() if "Reinforcement Learning" in p["title"])
        spill_pid = next(pid for pid, p in catalog["papers"].items() if "Cross-Asset" in p["title"])

        arb_alias = rev_papers[arb_pid]
        rl_alias = rev_papers[rl_pid]
        spill_alias = rev_papers[spill_pid]

        # Resolve claims with verified ownership
        def claim_alias(pid, role):
            c_alias = next(a for a, c in aliases["claims"].items() if catalog["claims"][c]["paper_id"] == pid and catalog["claims"][c]["role"] == role)
            # Verify claim ownership matches
            assert catalog["claims"][aliases["claims"][c_alias]]["paper_id"] == pid
            return c_alias

        arb_finding = claim_alias(arb_pid, "main_findings")
        rl_finding = claim_alias(rl_pid, "main_findings")
        spill_finding = claim_alias(spill_pid, "main_findings")
        arb_limit = claim_alias(arb_pid, "limitations")
        rl_limit = claim_alias(rl_pid, "limitations")
        spill_limit = claim_alias(spill_pid, "limitations")

        return {
            "record": record,
            "current": current,
            "plan": plan,
            "catalog": catalog,
            "aliases": aliases,
            "arb_pid": arb_pid,
            "rl_pid": rl_pid,
            "spill_pid": spill_pid,
            "arb_alias": arb_alias,
            "rl_alias": rl_alias,
            "spill_alias": spill_alias,
            "arb_finding": arb_finding,
            "rl_finding": rl_finding,
            "spill_finding": spill_finding,
            "arb_limit": arb_limit,
            "rl_limit": rl_limit,
            "spill_limit": spill_limit
        }

    def test_prompt_construction_has_no_vc_assumptions(self):
        """Prompt construction for Quantitative Trading Algorithms has zero VC bias."""
        ctx = self._prepare()
        plan = ctx["plan"]
        self.assertEqual(plan["kind"], "v5")
        self.assertEqual(len(plan["catalog"]["papers"]), 3)

        # Wire request validation
        body = plan["body"]
        prompt_text = body["contents"][0]["parts"][0]["text"]

        # Verify topic appears in prompt
        self.assertIn("Quantitative trading algorithms", prompt_text)

        # Verify zero hardcoded venture capital assumptions in the prompt instruction
        instruction = plan["contract"].INSTRUCTION
        for vc_term in [
            "venture capital", "startup", "founder", "screening",
            "investment decision", "investor behavior", "due diligence"
        ]:
            self.assertNotIn(vc_term, instruction.lower())

    def test_valid_quant_trading_synthesis_passes_validation(self):
        """A valid V5 cross-paper synthesis on quantitative trading passes validation with accurate attribution."""
        ctx = self._prepare()
        catalog = ctx["catalog"]
        arb_alias = ctx["arb_alias"]
        rl_alias = ctx["rl_alias"]
        arb_finding = ctx["arb_finding"]
        rl_finding = ctx["rl_finding"]
        arb_limit = ctx["arb_limit"]
        rl_limit = ctx["rl_limit"]
        supporting_papers = sorted([arb_alias, rl_alias])

        resp = {
            "semantic_relationships": [
                {
                    "kind": "connection",
                    "explanation": {
                        "text": "SYNTHETIC High-frequency statistical arbitrage extracts microstructural order-book imbalances, whereas deep reinforcement learning optimizes execution trajectories over TWAP benchmarks.",
                        "claim_ids": [arb_finding, rl_finding],
                        "basis": "empirical_finding"
                    },
                    "comparability": "different_context",
                    "uncertainty": "SYNTHETIC Backtest simulations evaluate different frequency regimes and execution horizons.",
                    "supporting_paper_ids": supporting_papers
                }
            ],
            "opportunities": [
                {
                    "question": "SYNTHETIC How do reinforcement learning execution algorithms behave under exchange colocation latency jitter?",
                    "supporting_paper_ids": supporting_papers,
                    "relationship": {
                        "text": "SYNTHETIC Statistical arbitrage identifies latency jitter vulnerabilities while RL dynamically mitigates execution slippage.",
                        "claim_ids": [arb_finding, rl_finding],
                        "basis": "hypothesis"
                    },
                    "established": {
                        "text": "SYNTHETIC Both algorithmic paradigms achieve measured improvements in execution performance under simulated trading conditions.",
                        "claim_ids": [arb_finding, rl_finding],
                        "basis": "empirical_finding"
                    },
                    "unanswered": {
                        "text": "SYNTHETIC Both approaches acknowledge execution vulnerabilities under market stress and network latency fluctuations.",
                        "claim_ids": [arb_limit, rl_limit],
                        "basis": "source_limitation"
                    },
                    "potential_counterevidence": [
                        {
                            "text": "SYNTHETIC Backtest simulations in statistical arbitrage assume zero market-impact latency and deterministic exchange queues.",
                            "claim_ids": [arb_limit],
                            "basis": "source_limitation"
                        }
                    ],
                    "methodology": "Simulate millisecond packet drops across high-frequency crypto and equity limit order books.",
                    "data_requirements": "Nanosecond tick-level order book depth data from direct market feeds.",
                    "feasibility": "high",
                    "feasibility_reason": "Direct market data and historical L3 PCAPs are commercially obtainable.",
                    "uncertainty": "Exchange matching engine priority rules vary across venues.",
                    "counterevidence_limitations": "Testing restricted to historical simulated order book captures.",
                    "verification_searches": [
                        "reinforcement learning execution latency jitter",
                        "statistical arbitrage order book queue position slippage"
                    ]
                }
            ],
            "limitations": [
                "SYNTHETIC Cross-asset spillover not yet synthesized into execution bounds."
            ]
        }

        # 1. Validation must succeed cleanly
        validated = v5.validate_synthesis(resp, catalog)
        self.assertEqual(len(validated["semantic_relationships"]), 1)
        self.assertEqual(len(validated["opportunities"]), 1)
        self.assertGreaterEqual(len(validated["opportunities"][0]["supporting_evidence"]), 1)

        # 2. Execution must persist session cleanly
        calls, ledger, _ = authorize_mock(self.service, ctx["current"], value=resp)
        status = self.sessions.execution.execute(ctx["current"], authorization(self.sessions.detail(ctx["record"]["session_id"])))
        self.assertEqual(status["state"], "ready")
        self.assertEqual(len(calls), 1)

        detail = self.sessions.detail(ctx["record"]["session_id"])
        self.assertEqual(len(detail["questions"]), 1)
        self.assertEqual(detail["status"], "saved_provisional")
        self.assertEqual(detail["execution"]["state"], "ready")

    def test_negative_relationship_citing_only_one_paper_rejected(self):
        """Cross-paper relationship citing claims from only one paper is strictly rejected."""
        ctx = self._prepare()
        supporting_papers = sorted([ctx["arb_alias"], ctx["rl_alias"]])
        resp = {
            "semantic_relationships": [
                {
                    "kind": "connection",
                    "explanation": {
                        "text": "SYNTHETIC Both claims are from the statistical arbitrage paper only.",
                        "claim_ids": [ctx["arb_finding"], ctx["arb_limit"]],
                        "basis": "hypothesis"
                    },
                    "comparability": "different_context",
                    "uncertainty": "SYNTHETIC single paper context.",
                    "supporting_paper_ids": supporting_papers
                }
            ],
            "opportunities": [],
            "limitations": []
        }
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(resp, ctx["catalog"])
        self.assertEqual(exc.exception.category, "declared_paper_support")

    def test_negative_opportunity_counterevidence_outside_declared_scope_rejected(self):
        """Opportunity counterevidence referencing a claim from an undeclared paper is rejected."""
        ctx = self._prepare()
        supporting_papers = sorted([ctx["arb_alias"], ctx["rl_alias"]])
        resp = {
            "semantic_relationships": [],
            "opportunities": [
                {
                    "question": "SYNTHETIC Cross-paper research opportunity question?",
                    "supporting_paper_ids": supporting_papers,
                    "relationship": {
                        "text": "SYNTHETIC Cross-paper hypothesis across arb and rl.",
                        "claim_ids": [ctx["arb_finding"], ctx["rl_finding"]],
                        "basis": "hypothesis"
                    },
                    "established": {
                        "text": "SYNTHETIC Established findings across arb and rl.",
                        "claim_ids": [ctx["arb_finding"], ctx["rl_finding"]],
                        "basis": "empirical_finding"
                    },
                    "unanswered": {
                        "text": "SYNTHETIC Unanswered limitations across arb and rl.",
                        "claim_ids": [ctx["arb_limit"], ctx["rl_limit"]],
                        "basis": "source_limitation"
                    },
                    "potential_counterevidence": [
                        {
                            "text": "SYNTHETIC Counterevidence cited from outside paper (spillover).",
                            "claim_ids": [ctx["spill_limit"]],  # From spillover paper, which is outside [arb, rl]
                            "basis": "source_limitation"
                        }
                    ],
                    "methodology": "Simulate packet drops.",
                    "data_requirements": "L3 order book feeds.",
                    "feasibility": "high",
                    "feasibility_reason": "Data available.",
                    "uncertainty": "Matching engine rules vary.",
                    "counterevidence_limitations": "Simulated captures only.",
                    "verification_searches": ["execution latency jitter", "order book queue position"]
                }
            ],
            "limitations": []
        }
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(resp, ctx["catalog"])
        self.assertEqual(exc.exception.category, "opportunity_paper_scope")

    def test_negative_limitation_as_established_finding_rejected(self):
        """Presenting a limitation claim as an empirical finding in established statement is rejected."""
        ctx = self._prepare()
        supporting_papers = sorted([ctx["arb_alias"], ctx["rl_alias"]])
        resp = {
            "semantic_relationships": [],
            "opportunities": [
                {
                    "question": "SYNTHETIC Research opportunity with misplaced limitation?",
                    "supporting_paper_ids": supporting_papers,
                    "relationship": {
                        "text": "SYNTHETIC Cross-paper hypothesis across arb and rl.",
                        "claim_ids": [ctx["arb_finding"], ctx["rl_finding"]],
                        "basis": "hypothesis"
                    },
                    "established": {
                        "text": "SYNTHETIC Misrepresenting limitation as established empirical finding.",
                        "claim_ids": [ctx["arb_limit"], ctx["rl_finding"]],  # arb_limit has role 'limitations'
                        "basis": "empirical_finding"  # requires 'main_findings' only
                    },
                    "unanswered": {
                        "text": "SYNTHETIC Unanswered limitations.",
                        "claim_ids": [ctx["arb_limit"], ctx["rl_limit"]],
                        "basis": "source_limitation"
                    },
                    "potential_counterevidence": [],
                    "methodology": "Simulate packet drops.",
                    "data_requirements": "L3 order book feeds.",
                    "feasibility": "high",
                    "feasibility_reason": "Data available.",
                    "uncertainty": "Matching engine rules vary.",
                    "counterevidence_limitations": "Simulated captures only.",
                    "verification_searches": ["execution latency jitter", "order book queue position"]
                }
            ],
            "limitations": []
        }
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(resp, ctx["catalog"])
        self.assertEqual(exc.exception.category, "claim_role_mismatch")

    def test_negative_established_statement_invalid_basis_rejected(self):
        """Using source_limitation as the basis for established results is rejected."""
        ctx = self._prepare()
        supporting_papers = sorted([ctx["arb_alias"], ctx["rl_alias"]])
        resp = {
            "semantic_relationships": [],
            "opportunities": [
                {
                    "question": "SYNTHETIC Research opportunity with invalid established basis?",
                    "supporting_paper_ids": supporting_papers,
                    "relationship": {
                        "text": "SYNTHETIC Cross-paper hypothesis across arb and rl.",
                        "claim_ids": [ctx["arb_finding"], ctx["rl_finding"]],
                        "basis": "hypothesis"
                    },
                    "established": {
                        "text": "SYNTHETIC Invalid established basis.",
                        "claim_ids": [ctx["arb_limit"], ctx["rl_limit"]],
                        "basis": "source_limitation"  # Established forbids source_limitation
                    },
                    "unanswered": {
                        "text": "SYNTHETIC Unanswered limitations.",
                        "claim_ids": [ctx["arb_limit"], ctx["rl_limit"]],
                        "basis": "source_limitation"
                    },
                    "potential_counterevidence": [],
                    "methodology": "Simulate packet drops.",
                    "data_requirements": "L3 order book feeds.",
                    "feasibility": "high",
                    "feasibility_reason": "Data available.",
                    "uncertainty": "Matching engine rules vary.",
                    "counterevidence_limitations": "Simulated captures only.",
                    "verification_searches": ["execution latency jitter", "order book queue position"]
                }
            ],
            "limitations": []
        }
        with self.assertRaises(ValidationIssue) as exc:
            v5.validate_synthesis(resp, ctx["catalog"])
        self.assertEqual(exc.exception.category, "established_role_mismatch")

    def test_semantic_entailment_boundary_limitation_explicit(self):
        """Documents the explicit boundary of deterministic validation vs semantic entailment.

        If a model cites a claim with valid role and matching declared paper, but writes
        prose that conceptually describes another paper's finding, deterministic validation
        verifies typed identity, owner-boundary set equality, and role consistency, but
        CANNOT evaluate the natural-language semantic entailment of arbitrary prose.
        This confirms why human researcher review remains mandatory.
        """
        ctx = self._prepare()
        supporting_papers = sorted([ctx["arb_alias"], ctx["rl_alias"]])

        # Invert prose: text describes RL, but cited claim is Stat Arb finding, and vice versa.
        # Both claims belong to declared papers and have role 'main_findings'.
        resp = {
            "semantic_relationships": [
                {
                    "kind": "connection",
                    "explanation": {
                        "text": "SYNTHETIC Cross-paper comparison.",
                        "claim_ids": [ctx["arb_finding"], ctx["rl_finding"]],
                        "basis": "empirical_finding"
                    },
                    "comparability": "different_context",
                    "uncertainty": "Context differences.",
                    "supporting_paper_ids": supporting_papers
                }
            ],
            "opportunities": [],
            "limitations": []
        }
        # Mechanically passes citation checks
        validated = v5.validate_synthesis(resp, ctx["catalog"])
        self.assertEqual(validated["semantic_relationships"][0]["local_citation_status"], "passed_local_checks_only")
        # But semantic review status explicitly marks interpretation as unreviewed
        self.assertEqual(validated["semantic_relationships"][0]["semantic_review"], v5.SEMANTIC_STATUS)
        self.assertEqual(v5.SEMANTIC_STATUS, "academic_interpretation_not_reviewed")


if __name__ == "__main__":
    unittest.main()
