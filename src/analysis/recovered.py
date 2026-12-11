"""Append-only recovery imports in the existing analysis/review artifact tables."""
from contextlib import closing
from copy import deepcopy
import json
import sqlite3

from processing.records import ProcessingError,now,stable_id
from . import source_spans as spans
from .span_resolution import POLICY,materialize
from .schema import SPAN_CONTRACT

VERSION='audited-paper-recovery-v1'
ORIGIN='audited_gemini_recovery'
LABEL='Technically validated Gemini analysis recovered offline; academic approval pending'


def raw_analysis(analysis):
    result={}
    for role in spans.ROLES:
        values=[analysis[role]] if role=='research_objective' else analysis[role]
        fields=('question','kind','reason_unanswered') if role=='gaps' else ('text',)
        restored=[{**{k:c[k] for k in fields},'evidence':[{k:e[k] for k in ('quote','page_number')} for e in c['evidence']]} for c in values]
        result[role]=restored[0] if role=='research_objective' else restored
    return result


def validate_concerns(concerns,analysis):
    if not isinstance(concerns,list) or not 1<=len(concerns)<=32:raise ProcessingError('Provide bounded explicit researcher-review concerns.')
    for c in concerns:
        if (not isinstance(c,dict) or set(c)!={'role','index','message'}
                or not isinstance(c['message'],str) or not c['message'].strip() or len(c['message'])>2000):
            raise ProcessingError('Review concern structure is invalid.')
        if c['role']=='all':
            if c['index'] is not None:raise ProcessingError('Global concerns must not select a claim index.')
        elif c['role'] not in spans.ROLES or type(c['index']) is not int or not 0<=c['index']< (1 if c['role']=='research_objective' else len(analysis[c['role']])):
            raise ProcessingError('Review concern points outside the original analysis.')
    return deepcopy(concerns)


def messages(concerns,role,index):
    return ['Original interpretation review concern: '+c['message'] for c in concerns
        if c['role']=='all' or (c['role']==role and c['index']==index)]


