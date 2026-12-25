"""Run the chat agent as a CHP peer. Live and offline facts share one decoder."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import uuid
from dataclasses import asdict
from pathlib import Path

from candle.chp import dialects, peer, seal
from candle.chp import schema as s
from candle.chp.dialects import canonical, content_digest, digest
from candle.hosts.reference import agent, faults
from candle.hosts.reference.agent import Row, Settings

JOURNAL = "journal.jsonl"
INTENTS = {"file.read": "read", "file.write": "write", "file.list": "list", "deliver": "present"}
LEVERS = {"context.compaction.prompt": "prompt", "context.compaction.at_messages": "at_messages", "tools.output_limit": "output_limit"}
UNITS = {"context.compaction.at_messages": "messages of the context", "tools.output_limit": "characters of any tool result"}
REVISIONS = {"notes": {"v1": "Use a short paragraph.", "v2": "Use a bulleted list."}, "tables": {"v1": "Use a header row.", "v2": "Use numbered columns."}}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def lower(intent: s.Intent) -> s.NativeCall:
    name = INTENTS.get(intent.intent)
    if not name:
        raise peer.Refused("unsupported", intent.intent)
    properties = next(tool["function"]["parameters"]["properties"] for tool in agent.TOOLS if tool["function"]["name"] == name)
    args = intent.args
    if args.keys() != properties.keys() or any(not isinstance(v, str) for k, v in args.items() if k != "paths"):
        raise peer.Refused("invalid", intent.intent)
    if name == "present" and (not isinstance(args["paths"], list) or not args["paths"] or not all(isinstance(p, str) for p in args["paths"])):
        raise peer.Refused("invalid", intent.intent)
    return s.NativeCall(name=name, args=args)


def settings(job: s.Job) -> Settings:
    if job.provisions or job.interaction != "interactive" or (job.steps and job.steps[0] != "decisions"):
        raise peer.Refused("unsupported", "expected an interactive job with an optional main decision limit")
    params = dict(job.settings.get("config", {}))
    if any(value for key, value in job.settings.items() if key != "config") or params.keys() - set(LEVERS.values()):
        raise peer.Refused("unsupported", "unknown common setting")
    if isinstance(job.change, s.Setting):
        change = job.change
        if change.section != "config" or len(change.path) != 1 or change.path[0] not in LEVERS.values():
            raise peer.Refused("unsupported", change.lever)
        if change.present:
            params[change.path[0]] = change.value
    elif not isinstance(job.change, s.SkillText):
        raise peer.Refused("unsupported", job.change.kind)
    if params.get("prompt", "") is None:
        del params["prompt"]  # Reset to the built-in instruction.
    for key, value in params.items():
        if not (isinstance(value, str) and value.strip() if key == "prompt" else type(value) is int and 0 < value < 2**63):
            raise peer.Refused("invalid", key)
    return Settings(**params, decisions=job.steps[1] if job.steps else None)


def describe(message: dialects.Message, **extra) -> s.Message:
    calls = tuple(s.CallRef(id=c.id, name=c.name, args_sha256=digest(c.args)) for c in message.calls)
    return s.Message(role=message.role, sha256=content_digest(message.content), chars=len(message.text), calls=calls, call_id=message.call_id, **extra)


def chat(payload: Row) -> dialects.Request:
    return dialects.read("/chat/completions", canonical(payload).encode())


def message(item: Row, **extra) -> s.Message:
    return describe(chat({"messages": [item]}).messages[0], **extra)


def result(data: Row) -> s.Message:
    error = data["error"]
    stamp = s.Stamp(status="error" if error else "success", error_type=error, source="tool")
    edits = ()
    if data.get("original") is not None:
        edits = (s.Edit(kind="truncate", by="agent", version="1", source_sha256=content_digest(data["original"])),)
    return message({"role": "tool", "tool_call_id": data["call"], "content": data["text"]}, name=data["name"], stamp=stamp, failed=bool(error), edits=edits)


def usage(rows: list[Row | None]) -> s.Usage:
    def total(field):
        values = [(row or {}).get(field) for row in rows]
        return None if None in values else sum(values)

    cached = [((row or {}).get("prompt_tokens_details") or {}).get("cached_tokens") for row in rows]
    return s.Usage(input=total("prompt_tokens"), output=total("completion_tokens"), total=total("total_tokens"), cache_read=sum(cached) if cached and None not in cached else None)


def body(tap: str, data: Row) -> s.Shape:
    match tap:
        case "conversation":
            item = data["message"]
            if item["role"] == "tool":
                return s.ConversationBody(message=result(dict(data, call=item["tool_call_id"], text=item["content"])))
            return s.ConversationBody(message=message(item, hidden=data.get("hidden", False)))
        case "model.request":
            request = chat(data["payload"])
            markers = {key: sum(m.text.count(literal) for m in request.messages) for key, literal in data["markers"].items()}
            return s.RequestBody(n=data["n"], call=data["call"], attempt=data["attempt"], messages=tuple(describe(m) for m in request.messages), tools=tuple(request.tool_names), markers=markers)
        case "model.answer":
            response = data["response"]
            reply = message(response["choices"][0]["message"], id=response.get("id"))
            receipt = None
            if summary := data.get("summary_input"):
                request = chat(summary)
                markers = {k: request.messages[0].text.count(v) for k, v in data["markers"].items()}
                receipt = s.SummaryReceipt(input_sha256=request.sha256, output_sha256=reply.sha256, markers=markers)
            charged = usage([response["usage"]]) if response.get("usage") else None
            return s.AnswerBody(message=reply, call=data["call"], model=response.get("model"), usage=charged, latency_ms=data["latency_ms"], summary=receipt)
        case "tool.raw" | "tool.visible":
            ref = dict(edge=data["edge"], response=data["response"], call=data["call"], attempt=1)
            if tap == "tool.raw" and data.get("error"):
                return s.ToolBody(**ref, outcome="raised", exception=data["error"])
            if data["edge"] == "leave":
                return s.ToolBody(**ref, outcome="returned", results=(result(data),))
            return s.ToolBody(**ref)
        case "context.rewrite":
            return s.RewriteBody(transform="summary", version="1", removed=tuple(message(m).sha256 for m in data["removed"]), kept=data["kept"], inserted_sha256=content_digest(data["inserted"]))
        case "context.budget":
            return s.BudgetBody(basis="observed", **data)
        case "skill.activation":
            return s.ActivationBody(name=data["name"], category="public", sha256=sha(data["text"]))
        case "thread.final":
            messages = tuple(message(m, hidden=m["role"] == "system") for m in data["messages"])
            return s.ThreadBody(messages=messages, summary_sha256=content_digest(data["summary"]) if data["summary"] is not None else None, summary_known=True)
        case "run.end":
            rows = data["usage"]
            data = dict(data, calls=len(rows), usage=peer.plain(usage(rows)), unmetered=sum(not row for row in rows))
    return s.BODIES[tap].model_validate_json(canonical(data))


class Reference(peer.Host):
    def __init__(self, fault: str | None = None):
        self.fault = faults.Fault(fault)
        self.runs: list[str] = []

    def hello(self) -> s.Manifest:
        self.fault.phase("hello")
        if self.fault.name:
            self.fault.install(self.send)
        build = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(__file__).parent.glob("*.py"))}
        unavailable = {"actor", "note", "loaded"}
        if self.fault.name == "zero-without-tap":
            unavailable.add("context.rewrite")
        taps = []
        for tap in s.TAPS:
            if tap in unavailable:
                continue
            scope = ("main", "system") if tap.startswith("model.") or tap == "issue" else ("main",)
            position = "before HTTP send" if tap == "model.request" else "native journal"
            params = {"unit": "messages"} if tap == "context.budget" else {}
            taps.append(s.Tap(tap=tap, digest=digest(build), scope=scope, position=position, params=params))
        self.manifest = s.Manifest(
            protocol=s.PROTOCOL,
            host="reference",
            version="1",
            build=build,
            taps=tuple(taps),
            changes=("setting", "skill"),
            levers={name: s.Lever(path=(key,), unit=UNITS.get(name)) for name, key in LEVERS.items()},
            intents=tuple(INTENTS),
            roots={name: name for name in s.ROOTS},
            dialects=("openai.chat",),
            assembly="effective",
            cancel="soft",
            delivery="native",
            step_units=("decisions",),
        )

        return self.manifest

    def stage(self, change: s.Change, grant: s.Grant) -> s.Staged:
        self.fault.phase("stage")
        if not isinstance(change, s.SkillText) or change.revision not in REVISIONS.get(change.name, {}):
            raise peer.Refused("unsupported", "available skills: notes or tables, v1 or v2")
        root = Path(grant.home) / change.name
        root.mkdir()
        (root / "SKILL.md").write_text(f"---\nname: {change.name}\ndescription: Format {change.name}.\n---\n{REVISIONS[change.name][change.revision]}\n", encoding="utf-8")
        (root / "examples").mkdir()
        (root / "examples/example.txt").write_text(f"Example {change.name}\n", encoding="utf-8")
        return s.Staged(root=root.name)

    def _catalog(self):
        texts, trees = {}, {}
        for root in sorted(self.installed.iterdir()):
            trees[root.name] = digest(seal.tree(root))
            texts[root.name] = seal.read_file(root, "SKILL.md").decode()
        return texts, trees

    def build(self, job: s.Job, model: s.Model, grant: s.Grant) -> None:
        manifest = self.manifest
        if model.dialect not in manifest.dialects or any(not manifest.tap(tap) for tap in job.taps):
            raise peer.Refused("unsupported", "unknown dialect or tap")
        params = settings(job)
        names = {skill.name for skill in job.skills}
        if isinstance(job.change, s.SkillText):
            names.add(job.change.name)
        self.installed = Path(grant.home) / "installed"
        self.installed.mkdir()
        for name in sorted(names):
            root = job.material.get(f"skill:{name}")
            if not root or name not in REVISIONS:
                raise peer.Refused("invalid", "missing staged skill")
            try:
                seal.tree(Path(root), self.installed / name)
            except (OSError, ValueError) as error:
                raise peer.Refused("invalid", "unreadable staged skill") from error
        self.fault.catalog(self.installed)
        skills, trees = self._catalog()
        self.grant = grant
        self.roots = {name: Path(grant.home) / name for name in s.ROOTS}
        for root in (*self.roots.values(), Path(grant.native)):
            root.mkdir(parents=True, exist_ok=True)
        cls = faults.FaultJournal if self.fault.name else agent.Journal
        journal = cls(Path(grant.native) / JOURNAL, job.taps, self.observe, job.markers)
        if isinstance(journal, faults.FaultJournal):
            journal.fault = self.fault
        try:
            self.agent = agent.Agent(model, params, self.roots, skills, journal)
        except ValueError as error:
            raise peer.Refused("invalid", str(error)) from error
        tools = tuple(s.ToolDef(name=tool["function"]["name"], sha256=digest(tool), origin="builtin") for tool in agent.TOOLS)
        self.assembly = s.Assembly(
            level="effective",
            model=model.name,
            prompt_sha256=digest(agent.PROMPT),
            tools=tools,
            skills={key: sha(value) for key, value in skills.items()},
            settings=asdict(params),
            layers=(s.Layer(name="summary"), s.Layer(name="truncate")),
            policies={"retry": 1, "output_unit": "characters", "skill_trees": trees},
        )

    def preview(self, job: s.Job, model: s.Model, grant: s.Grant) -> s.Preview:
        self.fault.phase("preview")
        self.build(job, model, grant)
        calls = tuple(tuple(tuple(lower(intent) for intent in step) for step in turn) for turn in job.script)
        return s.Preview(assembly=self.fault.preview(self.agent, self.assembly), calls=calls, summary=True)

    def open(self, job: s.Job, model: s.Model, grant: s.Grant) -> s.Opened:
        self.fault.phase("open")
        self.build(job, model, grant)
        self.fault.open(grant, self.roots)
        return s.Opened(thread=uuid.uuid4().hex, data={key: str(root) for key, root in self.roots.items()})

    def put(self, turn: int, names: tuple[str, ...]) -> s.Put:
        self.fault.phase("put")
        try:
            for name in names:
                key = s.logical(f"inputs/{name}")
                source = agent.local_path({"inputs": Path(self.grant.drop)}, key)
                target = agent.local_path(self.roots, key)
                if not source.is_file() or target.exists():
                    raise ValueError("missing or duplicate input")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        except (ValueError, OSError) as error:
            raise peer.Refused("upload", str(error)) from error
        self.fault.put(self.roots["inputs"], turn, names)
        return s.Put(accepted=names)

    def turn(self, number: int, text: str, ms: int) -> s.TurnEnd:
        self.fault.phase("turn")
        run = uuid.uuid4().hex
        self.runs.append(run)
        log = self.agent.log
        log.turn, log.run = number, run
        skills, trees = self._catalog()
        if skills != self.agent.skills or trees != self.assembly.policies["skill_trees"]:
            raise peer.Refused("drift", "installed skill changed")
        log.record("assembly", **peer.plain(self.assembly))
        outcome = self.agent.turn(text, ms)
        self.fault.end(self.agent, outcome, self.runs)
        log.record("run.end", **outcome)
        log.run = run
        return s.TurnEnd(run=run, status=outcome["status"], stop=s.Stop(**outcome["stop"]) if outcome["stop"] else None)

    def cancel(self) -> None:
        self.fault.phase("cancel")
        if self.fault.name != "ignore-cancel":
            self.agent.cancel()

    def finish(self):
        self.fault.phase("finish")
        self.agent.finish()
        return tuple(self.runs), True, None

    def observe(self, line: int, row: Row) -> None:
        tap = row["tap"]
        self.send.watch(tap)
        try:
            value = body(tap, row["data"])
            self.send.fact(tap, value, turn=row["turn"], run=row["run"], actor=row["actor"], src=s.Src(file=JOURNAL, line=line), watched=True)
        except (ValueError, KeyError, TypeError, IndexError) as error:
            self.send.lose(tap, type(error).__name__)

    def translate(self, native: Path) -> None:
        self.fault.phase("translate")
        path = native / JOURNAL
        if not path.is_file() or path.is_symlink():
            raise peer.Refused("invalid", "missing journal")
        with path.open("rb") as file:
            for line, raw in enumerate(file, 1):
                if not raw.endswith(b"\n"):
                    raise peer.Refused("invalid", "torn journal")
                self.observe(line, json.loads(raw))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", choices=faults.NAMES)
    host = Reference(parser.parse_args().fault)
    peer.serve(lambda: host)
    host.fault.phase("exit")


if __name__ == "__main__":
    main()
