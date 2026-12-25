"""One CHP session drives one Gateway through its real HTTP and worker paths."""

from __future__ import annotations

import os
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from candle.chp import schema as s
from candle.chp.dialects import canonical, digest
from candle.chp.peer import Host, Refused
from candle.core import config
from candle.core.materials import git, harness
from candle.core.repository import ROOT, backend_dir, checkout_revision
from candle.runtime import assembly, collector, gateway, worker

from . import materials, translate

INTENTS = {"file.read": "read_file", "file.write": "write_file", "file.list": "ls", "deliver": "present_files"}
OBSERVERS = ("candle.hosts.deerflow.observe:install", "candle.adapters.deerflow.tool_results:install_raw", "candle.adapters.deerflow.tool_results:install_visible")
MODEL_OPTIONS = {"max_retries": 0, "timeout": 60, "use_responses_api": False, "stream_usage": True}
SUMMARY_OPTIONS = {"context_window": 1000000, "max_tokens": 1024}
LEVERS = {
    "context.compaction.prompt": "summarization.summary_prompt",
    "context.compaction.at_messages": "summarization.trigger.value",
    "context.compaction.keep_messages": "summarization.keep.value",
    "context.compaction.enabled": "summarization.enabled",
    "tools.deferred": "tool_search.enabled",
    "tools.output_limit": "sandbox.read_file_output_max_chars",
    "tools.externalize_at": "tool_output.externalize_min_chars",
    "tools.elide_superseded_writes": "tool_output.elide_superseded_writes",
}
UNITS = {
    "context.compaction.at_messages": "messages of the context",
    "context.compaction.keep_messages": "messages of the context",
    "tools.output_limit": "characters of one read_file result",
    "tools.externalize_at": "characters of any tool result",
}
POSITIONS = {
    "assembly": "lead descriptor builder before graph invocation",
    "loaded": "module origins in sys.modules and digests of the selected package",
    "model.decision": "MODEL_LOGICAL outside retries, tagged auxiliary invocations at ChatOpenAI",
    "model.request": "ChatOpenAI generation after middleware and tool binding, before provider serialization",
    "model.answer": "RunJournal llm.ai.response",
    "conversation": "RunJournal human, system and tool messages",
    "context.rewrite": "lead context compaction extension callback",
    "context.pass": "RunJournal summary_result",
    "context.budget": "ContextBudgetMiddleware.bound_request with a known window",
    "tool.raw": "TOOL_RAW middleware at the callable side of the lead tool chain",
    "tool.visible": "TOOL_VISIBLE middleware on return, plus subsequent request transform metadata",
    "skill.activation": "RunJournal skill_activation",
    "actor": "task lifecycle callbacks for children of the lead",
    "delivery": "RunJournal run.delivery",
    "issue": "RunJournal llm.error and run.error, supplemented by SDK exception attributes",
    "thread.final": "Gateway thread state after terminal events",
    "run.end": "Gateway run row after run.terminal",
    "note": "archive only, model_requests.v1 at MODEL_PHYSICAL before RunInputMiddleware",
}


def _lower(item: s.Intent, available: set[str]) -> s.NativeCall:
    name = INTENTS.get(item.intent)
    if name not in available:
        raise Refused("unsupported", item.intent)
    args = item.args
    if item.intent == "deliver":
        if set(args) != {"paths"} or not isinstance(args["paths"], list) or not all(isinstance(p, str) for p in args["paths"]):
            raise Refused("invalid", "deliver requires paths")
        args = {"filepaths": args["paths"]}
    else:
        keys = {"path", "content"} if item.intent == "file.write" else {"path"}
        if set(args) != keys or not all(isinstance(x, str) for x in args.values()):
            raise Refused("invalid", item.intent)
    return s.NativeCall(name=name, args=args)


