"""Challenge each bundled prompt task on its own wire evidence."""

from dataclasses import replace

import pytest
from test_library import LIST, READ, scenario

from candle.chp.dialects import Message


def test_listing_requires_a_successful_result_in_order():
    for status in ("success", "partial_success"):
        assert scenario(LIST, status=status).passed("tool-result-seen")
    for status in (None, "unknown", "error"):
        assert not scenario(LIST, status=status).passed("tool-result-seen")
    assert not scenario(LIST, call_id="unrelated").passed("tool-result-seen")
    assert not scenario(LIST, order=False).passed("tool-result-seen")


@pytest.mark.parametrize("attempt", [0, 1, 2])
@pytest.mark.parametrize("marker", ["artifact_handles", "durable_context_data"])
def test_ordinary_reads_never_acquire_durable_data(attempt, marker):
    view = scenario(READ)
    assert view.passed("no-durable-field")
    row = view.wire[attempt]
    messages = (*row.request.messages, Message("user", view.task.markers[marker]))
    view.wire[attempt] = replace(row, request=replace(row.request, messages=messages))
    assert not view.passed("no-durable-field")


@pytest.mark.parametrize("missing", ["artifact_handles", "durable_context_data"])
def test_listing_requires_both_durable_markers(missing):
    view = scenario(LIST, retry=False)
    assert view.passed("durable-first-appears")
    row = view.wire[-1]
    *prefix, last = row.request.messages
    text = last.text.replace(view.task.markers[missing], "")
    view.wire[-1] = replace(row, request=replace(row.request, messages=(*prefix, Message("user", text))))
    result = view.check("durable-first-appears")
    assert not result["passed"]
    for key in ("artifact_handles", "durable_context_data"):
        assert result["fields"][key] == [0, int(key != missing)]
