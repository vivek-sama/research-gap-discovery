# Project requirements (v1.0)

**Research sponsor/context:** Professor Batebi's research collaboration. **Initial target:** November 16, 2026.

## Purpose

Support an ongoing academic research paper, not a general-purpose commercial platform. Begin with a moderately broad literature exploration of **AI-assisted venture capital investment decisions**, including startup screening/prediction, investor behavior, information asymmetry, and financial decision-making. Research question and eventual empirical methodology are **not fixed**: this pipeline should help identify them.

## Scope and agreed decisions

- Analyze research published **2020–2026**, initially. Future research may change the year range.
- Peer review **not required**; working papers, SSRN preprints, conference papers, and peer-reviewed articles are eligible. Record publication status; do not equate SSRN availability with peer review.
- Prefer SSRN-relevant work, but use authorized and documented discovery sources (e.g., OpenAlex and Semantic Scholar); never depend on bypassing account restrictions or CAPTCHAs.
- Main input: general topic. AI generates multiple search queries; user can supply extra keywords.
- Citation/reference expansion: bounded to **one additional round** for the first version.
- Pilot: **4–5** papers; eventual practical target: **20–50**, not 100+.
- **Two independent tests:** (1) analyze the four previously selected papers against human annotations; (2) discover papers from topic-only inputs without seeding their titles.
- Download accessible full-text papers when permitted; provide **manual upload fallback**; label abstract-only or inaccessible papers and exclude them from full-text evidence claims.
- Extract at most **three major gaps per paper** with an original supporting passage, page/section when available, and a clear explicit-versus-inferred distinction.
- Identify cross-paper gaps, contradictions, and connections; conduct additional searches that seek prior answers, not just confirming citations.
- Classify gap verification as **supported within searched literature**, **partially addressed**, **already addressed**, or **uncertain**. An absence of search results is not proof of novelty.
- Evaluate **academic importance, evidence strength, apparent novelty, and research feasibility** on separate 1–5 scales; keep uncertainty visible.
- User approves or rejects final opportunities. Preserve rejected or superseded candidates and reasons in local structured storage.
- Primary deliverable: **one consolidated HTML report** highlighting the top ~5 opportunities, with source links, evidence, contrary/answering studies, and caveats. Optional **one Excel workbook** export, never one workbook per paper.
- Mostly automated with limited human decisions at validation and final review.
- Local **Windows + VS Code + Python**. Build in small, testable phases.
- Prefer free academic and Google/Gemini APIs. Paid calls **disabled by default**; total user budget $10 maximum. Review provider quotas, data-use terms, and spending controls before enabling any billing.

## Non-goals for v1

No public hosted service, sign-in, multi-user UI, elaborate dashboard, 100-paper crawl, automatic paper writing, or claim to establish definitively that no other research exists. Generalization to other fields happens **after** this paper.

## Definition of done (initial demonstration)

1. Given a topic, run a bounded academic discovery search and show deduplicated source records.
2. Analyze four known full-text papers with auditable source evidence and useful research gaps.
3. Run an independent discovery test and document relevance results.
4. Verify top gaps via targeted follow-up searches; report uncertain or already-addressed results appropriately.
5. Produce a single readable HTML report plus underlying local structured records.
6. Demonstrate no secrets or protected PDFs committed to Git and no unapproved paid API charges.
