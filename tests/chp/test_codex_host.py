"""The Codex adapter as a process, against the runner's endpoint and the real binary. No model and no outside network."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from candle.chp.egress import Outside
from candle.chp.endpoint import Attribution, Endpoint, Reply, Script
from candle.chp.schema import Fact, Intent, Job, Manifest, Setting, SkillText

BINARY = shutil.which("codex")
pytestmark = pytest.mark.skipif(BINARY is None, reason="no codex executable")


class Peer:
    def __init__(self, *args: str, env: dict[str, str] | None = None):
        command = [sys.executable, "-m", "candle.hosts.codex", "--binary", os.path.realpath(BINARY or ""), *args]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, **(env or {})})
        self.count, self.facts = 0, []

    def send(self, call: str, **args) -> int:
        self.count += 1
        self.process.stdin.write(json.dumps({"q": self.count, "call": call, "ms": 60000, "args": args}).encode() + b"\n")
        self.process.stdin.flush()
        return self.count

    def reply(self, number: int):
        while True:
            frame = json.loads(self.process.stdout.readline())
            if "k" in frame:
                self.facts.append(Fact.model_validate(frame))
            elif frame["q"] == number:
                return frame

    def __call__(self, call: str, **args):
        frame = self.reply(self.send(call, **args))
        assert "ok" in frame, frame
        return frame["ok"]

    def tap(self, name: str):
        return [fact for fact in self.facts if fact.tap == name]


@pytest.fixture
def peer():
    started = []

    def start(*args: str, env: dict[str, str] | None = None) -> Peer:
        started.append(Peer(*args, env=env))
        return started[-1]

    yield start
    for one in started:
        one.process.stdin.close()
        try:
            one.process.wait(10)
        except subprocess.TimeoutExpired:
            one.process.kill()
            one.process.wait()
        one.process.stdout.close()


def grant(root: Path) -> dict[str, str]:
    paths = {name: root / name for name in ("home", "drop", "native")}
    for path in paths.values():
        path.mkdir(parents=True)
    return {name: str(path) for name, path in paths.items()}


def model(endpoint: Endpoint) -> dict[str, str]:
    return {"base_url": endpoint.base_url, "key": endpoint.key, "dialect": "openai.responses", "name": "scripted"}


def job(taps, *, texts=("SYNTHETIC one",), change=None, script=((),), **more) -> dict:
    change = change or Setting(lever="context.compaction.prompt", path=("compact_prompt",), value="SUMMARIZE")
    return json.loads(Job(task="t", change=change, taps=taps, texts=texts, script=script, **more).model_dump_json())


@pytest.fixture
def manifest(peer) -> Manifest:
    return Manifest.model_validate_json(json.dumps(peer()("hello")))


def test_three_turns_with_a_file_a_delivery_and_a_compaction(peer, tmp_path, manifest):
    taps = tuple(tap.tap for tap in manifest.taps)
    texts = ("SYNTHETIC one", "SYNTHETIC two", "SYNTHETIC three")
    steps = (
        (Intent(intent="file.read", args={"path": "inputs/a.txt"}),),
        (Intent(intent="file.write", args={"path": "deliver/o.txt", "content": "it's\nok"}),),
        (Intent(intent="deliver", args={"paths": ["deliver/o.txt"]}),),
    )
    wanted = job(taps, texts=texts, script=(steps, (), ()), settings={"config": {"model_auto_compact_token_limit": 11500}})
    with Endpoint(Script(()), tmp_path / "p.jsonl", tmp_path / "b") as endpoint:
        preview = peer()("preview", job=wanted, model=model(endpoint), grant=grant(tmp_path / "preview"))
        assert endpoint.records == []
    calls = [tuple((call["name"], call["args"]) for call in step) for step in preview["calls"][0]]
    pad = "x" * 2000
    script = Script(((*(Reply(calls=step) for step in calls), Reply(text="Done. " + pad)), (Reply(text="Two. " + pad * 4),), (Reply(text="Three."),)), {"system:compaction": Reply(text="SYNTHETIC SUMMARY")})
    where = grant(tmp_path / "trial")
    with Endpoint(script, tmp_path / "wire.jsonl", tmp_path / "bodies", attribution=Attribution(list(manifest.attribution))) as endpoint:
        host = peer()
        host("open", job=wanted, model=model(endpoint), grant=where)
        for number, text in enumerate(texts, 1):
            if number == 1:
                Path(where["drop"], "a.txt").write_text("ALPHA\n")
            host("put", turn=number, names=["a.txt"] if number == 1 else [])
            endpoint.open_turn(number)
            assert host("turn", turn=number, text=text)["status"] == "completed"
            assert (endpoint.player.unplayed(), endpoint.player.faults) == (0, [])
        ended = host("finish")
        assert [row["actor"] for row in endpoint.records] == ["main"] * 5 + ["system:compaction", "main"]
        served = sum(row["served"]["usage"]["total_tokens"] for row in endpoint.records)
    assert ended["quiescent"] and len(set(ended["runs"])) == 3
    assert sum(fact.body.usage.total for fact in host.tap("run.end")) == served
    assert [fact.body.presented for fact in host.tap("delivery")] == [("deliver/o.txt",)]
    assert Path(where["home"], "data/deliver/o.txt").read_text() == "it's\nok"
    assert len(host.tap("context.rewrite")) == 1
    fingerprints = {fact.body.fingerprint for fact in host.tap("assembly")}
    assert fingerprints == {type(host.tap("assembly")[0].body).model_validate(preview["assembly"]).fingerprint}

    again = peer()
    again("translate", native=where["native"])
    key = [(fact.tap, fact.turn, fact.run, fact.actor, fact.body, fact.src) for fact in again.facts]
    assert key == [(fact.tap, fact.turn, fact.run, fact.actor, fact.body, fact.src) for fact in host.facts if fact.src]


REFUSED = [
    ({"tools": {"deferred": True}}, "tools.deferred"),
    ({"tool_output_token_limit": "many"}, "invalid type"),
    ({"approval_policy": "always"}, "owns approval_policy"),
    ({"features": {"plugins": True}}, "owns features.plugins"),
]


@pytest.mark.parametrize(("config", "words"), REFUSED)
def test_a_setting_the_agent_does_not_know_is_refused_before_any_model_call(peer, tmp_path, config, words):
    with Endpoint(Script(()), tmp_path / "w.jsonl", tmp_path / "b") as endpoint:
        host = peer()
        error = host.reply(host.send("preview", job=job((), settings={"config": config}), model=model(endpoint), grant=grant(tmp_path / "g")))["error"]
        assert error["code"] == "invalid" and words in error["detail"]
        assert endpoint.records == []


def test_a_cancelled_turn_ends_and_leaves_no_process(peer, tmp_path):
    with Endpoint(Script(((Reply(block=True),),)), tmp_path / "w.jsonl", tmp_path / "b") as endpoint:
        host, where = peer(), grant(tmp_path / "g")
        host("open", job=job(()), model=model(endpoint), grant=where)
        host("put", turn=1, names=[])
        endpoint.open_turn(1)
        turn = host.send("turn", turn=1, text="SYNTHETIC one")
        # The endpoint records a blocked request only when it is released, so watch its body arrive.
        deadline = time.monotonic() + 20
        while not (tmp_path / "b").is_dir() or not any((tmp_path / "b").iterdir()):
            assert time.monotonic() < deadline, "the agent never asked its model"
            time.sleep(0.05)
        timer = threading.Timer(30, host.process.kill)
        timer.start()
        host.send("cancel")
        assert host.reply(turn)["ok"]["status"] == "cancelled"
        timer.cancel()
        endpoint.release()
        host("finish")
    assert [fact.body.status for fact in host.tap("run.end")] == ["cancelled"]
    listing = subprocess.run(["/bin/ps", "axeww", "-o", "command="], capture_output=True, text=True, errors="replace").stdout
    assert f"CODEX_HOME={where['home']}/codex" not in listing


def test_a_failed_model_is_a_failed_turn_with_the_agents_reason(peer, tmp_path):
    quota = Reply(status=429, code="insufficient_quota", message="SYNTHETIC quota", times=9)
    with Endpoint(Script(((quota,),)), tmp_path / "w.jsonl", tmp_path / "b") as endpoint:
        host = peer()
        host("open", job=job(("issue",)), model=model(endpoint), grant=grant(tmp_path / "g"))
        host("put", turn=1, names=[])
        endpoint.open_turn(1)
        assert host("turn", turn=1, text="SYNTHETIC one")["status"] == "failed"
        host("finish")
    assert [fact.body.issue.cause for fact in host.tap("run.end")] == ["provider"]


def test_a_skill_is_taken_from_the_repository_and_shown_to_the_model(peer, tmp_path):
    repository = tmp_path / "skills"
    (repository / "tables").mkdir(parents=True)
    text = "---\nname: tables\ndescription: SYNTHETIC\n---\n\nUse two columns.\n"
    (repository / "tables/SKILL.md").write_text(text)
    git = ["git", "-C", str(repository), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run([*git[:3], "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "one"], check=True)
    revision = subprocess.run([*git[:3], "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    (repository / "tables/SKILL.md").write_text("dirty")
    change, where = SkillText(name="tables", revision=revision), grant(tmp_path / "g")
    host = peer("--skills", str(repository))
    staged = host("stage", change=json.loads(change.model_dump_json()), grant=where)
    material = Path(where["home"], staged["root"])
    assert (material / "SKILL.md").read_text() == text
    kept = tmp_path / "kept"
    shutil.copytree(material, kept)
    with Endpoint(Script(((Reply(text="ok"),),)), tmp_path / "w.jsonl", tmp_path / "bodies") as endpoint:
        host = peer("--skills", str(repository))
        host("open", job=job(("skill.activation",), texts=("Follow $tables",), change=change, material={"skill:tables": str(kept)}), model=model(endpoint), grant=grant(tmp_path / "t"))
        host("put", turn=1, names=[])
        endpoint.open_turn(1)
        host("turn", turn=1, text="Follow $tables")
        host("finish")
        body = (tmp_path / "bodies" / endpoint.records[0]["body_sha256"]).read_text()
    assert "Use two columns." in body and "dirty" not in body
    built = host.tap("assembly")[0].body
    installed = built.skills["tables"]
    assert set(built.skills) == set(built.policies["skill_trees"]) == {"tables"} and "skill-creator" in built.policies["bundled_skills"]
    assert [(fact.body.name, fact.body.sha256) for fact in host.tap("skill.activation")] == [("tables", installed)]


def test_a_turn_with_a_command_asks_for_nothing_outside(peer, tmp_path):
    """The proxy sees what honours the proxy variables. The second run shows that it would have seen Codex's plugin check."""
    script = Script(((Reply(calls=(("exec_command", {"cmd": "echo hi"}),)), Reply(text="ok")),))
    with Outside(tmp_path / "off.jsonl") as off, Outside(tmp_path / "on.jsonl") as on, Endpoint(script, tmp_path / "w.jsonl", tmp_path / "b") as endpoint:
        host = peer(env=off.env)
        host("open", job=job(()), model=model(endpoint), grant=grant(tmp_path / "g"))
        host("put", turn=1, names=[])
        endpoint.open_turn(1)
        assert host("turn", turn=1, text="SYNTHETIC one")["status"] == "completed"
        host("finish")
        config = tmp_path / "g/home/codex/config.toml"
        config.write_text(config.read_text().replace('"plugins" = false', '"plugins" = true'))
        env = {"PATH": os.defpath, "HOME": str(config.parent), "CODEX_HOME": str(config.parent), "CANDLE_MODEL_KEY": endpoint.key, **on.env}
        subprocess.run([os.path.realpath(BINARY or ""), "exec", "--skip-git-repo-check", "x"], cwd=tmp_path / "g/home/data", env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=40)
        assert "github.com" in {entry["host"] for entry in on.records}
        assert off.records == []


def test_a_skill_nobody_planned_shows_in_the_assembly(peer, tmp_path):
    with Endpoint(Script(((Reply(text="ok"),), (Reply(text="ok"),))), tmp_path / "w.jsonl", tmp_path / "b") as endpoint:
        host, where = peer(), grant(tmp_path / "g")
        host("open", job=job((), texts=("one", "two"), script=((), ())), model=model(endpoint), grant=where)
        for number in (1, 2):
            host("put", turn=number, names=[])
            endpoint.open_turn(number)
            host("turn", turn=number, text="x")
            extra = Path(where["home"], "codex/skills/extra")
            extra.mkdir(exist_ok=True)
            (extra / "SKILL.md").write_text("---\nname: extra\ndescription: SYNTHETIC\n---\n")
        first, second = (fact.body for fact in host.tap("assembly"))
        host("finish")
    assert first.skills == {} and set(second.skills) == {"extra"} and first.fingerprint != second.fingerprint