def import_capture(store,capture_id,*,policy,concerns,authorized_by,diagnostics=None):
    """Explicitly authorized technical import; never academic approval or v6 cache."""
    from research.span_replay import load_preview
    from .rejected_capture import RejectedResponseStore
    from .response_validation import parse_json
    from .review import REVIEW_VERSION,duplicate_hints
    from .paper import PaperAnalyzer
    if not isinstance(authorized_by,str) or not authorized_by.strip() or len(authorized_by)>200:
        raise ProcessingError('Identify the explicit offline import authorization.')
    preview=load_preview(store,capture_id,policy=policy,diagnostics=diagnostics)
    if preview['total_segments']!=1 or preview['segment_number']!=1:
        raise ProcessingError('A single recovered segment cannot be imported as a multi-segment full-paper analysis.')
    concerns=validate_concerns(concerns,preview['analysis'])
    private=diagnostics or RejectedResponseStore()
    record,raw=private._read(private.directory/(capture_id+'.json'))
    if record['response_sha256']!=preview['captured_response_sha256']:raise ProcessingError('Capture changed during import preflight.')
    envelope=parse_json(raw.decode('utf-8'));model=record['metadata']['requested_model']
    original=PaperAnalyzer(None,None,'',model,contract_version=SPAN_CONTRACT)._parse_json(envelope)
    if spans.digest(original)!=preview['original_wire_selection_sha256']:raise ProcessingError('Original captured selections changed.')
    pid=preview['paper_id'];extraction=store.get('extraction',pid,content_hash=record['metadata']['source_pdf_sha256'])
    registry=spans.build_registry(pid,extraction)
    import_id='recovery-import-'+stable_id(VERSION,preview['replay_id'],concerns)
    source_id='recovered-review-'+stable_id(import_id);timestamp=now()
    provenance={'kind':ORIGIN,'label':LABEL,'validation_policy':POLICY,'replay_id':preview['replay_id'],
        'requested_model':model,'provider_reported_model':envelope.get('modelVersion'),
        'capture_artifact_id':capture_id,'captured_response_sha256':preview['captured_response_sha256'],
        'original_execution_id':preview['original_execution_id'],'original_receipt_id':preview['original_receipt_id'],
        'original_request_wire_sha256':preview['original_request_wire_sha256'],
        'request_body_sha256':preview['request_body_sha256'],'original_validation_status':'analysis_failed',
        'source_extraction_sha256':registry['source_extraction_sha256'],'registry_sha256':registry['registry_sha256']}
    snapshot={'original_selection_response':original,'resolution_audit':deepcopy(preview['resolution_audit']),
        'original_v6_plan':deepcopy(preview['persistence_preflight'])}
    checked=deepcopy(preview['analysis']);claims=[];canonical=raw_analysis(checked)
    for role in spans.ROLES:
        values=[checked[role]] if role=='research_objective' else checked[role]
        originals=[canonical[role]] if role=='research_objective' else canonical[role]
        for i,value in enumerate(values):
            notes=messages(concerns,role,i);value['warnings']=list(dict.fromkeys([*value['warnings'],*notes]))
            value['researcher_approved']=False
            claims.append({'claim_id':'recovered-claim-'+stable_id(source_id,role,i),'role':role,
                'original':deepcopy(originals[i]),'validated':deepcopy(value),'source_segments':[],
                'checkpoint_keys':[],'source_location':f'{role}[{i}]','review_concerns':notes,'review_status':'provisional'})
    warnings=[LABEL,'Original provider validation failed; its response/receipt and failure remain preserved.',
        'Source authenticity does not establish interpretation support, explicit attribution or literature novelty.',
        *[c['message'] for c in concerns]]
    analysis={'schema_version':1,'paper_id':pid,'paper':preview['paper'],'status':'analyzed',
        'analysis_id':'recovered-analysis-'+stable_id(import_id),'analysis_timestamp':timestamp,
        'model':model,'requested_model':model,'provider_reported_models':[envelope['modelVersion']] if envelope.get('modelVersion') else [],
        'request_profile':'flash-lite-minimal-v1','prompt_version':VERSION,'source_analysis_contract':SPAN_CONTRACT,
        'content_hash':extraction['content_hash'],'extraction_version':extraction['extraction_version'],
        'extraction_status':extraction['status'],'extraction_quality':extraction.get('quality',{}),
        'analysis_scope':extraction['analysis_scope'],'full_text_available':True,'segments':1,
        'technical_validation_status':'passed','validation_status':'human_review_required','researcher_approved':False,
        'human_review_status':'pending','substantive_verification_status':'pending_researcher_review',
        'literature_verification_status':'not_performed','provenance':provenance,'recovery_snapshot':snapshot,
        'source_review_id':source_id,'recovery_import_id':import_id,'review_concerns':concerns,
        'original_ai_analysis_status':'original_validation_failed_offline_recovered','warnings':warnings,'errors':[],**checked}
    analysis['explicit_unanswered_questions']=[g for g in checked['gaps'] if g['kind']=='explicit']
    analysis['inferred_potential_questions']=[g for g in checked['gaps'] if g['kind']=='inferred']
    bundle={'schema_version':1,'paper_id':pid,'paper':preview['paper'],'review_source_id':source_id,
        'review_version':REVIEW_VERSION,'created_at':timestamp,'status':'recovered_provisional_analysis',
        'content_hash':extraction['content_hash'],'pdf_path':preview['pdf_path'],
        'extraction_version':extraction['extraction_version'],'extraction_status':extraction['status'],
        'extraction_quality':extraction.get('quality',{}),'extraction_text_digest':stable_id(extraction['pages']),
        'source_analysis_contract':SPAN_CONTRACT,'provenance':deepcopy(provenance),'recovery_import_id':import_id,
        'technical_validation_status':'passed','review_concerns':deepcopy(concerns),'claims':claims,
        'original_segments':[],'saved_segments':0,'expected_segments':0,'all_segments_present':False,
        'original_ai_analysis_status':analysis['original_ai_analysis_status'],'duplicate_hints':duplicate_hints(claims),
        'original_rejected_selection':original,'resolution_audit':snapshot['resolution_audit'],
        'requested_model':model,'provider_reported_models':analysis['provider_reported_models'],
        'evidence_pages':[p for p in extraction['pages'] if any(e['page_number']==p['page_number'] for c in claims for e in c['original']['evidence'])],
        'warnings':warnings}
    with closing(sqlite3.connect(store.path)) as db,db:
        old=db.execute('SELECT kind FROM artifacts WHERE (kind=? AND paper_id=? AND version=? AND content_hash=?) OR (kind=? AND paper_id=? AND version=? AND content_hash=?)',
            ('analysis',pid,VERSION,import_id,'segment_review_source',pid,REVIEW_VERSION,source_id)).fetchall()
        if old:
            if len(old)!=2:raise ProcessingError('Incomplete recovery import detected; no records were overwritten.')
        else:
            for kind,version,key,payload in [('analysis',VERSION,import_id,analysis),('segment_review_source',REVIEW_VERSION,source_id,bundle)]:
                db.execute('INSERT INTO artifacts VALUES (?,?,?,?,?,?)',(kind,pid,version,key,timestamp,json.dumps(payload,ensure_ascii=False)))
            event={'import_id':import_id,'authorized_by':authorized_by.strip(),'at':timestamp,
                'analysis_sha256':spans.digest(analysis),'review_source_sha256':spans.digest(bundle),
                'provenance':provenance,'researcher_approved':False,'technical_validation_status':'passed'}
            db.execute('INSERT INTO processing_events(kind,paper_id,created,payload) VALUES (?,?,?,?)',
                ('analysis_recovery_import',import_id,timestamp,json.dumps(event,ensure_ascii=False)))
    source=load_source(store,pid,source_id)
    return store.get('analysis',pid,VERSION,source['recovery_import_id'])


