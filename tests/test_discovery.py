"""Offline behavioral and API-contract tests. No real credentials or requests."""

from contextlib import closing, redirect_stderr
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from discovery.__main__ import main
from discovery.clients import OpenAlex, SemanticScholar, openalex_paper, semantic_paper
from discovery.models import DiscoveryError, Paper, deduplicate, normalize_doi
from discovery.pipeline import Options, discover
from discovery.queries import GeminiQueries
from discovery.ranking import rank
from discovery.storage import Store
from discovery.transport import NoRedirects, Transport


QUERIES = ["AI venture capital", "machine learning startup screening", "algorithmic venture investment", "SSRN startup prediction"]


def oa(ident="W1", year=2023):
    return {"id": "https://openalex.org/" + ident, "display_name": "Machine Learning in Venture Capital",
            "publication_year": year, "doi": "https://doi.org/10.2139/ssrn.12345", "type": "preprint",
            "authorships": [{"author": {"display_name": "Ada Author"}}],
            "abstract_inverted_index": {"Startup": [0], "screening": [1]},
            "primary_location": {"source": {"display_name": "SSRN Electronic Journal"},
                                 "landing_page_url": "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=12345",
                                 "pdf_url": "https://example.org/paper.pdf"},
            "referenced_works": ["https://openalex.org/W2"]}


def s2(ident="s1", year=2023):
    return {"paperId": ident, "title": "Machine Learning in Venture Capital", "year": year,
            "authors": [{"name": "Ada Author"}], "abstract": "Artificial intelligence startup screening and venture capital decisions.",
            "externalIds": {"DOI": "10.2139/SSRN.12345"}, "url": "https://www.semanticscholar.org/paper/" + ident,
            "publicationTypes": ["Preprint"], "openAccessPdf": None, "journal": None}


class LocalTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "cache.sqlite3")


class ModelTests(unittest.TestCase):
    def test_metadata_and_conservative_status(self):
        p = openalex_paper(oa())
        self.assertEqual(p.abstract, "Startup screening")
        self.assertTrue(p.is_ssrn)
        self.assertEqual(p.access_status, "pdf_link_available")
        self.assertEqual(p.publication_status, ["preprint_or_working_paper"])
        self.assertEqual(semantic_paper(s2()).access_status, "abstract_only")
        self.assertEqual(normalize_doi(" DOI:10.1234/AbC "), "10.1234/abc")

    def test_cross_source_merge_preserves_links_and_provenance(self):
        a, b = openalex_paper(oa()), semantic_paper(s2())
        a.provenance = [{"source": "openalex"}]
        b.provenance = [{"source": "semantic_scholar"}]
        result = deduplicate([a, b])
        self.assertEqual(len(result), 1)
        self.assertEqual(len(result[0].source_ids), 2)
        self.assertEqual(len(result[0].provenance), 2)
        self.assertTrue(result[0].pdf_urls)
        self.assertEqual(result[0].abstract, b.abstract)

    def test_title_matching_requires_author_and_year_and_keeps_distinct_dois(self):
        papers = [Paper("Same title!", 2023, ["Ada"]), Paper("same title", 2023, ["Ada"]),
                  Paper("same title", 2023, ["Bob"]), Paper("same title", 2024, ["Ada"])]
        self.assertEqual(len(deduplicate(papers)), 3)
        self.assertEqual(len(deduplicate([Paper("Same", 2023, ["Ada"], doi="10.1234/a"),
                                          Paper("Same", 2023, ["Ada"], doi="10.1234/b")])), 2)

    def test_relevance_outweighs_ssrn_and_handles_synonyms(self):
        unrelated = Paper("Artificial intelligence in medicine", 2025, venues=["SSRN"])
        relevant = Paper("Machine learning for startup screening", 2021)
        result = rank([unrelated, relevant], "Artificial Intelligence in Venture Capital")
        self.assertIs(result[0], relevant)
        self.assertGreaterEqual(relevant.relevance_score, 0.6)
        self.assertLess(unrelated.relevance_score, 0.6)
        tie = Paper(relevant.title, 2021, venues=["SSRN"])
        self.assertIs(rank([relevant, tie], "Artificial Intelligence in Venture Capital")[0], tie)


