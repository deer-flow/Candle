"""A confirmed zero requires reconciled rewrites and a known final state."""

import json

from candle.chp.schema import ThreadBody
from candle.chp.view import Missing, View


def _zero(view: View) -> None:
    if view.count("context.rewrite", actor=None):
        raise Missing("the scenario requires zero compactions")


def _thread(view: View) -> ThreadBody:
    _zero(view)
    states = view.facts("thread.final")
    if len(states) != 1:
        raise Missing("need the final thread")
    return states[0].body


def no_compaction(view: View) -> dict:
    state = _thread(view)
    if not state.summary_known:
        raise Missing("final summary was not observed")
    present = state.summary_sha256 is not None
    return {"passed": not present, "fields": {"compactions": 0, "state_holds_summary": present}}


def history_intact(view: View) -> dict:
    expected = json.loads((view.hidden / "expected.json").read_bytes())["turns"]
    humans = [m.sha256 for m in _thread(view).messages if m.role == "user"]
    ordered = [sha for sha in humans if sha in expected] == expected
    return {"passed": ordered, "fields": {"human_messages": len(humans), "requests_in_order": ordered}}


def no_summary_call(view: View) -> dict:
    _zero(view)
    calls = len(view.requests(actor="system:compaction"))
    results = view.count("context.pass", actor=None)
    return {"passed": not calls and not results, "fields": {"summary_calls": calls, "summary_results": results}}
