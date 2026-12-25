"""Select the interpreter and import roots before loading the Gateway."""

import argparse
import gc
import os
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.root.resolve()
    backend = root / "backend"
    python = backend / ".venv/bin/python"
    roots = (Path(__file__).resolve().parents[3], backend / "packages/harness", backend / "packages/extension-api", backend)
    if not args.worker:
        env = {key: os.environ[key] for key in ("HOME", "PATH", "TMPDIR", "LANG", "LC_ALL") if key in os.environ}
        env.update(CANDLE_DEERFLOW_ROOT=str(root), PYTHONPATH=os.pathsep.join(map(str, roots)), PYTHONDONTWRITEBYTECODE="1")
        os.execve(python, [str(python), "-BPs", "-m", "candle.hosts.deerflow", "--worker", "--root", str(root)], env)
    if Path(sys.executable) != python or sys.path[: len(roots)] != list(map(str, roots)) or os.environ.get("CANDLE_DEERFLOW_ROOT") != str(root):
        raise SystemExit("incorrect DeerFlow interpreter or import roots")

    def offline(event, args):
        if event == "socket.getaddrinfo":
            address = args[0]
        elif event == "socket.connect" and isinstance(args[1], tuple):
            address = args[1][0]
        else:
            return
        if address not in ("localhost", "127.0.0.1", "::1", None):
            raise PermissionError("DeerFlow host is offline")

    sys.addaudithook(offline)
    from candle.chp.peer import serve

    from .host import DeerFlow

    host = DeerFlow()
    try:
        serve(lambda: host)
    finally:
        host.stack.close()
    # Gateway has shut down. Avoid rescanning its large import graph at exit.
    gc.freeze()


if __name__ == "__main__":
    main()
