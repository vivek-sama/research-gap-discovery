"""Small strict schema used for both Gemini structured output and local validation."""

from processing.records import ProcessingError


EVIDENCE = {"type": "OBJECT", "properties": {"quote": {"type": "STRING"}, "page_number": {"type": "INTEGER"}},
            "required": ["quote", "page_number"]}
CLAIM = {"type": "OBJECT", "properties": {"text": {"type": "STRING"}, "evidence": {"type": "ARRAY", "items": EVIDENCE}},
         "required": ["text", "evidence"]}
GAP = {"type": "OBJECT", "properties": {
    "question": {"type": "STRING"}, "kind": {"type": "STRING", "enum": ["explicit", "inferred"]},
    "reason_unanswered": {"type": "STRING"}, "evidence": {"type": "ARRAY", "items": EVIDENCE}},
    "required": ["question", "kind", "reason_unanswered", "evidence"]}
ANALYSIS_SCHEMA = {"type": "OBJECT", "properties": {
    "research_objective": CLAIM, "main_findings": {"type": "ARRAY", "items": CLAIM},
    "limitations": {"type": "ARRAY", "items": CLAIM}, "future_research": {"type": "ARRAY", "items": CLAIM},
    "gaps": {"type": "ARRAY", "items": GAP}},
    "required": ["research_objective", "main_findings", "limitations", "future_research", "gaps"]}


def validate_response(value):
    def keys(obj, expected):
        if not isinstance(obj, dict) or set(obj) != set(expected):
            raise ProcessingError("Analysis JSON has missing or unexpected fields.")

    def text(value, limit):
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ProcessingError("Analysis contains empty, non-text or excessive fields.")

    def evidence(items):
        if not isinstance(items, list) or len(items) > 3:
            raise ProcessingError("Each claim may have at most three short evidence passages.")
        for item in items:
            keys(item, ("quote", "page_number"))
            text(item["quote"], 300)
            if len(item["quote"].split()) > 50 or type(item["page_number"]) is not int or item["page_number"] < 1:
                raise ProcessingError("Evidence must be brief and use a positive physical page number.")

    def claim(item):
        keys(item, ("text", "evidence"))
        text(item["text"], 2000)
        evidence(item["evidence"])

    keys(value, ANALYSIS_SCHEMA["required"])
    claim(value["research_objective"])
    for key in ("main_findings", "limitations", "future_research"):
        if not isinstance(value[key], list) or len(value[key]) > 8:
            raise ProcessingError("Analysis claim list exceeds its bounds.")
        for item in value[key]:
            claim(item)
    if not isinstance(value["gaps"], list) or len(value["gaps"]) > 3:
        raise ProcessingError("At most three significant candidate gaps per paper are permitted.")
    for item in value["gaps"]:
        keys(item, ("question", "kind", "reason_unanswered", "evidence"))
        text(item["question"], 1500)
        text(item["reason_unanswered"], 2000)
        if item["kind"] not in {"explicit", "inferred"}:
            raise ProcessingError("Gap kind must be explicit or inferred.")
        evidence(item["evidence"])
    return value
