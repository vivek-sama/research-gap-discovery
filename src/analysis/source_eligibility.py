"""Conservative, hash-bound prose/table ranges for opt-in corrected sources.

Location matching is not academic support. Unclassified text stays in the
extraction and registry, but cannot be selected as supporting evidence.
Historical extractions without this metadata retain their original semantics.
"""
import hashlib
import re

from processing.records import ProcessingError


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def required(extraction):
    return any(extraction.get(k) for k in (
        'evidence_eligibility_required', 'accepted_standard_provenance',
        'page_review_provenance', 'experimental_provenance'))


def validate_pages(pages, *, required=False):
    """Return whether the range policy is active; reject incomplete declarations.

    Offsets are Unicode character offsets in the exact stored physical page.
    Empty allowed lists explicitly mean no eligible evidence on that page.
    An exclusion can document known defects; all unclassified text also fails.
    """
    active = required or any('evidence_eligibility' in p for p in pages)
    if not active:
        return False
    if not pages or len({p['page_number'] for p in pages}) != len(pages):
        raise ProcessingError('Evidence eligibility requires unique physical pages.')
    for page in pages:
        policy = page.get('evidence_eligibility')
        text = page['text']
        if (not isinstance(policy, dict) or policy.get('text_sha256') != text_hash(text)
                or not isinstance(policy.get('reviewer'), str) or not policy['reviewer'].strip()
                or not isinstance(policy.get('allowed'), list)
                or not isinstance(policy.get('excluded', []), list)):
            raise ProcessingError('Every corrected page needs intact, hash-bound evidence eligibility ranges.')
        ranges = []
        for name in ('allowed', 'excluded'):
            for row in policy.get(name, []):
                if not isinstance(row, dict):
                    raise ProcessingError('Evidence eligibility has an invalid region.')
                a, b = row.get('start'), row.get('end')
                if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text)
                        or row.get('text_sha256') != text_hash(text[a:b])
                        or (name == 'allowed' and row.get('kind') not in ('prose', 'results_table'))
                        or (name == 'excluded' and not row.get('reason'))):
                    raise ProcessingError('Evidence eligibility has stale, unclassified or invalid bounds.')
                ranges.append((a, b))
        ordered = sorted(ranges)
        if any(a < previous[1] for previous, (a, b) in zip(ordered, ordered[1:])):
            raise ProcessingError('Evidence eligibility regions overlap; resolve ambiguity before use.')
        omitted=policy.get('omitted_visual_regions',[])
        if (not isinstance(omitted,list) or any(not isinstance(r,dict)
                or type(r.get('offset')) is not int or not 0<=r['offset']<=len(text)
                or r.get('category') not in ('figure','algorithm') for r in omitted)):
            raise ProcessingError('Visual omissions need a physical-page offset and a figure/algorithm classification.')
    return True


def range_allowed(page, start, end):
    return any(row['start'] <= start < end <= row['end']
               for row in page['evidence_eligibility']['allowed'])


def span_allowed(page,start,end):
    passage=page['text'][start:end]
    normalized=' '.join(passage.split())
    source=' '.join(page['text'].split())
    at=source.find(normalized)
    return (range_allowed(page,start,end) and len(''.join(passage.split()))>=20
            and at>=0 and source.find(normalized,at+1)<0
            and '[excluded:' not in passage)


def quote_allowed(pages, number, quote):
    """Fail closed on bad policy or ambiguous locations; legacy matching is external.

    A single located substring must fit in one reviewed prose/table region.
    No inference about formula fidelity, entailment or researcher approval follows.
    """
    try:
        if not validate_pages(pages):
            return True
        page = next(p for p in pages if p['page_number'] == number)
        normalized = ' '.join(quote.split())
        if not normalized or '[excluded:' in normalized:
            return False
        # Keep raw offsets while reproducing the existing whitespace-only match.
        chars, offsets = [], []
        for match in re.finditer(r'\S+|\s+', page['text']):
            token = match.group()
            if token.isspace():
                if chars:
                    chars.append(' '); offsets.append((match.start(), match.end()))
            else:
                chars.extend(token)
                offsets.extend((i, i + 1) for i in range(match.start(), match.end()))
        source = ''.join(chars).rstrip()
        start = source.find(normalized)
        if start<0 or source.find(normalized,start+1)>=0:return False
        a,b=offsets[start][0],offsets[start+len(normalized)-1][1]
        if not range_allowed(page,a,b):return False
        from .source_spans import eligible_pieces
        covered=set()
        for left,right,_ in eligible_pieces(page):
            if left<b and a<right and span_allowed(page,left,right):
                covered.update(range(max(a,left),min(b,right)))
        return all(i in covered for i in range(a,b) if not page['text'][i].isspace())
    except (ProcessingError, KeyError, TypeError, AttributeError, StopIteration):
        return False
