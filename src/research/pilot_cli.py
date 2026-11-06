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

ROOT=Path(__file__).resolve().parents[2]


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
    for name in ("status","candidates","preview","select","permit-pdf","import-pdf","confirm-pdf","extract","queries","discover","acquire","analyze","synthesize","report","advance"):
        cmd=sub.add_parser(name);cmd.add_argument("--pilot-id",required=True)
        if name=="preview":cmd.add_argument("--stage",choices=["queries","discovery","pdfs","analysis","synthesis"],required=True)
        if name=="select":
            cmd.add_argument("--paper-id",action="append",required=True);cmd.add_argument("--reason",required=True)
        if name in {"permit-pdf","import-pdf"}:
            cmd.add_argument("--paper-id",required=True);cmd.add_argument("--confirm-identity",action="store_true")
            cmd.add_argument("--confirm-permitted",action="store_true")
            cmd.add_argument("--url" if name=="permit-pdf" else "--file",required=True)
        if name=="confirm-pdf":
            cmd.add_argument("--paper-id",required=True);cmd.add_argument("--sha256",required=True)
            cmd.add_argument("--confirm-identity",action="store_true");cmd.add_argument("--confirm-permitted",action="store_true")
        if name in {"queries","discover","acquire","analyze","synthesize"}:
            cmd.add_argument("--execute",action="store_true");cmd.add_argument("--approval",required=True)
            cmd.add_argument("--ledger",required=True);cmd.add_argument("--env-file")
        if name=="analyze":cmd.add_argument("--allow-partial",action="store_true")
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
            store=ProcessingStore(data/"discovery.sqlite3",data)
            if args.command=="prepare":
                result=Pilot.create(store,args.topic,queries=args.query,keywords=args.keyword,start_year=args.year_from,
                    candidate_limit=args.candidate_limit,analysis_target=args.analysis_target,
                    expansion_seeds=args.expansion_seeds,segment_chars=args.segment_chars,reports_dir=args.reports_dir).summary()
            else:
                pilot=Pilot(store,args.pilot_id,reports_dir=args.reports_dir)
                command=args.command
                if command=="preview":
                    print(json.dumps(pilot.preview(args.stage),indent=2));return 0
                elif command=="candidates":
                    print(json.dumps([{**p,"paper_id":paper_id(paper_from_dict(p))} for p in pilot.candidates()],indent=2));return 0
                elif command!="status":
                    with pilot.locked():
                        if command in {"queries","discover","acquire","analyze","synthesize"}:
                            if not args.execute:raise ProcessingError("External execution is disabled. Review the preview and supply separately approved files plus --execute.")
                            if args.env_file:load_environment(args.env_file)
                            if command=="analyze":pilot.analyze(args.approval,args.ledger,allow_partial=args.allow_partial)
                            else:getattr(pilot,command)(args.approval,args.ledger)
                        elif command=="advance":
                            if args.env_file and args.execute:load_environment(args.env_file)
                            approvals={s:(Path(args.approval_dir)/s/"approval.json",Path(args.approval_dir)/s/"allowance.json") for s in ("queries","discovery","pdfs","analysis","synthesis")} if args.approval_dir else {}
                            pilot.advance(approvals,execute=args.execute,allow_partial=args.allow_partial)
                        elif command=="select":pilot.select(args.paper_id,args.reason)
                        elif command=="permit-pdf":pilot.permit_pdf(args.paper_id,args.url,confirm_identity=args.confirm_identity,confirm_permitted=args.confirm_permitted)
                        elif command=="import-pdf":pilot.import_pdf(args.paper_id,args.file,confirm_identity=args.confirm_identity,confirm_permitted=args.confirm_permitted)
                        elif command=="confirm-pdf":pilot.confirm_pdf(args.paper_id,args.sha256,confirm_identity=args.confirm_identity,confirm_permitted=args.confirm_permitted)
                        elif command=="extract":pilot.extract()
                        elif command=="report":pilot.report()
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
