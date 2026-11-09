"""Retrieval ordering, plus the original pilot's lexical rules for its exact topic only."""

import re

from .relevance import not_assessed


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


CLASSIFICATION_VERSION = "vc-relevance-v1"
VENTURE = ("venture capital", "vc", "vcs", "angel investor", "angel investors", "startup", "startups", "start up", "start ups", "pitch deck", "entrepreneurial finance", "early stage", "seed funding")
DECISION = ("screening", "evaluation", "evaluations", "evaluating", "due diligence", "deal sourcing", "deal selection", "investment decisions", "investment decision", "venture capital decisions", "venture capital decision", "investment analysis", "risk assessment", "investment accuracy", "decision accuracy", "investor reliance", "investor confidence", "investor trust", "trust in ai", "investor behavior", "investor behaviour", "information asymmetry", "investment recommendations", "decision making")
AI_BUSINESS = (
    r"(?:investments?|investing|financing|funding) (?:in|of|into) (?:artificial intelligence|ai)(?: businesses| companies| startups| ventures)?",
    r"(?:artificial intelligence|ai) (?:companies|startups|businesses|ventures|innovation)",
    r"startup ai innovation",
)


def classify(title, abstract):
    """Metadata signals describe research direction, never the paper's findings."""
    text = " ".join(re.findall(r"\w+", (title + " " + abstract).casefold()))
    ai = any(contains(text, p) for p in AI)
    venture = any(contains(text, p) for p in VENTURE)
    direction_in = any(re.search(p, title) for p in AI_BUSINESS)
    # A local sentence must connect AI and an analytical task; domain co-occurrence
    # alone cannot establish that investors are using AI.
    sentences = [title, *[" ".join(re.findall(r"\w+", s.casefold())) for s in re.split(r"[.!?;\n]", abstract)]]
    analytical = any(any(contains(s, p) for p in AI) and any(contains(s, p) for p in DECISION) for s in sentences)
    if ai and venture and analytical and not direction_in:
        return "core", ["AI method and investor/startup analytical task occur together", "Venture/startup context present"]
    # Explicit use in the abstract can override an investment-in-AI title, while
    # a mere incidental mention of investor behavior cannot.
    explicit_use = any(re.search(r"(?:using|use of|apply|applying|assisted by|powered by) (?:artificial intelligence|ai|machine learning|generative ai)", s)
                       and any(contains(s, p) for p in DECISION) for s in sentences[1:])
    if ai and venture and analytical and explicit_use:
        return "core", ["Abstract explicitly describes AI use for an analytical task", "Investment-in-AI title also present; review scope manually"]
    if venture or (ai and any(contains(text, p) for p in VC)):
        return "related", ["Financing/innovation of AI businesses" if direction_in else "Broader venture/financial context; AI-assisted investor use not established"]
    return "unrelated", ["No meaningful venture or financial-decision context found in metadata"]


LEGACY_FROZEN_PILOT = "frozen-five-paper-pilot-lexical-v1"


def rank(papers, topic, keywords=(), *, legacy_policy=None):
    """Order retrieval results.

    Every run receives retrieval ordering with an explicit "not assessed" status:
    word overlap cannot tell a trading-card paper from a trading-strategy paper, so
    it may not stand in for relevance. RelevanceAssessor supplies that judgment.

    The historical lexical rules run only when a caller passes LEGACY_FROZEN_PILOT.
    The pilot grants that for one named frozen run. A topic string never selects it.
    """
    if legacy_policy not in {None, LEGACY_FROZEN_PILOT}:
        raise ValueError("Unknown relevance policy.")
    topic_lower = topic.casefold()
    require_ai = contains(topic_lower, "artificial intelligence") or contains(topic_lower, "ai")
    require_vc = contains(topic_lower, "venture capital") or contains(topic_lower, "vc")
    terms = sorted(set(re.findall(r"\w+", " ".join([topic, *keywords]).casefold())) - STOP)
    legacy_rules = legacy_policy == LEGACY_FROZEN_PILOT and require_ai and require_vc

    for paper in papers:
        title = " ".join(re.findall(r"\w+", paper.title.casefold()))
        text = title + " " + " ".join(re.findall(r"\w+", (paper.abstract or "").casefold()))
        abstract = (paper.abstract or "").casefold()
        if not legacy_rules:
            coverage = sum(1 for t in terms if contains(text, t)) / max(1, len(terms))
            title_coverage = sum(1 for t in terms if contains(title, t)) / max(1, len(terms))
            paper.matched_terms = [t for t in terms if contains(text, t)]
            paper.relevance_category = "unclassified"
            paper.relevance_reasons = ["Keyword overlap only orders retrieval results; relevance has not been assessed"]
            paper.relevance_assessment = not_assessed(paper, topic, keywords, prior=0.75 * coverage + 0.25 * title_coverage)
            paper.relevance_score = paper.relevance_assessment["relevance_score"]
            continue
        paper.relevance_category, paper.relevance_reasons = classify(title, abstract)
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

    priorities = {"core": 0, "related": 1, "unclassified": 1, "unrelated": 2}
    return sorted(papers, key=lambda p: (priorities[p.relevance_category], -p.relevance_score, -int(p.is_ssrn), -(p.year or 0), p.title.casefold()))

