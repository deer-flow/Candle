"""Command line for the online runner and offline verifier."""

import argparse
import json
import sys
from pathlib import Path


def _main(args):
    if args and args[0] in ("grade", "report", "progress", "verify", "reclaim"):
        shared = argparse.ArgumentParser(prog=f"python -m candle.chp {args[0]}", add_help=False, allow_abbrev=False)
        shared.add_argument("--host")  # ignored offline
        _, rest = shared.parse_known_args(args[1:])
        if args[0] == "grade":
            from candle.chp.grade import main as grade

            return grade(rest)
        if args[0] == "report":
            from candle.chp.report import main as report

            return report(rest)
        shared.add_argument("-h", "--help", action="help")
        shared.add_argument("archive", type=Path)
        shared.add_argument("--json", action="store_true")
        if args[0] == "verify":
            shared.add_argument("--execution-id")
            shared.add_argument("--plan-sha256")
            shared.add_argument("--report-seal-sha256")
        options = shared.parse_args(rest)
        directory = options.archive
        if args[0] == "progress":
            from candle.chp.progress import progress

            result = progress(directory)
        elif args[0] == "reclaim":
            from candle.chp.place import reclaim
            from candle.chp.progress import locked

            with locked(directory):
                receipts = reclaim(directory)
            print(json.dumps([r.model_dump() for r in receipts]))
            return int(any(r.clean is not True for r in receipts))
        else:
            from candle.chp.report import verify

            result = verify(directory)
            for key in ("execution_id", "plan_sha256", "report_seal_sha256"):
                expected = getattr(options, key)
                if expected is not None and expected != result[key]:
                    raise ValueError(f"unexpected {key}")
        print(json.dumps(result, sort_keys=True))
        return 0

    from candle.chp import define
    from candle.chp.plan import plan
    from candle.chp.run import run

    parser = argparse.ArgumentParser(prog="python -m candle.chp", allow_abbrev=False)
    parser.add_argument("action", choices=("plan", "run", "grade", "report", "progress", "verify", "reclaim"))
    parser.add_argument("source", help="experiment YAML, library name or planned archive")
    parser.add_argument("--host", required=True, help="command and arguments")
    parser.add_argument("--out", type=Path)
    if args and args[0] == "run":
        parser.add_argument("--live", action="store_true", help="allow this invocation to contact the pinned provider")
        parser.add_argument("--resume", action="store_true", help="run only slots that have never started")
    options = parser.parse_args(args)
    source = Path(options.source)
    archive = source.parent if source.name == "plan.json" else source
    upstream_url = None
    if options.action == "plan" or not (archive / "plan.json").is_file():
        if options.action == "run" and options.resume:
            parser.error("--resume requires a planned archive")
        if options.out is None:
            parser.error("--out is required with an experiment")
        archive = options.out
        frozen = plan(options.source, options.host, archive)
        print(f"planned {len(frozen.schedule)} trials in {archive}")
        if options.action == "run" and frozen.experiment.model and source.is_file():
            upstream_url = define.load_experiment(source).model.url
    elif options.out and options.out.resolve() != archive.resolve():
        parser.error("a frozen archive must run in its original directory")
    if options.action == "run":
        records = run(archive, options.host, resume=options.resume, live=options.live, upstream_url=upstream_url)
        for record in records:
            slot = record.slot
            reason = record.refused or (record.problem.code if record.problem else "")
            print(f"{slot.task}/{slot.arm}/{slot.rep} {record.outcome} {reason}".rstrip())
        return int(any(record.outcome == "fault" for record in records))
    return 0


def main(argv=None):
    try:
        return _main(sys.argv[1:] if argv is None else argv)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
