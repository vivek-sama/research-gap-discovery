"""Self-contained escaped HTML with no scripts, external assets or invented citations."""

from html import escape
from pathlib import Path
from urllib.parse import urlsplit


STATUS = {"already_addressed": "Already addressed", "partially_addressed": "Partially addressed",
          "substantially_addressed": "Substantially addressed (researcher confirmation pending)",
          "likely_addressed_scope_confirmation_required": "Likely addressed (scope confirmation required)",
          "likely_addressed_fulltext_required": "Likely addressed (full-text confirmation required)",
          "conflicting_evidence_human_review": "Conflicting evidence (researcher review required)",
          "potentially_underexplored": "Potentially underexplored within searched literature",
          "insufficient_evidence": "Insufficient evidence",
          "supported_within_searched_literature": "Supported within searched literature", "uncertain": "Uncertain"}
SCOPE = {"full_pdf_text": "Full PDF text analyzed; interpretation needs review", "partial_pdf_text": "Partial PDF text analyzed",
         "researcher_reviewed_segments": "Researcher-reviewed saved segments; separate approval provenance",
         "researcher_reviewed_external_draft": "Human-reviewed external ChatGPT-assisted draft; literature verification pending",
         "abstract_only": "Abstract-only discovery; provisional", "metadata_only": "Metadata only"}


def h(value):
    return escape(str(value if value is not None else "Not available"), quote=True)


def link(url, label):
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username:
            return f'<a href="{h(url)}" rel="noopener noreferrer">{h(label)}</a>'
    except (ValueError, TypeError):
        pass
    return h(label)


def paper_links(paper):
    values = [link(url, "Source") for url in paper.get("source_urls", [])]
    if paper.get("doi"):
        values.append(link("https://doi.org/" + paper["doi"], "DOI " + paper["doi"]))
    return " · ".join(values) or "No source URL recorded"


def evidence_html(passages, papers):
    if not passages:
        return '<p class="muted">No located supporting passage. Human review required.</p>'
    result = []
    for e in passages:
        paper = papers.get(e["paper_id"], {})
        page = f'PDF page {e["page_number"]}' if e.get("page_number") is not None else "Abstract; no PDF page"
        result.append(f'<blockquote>{h(e["quote"])}<footer>{h(paper.get("title", e["paper_id"]))} — {h(page)} · {h(e["validation_status"])} · {paper_links(paper)}</footer></blockquote>')
    return "".join(result)


def analysis_coverage(paper):
    value = h(SCOPE.get(paper.get("analysis_scope", "metadata_only"), "Metadata only"))
    if paper.get("analysis_status"):
        value += f'<br><small>Analysis status: {h(paper["analysis_status"])}. Original AI analysis: {h(paper.get("original_ai_analysis_status", "not recorded"))}.</small>'
    review = paper.get("researcher_review") or {}
    if review:
        value += f'<br><small>Reviewer: {h(review.get("reviewer"))}. Approved: {h(review.get("approved_at"))}. Revision: {h(review.get("revision_id"))}.</small>'
    return value


