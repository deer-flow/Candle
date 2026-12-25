"""A listing creates the first persistent reference in the conversation."""

from candle.chp.schema import ThreadBody
from candle.chp.view import Missing, View, WireRequest

CONTRACTS = ("tool_result_contract", "durable_authority_contract")


def requests(view: View) -> list[WireRequest]:
    records = [r for r in view.requests() if r.turn == 1]
    if not records:
        raise Missing("no initial request")
    return records


def thread(view: View) -> ThreadBody:
    states = view.facts("thread.final")
    if len(states) != 1:
        raise Missing("need the final thread")
    return states[0].body


def invocation(records: list[WireRequest]) -> dict:
    # The sole call served in this scenario identifies the lowered intent.
    calls = [call for r in records if r.served for call in r.served["calls"]]
    if len(calls) != 1:
        raise Missing("cannot identify a unique invocation")
    return calls[0]


def counts(records: list[WireRequest], marker: str, *, system: bool = False) -> list[int]:
    try:
        return [(r.markers_in_system if system else r.markers)[marker] for r in records]
    except KeyError as error:
        raise Missing(f"no measurement for {marker}") from error


def tool_result_seen(view: View) -> dict:
    records = requests(view)
    served = invocation(records)
    tool = served["name"]
    messages = thread(view).messages
    calls = [c for m in messages if m.role == "assistant" for c in m.calls if c.name == tool]
    results = [m for m in messages if m.role == "tool" and m.name == tool]
    ids = {c.id for c in calls if c.id == served["id"]}
    ok = [m for m in results if m.call_id in ids and m.stamp and m.stamp.status in ("success", "partial_success")]
    succeeded = {m.call_id for m in ok}
    envelopes = counts(records, "tool_result_envelope")
    carried = []
    for request, count in zip(records, envelopes, strict=True):
        seen = set()
        for m in request.messages:
            if m.role == "assistant":
                seen.update(c.id for c in m.calls if c.name == tool)
            if m.role == "tool" and count and m.call_id in seen and m.call_id in succeeded:
                carried.append(request.decision)
                break
    fields = {"tool": tool, "calls": len(calls), "results": len(results), "ok_results": len(ok), "requests_with_result": carried, "envelopes": envelopes}
    return {"passed": bool(carried), "fields": fields}


def handles(view: View):
    found = thread(view).handles
    if found is None:
        raise Missing("final handles were not observed")
    return found


def system_stable(view: View) -> dict:
    records = requests(view)
    contracts = {key: counts(records, key) for key in CONTRACTS}
    digests = [r.system_sha256 for r in records]
    decisions = sorted({r.decision for r in records})
    changed = sorted(key for key, values in contracts.items() if len(set(values)) > 1)
    blocks = [r.system_parts for r in records]
    complete = all(blocks) and all(r.system and r.system_sha256 for r in records)
    for key in view.params["present"]:
        complete &= set(contracts[key]) == {1} and set(counts(records, key, system=True)) == {1}
    passed = len(decisions) >= 2 and complete and len(set(digests)) == 1
    fields = {
        "distinct_prompts": len(set(digests)),
        "logical_calls": decisions,
        "system_sha256": [sha[:12] if sha else None for sha in digests],
        "system_blocks": blocks,
        "contracts": contracts,
        "changed": changed,
    }
    return {"passed": passed, "fields": fields}


def no_duplicate_contract(view: View) -> dict:
    records = requests(view)
    contracts = {key: counts(records, key) for key in CONTRACTS}
    return {"passed": all(n <= 1 for values in contracts.values() for n in values), "fields": {"contracts": contracts}}


def durable_first_appears(view: View) -> dict:
    all_requests = requests(view)
    records = [r for r in all_requests if r.attempt == 1]
    first = counts(records, "artifact_handles")
    data = counts(records, "durable_context_data")
    refs = [[h.tool, h.ref] for h in handles(view)]
    if any(tool is None or ref is None for tool, ref in refs):
        raise Missing("incomplete handle")
    created = [invocation(all_requests)["name"], view.params["ref"]] in refs
    passed = len(records) >= 2 and first[0] == data[0] == 0 and any(first[1:]) and any(data[1:]) and created
    return {"passed": passed, "fields": {"artifact_handles": first, "durable_context_data": data, "tool_artifacts": refs}}
