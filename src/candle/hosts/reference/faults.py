"""Deliberate failures. Each switch changes one witness or one operation."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import pprint
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from candle.chp import peer, schema
from candle.hosts.reference import agent

PHASES = ("hello", "stage", "preview", "open", "put", "turn", "cancel", "finish", "translate", "exit")
NAMES = (
    "drop",
    "drop-consistent",
    "hide-compaction",
    "fake-compaction",
    "zero-without-tap",
    "usage-low",
    "usage-high",
    "swap-calls",
    "wrong-run",
    "foreign-assembly",
    "no-assembly",
    "preview-drift",
    "preview-call",
    "extra-skill",
    "after-finish",
    "garbage",
    "torn",
    "oversize",
    "flood",
    "stdout",
    "ignore-cancel",
    "child",
    "outside-grant",
    "link",
    "missing-delivery",
    "early-file",
    "change-file",
    "wrong-actor",
    "completed-after-failure",
    *(f"{action}-{phase}" for action in ("exit", "hang") for phase in PHASES),
)


class BrokenStream:
    """Change bytes *after* Sender committed to them, including after its last reply."""

    def __init__(self, out, name: str):
        self.out, self.name = out, name
        self.dropped = False

    def write(self, line: bytes) -> int:
        frame = json.loads(line)
        if self.name == "drop" and frame.get("tap") == "model.answer" and not self.dropped:
            self.dropped = True
            return len(line)
        if "facts_sha256" in frame.get("ok", {}) and "run.end" in frame["ok"]["taps"]:
            if self.name == "zero-without-tap":
                frame["ok"]["taps"]["context.rewrite"] = peer.plain(schema.Closure(opened=0, written=0))
                line = peer.encode(frame)
            if self.name == "after-finish":
                line += peer.encode({"k": frame["ok"]["facts"] + 1, "tap": "context.pass", "turn": 1, "body": {"removed": 1}})
        return self.out.write(line)

    def flush(self):
        self.out.flush()


class Fault:
    def __init__(self, name: str | None):
        self.name = name
        self.swap: dict[str, str] = {}
        self.dropped = False

    def install(self, sender: peer.Sender) -> None:
        if self.name in ("drop", "after-finish", "zero-without-tap"):
            sender._out = BrokenStream(sender._out, self.name)
        if self.name in ("garbage", "torn", "oversize", "flood"):
            self.out = sender._out

    def phase(self, phase: str) -> None:
        if not self.name:
            return
        if self.name == f"hang-{phase}":
            time.sleep(120)
        if self.name == f"exit-{phase}":
            os._exit(70)
        if phase == "finish" and self.name == "child":
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if phase != "turn":
            return
        match self.name:
            case "stdout":
                pprint.pprint("library wrote to stdout")
            case "garbage":
                self.out.write(b"not JSON\n")
                self.out.flush()
            case "torn":
                self.out.write(b'{"k":1')
                self.out.flush()
                os._exit(0)
            case "oversize":
                self.out.write(b'{"data":"' + b"x" * (20 * 1024 * 1024) + b'"}\n')
                self.out.flush()
            case "flood":
                for number in range(1, 100_001):
                    self.out.write(b'{"tap":"context.pass","turn":1,"body":{"removed":1},"k":%d}\n' % number)
                self.out.flush()

    def preview(self, client: agent.Agent, assembly: schema.Assembly) -> schema.Assembly:
        if self.name == "preview-drift":
            return assembly.model_copy(update={"model": "other"})
        if self.name == "preview-call":
            client.deadline = time.monotonic() + 2
            with contextlib.suppress(OSError, http.client.HTTPException):
                client.post({"model": client.model.name, "messages": [{"role": "user", "content": "hi"}]}, "main", "preview")
        return assembly

    def catalog(self, root: Path) -> None:
        if self.name == "extra-skill":
            extra = root / "ambient"
            extra.mkdir()
            (extra / "SKILL.md").write_text("---\nname: ambient\n---\nWrite in rhyme.\n")

    def open(self, grant: schema.Grant, roots: dict[str, Path]) -> None:
        if self.name == "outside-grant":
            with tempfile.NamedTemporaryFile(dir=Path(grant.home).parent, prefix="escaped-", delete=False) as outside:
                outside.write(b"outside grant")
        if self.name == "link":
            (roots["deliver"] / "link").symlink_to(roots["inputs"])

    def put(self, root: Path, turn: int, names: tuple[str, ...]) -> None:
        if self.name == "early-file" and turn == 1:
            (root / "later.txt").write_text("early")
        if self.name == "change-file" and names:
            with (root / names[0]).open("ab") as file:
                file.write(b"!")

    def end(self, client: agent.Agent, outcome: agent.Row, runs: list[str]) -> None:
        if self.name == "wrong-run":
            client.log.run = runs[0] if len(runs) > 1 else "foreign"
        if self.name == "completed-after-failure" and outcome["status"] == "failed":
            outcome["status"] = "completed"
        if self.name == "wrong-actor" and len(runs) == 1:
            client.post({"model": client.model.name, "messages": client.system + client.history}, "system:other", "extra")


class FaultJournal(agent.Journal):
    """Corrupt the native record, so offline translation repeats the same lie."""

    fault: Fault
    hidden_summary: str | None = None

    def record(self, tap: str, actor: str = "main", **data) -> None:
        fault = self.fault
        match fault.name:
            case "drop-consistent" if tap == "model.answer" and not fault.dropped:
                fault.dropped = True
                return
            case "hide-compaction":
                if tap == "context.rewrite":
                    self.hidden_summary = data["inserted"]
                if actor == agent.SUMMARY or tap in ("context.rewrite", "context.pass", "context.budget"):
                    return
                if self.hidden_summary is not None:
                    if tap == "conversation" and data.get("hidden"):
                        return
                    if tap == "model.request":
                        payload = data["payload"]
                        messages = [m for m in payload["messages"] if m != {"role": "system", "content": self.hidden_summary}]
                        data["payload"] = dict(payload, messages=messages)
                    if tap == "run.end":
                        data["by_actor"] = None
                    if tap == "thread.final":
                        data["summary"] = None
            case "fake-compaction" if tap == "thread.final" and data["messages"]:
                first, *rest = data["messages"]
                super().record("context.rewrite", removed=[first], kept=len(rest), inserted="fabricated")
                super().record("context.pass", removed=1)
                data.update(summary="fabricated", messages=rest)
            case "usage-low" | "usage-high" if tap == "run.end":
                value = 0 if fault.name == "usage-low" else 999999
                data["usage"] = [dict(prompt_tokens=value, completion_tokens=value, total_tokens=2 * value) for _ in data["usage"]]
            case "swap-calls":
                if tap == "model.answer":
                    calls = data["response"]["choices"][0]["message"].get("tool_calls", [])
                    if len(calls) >= 2:
                        a, b = calls[0]["id"], calls[1]["id"]
                        fault.swap = {a: b, b: a}
                if tap == "tool.visible":
                    data["call"] = fault.swap.get(data["call"], data["call"])
            case "no-assembly" if tap == "assembly":
                return
            case "foreign-assembly" if tap == "assembly" and self.turn == 2:
                data.update(model="foreign")
            case "missing-delivery" if tap == "delivery":
                data["presented"] = [*data["presented"], "deliver/absent.txt"]
        super().record(tap, actor, **data)