def render_report(run, path):
    papers = {p["paper_id"]: p for p in run["papers"]}
    candidates = {c["candidate_id"]: c for c in run["synthesis"]["candidates"]}
    priority = [r for r in run["rankings"] if r["priority_eligible"]][:5]
    count_labels = {"papers_discovered": "Paper records discovered", "unique_papers": "Unique paper records represented",
                    "researcher_reviewed_papers": "Researcher-reviewed analyses (separate source provenance)",
                    "full_text_analyzed": "Full-PDF-text analyses", "partial_text_analyzed": "Partial-text analyses",
                    "abstract_only": "Abstract-only discovery records", "metadata_only": "Metadata-only records",
                    "candidate_gaps": "Candidate questions", "verification_searches_completed": "Verification search operations completed",
                    "priority_opportunities": "Priority questions displayed"}
    stats = "".join(f'<div><strong>{h(run["metrics"].get(key, 0))}</strong><span>{h(label)}</span></div>' for key, label in count_labels.items())
    cards = []
    for index, ranking in enumerate(priority, 1):
        c = candidates[ranking["candidate_id"]]
        verification = run["verification"].get(c["candidate_id"], {})
        scores = "".join(f'<li><b>{h(name.replace("_", " ").title())}: {h(v["value"])}/5</b> — {h(v["reason"])}</li>' for name, v in ranking["scores"].items())
        answers = "".join(f'<li>{h(papers.get(a["paper_id"], {}).get("title", a["paper_id"]))}: {h(a["relationship"])} — {h(a["rationale"])}{evidence_html(a["evidence"], papers)}<b>{"Provisional metadata/partial assessment" if a["provisional"] else "Full-text quote located; semantic review required"}</b></li>' for a in verification.get("assessments", [])) or "<li>No answering-study assessment available.</li>"
        review_history = "".join(f'<li>{h(v["created_at"])} — {h(v["decision"])}: {h(v["comment"])}</li>' for v in ranking["review_history"]) or "<li>No researcher decision recorded.</li>"
        catalog = run["synthesis"]["catalog"]
        contrary = []
        for cid in c["counter_claim_ids"]:
            claim = catalog["claims"][cid]
            passages = [catalog["evidence"][eid] for eid in claim["evidence_ids"]]
            contrary.append('<p>' + h(claim["text"]) + '</p>' + evidence_html(passages, papers))
        cards.append(f'''<article id="opportunity-{index}"><div class="eyebrow">Question {index} · {h(c["relationship"])}</div>
<h3>{h(c["question"])}</h3><p>{h(c["rationale"])}</p>
<p><b>Origin:</b> {h(c["origin"])}. Source gap kinds: {h(", ".join(c["source_gap_kinds"]) or "findings-based inference")}. Human review: {h(ranking["human_review_status"])}.</p>
<p class="status" data-verification-status="{h(verification.get("status", "uncertain"))}"><b>Verification:</b> {h(STATUS.get(verification.get("status", "uncertain"), "Uncertain"))} — {h(verification.get("reason", "Not run"))}</p>
<h4>Supporting papers and direct evidence</h4>{evidence_html(c["supporting_evidence"], papers)}
<h4>Separate ordinal scores</h4><ul>{scores}</ul><p class="muted">Scores are judgments, not probabilities. Apparent novelty is provisional.</p>
<p><b>Possible methodology:</b> {h(c["methodology_suggestions"])}</p><p><b>Uncertainty:</b> {h(c["uncertainty"])}</p>
<ul>{"".join("<li>"+h(w)+"</li>" for w in c["warnings"])}</ul>
<details><summary>Answering and contradictory studies</summary><ul>{answers}</ul></details>
<details><summary>Minority / counter claims from the original corpus</summary>{"".join(contrary) or "No separate counter claims were linked; this does not establish consensus."}</details>
<details><summary>Human decision history</summary><ul>{review_history}</ul></details></article>''')
    if not cards:
        cards = ['<p>No adequately supported, eligible priority questions are available. Missing evidence is not replaced with invented questions.</p>']
    findings = "".join(f'<tr><td>{h(c["question"])}</td><td>{h(c["relationship"])}</td><td>{h(c["rationale"])}</td><td>{h(len(c["source_paper_ids"]))}</td><td>{h(c["comparability"])}; {h(c["uncertainty"])}</td></tr>' for c in candidates.values())
    literature = "".join(f'<tr><td>{h(p["title"])}</td><td>{h(", ".join(p.get("authors", [])) or "Not recorded")}</td><td>{h(p.get("year"))}</td><td>{paper_links(p)}</td><td>{h(", ".join(p.get("publication_status", ["unknown"])))}</td><td>{analysis_coverage(p)}<br><small>Extraction: {h(p.get("extraction_status", "not recorded"))}. Layout-review pages: {h(p.get("extraction_quality", {}).get("layout_review_pages", []))}</small></td></tr>' for p in papers.values())
    coverage = []
    for ident, v in run["verification"].items():
        operations = "".join(f'<li>{h(o["timestamp"])} · {h(o["provider"])} · {h(o["kind"])} · {h(o["query"])} · {h(o["status"])} · {h(o.get("error", o.get("results", 0)))}</li>' for o in v["coverage"]["operations"])
        coverage.append(f'<details><summary>{h(candidates.get(ident, {}).get("question", ident))}: {h(v["status"])}</summary><p>{h(v["reason"])}</p><ul>{operations or "<li>No searches run.</li>"}</ul></details>')
    warning_list = "".join(f'<li>{h(w)}</li>' for w in run["warnings"])
    classification = "".join(f'<li>{h(c["question"])} — {h(run["verification"].get(c["candidate_id"], {}).get("status", "uncertain"))}; human decision: {h(next(r["human_review_status"] for r in run["rankings"] if r["candidate_id"] == c["candidate_id"]))}</li>' for c in candidates.values())
    body = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Research questions — {h(run["topic"])}</title><style>
