"""Paired archives without a socket: the real relay reads its provider's answer from memory.

From the second attack (lab/round6/second.md). In each case the control arm is honest and the treatment says something else, or says it in another form.
"""

from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from exchange import COMPACT, MAIN, SUMMARY, USER, Exchange, make_plan, manifest, message

from candle.adapters.deerflow.tool_facts import tool_result_facts
from candle.chp import archive, endpoint, grade, plan, seal
from candle.chp import records as r
from candle.chp import schema as s
from candle.chp.dialects import canonical, digest
from candle.hosts.deerflow import translate as deer
from candle.hosts.reference import __main__ as ref

MODEL = r.Upstream(url="http://127.0.0.1:1/v1", model="offline", dialect="openai.chat", key="FIXTURE")
SPEC = endpoint.Script(((),))
WIRE = r.Need(tap="model.wire", level="independent")
TOOLS = r.Need(tap="conversation", level="reconciled", fields=("message",))
CHARGE = r.Need(tap="model.answer", fields=("usage",), level="independent")
REWRITE = r.Need(tap="context.rewrite", level="reconciled")
END = r.Need(tap="run.end", level="reconciled", fields=("stop",))
FIRST = 'v.facts("conversation")[1].body.message.sha256 == digest("YES")'
COPIED = 'v.requests(actor="system:compaction")[0].messages[-1].text == "YES"'
CASES = {
    "edit": ((TOOLS,), FIRST),
    "noedit": ((TOOLS,), FIRST),
    "copy": ((TOOLS, WIRE), COPIED),
    "nocopy": ((TOOLS, WIRE), COPIED),
    "actors": ((CHARGE,), 'v.facts("model.answer", actor="system:search")[0].body.usage.input < 8'),
    "partial": ((CHARGE,), 'v.facts("model.answer")[0].body.usage.input < 8'),
    "aux": ((END,), 'v.facts("run.end")[0].body.stop is None'),
    "length": ((END,), 'v.facts("run.end")[0].body.stop is None'),
    "ids": ((WIRE,), 'v.requests()[-1].messages[-1].call_id == "c2"'),
    "parts": ((TOOLS,), 'v.count("conversation") == 2'),
    "mcp": ((TOOLS,), 'v.count("conversation") == 2'),
    "blocks": ((TOOLS,), 'v.count("conversation") == 2'),
    "order": ((REWRITE,), 'v.facts("context.rewrite")[0].body.removed[1:] == tuple(map(digest, "ACB"))'),
    "first": ((REWRITE,), 'digest("policy") in v.facts("context.rewrite")[0].body.removed'),
    "retry": ((WIRE,), "bool(v.requests()[-1].served)"),
}


def freeze(root, name):
    needs, test = CASES[name]
    scopes = COMPACT if name in ("order", "first", "copy", "nocopy") else {}
    if name in ("blocks", "mcp", "order"):
        scopes = scopes | {"tool.visible": MAIN} | ({} if name == "order" else {"model.request": MAIN})
    p, _ = make_plan(manifest(scopes), SPEC, needs[0])
    task = p.tasks["sample"]
    check = task.checks[0].model_copy(update={"needs": needs})
    task = task.model_copy(update={"checks": (check,)})
    probe = f"from candle.chp.dialects import digest\ndef seen(v):\n    return dict(passed={test})\n".encode()
    key = "tasks/sample/probe.py"
    staged = {key: archive.sha(probe)}
    cells = tuple(c.model_copy(update={"job": c.job.model_copy(update={"script": ()}), "preview": c.preview.model_copy(update={"calls": (), "summary": bool(scopes)})}) for c in p.cells)
    selected, unmet = plan.resolve_needs({"sample": task}, p.manifest, "setting")
    frozen = p.model_copy(
        update=dict(
            source="live", cells=cells, tasks={"sample": task}, selected=selected, unmet=unmet, experiment=p.experiment.model_copy(update={"model": MODEL}), staged=staged, grader_sha256={"sample": grade.grader_digest(task, {}, staged)}
        )
    )
    (root / "staged" / key).parent.mkdir(parents=True)
    (root / "staged" / key).write_bytes(probe)
    seal.write(root / "plan.json", frozen)
    (root / "plan.sha256").write_text(frozen.sha256 + "\n")
    return frozen


def tool(text, call="c"):
    return {"role": "tool", "content": text, "tool_call_id": call}


