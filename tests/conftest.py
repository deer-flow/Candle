"""Host tests use the selected checkout's interpreter, even when Candle has its own venv."""

from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption("--deerflow", action="store_true", help="Include the adapter and Gateway suites (use scripts/test_deerflow.py)")


def pytest_ignore_collect(collection_path: Path, config):
    if collection_path.name == "test_bench_agent_tasks_run.py" and not config.getoption("--deerflow"):
        return True
    return None


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--deerflow"):
        reason = pytest.mark.skip(reason="requires the DeerFlow adapter test environment")
        for item in items:
            if item.get_closest_marker("deerflow"):
                item.add_marker(reason)
