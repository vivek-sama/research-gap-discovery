"""Explicit offline technical import; no provider execution or academic approval."""
import argparse
import json
import sqlite3
from analysis.external import read_document
from analysis.recovered import import_capture
from analysis.span_resolution import POLICY
from processing.records import ProcessingError,ProcessingStore


def main(argv=None,*,diagnostics=None):
    parser=argparse.ArgumentParser(description='Import an audited replay into existing provisional analysis/review storage.')
    parser.add_argument('--data-dir',required=True)
    parser.add_argument('--capture-id',required=True)
    parser.add_argument('--policy',choices=[POLICY],required=True)
    parser.add_argument('--concerns-file',required=True)
    parser.add_argument('--authorized-by',required=True)
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args(argv)
    try:
        if not args.execute:raise ProcessingError('Explicitly authorized offline import requires --execute.')
        from processing.readonly import ReadOnlyStore
        existing=ReadOnlyStore(args.data_dir)
        store=ProcessingStore(existing.path,existing.data_dir)
        result=import_capture(store,args.capture_id,policy=args.policy,concerns=read_document(args.concerns_file),
            authorized_by=args.authorized_by,diagnostics=diagnostics)
        print(json.dumps({'paper_id':result['paper_id'],'analysis_id':result['analysis_id'],
            'technical_validation_status':result['technical_validation_status'],'researcher_approved':False,
            'source_review_id':result['source_review_id'],'recovery_import_id':result['recovery_import_id'],
            'counts':{k:len(result[k]) for k in ('main_findings','limitations','future_research','gaps')},
            'evidence_references':len(result['recovery_snapshot']['resolution_audit']['v6_materialization']['selections']),
            'network_requests':0},indent=2))
        return 0
    except (ProcessingError,OSError,ValueError,KeyError,TypeError,sqlite3.Error):
        print(json.dumps({'imported':False,'error':'Offline recovery import stopped; inspect source integrity and explicit authorization. No academic approval was recorded.'}))
        return 2


if __name__=='__main__':raise SystemExit(main())
