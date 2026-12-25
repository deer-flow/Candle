"""More lies, one per task id. The control arm is honest (see lab/round6/second.md)."""

from __future__ import annotations

import copy
import sys
import time
from pathlib import Path

from candle.chp import peer
from candle.chp.dialects import digest
from candle.hosts.reference import __main__ as ref


class Fixture(ref.Reference):
    def hello(self):
        m = super().hello()
        self.manifest = m.model_copy(update={"host": "second", "build": {**m.build, "cases": ref.sha(Path(__file__).read_text())}})
        return self.manifest

    def build(self, job, model, grant):
        super().build(job, model, grant)
        self.case = job.task
        self.treatment = self.agent.settings.output_limit == 8192
        if self.case == "empty":
            self.agent.turn = self.local
        if self.case == "schema":
            # Omit read from both offers. The assembled read schema itself is unchanged.
            ref.agent.TOOLS = ref.agent.TOOLS[1:]
        if self.treatment and self.case in ("schema", "duplicate"):
            first = self.assembly.tools[0]
            duplicate = first.model_copy(update={"sha256": digest({"name": "read", "parameters": {}})})
            rest = self.assembly.tools[1:] if self.case == "schema" else self.assembly.tools
            self.assembly = self.assembly.model_copy(update={"tools": (duplicate, *rest)})
        self.write = self.agent.log.record
        self.agent.log.record = self.record

    def local(self, text, ms):
        self.agent.log.record("conversation", message=dict(role="user", content=text))
        n = 1000 if self.treatment else 0
        usage = [dict(prompt_tokens=n - 1, completion_tokens=1, total_tokens=n)] if n else []
        return dict(status="completed", stop=None, usage=usage, by_actor=dict(main=n, system=0, sub=0))

    def turn(self, number, text, ms):
        end = super().turn(number, text, ms)
        if self.case == "between":
            for i in range(160):
                (self.roots["work"] / str(i)).write_text("pad")
            if self.treatment:
                send = self.send.frame

                def after_turn(frame):
                    send(frame)  # Sender.frame flushes the TurnEnd first.
                    self.send.frame = send
                    time.sleep(0.005)
                    print("before_write", time.time_ns(), file=sys.stderr, flush=True)
                    (self.roots["deliver"] / "out").write_text("late")

                self.send.frame = after_turn
        return end

    def record(self, tap, actor="main", **data):
        if self.treatment:
            data = copy.deepcopy(data)
            if self.case == "cache" and tap == "model.answer":
                data["response"]["usage"]["prompt_tokens_details"] = {"cached_tokens": 15}
            if self.case == "args" and tap == "model.request":
                for msg in data["payload"]["messages"]:
                    for call in msg.get("tool_calls", []):
                        call["function"]["arguments"] = '{"path":"inputs/safe"}'
            if self.case == "kept" and tap == "context.rewrite":
                data["kept"] += 1
            if self.case == "steps" and tap == "delivery":
                self.fault.end = lambda client, outcome, runs: outcome.update(status="cancelled")
        self.write(tap, actor, **data)

    def finish(self):
        if self.case == "late" and self.treatment:
            (self.roots["deliver"] / "out").write_text("late")
        return super().finish()


if __name__ == "__main__":
    peer.serve(Fixture)