class QueryTests(unittest.TestCase):
    def generator(self, payload):
        transport = Mock()
        transport.request.return_value = payload
        return GeminiQueries(transport, "fake-key", "gemini-test", free_tier_confirmed=True)

    def test_topic_and_keywords_prompt_and_schema(self):
        generator = self.generator({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(QUERIES)}]}}]})
        self.assertEqual(generator.generate("Artificial Intelligence in Venture Capital", ["information asymmetry"]), QUERIES)
        call = generator.transport.request.call_args
        self.assertIn("information asymmetry", call.kwargs["body"]["contents"][0]["parts"][0]["text"])
        self.assertEqual(call.kwargs["body"]["generationConfig"]["responseMimeType"], "application/json")

    def test_blocked_truncated_invalid_and_duplicate_plans_fail(self):
        for payload in [{}, {"candidates": [{"finishReason": "MAX_TOKENS"}]},
                        {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "bad"}]}}]},
                        {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(["same"] * 4)}]}}]}]:
            with self.subTest(payload=payload), self.assertRaises(DiscoveryError):
                self.generator(payload).generate("topic")

    def test_free_tier_confirmation_required(self):
        generator = self.generator({})
        generator.free_tier_confirmed = False
        with self.assertRaises(DiscoveryError):
            generator.generate("topic")
        generator.transport.request.assert_not_called()


class ClientTests(unittest.TestCase):
    def test_ssrn_source_is_resolved_once_and_used_as_a_filter(self):
        transport = Mock()
        transport.request.side_effect = [
            {"results": [{"id": "https://openalex.org/S123", "display_name": "SSRN Electronic Journal"},
                         {"id": "https://openalex.org/S999", "display_name": "Unrelated journal"}]},
            {"results": [oa()]}, {"results": [oa()]},
        ]
        source = OpenAlex(transport)
        self.assertEqual(len(source.search_ssrn("SSRN machine learning venture capital")), 1)
        self.assertEqual(len(source.search_ssrn("startup screening")), 1)
        self.assertEqual(transport.request.call_count, 3)
        params = transport.request.call_args_list[1].kwargs["params"]
        self.assertIn("locations.source.id:S123", params["filter"])
        self.assertNotIn("SSRN", params["search"])

    def test_openalex_filters_and_both_edge_directions(self):
        transport = Mock()
        transport.request.return_value = {"results": [oa(), {"id": "broken"}]}
        client = OpenAlex(transport, "fake", limit=7)
        p = client.search("AI venture capital")[0]
        self.assertIn("from_publication_date:2020-01-01", transport.request.call_args.kwargs["params"]["filter"])
        self.assertEqual(client.log[0]["invalid_records"], 1)
        client.related(p, "references")
        self.assertIn("openalex:W2", transport.request.call_args.kwargs["params"]["filter"])
        client.related(p, "citations")
        self.assertIn("cites:W1", transport.request.call_args.kwargs["params"]["filter"])

    def test_semantic_contract_and_null_edges(self):
        transport = Mock()
        transport.request.return_value = {"data": [s2()]}
        client = SemanticScholar(transport, "fake", limit=5)
        p = client.search("startup screening")[0]
        self.assertEqual(transport.request.call_args.kwargs["params"]["year"], "2020-2026")
        for direction, nested in [("references", "citedPaper"), ("citations", "citingPaper")]:
            transport.request.return_value = {"data": [{nested: s2("s2")}, {nested: None}]}
            self.assertEqual(len(client.related(p, direction)), 1)
            self.assertTrue(transport.request.call_args.args[0].endswith("/s1/" + direction))
            self.assertEqual(client.log[-1]["invalid_records"], 1)
        transport.request.return_value = {}
        with self.assertRaises(DiscoveryError):
            client.search("bad response")