:root{{color-scheme:light;--ink:#183047;--muted:#526373;--line:#d9e1e7}}*{{box-sizing:border-box}}body{{margin:0;background:#f4f6f8;color:var(--ink);font:16px/1.65 Georgia,serif}}main{{max-width:1150px;margin:auto;padding:36px 28px 80px}}header{{border-bottom:3px solid #b18b4f;padding-bottom:24px}}h1{{font-size:2.1rem;line-height:1.2}}h2{{font-size:1.6rem;margin-top:44px}}h3{{font-size:1.35rem}}nav,a,.eyebrow,.stats,.status,summary,th{{font-family:Arial,sans-serif}}a{{color:#185b83}}nav{{display:flex;gap:20px;flex-wrap:wrap;margin-top:20px}}.eyebrow{{font-size:.78rem;text-transform:uppercase;letter-spacing:.1em}}.muted,footer{{color:var(--muted);font-size:.9rem}}.badge{{background:#fff1cc;border:1px solid #d2aa53;padding:12px 18px}}.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:25px 0}}.stats div{{background:white;border:1px solid var(--line);padding:16px}}.stats strong{{display:block;font-size:1.7rem}}.stats span{{font-size:.82rem}}article{{background:#fff;padding:26px;margin:24px 0;border:1px solid var(--line);border-top:4px solid #36576f}}blockquote{{border-left:3px solid #b18b4f;margin:18px 0;padding:8px 18px;background:#faf9f5}}blockquote footer{{margin-top:8px}}table{{border-collapse:collapse;width:100%;background:white;font-size:.9rem}}th,td{{text-align:left;vertical-align:top;padding:12px;border:1px solid var(--line)}}th{{background:#e9eef2}}.table-wrap{{overflow-x:auto}}details{{padding:12px 0;border-top:1px solid var(--line)}}summary{{cursor:pointer}}.status{{background:#edf2f6;padding:12px}}@media print{{body{{background:white}}main{{padding:0}}article{{break-inside:avoid}}nav{{display:none}}details{{display:block}}}}
</style></head><body><main><header><div class="eyebrow">University research working report · evidence for human review</div><h1>{h(run["topic"])}</h1>
<p>Literature discovery date: {h(run.get("discovery_date"))} · Report/run timestamp: {h(run["created_at"])} · Run {h(run["run_id"])}</p>
<p class="badge">{h("SYNTHETIC DEMONSTRATION — invented fixture papers; not academic findings." if run["synthetic"] else "Researcher review required — bounded literature coverage; novelty is not established.")}</p>
<nav><a href="#summary">Summary</a><a href="#opportunities">Priority questions</a><a href="#findings">Cross-paper findings</a><a href="#literature">Literature</a><a href="#method">Methodology</a><a href="#limits">Limitations</a></nav></header>
<section id="summary"><h2>Executive summary</h2><div class="stats">{stats}</div><p>{h(run.get("evaluation_scope", ""))}</p><p>Only evidence-linked candidates are eligible for the priority list. All candidate questions and rejection history remain retained.</p></section>
<section id="opportunities"><h2>{len(priority)} priority research question{"s" if len(priority)!=1 else ""}</h2>{"".join(cards)}</section>
<section id="findings"><h2>Cross-paper findings</h2><div class="table-wrap"><table><tr><th>Candidate</th><th>Relationship</th><th>Source-based rationale</th><th>Papers</th><th>Comparability / uncertainty</th></tr>{findings}</table></div><details><summary>All classifications and decisions</summary><ul>{classification}</ul></details></section>
<section id="literature"><h2>Literature coverage</h2><div class="table-wrap"><table><tr><th>Paper</th><th>Authors</th><th>Year</th><th>Links</th><th>Publication status</th><th>Analysis coverage</th></tr>{literature}</table></div><h3>Verification search audit</h3>{"".join(coverage)}</section>
<section id="method"><h2>Methodology</h2><p>Topic-driven queries search OpenAlex and Semantic Scholar, including SSRN-indexed copies, from 2020 onward. Discovery is deduplicated and relevance classified; citation expansion is bounded to one round. Authorized PDFs or manual imports are content-hashed and extracted by physical page. Structured individual analyses retain explicit/inferred gap distinctions and located quotations. Cross-paper synthesis references existing claim/evidence IDs rather than resending entire PDFs. Counterevidence queries seek answering or conflicting studies. Abstract-only assessments remain provisional; failed searches cannot establish absence. Separate 1–5 judgments describe importance, evidence, apparent novelty and feasibility; no weighted probability or automatic human approval is used.</p><p>Method versions: {h(run["method_versions"])}</p><details><summary>Model and execution audit</summary><p>Synthesis model: {h(run["synthesis"].get("model"))}. Individual model/prompt versions: {h([(a.get("model"), a.get("prompt_version")) for a in run["analyses"]])}</p><p>Recorded API usage: {h(run.get("api_usage", "Not recorded"))}</p><p>{h(run.get("discovery", {}).get("coverage_note", "See original discovery and verification logs for exact coverage."))}</p></details></section>
<section id="limits"><h2>Limitations</h2><ul>{warning_list}</ul><p>This report is not an exhaustive review of the academic literature. Located quotations do not validate semantic interpretation, causal claims, author attribution or global novelty. Publication status is provider-reported and does not imply peer review.</p></section></main></body></html>'''
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".html.tmp")
    temporary.write_text(body, encoding="utf-8")
    temporary.replace(path)
    return path
