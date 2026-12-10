"""Explicit offline recovery policy; historical v6 materialization is unchanged.

This module cannot write research artifacts or call a provider. Its result is a
review preview, never an analyzed/approved record or a trusted checkpoint.
"""
from copy import deepcopy
import hashlib
import re

from processing.records import ProcessingError,paper_id,stable_id
from discovery.transport import request_cache_key
from . import source_spans as spans
from .evidence import validate_claim,validate_gap
from .paper import PaperAnalyzer,analysis_segments,analysis_payload,analysis_keys
from .response_validation import parse_json,validate_source_quotes
from .schema import SPAN_CONTRACT,ValidationFailure,issue

POLICY='source-span-literal-prefix-v1'
EXACT_MAPPING_POLICY='source-span-exact-mapping-v1'
POLICIES={POLICY,EXACT_MAPPING_POLICY}
STATUS='offline_span_replay_pending_review_and_promotion'
BARE=re.compile(r'[a-f0-9]{24}\Z')
CANONICAL=re.compile(r'sp-[a-f0-9]{24}\Z')

EXACT_MAPPINGS={
    ('failure-85b35f1a87994dbe94b187678b9a1490',
     'paper-5d80c954e51dff6ecd495e4cfa76d861',
     1,
     '$.gaps[0].evidence_span_ids[0]',
     'sp-b8ba05195ee1beed5706c425'): {
        'canonical_id': 'sp-b9ba05195ee1beed5706c425',
        'captured_response_sha256': 'fc1e4397ff0b713308d4bd6570b5510b017e0eaa2aef20583468a0ce9b86b1af',
        'rule': 'single_character_hex_substitution_unambiguous_registry_match'
    }
}


def fail(path,category,actual=None,policy=POLICY):
    exc=ValidationFailure([issue(path,category,{'policy':policy,'exact_source_identity_required':True},actual)])
    exc.code='identifier_resolution';raise exc


def _resolve(submitted,registry,path,*,policy=POLICY,capture_id=None,expected_paper_id=None,segment_number=None,response_sha256=None):
    if not isinstance(submitted,str):fail(path,'invalid_span_id',submitted,policy=policy)
    if policy==EXACT_MAPPING_POLICY:
        key=(capture_id,expected_paper_id,segment_number,path,submitted)
        if key in EXACT_MAPPINGS:
            mapping=EXACT_MAPPINGS[key]
            if response_sha256 is not None and response_sha256!=mapping['captured_response_sha256']:
                fail(path,'capture_response_mismatch',submitted,policy=policy)
            target=mapping['canonical_id']
            if target not in registry:
                fail(path,'unknown_span_id',submitted,policy=policy)
            return target,mapping['rule']
        if submitted in registry and CANONICAL.fullmatch(submitted):
            return submitted,None
        fail(path,'unknown_span_id',submitted,policy=policy)
    if CANONICAL.fullmatch(submitted):candidates=[submitted]
    elif BARE.fullmatch(submitted):candidates=[submitted,'sp-'+submitted]
    else:fail(path,'invalid_span_id',submitted,policy=policy)
    matches=[s for s in candidates if s in registry]
    if len(matches)>1:fail(path,'ambiguous_span_id',submitted,policy=policy)
    if len(matches)!=1 or not CANONICAL.fullmatch(matches[0]):fail(path,'unknown_span_id',submitted,policy=policy)
    return matches[0],'add_literal_sp_prefix_to_complete_hash'


def materialize(value,registry,extraction,allowed_ids,*,expected_paper_id,policy,capture_id=None,response_sha256=None,segment_number=None):
    """Resolve offline citations under either literal prefix or exact approved mapping policy."""
    if policy not in POLICIES:raise ProcessingError('Select the explicit supported offline resolution policy.')
    if not isinstance(registry,dict) or registry.get('paper_id')!=expected_paper_id:
        fail('$','wrong_paper',policy=policy)
    spans.verify_registry(registry,extraction)
    allowed=set(allowed_ids)
    if not allowed<=set(registry['spans']):fail('$','invalid_span_scope',policy=policy)
    resolved=deepcopy(value);changes=[]
    if not isinstance(resolved,dict) or set(resolved)!=set(spans.ROLES):fail('$','span_response_schema',policy=policy)
    for role in spans.ROLES:
        claims=[resolved[role]] if role=='research_objective' else resolved[role]
        if not isinstance(claims,list):fail('$.'+role,'wrong_type',claims,policy=policy)
        for i,claim in enumerate(claims):
            path='$.research_objective' if role=='research_objective' else f'$.{role}[{i}]'
            if not isinstance(claim,dict) or not isinstance(claim.get('evidence_span_ids'),list):
                fail(path,'span_response_schema',claim,policy=policy)
            for j,submitted in enumerate(claim['evidence_span_ids']):
                at=f'{path}.evidence_span_ids[{j}]'
                canonical,rule=_resolve(submitted,registry['spans'],at,policy=policy,
                    capture_id=capture_id,expected_paper_id=expected_paper_id,
                    segment_number=segment_number,response_sha256=response_sha256)
                if canonical not in allowed:fail(at,'out_of_segment_span_id',submitted,policy=policy)
                if canonical!=submitted:
                    row=registry['spans'][canonical]
                    changes.append({'path':at,'submitted_id':submitted,'canonical_id':canonical,
                        'rule':rule,'paper_id':expected_paper_id,
                        'physical_page':row['page_number'],'span_content_sha256':row['span_content_sha256']})
                claim['evidence_span_ids'][j]=canonical
    # Duplicate canonical references, extra fields, claim bounds, exact source
    # offsets, pages and quote budgets are checked by the unchanged v6 validator.
    canonical,audit=spans.materialize(resolved,registry,extraction,allowed)
    validate_source_quotes(canonical,extraction['pages'],contract_version=SPAN_CONTRACT)
    return canonical,{'policy':policy,'original_contract':SPAN_CONTRACT,
        'submitted_selection_sha256':spans.digest(value),'resolved_selection_sha256':spans.digest(resolved),
        'canonicalizations':changes,'registry_sha256':registry['registry_sha256'],
        'source_extraction_sha256':registry['source_extraction_sha256'],'v6_materialization':audit}


