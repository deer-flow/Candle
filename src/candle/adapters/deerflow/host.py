"""Boundary between a Candle installation and a trusted local DeerFlow checkout."""

from __future__ import annotations

import os
from pathlib import Path
from typing import NoReturn

from ...core.repository import HOST_ENV, ROOT, host_imports, run_git


def host_environment(root: Path) -> tuple[Path, dict[str, str]]:
    """Use the target's locked environment. Never load paths from an experiment or archive."""
    root = root.expanduser().resolve()
    backend = root / "backend"
    required = ("app/gateway/app.py", "packages/harness/deerflow/__init__.py", "packages/extension-api/deerflow_extension_api/__init__.py", "pyproject.toml", "uv.lock")
    if not (root / ".git").exists() or any(not (backend / item).is_file() for item in required):
        raise ValueError("expected the root of a DeerFlow Git checkout with backend/app and backend/packages")
    if Path(os.fsdecode(run_git(root, "rev-parse", "--show-toplevel").strip())).resolve() != root:
        raise ValueError("DeerFlow root must match its Git checkout")
    python = backend / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise ValueError("prepare the trusted DeerFlow checkout first with uv sync --locked --group dev in backend/")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GIT_"))}
    env.update({HOST_ENV: str(root), "PYTHONPATH": host_imports(backend), "VIRTUAL_ENV": str(python.parent.parent)})
    return python, env


def launch(root: Path, argv: list[str]) -> NoReturn:
    python, env = host_environment(root)
    os.execve(python, [str(python), "-P", "-s", "-B", str(ROOT / "_bootstrap.py"), "cli", *argv], env)


def normalize_upload(name: str) -> str:
    from deerflow.uploads.manager import normalize_filename

    return normalize_filename(name)


def config_fields() -> frozenset[str]:
    from deerflow.config.app_config import AppConfig

    return frozenset(AppConfig.model_fields)