def _settings(job: s.Job, model: s.Model, home: Path):
    if model.dialect != "openai.chat" or job.interaction != "interactive" or job.provisions or not job.texts:
        raise Refused("unsupported", "expected interactive chat and built-in tools")
    url = urlsplit(model.base_url)
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "::1") or not url.port or url.username or not model.key:
        raise Refused("isolation", "a loopback model endpoint is required")
    if job.steps and (job.steps[0] != "recursion_limit" or job.steps[1] > config.MAX_STEPS):
        raise Refused("unsupported", "invalid Gateway recursion limit")
    if set(job.taps) - POSITIONS.keys() or "assembly" not in job.taps:
        raise Refused("unsupported", "invalid selection of taps")
    settings = config.deep_merge({}, job.settings)
    change = job.change
    if isinstance(change, s.Setting) and change.present:
        if not change.path:
            raise Refused("invalid", "empty setting path")
        branch = settings.setdefault(change.section, {})
        for part in change.path[:-1]:
            branch = branch.setdefault(part, {})
        branch[change.path[-1]] = change.value
    if set(settings) - {"context", "config"} or config.env_references(settings):
        raise Refused("invalid", "unknown section or environment reference")
    context, patch = settings.get("context", {}), settings.get("config", {})
    if set(context) - {"is_plan_mode", "subagent_enabled", "thinking_enabled"} or not all(type(v) is bool for v in context.values()):
        raise Refused("unsupported", "unrecognized run context")
    if set(patch) - {"tool_search", "tool_output", "summarization", "sandbox", "loop_detection", "tool_progress", "read_before_write", "token_budget"}:
        raise Refused("unsupported", "unrecognized or pinned configuration section")
    summary = patch.get("summarization", {})
    for field in ("trigger", "keep"):
        if field in summary and isinstance(summary[field], dict) and "type" not in summary[field]:
            summary[field]["type"] = "messages"
    if "trigger" in summary:
        summary.setdefault("enabled", True)
        summary.setdefault("keep", {"type": "messages", "value": 1})
    if summary.get("model_name") not in (None, model.name):
        raise Refused("invalid", "summary must use the endpoint model")
    entry = {
        "name": model.name,
        "display_name": model.name,
        "model": model.name,
        "use": "candle.hosts.deerflow.observe:EndpointChat",
        "base_url": "$CHP_URL",
        "api_key": "$CHP_KEY",
        **MODEL_OPTIONS,
    }
    if summary.get("enabled"):
        entry.update(SUMMARY_OPTIONS)
    baseline = config.baseline_config(entry, home)
    sandbox = patch.get("sandbox", {})
    if set(sandbox) - {"read_file_output_max_chars"}:
        raise Refused("unsupported", "sandbox provider and isolation are pinned")
    baseline["sandbox"].update(sandbox)
    merged = config.deep_merge(baseline, patch)
    config.check_owned(merged, baseline)
    return merged, context


def _verify(configured):
    from deerflow.config.app_config import get_app_config
    from deerflow.config.sandbox_config import SandboxConfig

    app = get_app_config()
    for path, expected in assembly._LOADED_PINS.items():
        value = app
        for key in path.split("."):
            value = getattr(value, key)
        if value != expected:
            raise Refused("drift", f"pin {path} changed")
    if app.sandbox != SandboxConfig.model_validate(configured["sandbox"]):
        raise Refused("drift", "sandbox pin changed")
    if len(app.models) != 1 or app.models[0].use != configured["models"][0]["use"]:
        raise Refused("drift", "model changed")
    return {"read_file_output_max_chars": app.sandbox.read_file_output_max_chars}


