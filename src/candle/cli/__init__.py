"""The installed command selects a host only for execution. Offline input stays local."""

import argparse
import os
import sys
from pathlib import Path

from ..core.repository import HOST_ENV
from .parser import build_parser
from .presentation.console import diagnostic

__all__ = ["build_parser", "entrypoint", "main"]


def entrypoint() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if hasattr(args, "deerflow_root"):
        target = args.deerflow_root or os.environ.get(HOST_ENV)
        if target:
            from ..adapters.deerflow.host import launch

            try:
                launch(Path(target), sys.argv[1:])
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
        elif args.command != "validate-tasks":
            parser.error("provide --deerflow-root PATH or set CANDLE_DEERFLOW_ROOT to a trusted checkout")
    return _dispatch(parser, args)


def main(argv: list[str] | None = None) -> int:
    """In-process API for an already selected interpreter and host."""
    parser = build_parser()
    return _dispatch(parser, parser.parse_args(argv))


def _dispatch(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if getattr(args, "deerflow_root", None) and str(args.deerflow_root) != os.environ.get(HOST_ENV):
        parser.error("use the candle command to select a different DeerFlow root")
    try:
        if getattr(args, "offline_observers", False):
            if getattr(args, "live", False):
                parser.error("--offline-observers supports scripted experiments only")
            from ..adapters.deerflow.offline import approved

            with approved():
                return args.handler(args)
        return args.handler(args)
    except ValueError as error:
        from .commands import failure

        # Validation errors can quote input values. Only show field paths and types.
        failure("error: ", error)
        return 2
    except KeyboardInterrupt:
        if args.command == "run":
            diagnostic("interrupted; the trials that did not run have no record")
        else:
            diagnostic(f"{args.command.capitalize()} interrupted.")
        return 130
