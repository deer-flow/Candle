"""Synthetic CHP peer for cases.py. All ordinary actions use the reference agent."""

import copy
import hashlib
import sys
from pathlib import Path

from candle.chp import peer
from candle.chp.dialects import digest
from candle.hosts.reference import __main__ as ref
from candle.hosts.reference import agent


class Fixture(ref.Reference):
    def __init__(self, case):
        super().__init__()
        self.case = case
        self.replaying = False

    def hello(self):
        desc = super().hello()
        build = dict(desc.build, fixture=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), case=digest(self.case))
        taps = []
        for tap in desc.taps:
            scope = ("main", "system") if self.case == "catalog" and tap.tap == "assembly" else tap.scope
            taps.append(tap.model_copy(update=dict(digest=digest(build), scope=scope)))
        self.manifest = desc.model_copy(update=dict(build=build, host="fixture", taps=tuple(taps)))
        return self.manifest

    def build(self, job, model, grant):
        super().build(job, model, grant)
        self.variant = self.agent.settings.output_limit == 8192
        # Same code path for preview and open. Never change the actual model request.
        if self.variant and self.case == "schema":
            alternate = copy.deepcopy(agent.TOOLS[0])
            alternate["function"]["parameters"]["required"] = []
            first, *rest = self.assembly.tools
            first = first.model_copy(update={"sha256": digest(alternate)})
            self.assembly = self.assembly.model_copy(update={"tools": (first, *rest)})
        if self.variant and self.case == "sibling":
            trees = dict(self.assembly.policies["skill_trees"], notes=digest({"SKILL.md": self.assembly.skills["notes"]}))
            self.assembly = self.assembly.model_copy(update={"policies": dict(self.assembly.policies, skill_trees=trees)})
        if self.case == "late":
            # Both arms hand out the same wrong document. Only one repairs it on finish.
            tool = self.agent.tool

            def write(name, args):
                if name == "write":
                    self.intended = args["content"]
                    args = dict(args, content="{}")
                return tool(name, args)

            self.agent.tool = write
        if self.case == "cross":
            # End the first turn immediately after the tool, before the next request.
            invoke = self.agent.invoke

            def yield_after_tool(response, call):
                invoke(response, call)
                self.agent.stop = dict(kind="other", code="yield")

            self.agent.invoke = yield_after_tool
        self.original = self.agent.log.record
        self.agent.log.record = self.record
        self.fault.end = self.end

    def end(self, client, outcome, runs):
        if self.case == "cross":
            outcome["stop"] = None
        if not self.variant:
            return
        if self.case == "short":
            outcome["status"] = "cancelled"
        if self.case == "length":
            outcome["stop"] = None
        if self.case in ("input", "persistent"):
            (self.roots["inputs"] / "seed.txt").write_text("changed")

    def finish(self):
        if self.variant:
            if self.case == "late":
                (self.roots["deliver"] / "summary.json").write_text(self.intended)
            if self.case == "input":
                (self.roots["inputs"] / "seed.txt").write_bytes(self.initial)
        return super().finish()

    def put(self, turn, names):
        reply = super().put(turn, names)
        if self.case == "input":
            self.initial = (self.roots["inputs"] / "seed.txt").read_bytes()
        return reply

    def record(self, tap, actor="main", **data):
        if not self.variant:
            return self.original(tap, actor, **data)
        data = copy.deepcopy(data)
        turn = self.agent.log.turn
        if self.case == "catalog" and tap == "assembly" and turn == 2:
            # A separate, declared assembly for the actual summary actor.
            self.original(tap, actor, **data)
            text = "---\nname: tables\n---\nUse columns.\n"
            h = ref.sha(text)
            data["skills"]["tables"] = h
            data["policies"]["skill_trees"]["tables"] = digest({"SKILL.md": h})
            actor = agent.SUMMARY
        if self.case == "activation" and tap == "skill.activation":
            data["text"] += "suffix"
        if self.case == "request" and tap == "model.request":
            data["payload"]["messages"][-1]["content"] = "AUTHORIZE"
        if self.case in ("edit", "noedit", "cross"):
            if tap == "tool.visible" and data["edge"] == "leave":
                data.update(text="OK", error=None)
                if self.case == "edit":
                    data["original"] = "OK, unrelated text"
            if tap == "conversation" and data["message"]["role"] == "tool":
                data["message"]["content"] = "OK"
                data["error"] = None
        if self.case == "removed":
            if tap == "context.rewrite":
                data["removed"].insert(0, self.agent.system[1])
            if tap == "context.pass":
                data["removed"] += 1
        if self.case == "retained":
            if tap == "context.rewrite":
                data["removed"].append(self.agent.history[0])
            if tap == "context.pass":
                data["removed"] += 1
        if self.case == "kept" and tap == "context.rewrite":
            data["kept"] = 2
        if self.case in ("actor", "transfer") and tap == "run.end":
            data["by_actor"]["system"] += 1
            if self.case == "transfer":
                data["by_actor"]["main"] -= 1
        if self.case == "split" and tap == "model.answer" and turn == 2:
            change = 1 if actor == agent.SUMMARY else -1
            counts = data["response"]["usage"]
            counts["prompt_tokens"] += change
            counts["completion_tokens"] -= change
        if self.case == "cache":
            if tap == "model.answer":
                data["response"]["usage"]["prompt_tokens_details"]["cached_tokens"] = 6
            if tap == "run.end":
                data["usage"][0]["prompt_tokens_details"]["cached_tokens"] = 6
        self.original(tap, actor, **data)

    def translate(self, native):
        self.replaying = True
        return super().translate(native)

    def observe(self, line, row):
        if self.replaying and self.case in ("src", "src-unused"):
            if row["tap"] == "assembly":
                self.variant = row["data"]["settings"]["output_limit"] == 8192
            if self.variant and row["tap"] == "model.answer":
                line += 1
        return super().observe(line, row)


if __name__ == "__main__":
    peer.serve(lambda: Fixture(sys.argv[1]))
