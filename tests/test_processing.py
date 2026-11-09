"""Offline PDF/network/security tests using synthetic papers and mock endpoints."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from analysis.evidence import validate_claim, validate_gap
from analysis.paper import MAX_SEGMENTS, PaperAnalyzer, segments
from analysis.schema import validate_response
from discovery.models import DiscoveryError, Paper
from discovery.pipeline import Options, discover
from discovery.queries import ManualQueries
from discovery.ranking import LEGACY_FROZEN_PILOT, rank as _rank
from discovery.transport import Transport
from extraction.reader import Extractor, column_order, pdf_engine
from processing.__main__ import load_papers, main
from processing.acquisition import Acquirer, DownloadError, PinnedHTTPS, PublicPDFDownloader, safe_destination, validate_pdf
from processing.records import ProcessingError, ProcessingStore, digest, paper_from_dict, paper_id
from pdf_fixtures import make_pdf


TEXT = ("Introduction\n\nWe evaluate machine learning for startup screening and venture capital investment decisions. "
        "Investors compare algorithmic recommendations with human judgment under uncertainty.")
LIMITATION = "Our small sample limits generalizability. Future research should evaluate investor reliance on AI."
PAGES = [{"page_number": 1, "text": TEXT}, {"page_number": 2, "text": LIMITATION}]


def response_value():
    claim = {"text": "Evaluate AI-assisted startup screening.", "evidence": [{"quote": "We evaluate machine learning for startup screening", "page_number": 1}]}
    return {"research_objective": claim, "main_findings": [claim], "limitations": [
        {"text": "Small sample limits generalization.", "evidence": [{"quote": "Our small sample limits generalizability.", "page_number": 2}]}],
        "future_research": [], "gaps": [{"question": "How does AI affect investor reliance outside this sample?", "kind": "explicit",
         "reason_unanswered": "Small sample and generalizability restrictions in this paper.",
         "evidence": [{"quote": LIMITATION, "page_number": 2}]}]}


def gemini(value=None, finish="STOP", raw=None):
    return {"candidates": [{"finishReason": finish, "content": {"parts": [{"text": raw if raw is not None else json.dumps(value or response_value())}]}}]}


def public_dns(host, port, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]


def rank(papers, topic, keywords=()):
    """These tests cover the historical rules, which run only under the frozen-pilot policy."""
    return _rank(papers, topic, keywords, legacy_policy=LEGACY_FROZEN_PILOT)


class Response(BytesIO):
    def __init__(self, body=b"", status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Type": "application/pdf", **(headers or {})}

    def getheader(self, name):
        return self.headers.get(name)


class LocalTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = ProcessingStore(self.root / "discovery.sqlite3", self.root / "data")
        self.paper = Paper("AI-assisted Startup Screening", 2024, ["Synthetic Author"], doi="10.1234/synthetic",
                           pdf_urls=["https://papers.example.org/paper.pdf"])

    def import_pdf(self, pages=None):
        path = self.root / "source.pdf"
        path.write_bytes(make_pdf(pages or [TEXT, LIMITATION + " " + TEXT]))
        return Acquirer(self.store).import_pdf(self.paper, path)

    def extraction(self):
        return {"status": "extracted", "paper_id": paper_id(self.paper), "pages": PAGES,
                "content_hash": "synthetic-content", "extraction_version": "test-v1", "analysis_scope": "full_pdf_text", "warnings": []}


class RelevanceDirectionTests(unittest.TestCase):
    def test_investing_in_ai_is_background_and_using_ai_is_core(self):
        background = Paper("Venture capital investments in artificial intelligence", 2024,
                           abstract="We examine funding stages of AI companies and investor experience.")
        core = Paper("Using AI for venture capital startup evaluation", 2021,
                     abstract="AI-assisted due diligence supports investment decisions.")
        result = rank([background, core], "Artificial Intelligence in Venture Capital")
        self.assertIs(result[0], core)
        self.assertEqual(core.relevance_category, "core")
        self.assertEqual(background.relevance_category, "related")
        self.assertTrue(core.relevance_reasons)
        self.assertGreaterEqual(background.relevance_score, 0.6)

    def test_ai_innovation_and_general_prediction_remain_related(self):
        for title in ("Governmental Venture Capital and Startup AI Innovation", "Machine Learning to Predict Startup Survival"):
            p = Paper(title, 2024)
            rank([p], "Artificial Intelligence in Venture Capital")
            self.assertEqual(p.relevance_category, "related")

    def test_investor_trust_and_recommendations_are_core(self):
        for title in ("Building Trust in AI-Driven Venture Capital Decisions", "Investor Reliance on AI Recommendations in Venture Capital", "Startup Evaluations with Generative Artificial Intelligence"):
            p = Paper(title, 2024)
            rank([p], "Artificial Intelligence in Venture Capital")
            self.assertEqual(p.relevance_category, "core")

    def test_unrelated_and_related_finance_distinguished(self):
        unrelated = Paper("Artificial intelligence for medical diagnostics", 2024)
        related = Paper("Algorithmic Investor Behavior in Financial Markets", 2024)
        rank([unrelated, related], "Artificial Intelligence in Venture Capital")
        self.assertEqual(unrelated.relevance_category, "unrelated")
        self.assertEqual(related.relevance_category, "related")

    def test_ssrn_background_cannot_displace_core(self):
        background = Paper("Venture capital investing in AI companies", 2026, venues=["SSRN"])
        core = Paper("AI-assisted venture capital due diligence", 2020)
        self.assertIs(rank([background, core], "Artificial Intelligence in Venture Capital")[0], core)

    def test_other_topic_keeps_general_ranking(self):
        p = Paper("Ocean ecology", 2022)
        rank([p], "Ocean ecology")
        self.assertEqual(p.relevance_category, "unclassified")

    def test_background_records_preserved_below_selection_threshold(self):
        store, source = Mock(), Mock()
        store.save.side_effect = lambda value: value
        source.name, source.log = "mock", []
        source.search.return_value = [Paper("Traditional Venture Capital Financing", 2022)]
        record = discover("Artificial Intelligence in Venture Capital", [], ManualQueries(["AI venture capital"]), [source], store, Options(expansion_seeds=0, legacy_policy=LEGACY_FROZEN_PILOT))
        self.assertEqual(len(record["background_papers"]), 1)
        self.assertEqual(record["papers"], [])


class DestinationTests(unittest.TestCase):
    def test_public_https_accepted_and_fragment_removed(self):
        clean, host, ip = safe_destination("https://papers.example.org/a.pdf#page=2", public_dns)
        self.assertEqual(clean, "https://papers.example.org/a.pdf")
        self.assertEqual((host, ip), ("papers.example.org", "8.8.8.8"))

    def test_unsafe_schemes_credentials_ports_and_hosts_rejected(self):
        for url in ("http://example.org/a.pdf", "file:///C:/x.pdf", "https://u:p@example.org/x", "https://localhost/x", "https://a.local/x", "https://example.org:8080/x", "https://example.org/a?api_key=secret", "https://papers.ssrn.com/a.pdf", "https://ssrn.com/a.pdf", "https://example.org/\r\na"):
            with self.subTest(url=url), self.assertRaises(DownloadError):
                safe_destination(url, public_dns)

    def test_private_loopback_link_local_and_mixed_dns_blocked(self):
        for ips in (["127.0.0.1"], ["10.0.0.1"], ["169.254.169.254"], ["::1"], ["192.168.1.1"], ["8.8.8.8", "10.0.0.1"], ["64:ff9b::7f00:1"]):
            resolver = lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]
            with self.subTest(ips=ips), self.assertRaises(DownloadError):
                safe_destination("https://host.example.org/paper.pdf", resolver)

    def test_dns_failure_sanitized(self):
        with self.assertRaises(DownloadError) as error:
            safe_destination("https://example.org/x", Mock(side_effect=socket.gaierror("secret")))
        self.assertNotIn("secret", str(error.exception))

    def test_connection_pins_ip_and_verifies_hostname(self):
        raw, wrapped = Mock(), Mock()
        with patch("processing.acquisition.socket.create_connection", return_value=raw) as connect:
            connection = PinnedHTTPS("papers.example.org", "8.8.8.8", 10)
            connection._context = Mock()
            connection._context.wrap_socket.return_value = wrapped
            connection.connect()
            connect.assert_called_once_with(("8.8.8.8", 443), 10)
            connection._context.wrap_socket.assert_called_once_with(raw, server_hostname="papers.example.org")


class DownloaderTests(unittest.TestCase):
    def downloader(self, responses, **kwargs):
        connections = []
        for response in responses:
            connection = Mock()
            connection.getresponse.return_value = response
            connections.append(connection)
        factory = Mock(side_effect=connections)
        return PublicPDFDownloader(resolver=public_dns, connection=factory, **kwargs), factory, connections

    def test_success_and_no_credentials_headers(self):
        body = make_pdf([TEXT])
        downloader, factory, connections = self.downloader([Response(body, headers={"Content-Length": str(len(body))})])
        content, url = downloader.download("https://example.org/a.pdf")
        self.assertEqual(content, body)
        headers = connections[0].request.call_args.kwargs["headers"]
        self.assertFalse(any(key.lower() in {"authorization", "x-api-key", "x-goog-api-key", "cookie"} for key in headers))
        factory.assert_called_once_with("example.org", "8.8.8.8", 10)
        connections[0].close.assert_called_once()

    def test_redirect_revalidated_and_private_redirect_never_connected(self):
        downloader, factory, connections = self.downloader([Response(status=302, headers={"Location": "https://private.example.org/x"})])
        def resolver(host, *a, **kw):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1" if host == "private.example.org" else "8.8.8.8", 443))]
        downloader.resolver = resolver
        with self.assertRaises(DownloadError):
            downloader.download("https://example.org/a.pdf")
        self.assertEqual(factory.call_count, 1)

    def test_public_relative_redirect_allowed(self):
        downloader, factory, connections = self.downloader([Response(status=302, headers={"Location": "/new.pdf"}), Response(make_pdf([TEXT]))])
        _, url = downloader.download("https://example.org/old.pdf")
        self.assertEqual(url, "https://example.org/new.pdf")
        self.assertEqual(factory.call_count, 2)

    def test_redirect_loops_bounded_and_https_downgrade_blocked(self):
        downloader, factory, _ = self.downloader([Response(status=302, headers={"Location": "/again"}) for _ in range(4)])
        with self.assertRaises(DownloadError):
            downloader.download("https://example.org/a.pdf")
        self.assertEqual(factory.call_count, 4)
        downloader, factory, _ = self.downloader([Response(status=302, headers={"Location": "http://example.org/x"})])
        with self.assertRaises(DownloadError):
            downloader.download("https://example.org/a.pdf")
        self.assertEqual(factory.call_count, 1)

    def test_statuses_and_html_content_types(self):
        for response, expected in ((Response(status=403), "access_restricted"), (Response(status=429), "access_restricted"),
                                   (Response(status=404), "pdf_unavailable"), (Response(status=503), "download_failed"),
                                   (Response(b"<html>captcha</html>", headers={"Content-Type": "text/html"}), "invalid_pdf")):
            downloader, _, _ = self.downloader([response])
            with self.subTest(expected=expected), self.assertRaises(DownloadError) as error:
                downloader.download("https://example.org/a.pdf")
            self.assertEqual(error.exception.status, expected)

    def test_declared_and_streamed_size_limits(self):
        for response in (Response(b"x", headers={"Content-Length": "200"}), Response(b"x" * 101)):
            downloader, _, _ = self.downloader([response], max_bytes=100)
            with self.assertRaises(DownloadError):
                downloader.download("https://example.org/a.pdf")

    def test_incomplete_response_and_http_compression_rejected(self):
        for response in (Response(b"123", headers={"Content-Length": "9"}), Response(b"123", headers={"Content-Encoding": "gzip"})):
            downloader, _, _ = self.downloader([response])
            with self.assertRaises(DownloadError):
                downloader.download("https://example.org/a.pdf")

    def test_network_error_and_deadline_sanitized(self):
        downloader, _, connections = self.downloader([Response()])
        connections[0].request.side_effect = TimeoutError("secret-url")
        with self.assertRaises(DownloadError) as error:
            downloader.download("https://example.org/a.pdf")
        self.assertNotIn("secret", str(error.exception))
        downloader, _, _ = self.downloader([Response()], deadline=-1)
        with self.assertRaises(DownloadError):
            downloader.download("https://example.org/a.pdf")


class AcquisitionTests(LocalTest):
    def test_html_returned_as_pdf_from_host_is_rejected(self):
        downloader = Mock()
        downloader.download.return_value = (b"<html>Authentication required</html>", "https://example.org/x.pdf")
        result = Acquirer(self.store, downloader).acquire(self.paper, approved=True)
        self.assertEqual(result["status"], "invalid_pdf")
        self.assertIsNone(self.store.get("acquisition", paper_id(self.paper)))

    def test_stable_paper_identifier_normalizes_doi(self):
        other = Paper("Different title spelling", 2025, doi="https://doi.org/10.1234/SYNTHETIC")
        self.assertEqual(paper_id(other), paper_id(self.paper))

    def test_download_duplicate_uses_no_second_network_call(self):
        downloader = Mock()
        downloader.download.return_value = (make_pdf([TEXT]), "https://example.org/a.pdf")
        acquirer = Acquirer(self.store, downloader)
        first = acquirer.acquire(self.paper, approved=True)
        second = acquirer.acquire(self.paper)  # Offline reuse needs no network approval.
        self.assertEqual(first["status"], "downloaded")
        self.assertTrue(second["cache_hit"])
        downloader.download.assert_called_once()

    def test_manual_import_links_metadata_and_safe_content_filename(self):
        record = self.import_pdf()
        self.assertEqual(record["status"], "manually_imported")
        self.assertEqual(record["paper"]["doi"], self.paper.doi)
        self.assertEqual(Path(record["pdf_path"]).stem, record["content_hash"])
        self.assertTrue(self.store.local_path(record["pdf_path"]).exists())

    def test_duplicate_content_shared_across_papers(self):
        first = self.import_pdf()
        other = Paper("Another metadata record", 2024)
        second = Acquirer(self.store).import_pdf(other, self.root / "source.pdf")
        self.assertNotEqual(first["paper_id"], second["paper_id"])
        self.assertEqual(first["pdf_path"], second["pdf_path"])

    def test_invalid_or_missing_import_does_not_destroy_previous_artifact(self):
        good = self.import_pdf()
        invalid = self.root / "invalid.pdf"
        invalid.write_bytes(b"<html>not a pdf</html>")
        self.assertEqual(Acquirer(self.store).import_pdf(self.paper, invalid)["status"], "invalid_pdf")
        self.assertEqual(Acquirer(self.store).import_pdf(self.paper, self.root / "missing.pdf")["status"], "pdf_unavailable")
        self.assertEqual(self.store.get("acquisition", paper_id(self.paper))["content_hash"], good["content_hash"])

    def test_unavailable_and_unapproved_calls(self):
        downloader = Mock()
        acquirer = Acquirer(self.store, downloader)
        self.assertEqual(acquirer.acquire(self.paper)["status"], "download_failed")
        self.paper.pdf_urls = []
        self.assertEqual(acquirer.acquire(self.paper, approved=True)["status"], "pdf_unavailable")
        downloader.download.assert_not_called()

    def test_invalid_pdf_bytes_and_encrypted_pdf(self):
        for content in (b"%PDF-1.7\ninvalid\n%%EOF", make_pdf([TEXT])[:-15], b"<html>error</html>"):
            with self.assertRaises(DownloadError):
                validate_pdf(content)
        with self.assertRaises(DownloadError) as error:
            validate_pdf(make_pdf([TEXT], password="test"))
        self.assertEqual(error.exception.status, "access_restricted")

    def test_failed_links_bounded_to_three(self):
        self.paper.pdf_urls = [f"https://example.org/{i}.pdf" for i in range(10)]
        downloader = Mock()
        downloader.download.side_effect = DownloadError("access_restricted", "Restricted")
        result = Acquirer(self.store, downloader).acquire(self.paper, approved=True)
        self.assertEqual(result["status"], "access_restricted")
        self.assertEqual(downloader.download.call_count, 3)

    def test_local_path_traversal_and_missing_metadata_rejected(self):
        with self.assertRaises(ProcessingError):
            self.store.local_path("../outside.pdf")
        with self.assertRaises(ProcessingError):
            paper_from_dict({"authors": []})
        self.assertEqual(paper_from_dict({"title": "Benchmark reference"}).year, None)


class ExtractionTests(LocalTest):
    def test_reimport_changed_pdf_creates_new_extraction(self):
        first = self.import_pdf()
        extractor = Extractor(self.store, engine="pypdf")
        old = extractor.extract(self.paper, first)
        second = self.import_pdf([TEXT + " New source content.", LIMITATION + " " + TEXT])
        new = extractor.extract(self.paper, second)
        self.assertNotEqual(old["content_hash"], new["content_hash"])
        self.assertFalse(new["cache_hit"])

    def test_pymupdf_adapter_contract_without_native_dll(self):
        extractor = Extractor(self.store)
        doc = Mock()
        doc.needs_pass, doc.page_count, doc.is_repaired = False, 1, False
        page = Mock()
        page.rect.width = 612
        page.get_text.return_value = [(40, 40, 550, 80, TEXT, 0, 0)]
        page.get_label.return_value = "iii"
        document = Mock()
        document.__enter__ = Mock(return_value=doc)
        document.__exit__ = Mock(return_value=False)
        # Iterable document context with one synthetic native page.
        doc = Mock(wraps=doc)
        doc.needs_pass, doc.page_count, doc.is_repaired = False, 1, False
        doc.__iter__ = Mock(return_value=iter([page]))
        document.__enter__.return_value = doc
        module = Mock()
        module.open.return_value = document
        pages, repaired = extractor._pymupdf(module, b"fixture")
        self.assertEqual(pages[0]["page_number"], 1)
        self.assertEqual(pages[0]["printed_label"], "iii")
        self.assertEqual(pages[0]["blocks"][0]["text"], TEXT)
        self.assertFalse(repaired)

    def test_multipage_text_pages_sections_and_cache(self):
        acquired = self.import_pdf()
        extractor = Extractor(self.store, engine="pypdf")
        first = extractor.extract(self.paper, acquired)
        self.assertEqual(first["status"], "extracted")
        self.assertEqual([p["page_number"] for p in first["pages"]], [1, 2])
        self.assertIn("Introduction", first["pages"][0]["sections"])
        self.assertIn("small sample", first["pages"][1]["text"])
        self.assertTrue(first["full_text_available"])
        second = extractor.extract(self.paper, acquired)
        self.assertTrue(second["cache_hit"])
        self.assertTrue(self.store.local_path(first["extracted_text_path"]).exists())

    def test_missing_text_is_partial_and_blank_pdf_is_not_full_text(self):
        acquired = self.import_pdf([TEXT, ""])
        result = Extractor(self.store, engine="pypdf").extract(self.paper, acquired)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["quality"]["empty_pages"], [2])
        self.assertFalse(result["full_text_available"])
        acquired = self.import_pdf([""])
        result = Extractor(self.store, engine="pypdf").extract(self.paper, acquired)
        self.assertEqual(result["status"], "scanned_or_no_text")

    def test_changed_and_missing_pdf_not_reused(self):
        acquired = self.import_pdf()
        path = self.store.local_path(acquired["pdf_path"])
        path.write_bytes(b"corrupt")
        result = Extractor(self.store, engine="pypdf").extract(self.paper, acquired)
        self.assertEqual(result["status"], "extraction_failed")
        path.unlink()
        self.assertEqual(Extractor(self.store).extract(self.paper, acquired)["status"], "extraction_failed")

    def test_corrupt_pdf_with_matching_checksum_fails(self):
        acquired = self.import_pdf()
        content = b"%PDF-corrupt\n%%EOF"
        self.store.local_path(acquired["pdf_path"]).write_bytes(content)
        acquired["content_hash"] = digest(content)
        result = Extractor(self.store, engine="pypdf").extract(self.paper, acquired)
        self.assertEqual(result["status"], "extraction_failed")

    def test_no_pdf_never_substitutes_abstract(self):
        self.paper.abstract = TEXT
        result = Extractor(self.store).extract(self.paper, {})
        self.assertFalse(result["full_text_available"])
        self.assertEqual(result["pages"], [])

    def test_two_column_fixture_keeps_text_and_warns(self):
        path = self.root / "columns.pdf"
        path.write_bytes(make_pdf(["Left column first paragraph. " * 8 + "\n\nRight column first paragraph. " * 8], columns=True))
        acquired = Acquirer(self.store).import_pdf(self.paper, path)
        result = Extractor(self.store, engine="pypdf").extract(self.paper, acquired)
        self.assertIn("Left column", result["pages"][0]["text"])
        self.assertIn("Right column", result["pages"][0]["text"])
        self.assertTrue(any("columns" in w for w in result["warnings"]))

    def test_pymupdf_clear_column_order_and_fallback_load(self):
        blocks = [(40, 10, 240, 30, "Left 1", 0, 0), (40, 50, 240, 70, "Left 2", 1, 0),
                  (330, 10, 550, 30, "Right 1", 2, 0), (330, 50, 550, 70, "Right 2", 3, 0)]
        ordered, columns = column_order(blocks, 612)
        self.assertTrue(columns)
        self.assertEqual([b[4] for b in ordered], ["Left 1", "Left 2", "Right 1", "Right 2"])
        with patch.dict("sys.modules", {"pymupdf": None}):
            self.assertEqual(pdf_engine()[0], "pypdf")
            with self.assertRaises(ProcessingError):
                pdf_engine("pymupdf")


class EvidenceTests(unittest.TestCase):
    def test_real_quote_verified_with_whitespace_normalization(self):
        claim = {"text": "An objective", "evidence": [{"page_number": 1, "quote": "We evaluate machine learning for\nstartup screening"}]}
        result = validate_claim(claim, PAGES, "paper", "hash")
        self.assertEqual(result["evidence"][0]["validation_status"], "verified_quote")
        self.assertTrue(result["human_review_required"])

    def test_fabricated_and_wrong_page_quotes_not_verified(self):
        for page, quote in ((1, "Invented conclusion"), (1, LIMITATION), (99, LIMITATION)):
            claim = {"text": "Claim", "evidence": [{"page_number": page, "quote": quote}]}
            result = validate_claim(claim, PAGES, "paper", "hash")
            self.assertEqual(result["validation_status"], "unverified")

    def test_empty_evidence_and_field_novelty_flagged(self):
        claim = {"text": "No prior studies have addressed this question.", "evidence": []}
        result = validate_claim(claim, PAGES, "paper", "hash")
        self.assertEqual(result["validation_status"], "unverified")
        self.assertTrue(any("field-wide" in w for w in result["warnings"]))

    def test_explicit_and_inferred_attribution_and_stable_ids(self):
        gap = response_value()["gaps"][0]
        explicit = validate_gap(gap, PAGES, "paper", "hash")
        self.assertEqual(explicit["validation_status"], "quote_locations_verified")
        self.assertEqual(explicit["gap_id"], validate_gap(gap, PAGES, "paper", "hash")["gap_id"])
        inferred = validate_gap({**gap, "kind": "inferred"}, PAGES, "paper", "hash")
        self.assertEqual(inferred["attribution"], "AI_inference_not_attributed_to_authors")
        self.assertEqual(inferred["literature_verification_status"], "not_performed")

    def test_explicit_gap_with_only_findings_quote_requires_review(self):
        gap = {**response_value()["gaps"][0], "evidence": [{"quote": "We evaluate machine learning", "page_number": 1}]}
        self.assertEqual(validate_gap(gap, PAGES, "paper", "hash")["validation_status"], "unverified")


class AnalysisTests(LocalTest):
    def test_real_transport_retries_503_and_analyzes_mock_response(self):
        opener = Mock(side_effect=[HTTPError("url", 503, "busy", {}, BytesIO()), BytesIO(json.dumps(gemini()).encode())])
        transport = Transport(self.store, live=True, opener=opener, sleep=Mock())
        analyzer = PaperAnalyzer(self.store, transport, "fake-key", "gemini-test")
        self.assertEqual(self.run_analysis(analyzer)["status"], "analyzed")
        self.assertEqual(transport.requests, 2)

    def test_real_transport_exhausts_429_without_losing_store(self):
        opener = Mock(side_effect=[HTTPError("url", 429, "quota", {}, BytesIO()) for _ in range(3)])
        transport = Transport(self.store, live=True, opener=opener, sleep=Mock())
        analyzer = PaperAnalyzer(self.store, transport, "fake-key", "gemini-test")
        self.assertEqual(self.run_analysis(analyzer)["status"], "analysis_failed")
        self.assertEqual(transport.requests, 3)
        self.assertIn("generativelanguage.googleapis.com", transport.blocked_hosts)

    def test_changed_pdf_blocks_analysis_even_with_extraction_record(self):
        acquired = self.import_pdf()
        extraction = Extractor(self.store, engine="pypdf").extract(self.paper, acquired)
        self.store.local_path(acquired["pdf_path"]).write_bytes(b"changed")
        analyzer = self.analyzer()
        self.assertEqual(self.run_analysis(analyzer, extraction)["status"], "analysis_failed")
        analyzer.transport.request.assert_not_called()

    def test_malformed_candidate_shape_is_a_controlled_failure(self):
        analyzer = self.analyzer([{"candidates": [None]}])
        self.assertEqual(self.run_analysis(analyzer)["status"], "analysis_failed")

    def analyzer(self, responses=None):
        transport = Mock()
        transport.request.side_effect = responses or [gemini()]
        return PaperAnalyzer(self.store, transport, "not-a-real-key", "gemini-test")

    def run_analysis(self, analyzer, extraction=None, **kwargs):
        return analyzer.analyze(self.paper, extraction or self.extraction(), approved=True,
                                free_tier_confirmed=True, submission_authorized=True, **kwargs)

    def test_valid_analysis_provenance_evidence_and_persistent_reuse(self):
        analyzer = self.analyzer()
        result = self.run_analysis(analyzer)
        self.assertEqual(result["status"], "analyzed")
        self.assertEqual(result["gaps"][0]["evidence"][0]["validation_status"], "verified_quote")
        self.assertEqual(result["model"], "gemini-test")
        self.assertTrue(result["full_text_available"])
        self.assertTrue(analyzer.analyze(self.paper, self.extraction())["cache_hit"])
        analyzer.transport.request.assert_called_once()
        self.assertNotIn("not-a-real-key", json.dumps(result))

    def test_all_three_authorizations_required_before_calls(self):
        for kwargs in ({}, {"approved": True}, {"approved": True, "free_tier_confirmed": True}):
            analyzer = self.analyzer()
            result = analyzer.analyze(self.paper, self.extraction(), **kwargs)
            self.assertEqual(result["status"], "analysis_failed")
            analyzer.transport.request.assert_not_called()

    def test_paid_mode_refused(self):
        analyzer = self.analyzer()
        with patch.dict("os.environ", {"ENABLE_PAID_API": "true"}):
            self.assertEqual(self.run_analysis(analyzer)["status"], "analysis_failed")
        analyzer.transport.request.assert_not_called()

    def test_missing_required_fields_malformed_truncated_and_too_many_gaps(self):
        too_many = response_value()
        too_many["gaps"] *= 4
        for payload in (gemini({"gaps": []}), gemini(raw="not JSON"), gemini(finish="MAX_TOKENS"), gemini(too_many), {}):
            analyzer = self.analyzer([payload])
            result = self.run_analysis(analyzer)
            self.assertEqual(result["status"], "analysis_failed")
            self.assertIsNone(self.store.get("analysis", paper_id(self.paper)))

    def test_bad_evidence_preserved_as_unverified(self):
        value = response_value()
        value["gaps"][0]["evidence"] = [{"quote": "A fabricated quotation.", "page_number": 99}]
        value["main_findings"][0]["text"] = "No studies have ever answered this field-wide question."
        result = self.run_analysis(self.analyzer([gemini(value)]))
        self.assertEqual(result["status"], "analyzed")
        self.assertEqual(result["gaps"][0]["validation_status"], "unverified")
        self.assertEqual(result["main_findings"][0]["validation_status"], "unverified")

    def test_no_abstract_substitution_and_partial_requires_opt_in(self):
        analyzer = self.analyzer()
        missing = {"status": "pdf_unavailable", "pages": []}
        self.assertEqual(self.run_analysis(analyzer, missing)["status"], "analysis_failed")
        partial = {**self.extraction(), "status": "partial", "analysis_scope": "partial_pdf_text"}
        self.assertEqual(self.run_analysis(analyzer, partial)["status"], "analysis_failed")
        result = self.run_analysis(analyzer, partial, allow_partial=True)
        self.assertEqual(result["status"], "analyzed")
        self.assertFalse(result["full_text_available"])
        self.assertEqual(result["analysis_scope"], "partial_pdf_text")

    def test_changed_content_and_model_invalidate_analysis_cache(self):
        analyzer = self.analyzer([gemini(), gemini(), gemini()])
        self.run_analysis(analyzer)
        extraction = {**self.extraction(), "content_hash": "changed"}
        self.assertFalse(self.run_analysis(analyzer, extraction)["cache_hit"])
        analyzer.model = "gemini-another"
        self.assertFalse(self.run_analysis(analyzer, extraction)["cache_hit"])
        self.assertEqual(analyzer.transport.request.call_count, 3)

    def test_changed_discovery_rank_does_not_repeat_text_submission(self):
        analyzer = self.analyzer()
        self.run_analysis(analyzer)
        self.paper.relevance_score = 0.99
        self.paper.provenance = [{"query": "new search query"}]
        self.assertTrue(analyzer.analyze(self.paper, self.extraction())["cache_hit"])
        analyzer.transport.request.assert_called_once()

    def test_segmentation_preserves_every_character_and_limits_before_api(self):
        text = "a b\n" * 7000
        page = {"page_number": 7, "text": text}
        chunks = segments([page], size=1000, max_segments=100)
        self.assertEqual("".join(fragment["text"] for chunk in chunks for fragment in chunk), text)
        self.assertTrue(all(fragment["page_number"] == 7 for chunk in chunks for fragment in chunk))
        with self.assertRaises(ProcessingError):
            segments([page], size=100, max_segments=2)
        analyzer = self.analyzer()
        extraction = {**self.extraction(), "pages": [{"page_number": 1, "text": "x" * (12000 * (MAX_SEGMENTS + 1))}]}
        self.assertEqual(self.run_analysis(analyzer, extraction)["status"], "analysis_failed")
        analyzer.transport.request.assert_not_called()

    def test_long_paper_segments_resume_after_quota_failure(self):
        extraction = {**self.extraction(), "pages": [{"page_number": 1, "text": TEXT * 100}, PAGES[1]]}
        count = len(segments(extraction["pages"]))
        first = self.analyzer([gemini(), DiscoveryError("quota failure")])
        self.assertEqual(self.run_analysis(first, extraction)["status"], "analysis_failed")
        second = self.analyzer([gemini() for _ in range(count)])
        result = self.run_analysis(second, extraction)
        self.assertEqual(result["status"], "analyzed")
        self.assertEqual(second.transport.request.call_count, count)  # remaining segments + consolidation
        self.assertLessEqual(len(result["gaps"]), 3)

    def test_failure_does_not_replace_previous_success(self):
        success = self.run_analysis(self.analyzer())
        failing = self.analyzer([DiscoveryError("HTTP 429")])
        extraction = {**self.extraction(), "content_hash": "new-pdf"}
        self.assertEqual(self.run_analysis(failing, extraction)["status"], "analysis_failed")
        self.assertEqual(self.store.get("analysis", paper_id(self.paper))["content_hash"], success["content_hash"])

    def test_json_schema_rejects_bad_kinds_pages_and_long_quotes(self):
        for change in ({"kind": "author_said_so"}, {"evidence": [{"page_number": True, "quote": "Quote"}]},
                       {"evidence": [{"page_number": 1, "quote": "x" * 301}]}):
            value = response_value()
            value["gaps"][0].update(change)
            with self.assertRaises(ProcessingError):
                validate_response(value)


class WorkflowTests(LocalTest):
    def test_offline_import_extract_mocked_analysis_and_show(self):
        metadata = self.root / "metadata.json"
        metadata.write_text(json.dumps({"papers": [self.paper.to_dict()]}), encoding="utf-8")
        pdf = self.root / "manual.pdf"
        pdf.write_bytes(make_pdf([TEXT, LIMITATION + " " + TEXT]))
        ident = paper_id(self.paper)
        with patch("processing.__main__.ROOT", self.root), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(["import", "--input", str(metadata), "--paper-id", ident, "--pdf", str(pdf)]), 0)
            self.assertEqual(main(["extract", "--input", str(metadata), "--paper-id", ident, "--engine", "pypdf"]), 0)
            self.assertEqual(main(["analyze", "--input", str(metadata), "--paper-id", ident]), 2)
            with patch("discovery.transport.Transport.request", return_value=gemini()):
                with patch.dict("os.environ", {"GEMINI_API_KEY": "fake", "GEMINI_MODEL": "gemini-test", "FREE_TIER_CONFIRMED": "true", "ENABLE_PAID_API": "false"}):
                    self.assertEqual(main(["analyze", "--input", str(metadata), "--paper-id", ident,
                                           "--confirm-paper-match", "--approve-live-analysis", "--authorize-provider-submission"]), 0)
            self.assertEqual(main(["show", "--paper-id", ident, "--kind", "analysis"]), 0)
        output = self.root / "data/processed" / ident / "analysis.json"
        self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["status"], "analyzed")

    def test_load_metadata_ignores_human_benchmark_annotations(self):
        path = self.root / "benchmark.json"
        path.write_text(json.dumps({"papers": [{"title": "Benchmark title", "year": None, "human_annotations": {"answer": "Do not send"}}]}), encoding="utf-8")
        papers = load_papers(path)
        self.assertEqual(len(papers), 1)
        self.assertNotIn("human_annotations", next(iter(papers.values())).to_dict())


if __name__ == "__main__":
    unittest.main()