def load_source(store,ident,source_id=None):
    """Revalidate persisted source snapshots without requiring expiring diagnostics."""
    from .review import REVIEW_VERSION,_source_extraction
    if source_id:
        bundle=store.get('segment_review_source',ident,REVIEW_VERSION,source_id)
        if not bundle or (bundle.get('provenance') or {}).get('kind')!=ORIGIN:return None
        analysis=store.get('analysis',ident,VERSION,bundle['recovery_import_id'])
    else:
        analysis=store.get('analysis',ident)
        if not analysis or (analysis.get('provenance') or {}).get('kind')!=ORIGIN:return None
        bundle=store.get('segment_review_source',ident,REVIEW_VERSION,analysis['source_review_id'])
    if not bundle or not analysis:raise ProcessingError('Recovery analysis/review source pair is incomplete.')
    events=store.events('analysis_recovery_import',analysis['recovery_import_id'])
    if (len(events)!=1 or events[0]['analysis_sha256']!=spans.digest(analysis)
            or events[0]['review_source_sha256']!=spans.digest(bundle)
            or analysis.get('researcher_approved') is not False or analysis.get('technical_validation_status')!='passed'):
        raise ProcessingError('Recovery import differs from its immutable audit record.')
    provenance=analysis['provenance'];receipt=store.get('pilot_request',provenance['original_receipt_id'])
    if (not receipt or receipt.get('approval_id')!=provenance['original_execution_id']
            or receipt.get('request_sha256')!=provenance['original_request_wire_sha256']
            or not any(e.get('outcome')=='failed_or_interrupted' for e in store.events('pilot_request_outcome',receipt['receipt_id']))):
        raise ProcessingError('Original failed execution receipt is unavailable or changed.')
    extraction=_source_extraction(store,bundle);acquired=store.get('acquisition',ident)
    if not acquired or acquired['paper']!=bundle['paper'] or acquired['content_hash']!=bundle['content_hash']:
        raise ProcessingError('Recovered source identity no longer matches the acquisition.')
    registry=spans.build_registry(ident,extraction);snapshot=analysis['recovery_snapshot']
    value,audit=materialize(snapshot['original_selection_response'],registry,extraction,registry['spans'],
        expected_paper_id=ident,policy=analysis['provenance']['validation_policy'])
    if (value!=raw_analysis(analysis) or audit!=snapshot['resolution_audit']
            or spans.digest(snapshot['original_selection_response'])!=audit['submitted_selection_sha256']
            or [c['original'] for c in bundle['claims']]!=[c for role in spans.ROLES for c in ([value[role]] if role=='research_objective' else value[role])]):
        raise ProcessingError('Recovered interpretations or evidence no longer match their original selections.')
    return bundle


def compatible_analysis(store,ident,item,*,model,profile):
    """Match a separate recovery identity to this exact original v6 source plan."""
    record=store.get('analysis',ident,VERSION)
    if not record:return None
    load_source(store,ident,record['source_review_id'])
    plan=record['recovery_snapshot']['original_v6_plan']
    if (plan['original_v6_input_key']!=item['input_key'] or plan['original_v6_analysis_version']!=item['analysis_version']
            or record['content_hash']!=item['content_hash'] or record['extraction_version']!=item['extraction_version']
            or record['model']!=model or record['request_profile']!=profile):return None
    return record


