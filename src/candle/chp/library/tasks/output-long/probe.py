"""Measure the contents of the first result the model received."""

from hashlib import sha256

from candle.chp.view import Missing, View


def visible(view: View) -> dict:
    data = view.file("inputs/records.txt")
    if not data or sha256(data).hexdigest() != view.params["sha256"]:
        raise Missing("the input file changed")
    source = data.decode("ascii").rstrip("\n")
    requests = view.requests()
    calls = [(r.seq, call["id"]) for r in requests if r.served for call in r.served["calls"]]
    if len(calls) != 1:
        raise Missing("expected one file read")
    issued, call_id = calls[0]
    follow = next((r for r in requests if r.seq > issued), None)
    if follow is None:
        raise Missing("no follow-up request")
    outputs = [m.text for m in follow.messages if m.role == "tool" and m.call_id == call_id]
    if len(outputs) != 1:
        raise Missing("no unique result for the file read")
    result = outputs[0]
    words = source.split()
    seen = [word for word in words if word in result]
    fields = {
        "source_records": len(words),
        "visible_records": len(seen),
        "first": words[0] in result,
        "middle": words[len(words) // 2] in result,
        "last": words[-1] in result,
        "complete": source in result,
    }
    if not seen:
        raise Missing("the result contains no record from this file")
    return {"passed": fields["complete"], "fields": fields}
