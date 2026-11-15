"""Content-free JSON and original-source citation diagnostics for paper analysis."""
import hashlib
import json
from .evidence import compact
from .source_eligibility import quote_allowed
from .schema import LEGACY_CONTRACT,QUOTATION_CONTRACT,LONG_QUOTE_CONTRACTS,ValidationFailure,issue,validate_response

KNOWN_FIELDS={"research_objective","main_findings","limitations","future_research","gaps",
    "text","evidence","evidence_span_ids","quote","page_number","question","kind","reason_unanswered"}


def parse_json(raw):
    """Detect duplicates with exact schema-owned paths, without echoing JSON text."""
    class Pairs(list):pass
    def restore(node,path,depth=0):
        if depth>64:raise ValidationFailure([issue(path,"nesting_limit",{"max_depth":64},node)])
        if isinstance(node,Pairs):
            result={}
            for key,value in node:
                at=path+"."+key if key in KNOWN_FIELDS else path+"[unexpected_field]"
                if key in result:raise ValidationFailure([issue(at,"duplicate_key",{"unique_object_keys":True},value)])
                result[key]=restore(value,at,depth+1)
            return result
        if isinstance(node,list):return [restore(v,f"{path}[{i}]",depth+1) for i,v in enumerate(node)]
        return node
    try:
        decoded=json.loads(raw,object_pairs_hook=Pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
        return restore(decoded,"$")
    except ValidationFailure:raise
    except (ValueError,TypeError,RecursionError):
        raise ValidationFailure([issue("$","invalid_json",{"format":"finite JSON with unique keys"},raw)]) from None


def validate_source_quotes(value,pages,*,contract_version=LEGACY_CONTRACT):
    """Empty support is explicit uncertainty. Supplied false citations are errors."""
    validate_response(value,contract_version=contract_version)
    source={}
    for page in pages:source[page["page_number"]]=source.get(page["page_number"],"")+page["text"]
    errors=[]
    for role in ("research_objective","main_findings","limitations","future_research","gaps"):
        claims=[value[role]] if role=="research_objective" else value[role]
        for n,claim in enumerate(claims):
            base="$.research_objective" if role=="research_objective" else f"$.{role}[{n}]"
            for i,e in enumerate(claim["evidence"]):
                at=f"{base}.evidence[{i}]"
                if e["page_number"] not in source:
                    errors.append(issue(at+".page_number","invalid_page",{"physical_pages":sorted(source)},e["page_number"]))
                elif compact(e["quote"]) not in compact(source[e["page_number"]]):
                    metadata={}
                    if contract_version in LONG_QUOTE_CONTRACTS:
                        # Future metadata only: do not retain rejected quotations,
                        # infer a replacement page, or change citation acceptance.
                        def sha(text):return hashlib.sha256(text.encode('utf-8',errors='surrogatepass')).hexdigest()
                        metadata={"cited_page_number":e["page_number"],
                            "quote_sha256":sha(e["quote"]),
                            "normalized_quote_sha256":sha(compact(e["quote"])),
                            "supplied_page_text_sha256":sha(source[e["page_number"]]),
                            "supplied_page_characters":len(source[e["page_number"]]),
                            "matching_policy":"unicode-whitespace-collapse-v1"}
                    errors.append(issue(at+".quote","quote_not_found",{"source":"exact passage on stated physical PDF page"},e["quote"],**metadata))
                elif not quote_allowed(pages,e['page_number'],e['quote']):
                    errors.append(issue(at+'.quote','source_region_ineligible',{'source':'reviewed prose/table'},e['quote']))
    if errors:
        failure=ValidationFailure(errors);failure.code="invalid_citations";raise failure
    return value