def import_recovered_segment(store, capture_id, *, policy, authorized_by, diagnostics=None):
    """Explicitly authorized technical segment checkpoint import; never full-paper analysis."""
    from research.span_replay import load_preview
    from .rejected_capture import RejectedResponseStore
    from .response_validation import parse_json
    from .paper import PaperAnalyzer, validate_checkpoint, validate_source_quotes, analysis_segments
    from research.independent_pilot import Pilot
    from research.pilot_control import VERSION as CONTROL_VERSION
    from processing.records import paper_id
    if not isinstance(authorized_by, str) or not authorized_by.strip() or len(authorized_by) > 200:
        raise ProcessingError('Identify the explicit offline segment import authorization.')
    preview = load_preview(store, capture_id, policy=policy, diagnostics=diagnostics)
    if preview['total_segments'] <= 1:
        raise ProcessingError('Single-segment papers use import_capture; this is for multi-segment paper checkpoints.')
    private = diagnostics or RejectedResponseStore()
    record, raw = private._read(private.directory / (capture_id + '.json'))
    if record['response_sha256'] != preview['captured_response_sha256']:
        raise ProcessingError('Capture changed during import preflight.')
    envelope = parse_json(raw.decode('utf-8'))
    model = record['metadata']['requested_model']
    pid = preview['paper_id']
    extraction = store.get('extraction', pid, content_hash=record['metadata']['source_pdf_sha256'])
    registry = spans.build_registry(pid, extraction)

    authority = store.get('pilot_authority', preview['original_execution_id'], CONTROL_VERSION) or {}
    pilot_id = authority.get('approval', {}).get('pilot_id')
    if not pilot_id:
        raise ProcessingError('Original pilot identity could not be verified.')
    pilot = Pilot(store, pilot_id, analysis_contract=SPAN_CONTRACT, analysis_paper_id=pid)
    paper = next(p for p in pilot._papers() if paper_id(p) == pid)
    chunks = analysis_segments(paper, extraction, pilot.record()['segment_chars'], SPAN_CONTRACT)
    segment_idx = preview['segment_number'] - 1
    chunk = chunks[segment_idx]

    analyzer = PaperAnalyzer(None, None, '', model, segment_chars=pilot.record()['segment_chars'], contract_version=SPAN_CONTRACT)
    wire = analyzer._parse_json(envelope)

    canonical, resolution_audit = materialize(wire, registry, extraction, [f['span_id'] for f in chunk if 'span_id' in f],
        expected_paper_id=pid, policy=policy, capture_id=capture_id,
        response_sha256=record['response_sha256'], segment_number=preview['segment_number'])

    resolved_wire = deepcopy(wire)
    for change in resolution_audit['canonicalizations']:
        path = change['path']
        parts = path.replace('$.', '').replace(']', '').split('[')
        if 'research_objective' in path:
            resolved_wire['research_objective']['evidence_span_ids'][int(parts[1])] = change['canonical_id']
        else:
            role = parts[0]
            item_idx = int(parts[1].split('.')[0])
            span_idx = int(parts[2])
            resolved_wire[role][item_idx]['evidence_span_ids'][span_idx] = change['canonical_id']

    restored, mat_audit = spans.materialize(resolved_wire, registry, extraction, [f['span_id'] for f in chunk if 'span_id' in f])
    if restored != canonical or mat_audit != resolution_audit['v6_materialization']:
        raise ProcessingError('Canonicalized span selection failed strict materialization recheck.')

    plan = preview['persistence_preflight']
    segment_version = plan['original_v6_segment_version']
    chunk_key = plan['original_segment_key']
    timestamp = now()

    checkpoint = {
        'paper_id': pid,
        'response': canonical,
        'model_provenance': {
            'requested_model': model,
            'provider_reported_model': envelope.get('modelVersion', model),
            'reported_model_source': 'provider response modelVersion'
        },
        'segment_number': preview['segment_number'],
        'total_segments': preview['total_segments'],
        'source_pdf_hash': extraction['content_hash'],
        'extraction_version': extraction['extraction_version'],
        'segment_chars': pilot.record()['segment_chars'],
        'page_fragments': [{k: f[k] for k in ('page_number', 'start', 'end')} for f in chunk],
        'span_selection_response': resolved_wire,
        'source_span_audit': resolution_audit['v6_materialization'],
        'recovery_audit': {
            'kind': 'audited_segment_recovery_v1',
            'policy': policy,
            'capture_artifact_id': capture_id,
            'captured_response_sha256': preview['captured_response_sha256'],
            'original_execution_id': preview['original_execution_id'],
            'original_receipt_id': preview['original_receipt_id'],
            'canonicalizations_count': len(resolution_audit['canonicalizations']),
            'authorized_by': authorized_by.strip(),
            'imported_at': timestamp,
            'technical_validation_status': 'passed',
            'researcher_approved': False
        }
    }

    val = validate_checkpoint(checkpoint, pid, extraction, chunks, segment_idx, pilot.record()['segment_chars'], contract_version=SPAN_CONTRACT)
    validate_source_quotes(val, chunk, contract_version=SPAN_CONTRACT)

    store.put('analysis_segment', pid, segment_version, chunk_key, checkpoint)

    event = {
        'kind': 'analysis_segment_recovery_import',
        'paper_id': pid,
        'segment_number': preview['segment_number'],
        'total_segments': preview['total_segments'],
        'segment_version': segment_version,
        'chunk_key': chunk_key,
        'capture_artifact_id': capture_id,
        'authorized_by': authorized_by.strip(),
        'at': timestamp,
        'policy': policy,
        'canonicalizations': len(resolution_audit['canonicalizations']),
        'technical_validation_status': 'passed',
        'researcher_approved': False
    }
    store.event('analysis_segment_recovery_import', pid, event)
    return checkpoint
