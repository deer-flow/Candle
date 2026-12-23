"""Run Candle with the target's dependencies without installing anything into its venv.

This file is a Python entry point for both the planning process and isolated workers.
Expose only the runner and its legacy namespace from the invoking installation. Leaving
the runner's site-packages on sys.path could replace the project's locked dependencies.
"""

import sys
from pathlib import Path


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    try:
        import candle
        import scripts.benchmark.agent_tasks
    finally:
        sys.path.pop(0)

    if Path(candle.__file__).resolve().parent != Path(__file__).resolve().parent:
        raise RuntimeError("Candle loaded from a different installation")
    if Path(scripts.benchmark.agent_tasks.__file__).resolve().parent != Path(candle.__file__).resolve().parent.parent / "scripts/benchmark/agent_tasks":
        raise RuntimeError("Candle compatibility package loaded outside its installation")

    role = sys.argv.pop(1)
    if role == "cli":
        from candle.cli import main as run
    elif role == "worker":
        from candle.runtime.trial import main as run
    else:
        raise ValueError("unknown Candle entry point")
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