class DeerFlow(Host):
    def __init__(self):
        self.cancelled = threading.Event()
        self.stack = ExitStack()
        self.rows = []
        self.ready = None

    def hello(self):
        pins = {
            **config.PINS,
            "database": {"backend": "sqlite", "sqlite_dir": "$HOME/db"},
            "skills": {"path": "$HOME/skills"},
            "plugins": [{"use": address, "required": True} for address in OBSERVERS],
        }
        assembly_params = {"pins": pins, "model": MODEL_OPTIONS, "when_summarizing": SUMMARY_OPTIONS}
        build = {
            "adapter": digest(git.tree(Path(__file__).parent)),
            "runtime": digest(git.tree(ROOT / "runtime")),
            "observers": digest(git.tree(ROOT / "adapters/deerflow")),
            "core": digest(git.tree(ROOT / "core")),
            "gateway": digest(git.tree(harness.gateway_dir())),
            "extension_api": digest(git.tree(harness.extension_dir())),
            "harness": digest(git.tree(backend_dir() / "packages/harness/deerflow")),
            "dependencies": harness.dependencies(),
            "pins": digest(assembly_params),
        }
        levers = {name: s.Lever(path=tuple(path.split(".")), unit=UNITS.get(name)) for name, path in LEVERS.items()}
        levers.update({k: s.Lever(section="context", path=(v,)) for k, v in (("agents.enabled", "subagent_enabled"), ("plan.enabled", "is_plan_mode"))})
        taps = []
        for name, position in POSITIONS.items():
            scope = ("main", "sub", "system") if name in {"model.request", "model.decision"} else ("main", "system") if name in {"model.answer", "issue"} else ("main",)
            params = assembly_params if name == "assembly" else {}
            if name == "model.request":
                params = {"counter": translate.COUNTER, "partitions": "main request at context budget entry, before trimming"}
            taps.append(s.Tap(tap=name, position=position, scope=scope, digest=digest(build), params=params))
        return s.Manifest(
            protocol=s.PROTOCOL,
            host="DeerFlow",
            version=checkout_revision(),
            build=build,
            taps=tuple(taps),
            levers=levers,
            changes=("setting", "source", "skill"),
            intents=tuple(INTENTS),
            roots=translate.ROOTS,
            dialects=("openai.chat",),
            assembly="effective",
            step_units=("recursion_limit",),
            cancel="soft",
            delivery="native",
            extensions=(translate.LEGACY_REQUEST,),
        )

    def stage(self, change, grant):
        try:
            return materials.stage(change, grant)
        except (ValueError, OSError, SyntaxError) as error:
            raise Refused("invalid", str(error)) from error

    def _build(self, job, model, grant, *, preview):
        home = Path(grant.home)
        self.native = Path(grant.native)
        self.drop = Path(grant.drop)
        self.native.mkdir(parents=True, exist_ok=True)
        self.job = job
        self.previewing = preview
        self.steps = job.steps[1] if job.steps else config.MAX_STEPS
        merged, self.context = _settings(job, model, home)
        self.materials = materials.Materials(home, job)
        if self.materials.source:
            worker.check_launch(self.materials.source)
        from . import observe

        merged["plugins"] = observe.plugins()
        settings = config.deep_merge(merged, {"database": {"sqlite_dir": "db"}, "skills": {"path": "skills"}})
        self.settings_sha256 = digest([settings, self.context, self.steps])
        paths = config.prepare_home(home, merged)
        env = config.isolated_env(paths, extra={"CHP_KEY": model.key, "CHP_URL": model.base_url, "PYTHONDONTWRITEBYTECODE": "1"})
        os.environ.clear()
        os.environ.update(env)
        os.chdir(home)
        self.capture = observe.Capture(self.native, self.send, job.taps, job.markers)
        self.stack.enter_context(collector.activate(self.capture))
        observe.observe_budget(self.capture)
        from deerflow.agents import assembly_descriptor
        from deerflow.config.paths import get_paths

        build = assembly_descriptor.build_assembly_descriptor

        def capture(*args, **kwargs):
            descriptor = build(*args, **kwargs)
            if assembly._is_lead(descriptor):
                self._assembled(assembly.descriptor_dict(descriptor), kwargs["enabled_skills"])
                if preview:
                    raise assembly.AssemblyCaptured("preview ended at assembly")
            return descriptor

        assembly_descriptor.build_assembly_descriptor = capture
        from app.gateway.app import create_app
        from starlette.testclient import TestClient

        client = self.stack.enter_context(TestClient(create_app()))
        worker.verify_imports(self.materials.source)
        self.effective = _verify(merged)
        if len(client.app.state.extensions.context_compaction_observers) != 1:
            raise Refused("drift", "missing or duplicate compaction extension")
        self.gateway = gateway.Gateway(client)
        self.gateway.login()
        self.thread = self.gateway.create_thread()
        base = get_paths().sandbox_user_data_dir(self.thread, user_id=self.gateway.user_id)
        self.data = {k: base / Path(v).name for k, v in translate.ROOTS.items()}
        for path in self.data.values():
            if not path.resolve().is_relative_to(home.resolve()):
                raise Refused("isolation", "foreign data directory")
            path.mkdir(parents=True, exist_ok=True)
        self.descriptors = []
        (self.native / "capture.json").write_text(canonical({"taps": job.taps}))
        (self.native / "runs.json").write_text("[]")

    def _assembled(self, descriptor, skills):
        trees = self.materials.installed()
        catalog = self.materials.catalog(skills, descriptor)
        # The endpoint port and key are fresh for each job.
        params = descriptor["model_parameters"]
        if params.get("base_url") != os.environ["CHP_URL"] or any(params.get(k) != v for k, v in MODEL_OPTIONS.items()):
            raise Refused("drift", "unexpected endpoint or model options")
        params["base_url"] = "$CHP_URL"
        mounted = [m["extension"] for m in descriptor["middlewares"] if m["extension"]]
        if sorted(mounted) != sorted(OBSERVERS):
            raise Refused("drift", f"unverified observer mounts {mounted}")
        row = {"run_id": self.capture.run, "descriptor": descriptor, "settings": self.effective, "skills": self.materials.skills, "skill_trees": trees, "catalog": catalog}
        body = translate.assembly(row)
        if not self.previewing:
            name = "observations/assemblies.jsonl"
            with (self.native / name).open("a", encoding="utf-8") as out:
                out.write(canonical(row) + "\n")
            self.send.fact("assembly", body, turn=self.number, run=self.capture.run, src=s.Src(file=name, line=len(self.descriptors) + 1))
        self.descriptors.append(body)

    def _loaded(self):
        self.materials.installed()
        return self.materials.receipt(self.settings_sha256)

    def preview(self, job, model, grant):
        try:
            self._build(job, model, grant, preview=True)
            run = self.gateway.start_run(self.thread, job.texts[0], self.context, self.steps)
            row = gateway.wait_terminal(self.gateway, self.thread, run, time.monotonic() + 30)
            if row is None or row.get("llm_call_count") or len(self.descriptors) != 1:
                raise Refused("infrastructure", "preview did not stop at a single lead descriptor")
            body = self.descriptors[0]
            names = {tool.name for tool in body.tools}
            calls = tuple(tuple(tuple(_lower(i, names) for i in step) for step in turn) for turn in job.script)
            return s.Preview(assembly=body, calls=calls, summary=any("SummarizationMiddleware" in m.name for m in body.layers), loaded=self._loaded())
        finally:
            self.stack.close()

    def open(self, job, model, grant):
        try:
            self._build(job, model, grant, preview=False)
            return s.Opened(thread=self.thread, data={k: str(v) for k, v in self.data.items()}, loaded=self._loaded())
        except Exception:
            self.stack.close()
            raise

    def put(self, turn, names):
        if turn != len(self.rows) + 1 or self.ready:
            raise Refused("protocol", "unexpected upload turn")
        files = {}
        for name in names:
            path = self.drop / name
            if not name or Path(name).name != name or "\\" in name or path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or name in files:
                raise Refused("upload", "expected a regular top-level file")
            files[name] = path.read_bytes()
        if files:
            result = self.gateway.upload(self.thread, files)
            if problems := gateway.seed_upload_problems(result, files, self.data["inputs"]):
                raise Refused("upload", str(problems))
        self.ready = turn
        self.cancelled.clear()
        return s.Put(accepted=names)

    def turn(self, number, text, ms):
        if self.ready != number:
            raise Refused("protocol", "turn requires put")
        self.materials.installed()
        self.number, self.ready = number, None
        deadline = time.monotonic() + ms / 1000
        while True:
            try:
                run = self.gateway.start_run(self.thread, text, self.context, self.steps)
                break
            except gateway.GatewayHTTPError as exc:
                if exc.status_code != 409 or number == 1 or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        while self.gateway.run(self.thread, run)["status"] in gateway.ACTIVE_RUN_STATUSES:
            if self.cancelled.wait(0.05) or time.monotonic() >= deadline:
                gateway._cancel_at_deadline(self.gateway, self.thread, run)
                break
        if not gateway._wait_terminal_event(self.gateway, self.thread, run, 10):
            raise Refused("infrastructure", "Gateway did not confirm run.terminal")
        row = self.gateway.run(self.thread, run)
        if row["thread_id"] != self.thread or row["run_id"] != run:
            raise Refused("drift", "foreign run row")
        if "thread.final" in self.job.taps:
            # Read the terminal checkpoint now, separately from the later final snapshot.
            if checkpoint_id := translate.checkpoint(self.gateway.state(self.thread), row):
                row = {**row, "checkpoint_id": checkpoint_id}
        if self.capture.run != run or len(self.descriptors) != number:
            raise Refused("drift", "no matching assembly")
        self.rows.append(row)
        (self.native / "runs.json").write_text(canonical(self.rows))
        with (self.native / "events.jsonl").open("a", encoding="utf-8") as log:
            for event in self.gateway.events(self.thread, run):
                log.write(canonical(event) + "\n")
        end = translate.run_end(row)
        return s.TurnEnd(run=run, status=end.status, stop=end.stop)

    def cancel(self):
        self.cancelled.set()

    def finish(self):
        try:
            if self.rows:
                state = self.gateway.state(self.thread)
                (self.native / "state.json").write_text(canonical(state))
                if state.get("values", {}).get("messages") is None:
                    self.capture.lose("thread.final", "no final messages in thread state")
        finally:
            self.stack.close()
        for evidence, _ in self.capture.pending:
            self.capture.note_gap(evidence, "tool attempt never returned")
        if self.capture.subtasks:
            self.capture.lose("actor", "subagent did not end")
        loaded = self._loaded()
        if self.rows and loaded and "loaded" in self.job.taps:
            self.capture.append("loaded", run_id=self.rows[-1]["run_id"], actor="main", facts=loaded.model_dump(mode="json"))
        self._emit(self.native, live=True)
        return tuple(row["run_id"] for row in self.rows), not self.capture.subtasks, loaded

    def _emit(self, native, *, live):
        for fact in translate.translate(native):
            if live and fact.tap == "assembly":
                continue
            self.send.fact(fact.tap, fact.body, turn=fact.turn, run=fact.run, actor=fact.actor, src=fact.src)

    def translate(self, native):
        self._emit(native, live=False)
