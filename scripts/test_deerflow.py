"""Run Candle tests with a trusted DeerFlow backend's existing dev dependencies."""

import argparse
import os
from pathlib import Path

from candle.adapters.deerflow.host import host_environment
from candle.core.repository import HOST_ENV


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, add_help=False)
    parser.add_argument("--deerflow-root", type=Path, default=os.environ.get(HOST_ENV), required=not os.environ.get(HOST_ENV))
    args, pytest_args = parser.parse_known_args()
    try:
        python, env = host_environment(args.deerflow_root)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    candle_root = Path(__file__).resolve().parents[1]
    env["PYTHONPATH"] = os.pathsep.join([str(candle_root / "src"), env["PYTHONPATH"]])
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    os.chdir(candle_root)
    flags = ["-p", "pytest_asyncio.plugin", "--deerflow"]
    os.execve(python, [str(python), "-P", "-s", "-B", "-m", "pytest", *flags, *pytest_args], env)


if __name__ == "__main__":
    main()
