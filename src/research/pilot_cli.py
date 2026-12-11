"""CLI for preparation, selected stage execution and offline report continuation."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from api.service import APIError
from discovery.models import DiscoveryError
from processing.records import ProcessingError, ProcessingStore, paper_from_dict, paper_id
from research.config import load_environment
from research.independent_pilot import Pilot
from processing.readonly import ReadOnlyStore
from analysis.schema import CONTRACTS, LEGACY_CONTRACT

ROOT=Path(__file__).resolve().parents[2]
GATED={"assess-relevance":"assess_relevance","plan-challenges":"plan_challenges","search-challenges":"search_challenges",
    "assess-challenges":"assess_challenges","acquire-challenge-fulltext":"acquire_challenge_fulltext","check-statements":"check_statements"}


def main(argv=None):
    p=argparse.ArgumentParser(description="Independent-paper backend. Preparation is offline; each live stage requires separate exact-scope approval and an existing allowance.")
    p.add_argument("--data-dir",default=str(ROOT/"data"))
    p.add_argument("--reports-dir")
    sub=p.add_subparsers(dest="command",required=True)
    prepare=sub.add_parser("prepare")
    prepare.add_argument("--topic",required=True);prepare.add_argument("--query",action="append",default=[])
    prepare.add_argument("--keyword",action="append",default=[]);prepare.add_argument("--year-from",type=int,default=2020)
    prepare.add_argument("--candidate-limit",type=int,default=20);prepare.add_argument("--analysis-target",type=int,default=5)
    prepare.add_argument("--expansion-seeds",type=int,default=0);prepare.add_argument("--segment-chars",type=int,default=48000)
    prepare.add_argument("--assess-relevance",action="store_true",help="Opt in: require a separately approved model relevance stage before researcher selection.")
    prepare.add_argument("--constraint",action="append",default=[],help="Optional research constraint given to the relevance stage.")
    for name in (*GATED,"configure-evidence","record-reading","prepare-fulltext-followup","status","candidates","preview","select","permit-pdf","import-pdf","confirm-pdf","extract","queries","discover","acquire","analyze","synthesize","report","advance","sources","recover","update-plan","apply-update","history","snapshot-export","import-revision","stage-corrected-source"):
        cmd=sub.add_parser(name);cmd.add_argument("--pilot-id",required=True)
        if name in {"preview","analyze","recover","advance","synthesize","report"}:
            cmd.add_argument("--analysis-contract",choices=CONTRACTS,default=LEGACY_CONTRACT,
                help="Use individual-paper-v6 for source-span selection; v2/v3/v4/v5 preserve historical contracts.")
        if name in {"preview","analyze"}:
            cmd.add_argument("--analysis-paper-id", help="Analyze one already selected paper using v5/v6; selection remains unchanged.")
        if name in {"preview","acquire","recover"}:cmd.add_argument("--source-plan")
        if name in {"preview","analyze"}:cmd.add_argument("--available-only",action="store_true")
        if name=="sources":
            cmd.add_argument("--additional-sources");cmd.add_argument("--output",required=True)
            cmd.add_argument("--max-redirects",type=int,default=3)
        if name=="recover":
            cmd.add_argument("--process-local",action="store_true");cmd.add_argument("--execute",action="store_true")
            cmd.add_argument("--approval-dir");cmd.add_argument("--env-file");cmd.add_argument("--allow-partial",action="store_true")
        if name=="update-plan":
            cmd.add_argument("--additional-papers");cmd.add_argument("--paper-id",action="append")
            cmd.add_argument("--topic");cmd.add_argument("--segment-chars",type=int);cmd.add_argument("--output",required=True)
            cmd.add_argument("--source-selections",help="JSON mapping of corrected extraction versions and per-paper segment sizes.")
        if name=="stage-corrected-source":
            cmd.add_argument("--file",required=True);cmd.add_argument("--page-review",required=True)
        if name=="apply-update":
            cmd.add_argument("--plan",required=True);cmd.add_argument("--reviewer",required=True)
            cmd.add_argument("--confirm-selection",action="store_true")
        if name=="snapshot-export":cmd.add_argument("--snapshot-key",required=True)
        if name=="import-revision":
            cmd.add_argument("--paper-id",required=True);cmd.add_argument("--file",required=True)
            cmd.add_argument("--confirm-revision",action="store_true")
        if name=="preview":cmd.add_argument("--stage",choices=["queries","discovery","pdfs","analysis","synthesis",*Pilot.EVIDENCE_STAGES],required=True)
        if name=="record-reading":
            cmd.add_argument("--candidate-id",required=True);cmd.add_argument("--paper-id",required=True)
            cmd.add_argument("--relationship",required=True);cmd.add_argument("--note",required=True);cmd.add_argument("--reviewer",required=True)
        if name=="configure-evidence":
            cmd.add_argument("--options",required=True,help="JSON file of evidence-stage options. Enabling a stage authorizes no request.")
        if name=="select":
            cmd.add_argument("--paper-id",action="append",required=True);cmd.add_argument("--reason",required=True)
        if name in {"permit-pdf","import-pdf"}:
            cmd.add_argument("--paper-id",required=True);cmd.add_argument("--confirm-identity",action="store_true")
            cmd.add_argument("--confirm-permitted",action="store_true")
            cmd.add_argument("--url" if name=="permit-pdf" else "--file",required=True)
        if name=="confirm-pdf":
            cmd.add_argument("--paper-id",required=True);cmd.add_argument("--sha256",required=True)
            cmd.add_argument("--confirm-identity",action="store_true");cmd.add_argument("--confirm-permitted",action="store_true")
        if name in {"queries","discover","acquire","analyze","synthesize",*GATED}:
            cmd.add_argument("--execute",action="store_true");cmd.add_argument("--approval",required=True)
            cmd.add_argument("--ledger",required=True);cmd.add_argument("--env-file")
        if name=="analyze":
            cmd.add_argument("--allow-partial",action="store_true")
            cmd.add_argument("--capture-rejected-response",action="store_true",
                help="Opt in for this execution only: privately retain bounded rejected HTTP bodies outside the repository.")
        if name=="advance":
            cmd.add_argument("--approval-dir");cmd.add_argument("--execute",action="store_true")
            cmd.add_argument("--env-file");cmd.add_argument("--allow-partial",action="store_true")
    demo=sub.add_parser("demo",help="New synthetic-only offline end-to-end demonstration; never opens the real store.")
    demo.add_argument("--output-root",default=str(ROOT/"data/independent-pilot-backend"))
    demo.add_argument("--failure-scenarios",action="store_true")
    args=p.parse_args(argv)
    try:
        if args.command=="demo":
            from research.pilot_demo import run_demo
            result=run_demo(Path(args.output_root),failures=args.failure_scenarios)
        else:
            data=Path(args.data_dir).resolve()
            if args.command!="prepare" and not (data/"discovery.sqlite3").is_file():
                raise ProcessingError("Open the existing pilot data directory; no database was created.")
            readonly=args.command in {"status","candidates","preview","sources","update-plan","history","snapshot-export"} or (args.command=="recover" and not args.process_local and not args.execute)
            store=ReadOnlyStore(data) if readonly else ProcessingStore(data/"discovery.sqlite3",data)
            if args.command=="prepare":
                result=Pilot.create(store,args.topic,queries=args.query,keywords=args.keyword,start_year=args.year_from,
                    candidate_limit=args.candidate_limit,analysis_target=args.analysis_target,
                    expansion_seeds=args.expansion_seeds,segment_chars=args.segment_chars,reports_dir=args.reports_dir,
                    evidence_options={"relevance":True,"constraints":args.constraint} if args.assess_relevance else None).summary()
            else:
                pilot=Pilot(store,args.pilot_id,reports_dir=args.reports_dir,
                    source_plan=getattr(args,"source_plan",None),available_only=getattr(args,"available_only",False),
                    analysis_contract=getattr(args,"analysis_contract",LEGACY_CONTRACT),
                    analysis_paper_id=getattr(args,"analysis_paper_id",None))
                command=args.command
                def read_json(path):
                    path=Path(path)
                    if path.stat().st_size>2_000_000:raise ProcessingError("Input JSON exceeds its bound.")
                    return json.loads(path.read_text(encoding="utf-8-sig"))
                def write_new(path,value):
                    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
                    with path.open("x",encoding="utf-8") as output:json.dump(value,output,ensure_ascii=False,indent=2)
                if command in {"sources","update-plan","history","snapshot-export","recover"}:
                    from research.fulltext import make_plan
                    from research.fulltext_acquisition import recovery,process_local,resume
                    from research.incremental import propose,history,export_snapshot
                    if command=="sources":
                        result=make_plan(pilot,read_json(args.additional_sources) if args.additional_sources else (),max_redirects=args.max_redirects)
                        write_new(args.output,result)
                    elif command=="update-plan":
                        result=propose(pilot,read_json(args.additional_papers) if args.additional_papers else (),selected=args.paper_id,
                            topic=args.topic,segment_chars=args.segment_chars,
                            source_selections=read_json(args.source_selections) if args.source_selections else None)
                        write_new(args.output,result)
                    elif command=="history":result=history(pilot)
                    elif command=="snapshot-export":result=export_snapshot(pilot,args.snapshot_key)
                    else:
                        if args.execute:
                            if args.env_file:load_environment(args.env_file)
                            approvals={s:(Path(args.approval_dir)/s/"approval.json",Path(args.approval_dir)/s/"allowance.json") for s in ("pdfs","analysis","synthesis")} if args.approval_dir else {}
                            with pilot.locked():result=resume(pilot,approvals,allow_partial=args.allow_partial)
                        elif args.process_local:
                            with pilot.locked():process_local(pilot)
                            result=recovery(pilot)
                        else:result=recovery(pilot)
                    print(json.dumps(result,indent=2));return 0
                if command=="preview":
                    print(json.dumps(pilot.preview(args.stage),indent=2));return 0
                elif command=="candidates":
                    print(json.dumps([{**p,"paper_id":paper_id(paper_from_dict(p))} for p in pilot.candidates()],indent=2));return 0
                elif command!="status":
                    with pilot.locked():
                        if command in {"queries","discover","acquire","analyze","synthesize",*GATED}:
                            if not args.execute:raise ProcessingError("External execution is disabled. Review the preview and supply separately approved files plus --execute.")
                            if args.env_file:load_environment(args.env_file)
                            if command=="analyze":pilot.analyze(args.approval,args.ledger,allow_partial=args.allow_partial,
                                **({"capture_rejected":True} if args.capture_rejected_response else {}))
                            elif command in GATED:getattr(pilot,GATED[command])(args.approval,args.ledger)
                            else:getattr(pilot,command)(args.approval,args.ledger)
                        elif command=="advance":
                            if args.env_file and args.execute:load_environment(args.env_file)
                            approvals={s:(Path(args.approval_dir)/s/"approval.json",Path(args.approval_dir)/s/"allowance.json") for s in ("queries","discovery","pdfs","analysis","synthesis",*Pilot.EVIDENCE_STAGES)} if args.approval_dir else {}
                            pilot.advance(approvals,execute=args.execute,allow_partial=args.allow_partial)
                        elif command=="configure-evidence":pilot.configure_evidence(**read_json(args.options))
                        elif command=="prepare-fulltext-followup":pilot.prepare_fulltext_followup()
                        elif command=="record-reading":pilot.record_challenge_reading(args.candidate_id,args.paper_id,args.relationship,args.note,args.reviewer)
                        elif command=="select":pilot.select(args.paper_id,args.reason)
                        elif command=="permit-pdf":pilot.permit_pdf(args.paper_id,args.url,confirm_identity=args.confirm_identity,confirm_permitted=args.confirm_permitted)
                        elif command=="import-pdf":pilot.import_pdf(args.paper_id,args.file,confirm_identity=args.confirm_identity,confirm_permitted=args.confirm_permitted)
                        elif command=="confirm-pdf":pilot.confirm_pdf(args.paper_id,args.sha256,confirm_identity=args.confirm_identity,confirm_permitted=args.confirm_permitted)
                        elif command=="extract":pilot.extract()
                        elif command=="report":pilot.report()
                        elif command=="apply-update":
                            from research.incremental import apply_update
                            pilot=apply_update(pilot,read_json(args.plan),reviewer=args.reviewer,confirm_selection=args.confirm_selection)
                        elif command=="stage-corrected-source":
                            from research.corrected_sources import stage
                            stage(pilot,read_json(args.file),read_json(args.page_review))
                        elif command=="import-revision":
                            from research.incremental import import_revision
                            import_revision(pilot,args.paper_id,args.file,confirm_revision=args.confirm_revision)
                result=pilot.summary()
        print(json.dumps(result,indent=2));return 0
    except KeyboardInterrupt:
        print("Pilot interrupted. Inspect saved stage status, checkpoints and request receipts before continuation; no automatic retry will occur.",file=sys.stderr)
        return 130
    except (ProcessingError,DiscoveryError,APIError,OSError,ValueError,KeyError,TypeError,sqlite3.Error):
        # Source passages, provider bodies, filesystem details and secrets never
        # appear in ordinary CLI failure output. Private stage history is retained.
        print("Pilot stopped. Check stage status, exact preview, source access and separately approved allowances. Existing checkpoints and receipts were preserved.",file=sys.stderr)
        return 2


if __name__=="__main__":sys.exit(main())
