"""Record observed provider identifiers separately from requested model aliases."""

import re


def response_model(response):
    value = response.get("modelVersion") if isinstance(response, dict) else None
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}", value) else None


def model_provenance(requested, response=None):
    return {"requested_model": requested, "provider_reported_model": response_model(response),
            "reported_model_source": "provider response modelVersion" if response_model(response) else "not recorded"}
