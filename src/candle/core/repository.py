"""Package data and the separate, explicitly selected Git repository under test."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST_ENV = "CANDLE_DEERFLOW_ROOT"


def host_configured() -> bool:
    return bool(os.environ.get(HOST_ENV))


def backend_dir() -> Path:
    """Only execution needs a target. Reading an archive never resolves a checkout."""
    root = os.environ.get(HOST_ENV)
    if not root:
        raise ValueError("provide --deerflow-root or set CANDLE_DEERFLOW_ROOT")
    return Path(root).expanduser().resolve() / "backend"


def host_imports(backend: Path, subject: Path | None = None) -> str:
    """Select the target before editable installs, without inheriting the caller's PYTHONPATH."""
    return os.pathsep.join(map(str, (subject or backend / "packages/harness", backend / "packages/extension-api", backend)))


def git_env() -> dict[str, str]:
    # Hooks can export GIT_DIR, GIT_INDEX_FILE etc. to a command targeting a different checkout.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if sys.platform == "darwin":
        # /usr/bin/git invokes xcrun. Keep its toolchain cache out of trial-specific temporary directories.
        env.pop("TMPDIR", None)
    return {**env, "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_OPTIONAL_LOCKS": "0"}


def run_git(cwd: Path, *args: str, data: bytes | None = None) -> bytes:
    env = git_env()
    if args[0] == "apply":
        env["GIT_CEILING_DIRECTORIES"] = str(cwd.parent.resolve())
    result = subprocess.run(["git", *args], cwd=cwd, input=data, env=env, capture_output=True)
    if result.returncode:
        raise ValueError("source patch cannot apply" if args[0] == "apply" else "missing local Git revision")
    return result.stdout


def checkout_revision() -> str:
    return run_git(backend_dir(), "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
