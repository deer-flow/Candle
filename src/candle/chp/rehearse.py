"""Does the agent really have what a task needs? It is asked to use it, once, before anything is planned.

A host's list of capabilities is a claim, and a look at the runner's own machine says
nothing about the agent's shell. So one throwaway session runs in the planned place
with the planned settings, the scripted model asks the agent's own shell tool for each
thing, and the answer is read from what the agent sends back to its model.
"""

from __future__ import annotations

import re
import secrets
import tempfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

from candle.chp import dialects
from candle.chp.define import ScriptSpec, Step
from candle.chp.endpoint import Attribution, Endpoint
from candle.chp.peer import plain
from candle.chp.schema import Intent, Job, Manifest, Model, Problem
from candle.chp.session import Session

NAMED = re.compile(r"(python|command):([A-Za-z_][\w.+-]*)")
TEXT = "Rehearsal. Nothing here is recorded."


class Lacking(Exception):
    """Names the capability. What the shell printed stays out of it."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code, self.detail = code, detail


def wanted(names: tuple[str, ...]) -> tuple[str, ...]:
    """The requirements this module can show. Any other is a name the host has to declare."""
    return tuple(name for name in names if NAMED.fullmatch(name))


def _command(name: str, token: str) -> str:
    """Prints the token backwards, so an echo of the command is not an answer."""
    kind, what = NAMED.fullmatch(name).groups()  # type: ignore[union-attr]
    if kind == "command":
        return f"command -v {what} >/dev/null && printf %s {token} | rev"
    code = f'import importlib; m = importlib.import_module("{what}"); print("{token}"[::-1], getattr(m, "__version__", ""))'
    return f"python3 -c '{code}'"


def rehearse(names: tuple[str, ...], job: Job, manifest: Manifest, dialect: str, visit: Callable[[], AbstractContextManager[Session]], bind: Callable[[Job, Path], Job]) -> dict[str, str]:
    """Name -> version the agent's shell reported, or "" when there is none to report."""
    if "shell" not in manifest.intents:
        raise Lacking("unsupported", f"the host has no shell to show {', '.join(names)}")
    tokens = [secrets.token_hex(8) for _ in names]
    steps = tuple(Step(tools=(Intent(intent="shell", args={"command": _command(name, token)}),)) for name, token in zip(names, tokens))
    spec = ScriptSpec(turns=((*steps, Step(text="Done.")),))
    trial = job.model_copy(update={"texts": (TEXT,), "script": spec.intents(manifest.roots), "taps": ()})

    def ask(session: Session, call: str, **args):
        reply = session.call(call, args)
        if isinstance(reply, Problem):
            raise Lacking(reply.code, f"rehearsal ended at {call}: {reply.detail}")
        return reply

    with tempfile.TemporaryDirectory() as temp:
        with Endpoint(ScriptSpec(turns=()).lower(manifest.roots, ()), Path(temp) / "preview", Path(temp) / "none") as endpoint, visit() as session:
            model = Model(base_url=endpoint.base_url, key=endpoint.key, dialect=dialect)
            preview = ask(session, "preview", grant=plain(session.grant), model=plain(model), job=plain(bind(trial, session.home)))
        bodies = Path(temp) / "bodies"
        with Endpoint(spec.lower(manifest.roots, preview.calls), Path(temp) / "wire", bodies, attribution=Attribution(list(manifest.attribution))) as endpoint, visit() as session:
            model = Model(base_url=endpoint.base_url, key=endpoint.key, dialect=dialect)
            ask(session, "open", grant=plain(session.grant), model=plain(model), job=plain(bind(trial, session.home).model_copy(update={"script": ()})))
            ask(session, "put", turn=1, names=[])
            endpoint.open_turn(1)
            ended = ask(session, "turn", turn=1, text=TEXT)
            ask(session, "finish")
            rows = [row for row in endpoint.records if row["actor"] == "main"]
        if ended.status != "completed" or endpoint.player.faults or not rows:
            raise Lacking("capability", f"the rehearsal's turn {ended.status}")
        last = dialects.read(rows[-1]["path"], (bodies / rows[-1]["body_sha256"]).read_bytes())
    told = [message.text for message in last.messages if message.role == "tool"]
    shown = {}
    for name, token in zip(names, tokens):
        answer = next((match for text in told if (match := re.search(re.escape(token[::-1]) + r" ?([\w.+-]*)", text))), None)
        if answer is None:
            raise Lacking("capability", f"the agent's shell does not have {name}")
        shown[name] = answer[1]
    return shown
