"""Read-only, explicitly selected replay; emits untrusted previews, never imports."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import time

from analysis.rejected_capture import RejectedResponseStore,NAME,credential_free,safe_metadata
from analysis.schema import SPAN_CONTRACT
from analysis.source_spans import digest
from analysis.span_resolution import POLICY, POLICIES, replay
from processing.readonly import ReadOnlyStore
from processing.records import ProcessingError,paper_id
from reporting.span_replay import preview_html
from research.independent_pilot import Pilot,PROFILE
from research.pilot_control import VERSION as CONTROL_VERSION


def load_preview(store,capture_id,*,policy,diagnostics=None):
    """No schema creation, artifact writes, cleanup, acceptance or API clients."""
    if not NAME.fullmatch(capture_id+'.json'):raise ProcessingError('Select a valid private capture identifier.')
    diagnostics=diagnostics or RejectedResponseStore()
    path=diagnostics.directory/(capture_id+'.json')
    # _read verifies ownership format, size, file type, hashes and manifest without
    # load()'s expiration cleanup; historical private files must not be removed.
    record,raw=diagnostics._read(path)
    if record['expires_at']<=time.time():raise ProcessingError('Diagnostic retention expired; no artifact was deleted or replayed.')
    if not safe_metadata(record['metadata']) or not credential_free(raw):
        raise ProcessingError('Private capture failed metadata or credential protection.')
    metadata=record['metadata'];execution_id=metadata['execution_id'];pid=metadata['paper_id']
    authority=store.get('pilot_authority',execution_id,CONTROL_VERSION) or {}
    approval=authority.get('approval',{})
    if (digest(approval)!=authority.get('approval_sha256') or approval.get('stage')!='analysis'
            or approval.get('model')!=metadata['requested_model'] or approval.get('approval_id')!=execution_id
            or approval.get('source_sharing_authorized') is not True):
        raise ProcessingError('Original captured execution authority could not be verified.')
    pilot=Pilot(store,approval['pilot_id'],analysis_contract=SPAN_CONTRACT,analysis_paper_id=pid)
    paper=next(p for p in pilot._papers() if paper_id(p)==pid)
    extraction=pilot._extraction(paper)  # Existing PDF hash, physical pages and confirmed identity checks.
    preview=replay(record,raw,paper,extraction,policy=policy,segment_chars=pilot.record()['segment_chars'],
        request_profile=PROFILE,expected_execution_id=execution_id)
    receipt=store.get('pilot_request',preview['original_receipt_id'],CONTROL_VERSION,approval['scope_key'])
    if (not receipt or receipt.get('approval_id')!=execution_id or receipt.get('request_sha256')!=preview['original_request_wire_sha256']
            or not any(e.get('outcome')=='failed_or_interrupted' for e in store.events('pilot_request_outcome',receipt['receipt_id']))):
        raise ProcessingError('The original failed request receipt does not match this exact replay.')
    if not any(e.get('status')=='analysis_failed' and e.get('diagnostic_capture',{}).get('artifact_id')==capture_id for e in store.events('analysis',pid)):
        raise ProcessingError('The captured response has no matching preserved analysis failure.')
    plan=preview['persistence_preflight'];key=plan['original_v6_input_key']
    plan.update(original_authority_and_failed_receipt_verified=True,original_pdf_identity_verified=True,
        original_v6_analysis_present=bool(store.get('analysis',pid,plan['original_v6_analysis_version'],key)),
        original_v6_checkpoint_present=bool(store.get('analysis_segment',pid,plan['original_v6_segment_version'],plan['original_segment_key'])),
        original_trusted_raw_cache_present=bool(store.get('pilot_http_cache',plan['raw_request_key'],CONTROL_VERSION,approval['scope_key'])))
    preview['pdf_path']=store.get('acquisition',pid)['pdf_path']
    preview['synthetic']=pilot.record()['synthetic']
    return preview


def save_preview(preview,store):
    """Separate files under data/, with no research-store or trusted-cache writes."""
    parent=store.data_dir/'source-span-replays'
    if parent.is_symlink():raise ProcessingError('Replay output directory cannot be a symbolic link.')
    folder=parent/preview['replay_id']
    # Check before writing; never overwrite a prior replay or research file.
    if folder.exists():raise ProcessingError('This offline replay preview already exists; it was preserved.')
    parent.mkdir(parents=True,exist_ok=True)
    if not parent.resolve().is_relative_to(store.data_dir.resolve()):
        raise ProcessingError('Replay previews must remain inside the selected data directory.')
    folder.mkdir()
    pdf=store.local_path(preview['pdf_path'])
    href=Path(os.path.relpath(pdf,folder)).as_posix()
    html=preview_html(preview,pdf_href=href)
    with (folder/'validation-preview.json').open('x',encoding='utf-8') as file:json.dump(preview,file,indent=2,ensure_ascii=False)
    with (folder/'review-preview.html').open('x',encoding='utf-8') as file:file.write(html)
    return folder


def main(argv=None,*,diagnostics=None):
    parser=argparse.ArgumentParser(description='Explicit offline prefix-policy replay; no trusted import or network execution.')
    parser.add_argument('--data-dir',required=True)
    parser.add_argument('--capture-id',required=True)
    parser.add_argument('--policy',choices=sorted(POLICIES),required=True)
    args=parser.parse_args(argv)
    try:
        store=ReadOnlyStore(args.data_dir)
        preview=load_preview(store,args.capture_id,policy=args.policy,diagnostics=diagnostics)
        folder=save_preview(preview,store)
        print(json.dumps({'replay_id':preview['replay_id'],'technical_validation_passed':True,'trusted':False,
            'canonicalizations':len(preview['resolution_audit']['canonicalizations']),
            'evidence_references':len(preview['resolution_audit']['v6_materialization']['selections']),
            'counts':{k:len(preview['analysis'][k]) for k in ('main_findings','limitations','future_research','gaps')},
            'preview_directory':str(folder),'network_requests':0,'researcher_approved':False},indent=2))
        return 0
    except (ProcessingError,OSError,ValueError,TypeError,KeyError,StopIteration,sqlite3.Error) as exc:
        print(json.dumps({'technical_validation_passed':False,'trusted':False,'network_requests':0,
            'diagnostics':getattr(exc,'diagnostics',[]),
            'error':'Offline replay did not complete; no trusted import or research write was performed.'}))
        return 2


if __name__=='__main__':raise SystemExit(main())