def replay(record,raw,paper,extraction,*,policy,segment_chars,request_profile,expected_execution_id):
    """Reconstruct one captured segment without altering its bytes or source data.

    The caller must load the manifest-checked capture and verify the local PDF and
    original execution receipt. Recomputed request identity also binds this replay
    to the source spans actually submitted, not all possible registry passages.
    """
    if policy not in POLICIES:raise ProcessingError('Select the explicit supported offline resolution policy.')
    ident=paper_id(paper);registry=spans.build_registry(ident,extraction)
    metadata=record.get('metadata',{})
    expected={'paper_id':ident,'evidence_contract':SPAN_CONTRACT,'execution_id':expected_execution_id,
        'source_pdf_sha256':extraction['content_hash'],'source_extraction_sha256':registry['source_extraction_sha256']}
    if (record.get('trusted') is not False or record.get('researcher_approved') is not False
            or not isinstance(raw,bytes) or hashlib.sha256(raw).hexdigest()!=record.get('response_sha256')
            or any(metadata.get(k)!=v for k,v in expected.items()) or extraction.get('status') not in {'extracted','partial'}):
        fail('$','capture_source_identity',policy=policy)
    model=metadata.get('requested_model')
    analyzer=PaperAnalyzer(None,None,'',model,segment_chars=segment_chars,request_profile=request_profile,contract_version=SPAN_CONTRACT)
    chunks=analysis_segments(paper,extraction,segment_chars,SPAN_CONTRACT);requests=[]
    for i,chunk in enumerate(chunks):
        body=analyzer.body(analysis_payload(paper,extraction,chunk,i,len(chunks),SPAN_CONTRACT))
        if spans.digest(body)==metadata.get('request_body_sha256'):requests.append((i,chunk,body))
    if len(requests)!=1:fail('$','capture_request_identity',policy=policy)
    index,chunk,body=requests[0]
    envelope=parse_json(raw.decode('utf-8'));wire=analyzer._parse_json(envelope)
    canonical,audit=materialize(wire,registry,extraction,[f['span_id'] for f in chunk if 'span_id' in f],
        expected_paper_id=ident,policy=policy,capture_id=record.get('artifact_id'),
        response_sha256=record['response_sha256'],segment_number=index+1)
    checked={'research_objective':validate_claim(canonical['research_objective'],extraction['pages'],ident,extraction['content_hash'],contract_version=SPAN_CONTRACT)}
    for role in ('main_findings','limitations','future_research'):
        checked[role]=[validate_claim(c,extraction['pages'],ident,extraction['content_hash'],contract_version=SPAN_CONTRACT) for c in canonical[role]]
    checked['gaps']=[validate_gap(c,extraction['pages'],ident,extraction['content_hash'],contract_version=SPAN_CONTRACT) for c in canonical['gaps']]
    version,analysis_version,key=analysis_keys(paper,extraction,chunks,segment_chars,model,request_profile,contract_version=SPAN_CONTRACT)
    url=f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
    request_wire={'url':url,'params':{},'body':body}
    return {'version':policy,'status':STATUS,'trusted':False,'researcher_approved':False,
        'human_review_status':'pending','literature_verification_status':'not_performed',
        'substantive_verification_status':'pending_researcher_review',
        'replay_id':'span-replay-'+stable_id(policy,record['response_sha256'],registry['registry_sha256'],
            expected_execution_id,metadata['request_body_sha256']),
        'paper_id':ident,'paper':paper.to_dict(),'source_contract':SPAN_CONTRACT,
        'capture_artifact_id':record.get('artifact_id'),'captured_response_sha256':record['response_sha256'],
        'original_execution_id':expected_execution_id,'request_body_sha256':metadata['request_body_sha256'],
        'original_request_wire_sha256':spans.digest(request_wire),
        'original_receipt_id':spans.digest([expected_execution_id,request_wire]),
        'original_wire_selection_sha256':spans.digest(wire),'resolution_audit':audit,
        'segment_number':index+1,'total_segments':len(chunks),'analysis':checked,
        'technical_validation':{'schema':True,'source_span_identity':True,'exact_source_quotes':True,
            'physical_pages':True,'quotation_budgets':True,'substantive_support_independently_verified':False},
        'persistence_preflight':{'original_v6_segment_version':version,'original_v6_analysis_version':analysis_version,
            'original_v6_input_key':key,'original_segment_key':stable_id(key,index,chunk),
            'raw_request_key':request_cache_key(url,body=body),'native_v6_storage_authorized':False,'new_audited_import_required':True},
        'warnings':['Offline recovery preview only; no trusted analysis/checkpoint/cache or approval was created.',
            'Source authenticity is verified; evidence relevance, author attribution and unanswered status require researcher review.',
            'The historical v6 response remains rejected under its unchanged contract.']}
