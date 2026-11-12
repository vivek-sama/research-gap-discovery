"""Fail-closed recovery of redundant quotations, never semantic rewriting.

Python cannot generally establish whether a shorter sentence still supports an
AI interpretation. Automatic shortening removes boundary whitespace or exact
repetition of ONE complete sentence, with no distinct words/qualifiers discarded.
All other overlong quotations still require human review or a new authorization.
"""
from copy import deepcopy
import hashlib
import re

from .schema import ValidationFailure, validate_response
from .response_validation import validate_source_quotes

MAX_ORIGINAL_CHARACTERS = 1200
MAX_RECOVERIES = 64
METHOD = "identical-complete-sentence-repetition-v1"
WHITESPACE_METHOD = "boundary-whitespace-only-v1"
_REPEATED = re.compile(r"(?P<sentence>[^.!?\u2026\r\n]+[.!?])(?:[ \t\r\n]+(?P=sentence)){1,3}")


def _sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def recover_quotes(value, pages):
    """Return a separate validated value and bounded content-free correction audit.

    The original response is never mutated. Correction is considered only when
    EVERY structural problem is a quotation's 300-character limit. Both original
    and retained quotations must be literal substrings of the SAME supplied page
    fragment (no whitespace repair, page substitution or joining fragments).
    Audit offsets/hashes refer back to immutable extraction text, preserving the
    exact original wording without logging quotes or rejected provider bodies.
    """
    try:
        validate_response(value)
    except ValidationFailure as failure:
        errors = failure.diagnostics
        if any(e['category'] != 'max_length' or not e['path'].endswith('.quote')
               or e['expected'].get('max_characters') != 300 for e in errors):
            raise
    else:
        return validate_source_quotes(value, pages), []

    corrected = deepcopy(value)
    audit = []
    for role in ('research_objective', 'main_findings', 'limitations', 'future_research', 'gaps'):
        claims = [corrected[role]] if role == 'research_objective' else corrected[role]
        for n, claim in enumerate(claims):
            base = '$.research_objective' if role == 'research_objective' else f'$.{role}[{n}]'
            for i, evidence in enumerate(claim['evidence']):
                original = evidence['quote']
                if len(original) <= 300:
                    continue
                # No arbitrary prefix/word truncation and no semantic heuristics.
                match = _REPEATED.fullmatch(original) if len(original) <= MAX_ORIGINAL_CHARACTERS else None
                stripped = original.strip() if len(original) <= MAX_ORIGINAL_CHARACTERS else ''
                whitespace_only = bool(stripped and len(stripped) <= 300 and stripped != original)
                retained = stripped if whitespace_only else match['sentence'] if match else None
                fragment = next((p for p in pages if p['page_number'] == evidence['page_number']
                                 and original in p['text']), None)
                if (not retained or not retained.strip() or len(retained) > 300
                        or len(retained.split()) > 50 or fragment is None
                        or retained not in fragment['text'] or len(audit) >= MAX_RECOVERIES):
                    continue  # Keep the original invalid quote; final checks reject it.
                start = fragment['text'].index(original)
                offset = fragment.get('start', 0) + start
                retained_offset = offset + original.index(retained)
                audit.append({'path': f'{base}.evidence[{i}].quote',
                    'method': WHITESPACE_METHOD if whitespace_only else METHOD,
                    'rationale': ('Only boundary whitespace removed; all wording retained.' if whitespace_only else
                                  'Only identical complete-sentence repetitions removed; all distinct wording retained.'),
                    'page_number': evidence['page_number'],
                    'original_characters': len(original), 'retained_characters': len(retained),
                    'original_quote_sha256': _sha(original), 'retained_quote_sha256': _sha(retained),
                    'original_source_start': offset, 'original_source_end': offset + len(original),
                    'retained_source_start': retained_offset, 'retained_source_end': retained_offset + len(retained),
                    'distinct_content_removed': False, 'human_review_required': True})
                evidence['quote'] = retained
    # Any unrecoverable field/citation discards ALL proposed changes and audits.
    validate_source_quotes(corrected, pages)
    return corrected, audit
