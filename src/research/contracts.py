"""Small shared JSON schema builders and strict bounded local validation."""

from processing.records import ProcessingError


STRING = {"type": "STRING"}
STRINGS = {"type": "ARRAY", "items": STRING}


def obj(properties):
    return {"type": "OBJECT", "properties": properties, "required": list(properties)}


def array(item):
    return {"type": "ARRAY", "items": item}


def keys(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ProcessingError("Structured response has missing or unexpected fields.")


def text(value, limit=3000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ProcessingError("Structured response contains empty, non-text or excessive fields.")
    return value


def items(value, maximum):
    if not isinstance(value, list) or len(value) > maximum:
        raise ProcessingError("Structured response exceeds its list bound.")
    return value


def refs(value, registry, maximum=20):
    for ident in items(value, maximum):
        if not isinstance(ident, str) or ident not in registry:
            raise ProcessingError("Response references an unknown source identifier.")
    return list(dict.fromkeys(value))