class Arm(Exchange):
    def __init__(self, root, frozen, index):
        super().__init__(root, frozen, index, SPEC)
        self.ep = endpoint.Endpoint(None, self.path / "wire.jsonl", self.path / "bodies", clock=lambda: 0.001, upstream=MODEL, values={"FIXTURE": "only-in-memory"})
        self.ep.open_turn(1)
        self.variant = bool(index)
        self.stop = None

    def emit(self, tap, body, actor="main"):
        if tap == "run.end" and self.stop:
            body = body.model_copy(update={"stop": self.stop})
        super().emit(tap, body, actor)

    def say(self, history, *, actor="main", ids=(), finish=None, text=None, sent=(8, 2), told=None, torn=False, stamp=None):
        i = len(self.ep.records) + 1
        call = stamp or f"d{i}"
        reply = dict(role="assistant", content=text if text is not None else (None if ids else "done"))
        if ids:
            reply["tool_calls"] = [dict(id=x, type="function", function=dict(name="mark_done", arguments="{}")) for x in ids]
        response = dict(id=f"resp{i}", model="offline", usage=dict(prompt_tokens=sent[0], completion_tokens=sent[1], total_tokens=sum(sent)), choices=[dict(message=reply, finish_reason=finish or ("tool_calls" if ids else "stop"))])
        raw = canonical(response).encode()
        if torn:
            raw = raw[:-1]
        stub = MagicMock(status=200, length=len(raw))
        stub.__enter__.return_value = stub
        stub.read = io.BytesIO(raw).read
        stub.getheaders.return_value = []
        stub.getheader.side_effect = lambda key, default=None: "application/json" if key == "Content-Type" else default
        body = canonical(dict(model="scripted", messages=history, tools=[dict(type="function", function=dict(name="mark_done", parameters={}))])).encode()
        with patch("candle.chp.relay.http.client.HTTPConnection") as client:
            client.return_value.getresponse.return_value = stub
            status, _, answer = self.ep.serve("/v1/chat/completions", {"x-chp-call": call, "x-chp-actor": actor}, body)
        if torn:
            assert status == 502 and self.ep.records[-1]["unsettled"]
            return
        assert status == 200 and json.loads(answer) == response
        usage = self.ep.records[-1]["served"]["usage"]
        self.usage.update(usage)
        self.by_actor[actor.split(":")[0]] += usage["total_tokens"]
        msg = ref.message(reply, id=response["id"])
        self.emit("model.answer", s.AnswerBody(message=msg, call=call, usage=told or ref.usage([response["usage"]])), actor)
        return reply, msg

    def requested(self, call, n, *messages):
        self.emit("model.request", s.RequestBody(call=call, n=n, attempt=1, messages=messages, tools=("mark_done",)))

    def result(self, text, call="c", source=None, ident=None):
        edits = (s.Edit(kind="format", source_sha256=digest(source)),) if source else ()
        m = deer.message(dict(type="tool", content=text, id=ident, tool_call_id=call, name="mark_done"))
        m = m.model_copy(update={"edits": edits})
        self.emit("conversation", s.ConversationBody(message=m))
        return m

    def end(self, final=None):
        if self.stop:
            frame = self.sender.frame

            def with_stop(row):
                if row.get("q") == 4 and "ok" in row:
                    row["ok"]["stop"] = self.stop.model_dump()
                frame(row)

            self.sender.frame = with_stop
            # Exchange.end normally constructs a stop-free TurnRecord. Mirror the TurnEnd above.
            shapes = SimpleNamespace(**vars(r))
            shapes.TurnRecord = lambda **kw: r.TurnRecord(stop=self.stop, **kw)
            with patch("exchange.r", shapes):
                return super().end(final)
        return super().end(final)

    def rewrite(self, removed, kept=1):
        self.emit("context.rewrite", s.RewriteBody(transform="summary", version="1", removed=tuple(removed), kept=kept, inserted_sha256=digest("short")))
        self.emit("context.pass", s.PassBody(removed=len(removed), calls=1))

    def finish_compact(self):
        _, last = self.say([dict(role="system", content="short"), USER])
        return self.end(s.ThreadBody(summary_known=True, summary_sha256=digest("short"), messages=(message("user", "go", id="u"), last)))

    def play(self, name):
        b = self.variant
        if name in ("edit", "noedit", "copy", "nocopy"):
            a, issued = self.say([USER], ids=["c"])
            original = self.result("YES" if b and name in ("edit", "noedit") else "NO", ident="t1")
            history = [USER, a, tool("NO")]
            if name in ("copy", "nocopy"):
                self.say([USER, a, tool("YES" if b else "NO")], actor=SUMMARY, text="short")
                self.rewrite([issued.sha256, original.sha256])
                history = [dict(role="system", content="short"), USER]
            call = "c" if name in ("edit", "copy") else "different"
            a2, second = self.say(history, ids=[call])
            result = self.result("YES", call, source="NO" if name in ("edit", "noedit") else None, ident="t2")
            _, last = self.say([*history, a2, tool("YES", call)])
            if name in ("copy", "nocopy"):
                return self.end(s.ThreadBody(summary_known=True, summary_sha256=digest("short"), messages=(message("user", "go", id="u"), second, result, last)))
        elif name == "actors":
            self.say([USER])
            self.say([USER], actor="system:search", told=s.Usage(input=7, output=3, total=10) if b else None)
            self.say([USER], actor="system:rank", told=s.Usage(input=9, output=1, total=10) if b else None)
        elif name == "partial":
            self.say([USER], told=s.Usage(input=1, output=2, total=3) if b else None)
            self.say([USER], told=s.Usage(output=2, total=17) if b else None)
        elif name in ("length", "aux"):
            if name == "aux":
                self.say([USER])
            self.say([USER], actor="system:review" if name == "aux" else "main", finish="length", text="part")
            if not b:
                self.stop = s.Stop(kind="limit", code="length")
        elif name == "ids":
            call = "c2" if b else "c1"
            a, _ = self.say([USER], ids=[call])
            self.result("ok", call)
            self.say([USER, a, tool("ok", call)])
        elif name in ("parts", "mcp", "blocks"):
            if name != "parts":
                self.requested("d1", 1, message("user", "go", id="u"))
            a, issued = self.say([USER], ids=["c"])
            note = "[The tool completed without returning any text content.]"
            parts = [dict(type="text", text=note)]
            stored = [] if name == "mcp" and b else parts if name == "blocks" and b else note
            if name != "parts":
                native = SimpleNamespace(type="tool", content=stored, id="out", name="mark_done", tool_call_id="c", additional_kwargs={}, status="success")
                identity = dict(response_id=issued.id, tool_call_id="c", attempt=1)
                self.emit("tool.visible", deer._tool(dict(tool=identity)))
                facts = tool_result_facts(native).model_dump(mode="json")
                said, sources = deer._blocks([dict(type="tool", id="out", content=stored)])
                leave = deer._tool(dict(tool=identity, facts=facts))
                self.emit("tool.visible", leave.model_copy(update={"results": deer._named(leave.results, said)}))
            self.result(stored, ident="out")
            sent = tool(parts if b else note)
            if name != "parts":
                shown = deer.message(dict(type="tool", content=sent["content"], id="out", tool_call_id="c", name="mark_done"))
                self.requested("d2", 2, message("user", "go", id="u"), issued, deer._compatible(shown, sources))
            self.say([USER, a, sent])
        elif name == "order":
            a, issued = self.say([USER], ids=list("ABC"))
            for key in "ABC":
                self.emit("tool.visible", s.ToolBody(edge="enter", response=issued.id, call=key, attempt=1))
            for key in "CBA":
                self.emit("tool.visible", s.ToolBody(edge="leave", response=issued.id, call=key, attempt=1, outcome="returned", results=(message("tool", key, call_id=key),)))
                self.result(key, key)
            history = [USER, a, *(tool(k, k) for k in "CBA")]
            self.say(history, actor=SUMMARY, text="short")
            self.rewrite([issued.sha256, *map(digest, "ACB" if b else "CBA")])
            return self.finish_compact()
        elif name == "first":
            fixed = dict(role="system", content="policy")
            for key in ("policy", "old"):
                self.emit("conversation", s.ConversationBody(message=message("system", key, hidden=True)))
            self.say([fixed, dict(role="system", content="old"), USER], actor=SUMMARY, text="short")
            self.rewrite([digest("old")] if not b else [digest("policy"), digest("old")], kept=1 if b else 2)
            _, last = self.say([fixed, dict(role="system", content="short"), USER])
            return self.end(s.ThreadBody(summary_known=True, summary_sha256=digest("short"), messages=(message("user", "go", id="u"), last)))
        elif name == "retry":
            if b:
                self.say([USER], torn=True, stamp="again")
            self.say([USER], stamp="again")
        else:
            raise ValueError(name)
        return self.end()


def play(root, name):
    frozen = freeze(root, name)
    trials = [Arm(root, frozen, i).play(name) for i in (0, 1)]
    return trials, grade.grade(root)
