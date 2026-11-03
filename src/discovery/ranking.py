"""Explainable lexical relevance; SSRN is a preference after topical relevance."""

import re


STOP = set(
    (
        "a about above after again against all also am an and any are as at "
        "be because been before being below between both but by "
        "can could did do does doing down during "
        "each few for from further had has have having he her here hers herself him himself his how "
        "i if in into is it its itself "
        "me more most my myself no nor not "
        "of off on once only or other ought our ours ourselves out over own "
        "same she should so some such "
        "than that the their theirs them themselves then there these they this those through to too "
        "under until up very "
        "was we were what when where which while who whom why will with would you your yours yourself yourselves "
        "using study research paper papers based approach"
    ).split()
)

# Core domain concept lists (normalized with spaces for matching against stripped text).
# AI concepts including ML, deep learning, NLP, LLMs, and predictive/algorithmic methods.
AI = (
    "artificial intelligence",
    "machine learning",
    "deep learning",
    "large language model",
    "large language models",
    "generative ai",
    "genai",
    "foundation model",
    "foundation models",
    "neural network",
    "neural networks",
    "natural language processing",
    "nlp",
    "data science",
    "predictive model",
    "predictive models",
    "predictive modeling",
    "predictive analytics",
    "predictive algorithm",
    "predictive algorithms",
    "algorithmic decision making",
    "algorithmic investment",
    "algorithmic screening",
    "algorithmic",
    "algorithm",
    "algorithms",
    "reinforcement learning",
    "supervised learning",
    "unsupervised learning",
    "random forest",
    "decision tree",
    "decision trees",
    "gradient boosting",
    "xgboost",
    "machine intelligence",
    "automated decision making",
    "automated screening",
    "automated evaluation",
    "data driven",
    "ai",
    "llm",
    "llms",
)

# Venture capital, startup evaluation, and investment decision-making concepts.
VC = (
    # Venture capital & early stage investing
    "corporate venture capital",
    "venture capital",
    "venture capitalists",
    "venture capitalist",
    "venture financing",
    "venture funding",
    "venture investment",
    "venture investments",
    "venture backed",
    "entrepreneurial finance",
    "entrepreneurial venture",
    "entrepreneurial ventures",
    "angel investment",
    "angel investments",
    "angel investor",
    "angel investors",
    "business angel",
    "business angels",
    "seed investment",
    "seed investments",
    "seed funding",
    "seed financing",
    "seed stage",
    "early stage",
    "series a",
    "vc",
    "vcs",
    "cvc",
    # Startups & new ventures
    "startup evaluation",
    "evaluating startups",
    "startup prediction",
    "predicting startup",
    "predicting startups",
    "startup screening",
    "startup success",
    "startup failure",
    "startup survival",
    "startup performance",
    "startup valuation",
    "startup",
    "startups",
    "start up",
    "start ups",
    "new venture",
    "new ventures",
    "unicorn",
    "unicorns",
    # Investment decision-making & screening
    "investment decision making",
    "investment decisions",
    "investment decision",
    "investment screening",
    "investment selection",
    "investor decision making",
    "investor decisions",
    "investor decision",
    "financial decision making",
    "financial decisions",
    "financial decision",
    "deal screening",
    "deal sourcing",
    "deal selection",
    "deal origination",
    "due diligence",
    "pitch deck",
    "pitch decks",
    "portfolio company",
    "portfolio companies",
    "syndication",
    "syndicate",
    "syndicates",
    # Investor behavior & information asymmetry
    "investor behavior",
    "investor behaviour",
    "investor sentiment",
    "investor bias",
    "investor biases",
    "investor attention",
    "investor preference",
    "investor preferences",
    "information asymmetry",
    "asymmetric information",
)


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

        # Domain concept matching
        matched_ai = [p for p in AI if contains(text, p)]
        matched_vc = [p for p in VC if contains(text, p)]
        has_ai = bool(matched_ai)
        has_vc = bool(matched_vc)

        # Record matched terms for explainability
        matched_domain = []
        for p in (*AI, *VC):
            if contains(text, p) and p not in matched_domain:
                matched_domain.append(p)
        matched_terms = [t for t in terms if contains(text, t)]
        paper.matched_terms = list(dict.fromkeys([*matched_domain, *matched_terms]))

        coverage = sum(1 for t in terms if contains(text, t)) / max(1, len(terms))
        title_coverage = sum(1 for t in terms if contains(title, t)) / max(1, len(terms))

        if len(groups) == 2:
            # Both AI and VC concepts required for the primary research topic
            if has_ai and has_vc:
                # Fully relevant candidate addressing both core domains
                base = 0.70
                title_ai = any(contains(title, p) for p in AI)
                title_vc = any(contains(title, p) for p in VC)
                title_bonus = (0.05 if title_ai else 0.0) + (0.05 if title_vc else 0.0)
                depth_bonus = 0.05 if (len(matched_ai) >= 2 or len(matched_vc) >= 2) else 0.0
                term_bonus = 0.10 * coverage + 0.05 * title_coverage
                paper.relevance_score = round(min(1.0, base + title_bonus + depth_bonus + term_bonus), 4)
            elif has_ai or has_vc:
                # Matches only one domain (e.g. AI in healthcare, or traditional VC governance)
                # Capped strictly below 0.60 to eliminate false positives
                base = 0.35
                title_match = any(contains(title, p) for p in (AI if has_ai else VC))
                title_bonus = 0.05 if title_match else 0.0
                term_bonus = 0.08 * coverage + 0.02 * title_coverage
                paper.relevance_score = round(base + title_bonus + term_bonus, 4)
            else:
                # Matches neither domain
                paper.relevance_score = round(0.15 * coverage + 0.05 * title_coverage, 4)
        elif len(groups) == 1:
            group = groups[0]
            matched = any(contains(text, p) for p in group)
            if matched:
                title_match = any(contains(title, p) for p in group)
                paper.relevance_score = round(min(1.0, 0.70 + (0.10 if title_match else 0.0) + 0.15 * coverage + 0.05 * title_coverage), 4)
            else:
                paper.relevance_score = round(0.35 * coverage + 0.15 * title_coverage, 4)
        else:
            paper.relevance_score = round(0.75 * coverage + 0.25 * title_coverage, 4)

    return sorted(papers, key=lambda p: (-p.relevance_score, -int(p.is_ssrn), -(p.year or 0), p.title.casefold()))

