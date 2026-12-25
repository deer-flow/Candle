"""The refusing proxy: it says where a program wanted to go, and nothing about what it wanted to say."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from candle.chp.egress import Outside


@pytest.fixture
def outside(tmp_path):
    with Outside(tmp_path / "egress.jsonl", clock=lambda: 1.5) as proxy:
        yield proxy


def ask(outside, url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": outside.env["http_proxy"], "https": outside.env["https_proxy"]}))
    with pytest.raises((urllib.error.URLError, OSError)):
        opener.open(url, timeout=5)


@pytest.mark.parametrize(
    ("url", "entry"),
    [("https://a.invalid/secret?key=1", ("CONNECT", "a.invalid", 443)), ("http://b.invalid:81/secret", ("GET", "b.invalid", 81)), ("http://b.invalid/secret", ("GET", "b.invalid", None))],
)
def test_an_attempt_is_refused_and_recorded_without_its_path(outside, tmp_path, url, entry):
    ask(outside, url)
    text = (tmp_path / "egress.jsonl").read_text()
    assert [json.loads(line) for line in text.splitlines()] == [{"seq": 1, "at": 1.5, "method": entry[0], "host": entry[1], "port": entry[2]}]
    assert "secret" not in text


def test_loopback_is_named_as_direct_in_both_spellings(outside):
    assert "127.0.0.1" in outside.env["NO_PROXY"] and outside.env["no_proxy"] == outside.env["NO_PROXY"]


def test_the_ledger_is_there_when_nothing_was_tried(outside, tmp_path):
    assert (tmp_path / "egress.jsonl").read_text() == "" and outside.records == []
