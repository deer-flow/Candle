"""``python -m candle.hosts.codex --binary <path> [--skills <git repository>]``: the adapter of the Codex CLI.

Each turn is one ``codex exec`` (then ``codex exec resume``) in a private home. The
binary is not changed and has no hook of ours. What it built is known only from
its configuration and from the prompt it renders on request, so its assembly is
``launch`` and never claims a tool list.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
from pathlib import Path
from typing import Any

from candle.chp.dialects import digest
from candle.chp.peer import Host, Refused, serve
from candle.chp.schema import Assembly, Change, Grant, Intent, Job, Lever, Manifest, Model, NativeCall, Opened, Preview, Put, Setting, Shape, SkillText, SourcePatch, Staged, Tap, TurnEnd
from candle.hosts.codex import present
from candle.hosts.codex.translate import PRESENT, RECEIPTS, ROLLOUT, TURNS, Found, facts, lines, text_of

HERE = Path(__file__).parent
ROOTS = {"inputs": "inputs", "work": "work", "deliver": "deliver"}  # relative to the agent's directory, so equal in every session
KEY = "CANDLE_MODEL_KEY"
LENT = "candle"
ALWAYS = {"assembly", "conversation", "model.answer", "run.end"}
STOP_SECONDS = 5
# The adapter's own part of the configuration. A task or an arm that sets one of these is refused.
OWNED = ("model", "model_provider", "model_providers", "approval_policy", "sandbox_mode", "sandbox_workspace_write", "mcp_servers", "analytics", "history", "notify", "profile", "projects", "otel")
LEVERS = {
    "context.compaction.prompt": Lever(path=("compact_prompt",)),
    "context.compaction.at_tokens": Lever(path=("model_auto_compact_token_limit",), unit="tokens of the context"),
    "context.window": Lever(path=("model_context_window",), unit="tokens of the context"),
    "tools.output_limit": Lever(path=("tool_output_token_limit",), unit="tokens of any tool result"),
}
# Tap -> where it sits, in words. Everything but the assembly is read from the agent's own session log.
SEEN = {
    "assembly": "configuration file as written, and the prompt `codex debug prompt-input` renders from it",
    "conversation": "session log, response_item",
    "model.answer": "session log, items before a token_usage_record; a retried request leaves no line",
    "tool.raw": "session log, item_completed: the command's combined output, which the agent caps at 64 KiB, or a lent tool's result",
    "tool.visible": "session log, function_call and function_call_output",
    "context.rewrite": "session log, compacted: the history compared with its replacement",
    "context.pass": "session log, item_completed ContextCompaction",
    "delivery": "receipts of the lent tool, matched with the session log",
    "skill.activation": "session log, the message that carries the skill's text to the model",
    "issue": "session log, task_complete error",
    "thread.final": "session log, replayed",
    "run.end": "session log, task_complete or turn_aborted, else how the process ended",
}


def _sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def toml(table: dict[str, Any], prefix: tuple[str, ...] = ()) -> str:
    """The part of TOML a configuration needs. A JSON string is a TOML basic string."""
    values = [f"{json.dumps(key)} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in table.items() if not isinstance(value, dict)]
    head = f"[{'.'.join(json.dumps(part) for part in prefix)}]\n" if prefix and values else ""
    return head + "".join(values) + "".join(toml(value, (*prefix, key)) for key, value in table.items() if isinstance(value, dict))


def merge(into: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    return {**into, **{key: merge(into[key], value) if isinstance(value, dict) and isinstance(into.get(key), dict) else value for key, value in more.items()}}


def configured(job: Job) -> dict[str, Any]:
    """The settings of the task and the arm, without the adapter's own."""
    settings = job.settings.get("config", {})
    if set(job.settings) - {"config"}:
        raise Refused("unsupported", "this host has one settings section, config")
    change = job.change
    if isinstance(change, SourcePatch):
        raise Refused("unsupported", "the agent is a compiled binary; its source cannot be changed")
    if isinstance(change, Setting) and change.present:
        value: Any = change.value
        for part in reversed(change.path):
            value = {part: value}
        settings = merge(settings, value)
    owned = sorted(set(settings) & set(OWNED))
    if "plugins" in settings.get("features", {}):
        owned.append("features.plugins")
    if owned:
        raise Refused("invalid", f"the adapter owns {', '.join(owned)}")
    return settings


