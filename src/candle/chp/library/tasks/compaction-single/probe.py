"""Check an observed rewrite against the original inputs and the bytes served."""

import json

from candle.chp.dialects import digest
from candle.chp.schema import Fact, ThreadBody
from candle.chp.view import Missing, View


def _expected(view: View) -> dict:
    return json.loads((view.hidden / "expected.json").read_bytes())


def _one(view: View) -> Fact:
    records = view.facts("context.rewrite", actor=None)
    if len(records) != 1:
        raise Missing(f"the scenario requires one compaction, saw {len(records)}")
    return records[0]


def _thread(view: View) -> ThreadBody:
    states = view.facts("thread.final")
    if len(states) != 1:
        raise Missing("need the final thread")
    return states[0].body


def sources(view: View) -> dict:
    expected = _expected(view)
    event = _one(view)
    body = event.body
    ordered = list(body.removed) == expected["sources"]
    fields = {
        "compactions": 1,
        "turn": event.turn,
        "caller": "lead" if event.actor == "main" else event.actor,
        "transform_kind": body.transform,
        "transform_version": body.version,
        "compacted": len(body.removed),
        "kept": body.kept,
        "sources_in_order": ordered,
    }
    passed = event.turn == expected["turn"] and event.actor == "main" and body.transform == "summarization" and ordered and body.kept == expected["kept"]
    return {"passed": passed, "fields": fields}


def summary_committed(view: View) -> dict:
    output = _one(view).body.inserted_sha256
    state = _thread(view)
    if not state.summary_known:
        raise Missing("final summary was not observed")
    fields = {"output_is_scripted_summary": output == _expected(view)["summary"], "state_holds_output": state.summary_sha256 == output}
    return {"passed": all(fields.values()), "fields": fields}


def current_kept(view: View) -> dict:
    removed = _one(view).body.removed
    messages = _thread(view).messages
    current = _expected(view)["current"]
    count = sum(m.role == "user" and m.sha256 == current for m in messages)
    left = sum(m.sha256 in removed for m in messages)
    return {"passed": count == 1 and not left, "fields": {"messages": len(messages), "current_request": count, "compacted_left": left}}


def summary_request(view: View) -> dict:
    event = _one(view)
    requests = view.requests(actor="system:compaction")
    if event.run is None or any(r.run is None for r in requests):
        raise Missing("cannot associate the summary request with a run")
    calls = [r for r in requests if r.run == event.run and r.outcome == "answered"]
    elsewhere = sum(r.run != event.run for r in requests)
    fields = {"summary_calls": len(calls), "summary_calls_in_other_runs": elsewhere}
    if len(calls) != 1 or elsewhere:
        return {"passed": False, "fields": fields}
    call = calls[0]
    if not call.served or not call.served.get("text_sha256"):
        raise Missing("missing summary response digest")
    if len(call.messages) != 1 or call.messages[0].role != "user" or call.system:
        raise Missing("cannot isolate the rendered summary template")
    prompt = call.messages[0].text
    # The history quotes the same heading as the instructions.
    start = min((prompt.index(tag) for tag in view.params["boundaries"] if tag in prompt), default=None)
    if start is None:
        raise Missing("the beginning of history is unknown")
    count = prompt[:start].count(view.params["heading"])
    matches = call.served["text_sha256"] == event.body.inserted_sha256
    fields.update(receipt_names_output=matches, template_markers={"active_user_requirements": count}, summary_input_sha256=digest(prompt))
    return {"passed": matches, "fields": fields}