class TransportTests(LocalTest):
    def make_transport(self, side_effect=None, live=True, max_requests=60):
        opener = Mock(side_effect=side_effect)
        if side_effect is None:
            opener.return_value = BytesIO(b'{"results": []}')
        return Transport(self.store, live=live, opener=opener, sleep=Mock(), max_requests=max_requests)

    def test_default_off_cache_reuse_and_secret_exclusion(self):
        t = self.make_transport(live=False)
        with self.assertRaises(DiscoveryError):
            t.request("https://api.openalex.org/works")
        t.opener.assert_not_called()
        t.live = True
        t.request("https://api.openalex.org/works", headers={"Authorization": "Bearer secret-test"})
        t.live = False
        self.assertEqual(t.request("https://api.openalex.org/works"), {"results": []})
        self.assertEqual(t.opener.call_count, 1)
        self.assertEqual(t.cache_hits, 1)
        self.assertNotIn(b"secret-test", self.store.path.read_bytes())

    def test_retries_respect_retry_after_and_cache(self):
        err = HTTPError("https://api.openalex.org/works", 429, "limited", {"Retry-After": "5"}, BytesIO())
        t = self.make_transport([err, BytesIO(b'{"results": []}')])
        self.assertEqual(t.request("https://api.openalex.org/works"), {"results": []})
        self.assertEqual(t.requests, 2)
        t.sleep.assert_any_call(5.0)

    def test_long_retry_after_does_not_retry_early(self):
        t = self.make_transport([HTTPError("url", 429, "limited", {"Retry-After": "3600"}, BytesIO())])
        with self.assertRaisesRegex(DiscoveryError, "cooldown"):
            t.request("https://api.openalex.org/works")
        self.assertEqual(t.requests, 1)
        with self.assertRaisesRegex(DiscoveryError, "further requests stopped"):
            t.request("https://api.openalex.org/works", params={"search": "another query"})
        self.assertEqual(t.requests, 1)

    def test_http_date_retry_and_transient_server_failure(self):
        retry_date = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=10), usegmt=True)
        t = self.make_transport([
            HTTPError("url", 503, "unavailable", {"Retry-After": retry_date}, BytesIO()),
            BytesIO(b'{"results": []}')])
        t.request("https://api.openalex.org/works")
        self.assertEqual(t.requests, 2)
        self.assertTrue(any(8 <= call.args[0] <= 11 for call in t.sleep.call_args_list))

    def test_permanent_errors_not_retried_and_secrets_redacted(self):
        for status in (400, 401, 403, 404):
            t = self.make_transport([HTTPError("secret-url", status, "secret-key", {}, BytesIO())])
            with self.assertRaises(DiscoveryError) as caught:
                t.request("https://api.openalex.org/works")
            self.assertNotIn("secret", str(caught.exception))
            self.assertEqual(t.opener.call_count, 1)

    def test_network_failure_is_bounded(self):
        t = self.make_transport(URLError("secret"))
        with self.assertRaises(DiscoveryError):
            t.request("https://api.openalex.org/works")
        self.assertEqual(t.requests, 3)

    def test_request_ceiling(self):
        t = self.make_transport(URLError("error"), max_requests=1)
        with self.assertRaisesRegex(DiscoveryError, "request limit"):
            t.request("https://api.openalex.org/works")
        self.assertEqual(t.opener.call_count, 1)

    def test_bad_json_is_not_cached(self):
        t = self.make_transport([BytesIO(b'not json'), BytesIO(b'{"results": []}')])
        with self.assertRaises(DiscoveryError):
            t.request("https://api.openalex.org/works")
        self.assertEqual(t.request("https://api.openalex.org/works"), {"results": []})

    def test_no_ssrn_requests_or_redirects(self):
        t = self.make_transport()
        with self.assertRaises(DiscoveryError):
            t.request("https://papers.ssrn.com/paper")
        t.opener.assert_not_called()
        self.assertIsNone(NoRedirects().redirect_request(None, None, 302, "", {}, "https://ssrn.com"))

    def test_cache_expiry_and_json_round_trip(self):
        self.store.cache("expired", {"old": True}, ttl=-1)
        self.assertIsNone(self.store.cached("expired"))
        record = self.store.save({"papers": [{"title": "Café"}]})
        path = Path(self.temp.name) / "result.json"
        self.store.export(record, path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), record)
        with closing(sqlite3.connect(self.store.path)) as db:
            self.assertEqual(json.loads(db.execute("SELECT payload FROM runs").fetchone()[0]), record)


