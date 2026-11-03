"""Explainable lexical relevance; SSRN is a preference after topical relevance."""

import re


STOP = set("a an the in of on for and or to with from by using study research artificial intelligence venture capital".split())
# The two initial-topic concepts must both be present, including common synonyms.
AI = ("artificial intelligence", "machine learning", "deep learning", "large language model", "generative ai", "ai", "algorithm", "algorithms", "predictive model")
VC = ("venture capital", "venture capitalist", "venture capitalists", "startup", "startups", "start up", "start ups", "entrepreneurial finance", "venture financing", "vc")


def contains(text, phrase):
    return bool(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text))


def rank(papers, topic, keywords=()):
    topic_lower = topic.casefold()
    require_ai = contains(topic_lower, "artificial intelligence") or contains(topic_lower, "ai")
    require_vc = contains(topic_lower, "venture capital") or contains(topic_lower, "vc")
    terms = sorted(set(re.findall(r"\w+", " ".join([topic, *keywords]).casefold())) - STOP)
    for paper in papers:
        title = " ".join(re.findall(r"\w+", paper.title.casefold()))
        text = title + " " + " ".join(re.findall(r"\w+", (paper.abstract or "").casefold()))
        groups = [g for required, g in ((require_ai, AI), (require_vc, VC)) if required]
        matched_groups = [next((p for p in group if contains(text, p)), None) for group in groups]
        paper.matched_terms = [p for p in matched_groups if p] + [t for t in terms if contains(text, t)]
        coverage = sum(1 for t in terms if contains(text, t)) / max(1, len(terms))
        title_coverage = sum(1 for t in terms if contains(title, t)) / max(1, len(terms))
        if groups:
            # Full-topic coverage dominates any keyword or SSRN preference.
            base = 0.8 * sum(bool(m) for m in matched_groups) / len(groups)
            paper.relevance_score = round(base + 0.15 * coverage + 0.05 * title_coverage, 4)
        else:
            paper.relevance_score = round(0.75 * coverage + 0.25 * title_coverage, 4)
    return sorted(papers, key=lambda p: (-p.relevance_score, -int(p.is_ssrn), -(p.year or 0), p.title.casefold()))
