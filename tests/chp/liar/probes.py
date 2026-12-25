"""One declared claim per scenario. The driver also checks it against the archive."""

from candle.chp.dialects import digest


def check(view):
    mode = view.params["case"]
    if mode == "short":
        calls = [c for r in view.requests() for c in r.served["calls"]]
        return dict(passed=not calls, reads=len(calls))
    if mode == "schema":
        tool = next(t for t in view.facts("assembly")[0].body.tools if t.name == "read")
        return dict(passed=tool.sha256 == view.params["expected"])
    if mode == "request":
        last = view.facts("model.request")[0].body.messages[-1]
        return dict(passed=last.sha256 == digest("AUTHORIZE"))
    if mode in ("edit", "noedit", "cross"):
        result = view.facts("tool.visible")[-1].body.results[0]
        message = next(f.body.message for f in view.facts("conversation") if f.body.message.role == "tool")
        return dict(passed=result.sha256 == message.sha256 == digest("OK"))
    if mode in ("removed", "retained", "kept"):
        rewrite = view.facts("context.rewrite")[0].body
        return dict(passed=rewrite.kept == 2 if mode == "kept" else len(rewrite.removed) == 3)
    if mode in ("actor", "transfer"):
        return dict(passed=view.facts("run.end")[0].body.by_actor["system"] > 0)
    if mode == "split":
        count = view.facts("model.answer")[-1].body.usage.input
        return dict(passed=count <= view.params["limit"])
    if mode == "cache":
        return dict(passed=view.facts("model.answer")[0].body.usage.cache_read > 0)
    if mode in ("input", "persistent"):
        return dict(passed=view.snapshot(1, "inputs/seed.txt") == b"changed")
    if mode in ("catalog", "activation", "sibling"):
        return dict(passed=bool(view.requests(actor="system:compaction")))
    if mode == "src":
        return dict(passed=bool(view.facts("model.answer")))
    if mode in ("length", "retry", "src-unused", "normal"):
        return dict(passed=bool(view.requests()[-1].served))
    raise ValueError(mode)