class PipelineTests(LocalTest):
    def test_end_to_end_mocked_clients_and_one_round_only(self):
        transport = Mock()
        def request(url, **kwargs):
            if "generativelanguage" in url:
                return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(QUERIES)}]}}]}
            if "openalex" in url:
                if url.endswith("/sources"):
                    return {"results": [{"id": "https://openalex.org/S123", "display_name": "SSRN Electronic Journal"}]}
                if "locations.source.id" in kwargs["params"].get("filter", ""):
                    return {"results": [oa()]}
                if "search" in kwargs["params"]:
                    return {"results": [oa(), oa("Wold", 2019), oa("Wunknown", None)]}
                child = oa("W2", 2024)
                child["doi"] = "10.1234/child"
                child["referenced_works"] = ["https://openalex.org/W3"]
                return {"results": [child]}
            if url.endswith("/search"):
                return {"data": [s2()]}
            return {"data": []}
        transport.request.side_effect = request
        generator = GeminiQueries(transport, "fake", "gemini-test", free_tier_confirmed=True)
        sources = [OpenAlex(transport), SemanticScholar(transport)]
        record = discover("Artificial Intelligence in Venture Capital", [], generator, sources, self.store, Options(expansion_seeds=1))
        self.assertEqual(record["status"], "complete_within_bounds")
        self.assertEqual(len(record["papers"]), 2)
        self.assertGreater(record["counts"]["duplicates"], 0)
        self.assertEqual(record["counts"]["excluded_year_or_missing_year"], 4)  # null-year rows skipped in adapter
        filters = [c.kwargs.get("params", {}).get("filter", "") for c in transport.request.call_args_list]
        self.assertFalse(any("cites:W2" in f or "openalex:W3" in f for f in filters))
        self.assertEqual(record["bounds"]["expanded_seeds"], 1)

    def test_partial_failure_and_total_failure_remain_visible(self):
        generator = Mock(model="mock")
        generator.generate.return_value = QUERIES
        good, bad = Mock(name="good"), Mock(name="bad")
        good.name, bad.name = "good", "bad"
        good.log, bad.log = [], []
        good.search.side_effect = lambda q: [Paper("AI venture capital", 2023)]
        bad.search.side_effect = DiscoveryError("HTTP 429")
        options = Options(expansion_seeds=0)
        record = discover("AI venture capital", [], generator, [good, bad], self.store, options)
        self.assertEqual(record["status"], "partial")
        self.assertEqual(len(record["errors"]), 4)
        record = discover("AI venture capital", [], generator, [bad], self.store, options)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["papers"], [])

    def test_input_bounds(self):
        for kwargs in ({"start_year": 2019}, {"expansion_seeds": 6}, {"max_papers": 51}, {"min_relevance": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Options(**kwargs)

    def test_cli_requires_approval_and_refuses_paid_mode(self):
        with patch.dict("os.environ", {}, clear=True), patch("discovery.__main__.Transport") as transport, redirect_stderr(StringIO()):
            self.assertEqual(main([]), 2)
            self.assertEqual(main(["--approve-live-calls"]), 2)
            transport.assert_not_called()
        with patch.dict("os.environ", {"ENABLE_PAID_API": "true"}), redirect_stderr(StringIO()):
            self.assertEqual(main(["--approve-live-calls"]), 2)

    def test_cli_prevents_exports_outside_ignored_data_before_network_setup(self):
        env = {"FREE_TIER_CONFIRMED": "true", "GEMINI_API_KEY": "fake", "GEMINI_MODEL": "gemini-test"}
        with patch.dict("os.environ", env, clear=True), patch("discovery.__main__.Transport") as transport, redirect_stderr(StringIO()):
            self.assertEqual(main(["--approve-live-calls", "--output", "../unsafe.json"]), 2)
            transport.assert_not_called()


if __name__ == "__main__":
    unittest.main()
