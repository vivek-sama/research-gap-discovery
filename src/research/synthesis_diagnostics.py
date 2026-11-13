"""Allowlisted response diagnostics: no prompts, quotations, raw output or error text."""

import re

from analysis.exploratory import ValidationIssue

FINISH_REASONS = {"STOP", "MAX_TOKENS", "SAFETY", "RECITATION", "OTHER", "BLOCKLIST",
    "PROHIBITED_CONTENT", "SPII", "MALFORMED_FUNCTION_CALL", "LANGUAGE", "IMAGE_SAFETY",
    "UNEXPECTED_TOOL_CALL", "NO_IMAGE", "FINISH_REASON_UNSPECIFIED"}
TOKEN_FIELDS = ("promptTokenCount", "candidatesTokenCount", "totalTokenCount",
                "cachedContentTokenCount", "thoughtsTokenCount", "toolUsePromptTokenCount")


def empty_diagnostics():
    # None means not reached/unavailable, never a failed validation represented as success.
    return {"provider_reported_model": None, "candidate_finish_reason": None,
        "max_tokens_truncation": None, "output_text_length": None,
        "json_parsing_succeeded": None, "structural_schema_validation_succeeded": None,
        "academic_evidence_validation_succeeded": None, "validation_error_category": None,
        "validation_field_path": None, "token_usage": {}}


def metadata(response, diagnostics, api_key=""):
    """Extract only bounded provider identifiers, enum values and numeric token counts."""
    model = response.get("modelVersion")
    if (isinstance(model, str) and re.fullmatch(r"gemini-[a-zA-Z0-9.\-]{1,100}", model)
            and (not api_key or api_key not in model)):
        diagnostics["provider_reported_model"] = model
    usage = response.get("usageMetadata", {})
    if isinstance(usage, dict):
        diagnostics["token_usage"] = {k: usage[k] for k in TOKEN_FIELDS
            if type(usage.get(k)) is int and 0 <= usage[k] <= 1_000_000_000}
    candidates = response.get("candidates")
    if isinstance(candidates, list) and len(candidates) == 1 and isinstance(candidates[0], dict):
        candidate = candidates[0]
        finish = candidate.get("finishReason")
        if isinstance(finish, str):
            diagnostics["candidate_finish_reason"] = finish if finish in FINISH_REASONS else "UNKNOWN"
            diagnostics["max_tokens_truncation"] = finish == "MAX_TOKENS"
        content = candidate.get("content")
        if isinstance(content, dict) and isinstance(content.get("parts"), list):
            parts = content["parts"]
            if all(isinstance(p, dict) and ("text" not in p or isinstance(p["text"], str)) for p in parts):
                diagnostics["output_text_length"] = sum(len(p["text"]) for p in parts if "text" in p and not p.get("thought"))


def failed(diagnostics, category, path):
    diagnostics.update(validation_error_category=category, validation_field_path=path)
    return ValidationIssue(category, path, "Synthesis response validation failed; inspect sanitized diagnostics.")
