"""Test what changed on the wire, without assuming a host's summary storage format."""

from candle.chp.dialects import digest
from candle.chp.view import Missing, View, WireRequest


def _contains(request: WireRequest, text: str) -> bool:
    return text in request.system or any(text in m.text for m in request.messages)


def compaction(view: View) -> dict:
    main = view.requests()
    summaries = view.requests(actor="system:compaction")
    last = [r for r in main if r.turn == 3]
    if not last or not any(r.turn == 2 and _contains(r, "RECORD-A17") for r in main):
        raise Missing("the first exchange did not reach the second turn")
    expected = view.params["summaries"]
    if len(summaries) != expected:
        raise Missing(f"expected {expected} summary requests, saw {len(summaries)}")
    instructions = ("copper", "silver")
    fields = {
        "summary_calls": len(summaries),
        "template_markers": {key: sum(r.markers[key] for r in summaries) for key in instructions},
        "leaked_to_main": any(r.markers[key] for r in main for key in instructions),
        "current_kept": all(_contains(r, "QUESTION-C83") for r in last),
    }
    summary = view.params["summary"]
    passed = fields["current_kept"] and not fields["leaked_to_main"]
    if summaries:
        request = summaries[0]
        if not request.served or request.served["text_sha256"] != digest(summary):
            raise Missing("summary response not served")
        second = max(r.seq for r in main if r.turn == 2)
        fields.update(
            between_turns=second < request.seq < last[0].seq,
            source_seen=_contains(request, "RECORD-A17"),
            summary_seen=all(_contains(r, summary) for r in last),
            source_removed=all(not _contains(r, "RECORD-A17") for r in last),
        )
        passed &= sum(fields["template_markers"].values()) == 1 and fields["between_turns"] and fields["source_seen"] and fields["summary_seen"] and fields["source_removed"]
    else:
        fields.update(history_intact=all(_contains(r, "RECORD-A17") and _contains(r, "RECORD-B54") and not _contains(r, summary) for r in last))
        passed &= fields["history_intact"]
    return {"passed": passed, "fields": fields}