def lower(intent: Intent) -> NativeCall:
    args = intent.args
    match intent.intent:
        case "file.read":
            command = f"cat {shlex.quote(args['path'])}"
        case "file.list":
            command = f"ls -1 {shlex.quote(args['path'])}"
        case "file.write":
            command = f"printf %s {shlex.quote(args['content'])} > {shlex.quote(args['path'])}"
        case "shell":
            command = args["command"]
        case "deliver":
            return NativeCall(name=f"mcp__{LENT}.{PRESENT}", args={"paths": args["paths"]})
        case other:
            raise Refused("unsupported", f"no tool of this host does {other}")
    return NativeCall(name="exec_command", args={"cmd": command})


class Codex(Host):
    def __init__(self, binary: Path, skills: Path | None):
        self.binary, self.repository, self.process, self.cancelled = binary, skills, None, False
        self.runs: list[str] = []
        self.sent = 0

    # ---------------------------------------------------------------- planning

    def hello(self) -> Manifest:
        version = subprocess.run([self.binary, "--version"], capture_output=True, text=True, timeout=20, check=True, env={"PATH": os.defpath, "HOME": "/nonexistent"}).stdout.strip()
        adapter = digest({path.name: _sha(path) for path in sorted(HERE.glob("*.py"))})
        return Manifest(
            protocol="chp/1",
            host="codex-cli",
            version=version,
            build={"binary": _sha(self.binary), "adapter": adapter},
            taps=tuple(Tap(tap=tap, scope=("main", "system") if tap in ("model.answer", "context.rewrite", "context.pass") else ("main",), digest=adapter, position=position) for tap, position in SEEN.items()),
            changes=("setting", "skill") if self.repository else ("setting",),
            levers=LEVERS,
            intents=("file.read", "file.list", "file.write", "shell", "deliver"),
            roots=ROOTS,  # type: ignore[arg-type]
            dialects=("openai.responses",),
            attribution=({"header": "x-codex-turn-metadata", "json": "request_kind", "map": {"compaction": "system:compaction"}},),
            assembly="launch",
            capabilities=("files", "shell"),
            cancel="soft",
            delivery="provision",
        )

    def stage(self, change: Change, grant: Grant) -> Staged:
        """Export one skill at one revision. ``git archive`` reads the object store, so a dirty checkout cannot leak in."""
        if not isinstance(change, SkillText) or self.repository is None:
            raise Refused("unsupported", "only a skill of the repository given by --skills can be exported")
        target = Path(grant.home) / "stage"
        target.mkdir()
        archive = subprocess.run(["git", "-C", self.repository, "archive", "--format=tar", change.revision, "--", change.name], capture_output=True, timeout=60)
        if archive.returncode:
            raise Refused("invalid", f"no skill {change.name} at {change.revision}")
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(target, filter="data")
        return Staged(root=f"stage/{change.name}")

    def _skills(self, job: Job) -> None:
        for skill in (*job.skills, *([job.change] if isinstance(job.change, SkillText) else [])):
            shutil.copytree(job.material[f"skill:{skill.name}"], self.home / "skills" / skill.name)

    def _catalog(self, root: Path) -> tuple[dict[str, str], dict[str, str]]:
        """What lies in a skill directory now, whoever put it there: name -> digest of its text, name -> digest of its whole tree."""
        texts, trees = {}, {}
        for skill in sorted(root.iterdir()) if root.is_dir() else ():
            if skill.is_dir() and not skill.name.startswith("."):
                files = {path.relative_to(skill).as_posix(): _sha(path) for path in sorted(skill.rglob("*")) if path.is_file()}
                texts[skill.name], trees[skill.name] = files.get("SKILL.md", ""), digest(files)
        return texts, trees

    def _install(self, job: Job, model: Model, grant: Grant) -> None:
        self.job, self.grant = job, grant
        self.home, self.data, self.native = Path(grant.home) / "codex", Path(grant.home) / "data", Path(grant.native)
        for path in (self.home, self.home / "tmp", *(self.data / name for name in ROOTS)):
            path.mkdir(parents=True)
        if job.steps is not None:
            raise Refused("unsupported", "this host has no step limit")
        if model.dialect != "openai.responses":
            raise Refused("unsupported", f"this host does not speak {model.dialect}")
        self.settings = configured(job)
        # Sandboxes do not nest. Where the runner already confines writes and the network, the agent's own would fail every command.
        self.confined = {"writes", "network"} <= set(os.environ.get("CHP_PLACE", "").split(","))
        inner = {"sandbox_mode": "workspace-write", "sandbox_workspace_write": {"exclude_slash_tmp": True, "exclude_tmpdir_env_var": True}}
        sandbox = {"sandbox_mode": "danger-full-access"} if self.confined else inner
        own = {
            "model": model.name,
            "model_provider": LENT,
            "approval_policy": "never",
            **sandbox,
            "analytics": {"enabled": False},
            "features": {"plugins": False},  # else each start runs `git ls-remote` against github.com, and that child outlives the agent
            "model_providers": {LENT: {"name": LENT, "base_url": model.base_url, "wire_api": "responses", "env_key": KEY, "request_max_retries": 1, "stream_max_retries": 1}},
            "mcp_servers": {LENT: {"command": sys.executable, "args": ["-I", str(Path(present.__file__)), str(self.data), str(self.native / RECEIPTS)], "default_tools_approval_mode": "approve"}},
        }
        (self.home / "config.toml").write_text(toml(merge(self.settings, own)), encoding="utf-8")
        self.env = {"PATH": os.defpath, "HOME": str(self.home), "CODEX_HOME": str(self.home), "TMPDIR": str(self.home / "tmp"), "LANG": "en_US.UTF-8", KEY: model.key}
        # The runner may name a proxy that records and refuses outside traffic. The agent must get it too.
        self.env |= {name: value for name, value in os.environ.items() if name.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy") or name.startswith("CHP_")}
        self.model = model.name
        self._skills(job)

    def _assembly(self, text: str) -> Assembly:
        """What the binary would start with. It renders its prompt without a model call; paths of this session are masked."""
        run = subprocess.run([self.binary, "debug", "prompt-input", text], capture_output=True, text=True, timeout=60, cwd=self.data, env=self.env)
        if run.returncode:
            raise Refused("infrastructure", f"the agent could not render its prompt: {run.stderr[-500:]}")
        said = [text_of(item.get("content")).replace(os.path.realpath(self.home), "<home>").replace(str(self.home), "<home>") for item in json.loads(run.stdout) if item.get("role") in ("developer", "system")]
        said = [part.replace(os.path.realpath(self.data), "<data>").replace(str(self.data), "<data>") for part in said]
        skills, trees = self._catalog(self.home / "skills")
        # The binary unpacks skills of its own at its first start and names them in its prompt. They are part of the agent, so they are shown and not removed.
        _, bundled = self._catalog(self.home / "skills/.system")
        policies = {"skill_trees": trees, "bundled_skills": bundled}
        native = {"prompt_chars": [len(part) for part in said], "binary": str(self.binary)}
        return Assembly(level="launch", model=self.model, prompt_sha256=digest(said), skills=skills, policies=policies, settings=self.settings, native=native)

    def _strict(self) -> None:
        """Refuse a setting this binary does not know. It ignores one silently otherwise, and the arms would not differ.

        Resuming a thread that does not exist reads the configuration strictly and ends before any model call.
        """
        nobody = "00000000-0000-0000-0000-000000000000"
        run = subprocess.run([self.binary, "exec", "resume", "--strict-config", "--skip-git-repo-check", nobody, "-"], input="x", capture_output=True, text=True, timeout=60, cwd=self.data, env=self.env)
        if "Error loading config" in run.stderr:
            told = [line.split("config.toml:", 1)[1] for line in run.stderr.splitlines() if "/config.toml:" in line]
            raise Refused("invalid", f"the agent refuses its configuration at {told[0]}" if told else "the agent refuses its configuration")
        if "no rollout found" not in run.stderr:
            raise Refused("infrastructure", f"the configuration check ended in an unknown way: {run.stderr[-500:]}")

    def preview(self, job: Job, model: Model, grant: Grant) -> Preview:
        self._install(job, model, grant)
        self._strict()
        return Preview(assembly=self._assembly(job.texts[0]), calls=tuple(tuple(tuple(lower(intent) for intent in step) for step in turn) for turn in job.script), summary=True)

    # ---------------------------------------------------------------- a trial

    def open(self, job: Job, model: Model, grant: Grant) -> Opened:
        self._install(job, model, grant)
        self.native.mkdir(parents=True, exist_ok=True)
        # The agent names its thread itself, at its first turn. Until then the thread is this session's home.
        return Opened(thread=f"home:{digest(str(self.home))[:16]}", data={name: str(self.data / name) for name in ROOTS})  # type: ignore[misc]

    def put(self, turn: int, names: tuple[str, ...]) -> Put:
        for name in names:
            source, target = Path(self.grant.drop) / name, self.data / "inputs" / name
            if source.is_symlink() or not source.is_file():
                raise Refused("upload", f"{name} is not a file in the drop directory")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        return Put(accepted=names)

    def turn(self, number: int, text: str, ms: int) -> TurnEnd:
        self.send.fact("assembly", self._assembly(self.job.texts[0]), turn=number)
        self.cancelled = False
        base = [str(self.binary), "exec"]
        session = [*base, "resume"] if self.runs else base
        where = ["--json", "--strict-config", "--skip-git-repo-check", *([] if self.runs else ["-C", str(self.data)])]
        thread = [lines(self.native / ROLLOUT)[0]["payload"]["id"]] if self.runs else []
        with (self.native / f"exec-{number}.jsonl").open("wb") as out:
            self.process = subprocess.Popen([*session, *where, *thread, "--", text], cwd=self.data, env=self.env, stdin=subprocess.DEVNULL, stdout=out, stderr=sys.stderr)
            code = self.process.wait()
        with (self.native / TURNS).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"turn": number, "exit": code, "cancelled": self.cancelled}) + "\n")
        logs = sorted((self.home / "sessions").rglob("rollout-*.jsonl"))
        if len(logs) != 1:
            raise Refused("infrastructure", f"the agent left {len(logs)} session logs, exit {code}")
        shutil.copyfile(logs[0], self.native / ROLLOUT)
        self._send(facts(self.native, final=False))
        ended = [found for found in facts(self.native, final=False) if found.tap == "run.end" and found.turn == number]
        if len(ended) != 1 or ended[0].run is None:
            raise Refused("infrastructure", f"the session log shows {len(ended)} ends for turn {number}, exit {code}")
        self.runs.append(ended[0].run)
        return TurnEnd(run=ended[0].run, status=ended[0].body.status)  # type: ignore[attr-defined]

    def cancel(self) -> None:
        self.cancelled = True
        if (process := self.process) is not None and process.poll() is None:
            process.send_signal(signal.SIGINT)
            timer = threading.Timer(STOP_SECONDS, process.kill)
            timer.daemon = True
            timer.start()

    def _send(self, found: list[Found]) -> None:
        """Send what is new. The log only grows, so facts already sent keep their place."""
        for fact in found[self.sent :]:
            if fact.tap in ALWAYS or fact.tap in self.job.taps:
                self.send.fact(fact.tap, fact.body, turn=fact.turn, run=fact.run, actor=fact.actor, src=fact.src)
        self.sent = len(found)

    def _left(self) -> list[int]:
        """Processes that still carry this session's home in their environment. In a confining place the runner looks itself, and ``ps`` is closed."""
        if self.confined:
            return []
        listing = subprocess.run(["/bin/ps", "axeww", "-o", "pid=,command="], capture_output=True, text=True, errors="replace").stdout
        return [int(line.split(None, 1)[0]) for line in listing.splitlines() if f"CODEX_HOME={self.home}" in line]

    def finish(self) -> tuple[tuple[str, ...], bool, Shape | None]:
        for pid in self._left():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if self.runs:
            self._send(facts(self.native, final=True))
        return tuple(self.runs), True, None

    def translate(self, native: Path) -> None:
        for fact in facts(native, final=True):
            self.send.fact(fact.tap, fact.body, turn=fact.turn, run=fact.run, actor=fact.actor, src=fact.src)


def main() -> None:
    parser = argparse.ArgumentParser(prog="candle.hosts.codex")
    parser.add_argument("--binary", type=Path, default=None, help="the codex executable; default: the one on PATH")
    parser.add_argument("--skills", type=Path, default=None, help="a git repository with one directory per skill")
    given = parser.parse_args()
    binary = given.binary or Path(shutil.which("codex") or "")
    if not binary.is_file():
        parser.error("no codex executable; give --binary")
    serve(lambda: Codex(binary.resolve(), given.skills))


if __name__ == "__main__":
    main()
