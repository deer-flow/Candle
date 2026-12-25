import json
import sys

import pytest

from candle.chp.plan import PlanRefused, plan
from candle.chp.records import Plan
from candle.chp.seal import tree

FAKE = r"""
import hashlib, http.client, json, os, shutil, sys, threading, time
from pathlib import Path
from candle.chp import peer, schema as s
from candle.chp.dialects import digest

mode = sys.argv[1]
class Fake(peer.Host):
    def hello(self):
        taps = ("assembly","run.end","model.answer","conversation","loaded","skill.activation","issue")
        return s.Manifest(protocol="chp/1",host="test",version="2" if mode=="drift" else "1",build={"dependencies":"1"*64},
            taps=tuple(s.Tap(tap=name,digest="0"*64) for name in taps), changes=("setting","skill","source"), cancel="soft",
            roots={k:"/"+k for k in s.ROOTS},dialects=("openai.chat",),assembly="effective",levers={"switch":s.Lever(path=("x",))})
    def stage(self,change,grant):
        root=Path(grant.home)/"export"
        root.mkdir()
        if change.kind=="skill":
            marker=change.revision if mode=="header" else "same"
            (root/"SKILL.md").write_text(f"---\nname: memo\nmarker: {marker}\n---\n{change.revision}\n")
            return s.Staged(root="export")
        base=Path(grant.home)/"base"
        base.mkdir()
        (base/"a.txt").write_bytes(b"a\n")
        if change.patch:
            assert (Path(grant.drop)/change.patch).read_bytes().endswith(b"+b\n")
        (root/"a.txt").write_bytes(b"b\n" if change.patch and mode!="bad-patch" else b"a\n")
        return s.Staged(root="export",base="base")
    def build(self,job,model):
        self.model=model
        self.loaded=None
        settings,skills={},{}
        if job.change.kind=="setting":
            settings["x"]=False if mode=="unchanged" else job.change.value
        if job.change.kind=="source":
            files={"a.txt":hashlib.sha256((Path(job.material["source"])/"a.txt").read_bytes()).hexdigest()}
            self.loaded=s.Loaded(tree_sha256=digest(files),settings_sha256=digest({}),files=files)
        if job.change.kind=="skill":
            skills["memo"]=hashlib.sha256((Path(job.material["skill:memo"])/"SKILL.md").read_bytes()).hexdigest()
        trees={name:digest({"SKILL.md":sha}) for name,sha in skills.items()}
        self.assembly=s.Assembly(model=model.name,level="effective",settings=settings,skills=skills,policies={"skill_trees":trees})
    def ask(self,preview=False):
        con=http.client.HTTPConnection("127.0.0.1",int(self.model.base_url.split(":")[-1].split("/")[0]),timeout=3)
        if preview:
            con.request("GET","/v1/models")
        else:
            con.request("POST","/v1/chat/completions",json.dumps({"messages":[{"role":"user","content":"hi"}]}),{"authorization":"Bearer "+self.model.key})
        response=con.getresponse()
        response.read()
        con.close()
        return response.status
    def preview(self,job,model,grant):
        self.build(job,model)
        if mode=="request": self.ask(True)
        return s.Preview(assembly=self.assembly,loaded=self.loaded,calls=tuple(tuple(() for step in turn) for turn in job.script))
    def open(self,job,model,grant):
        self.build(job,model)
        self.grant=grant
        self.cancelled=threading.Event()
        self.runs=[]
        for key in s.ROOTS: Path(key).mkdir()
        if mode=="outside": Path("../outside").touch()
        if mode=="link": Path("work/draft").symlink_to("../native")
        if mode=="early": Path("inputs/later").touch()
        return s.Opened(thread="one",data={k:str(Path(k).absolute()) for k in s.ROOTS},loaded=self.loaded)
    def put(self,turn,names):
        for name in names: shutil.copyfile(Path(self.grant.drop)/name,Path("inputs")/name)
        if mode=="tamper": Path("inputs/now").write_text("changed")
        return s.Put(accepted=names)
    def turn(self,number,text,ms):
        assert 0<ms<=5000
        run=f"r{number}"
        self.runs.append(run)
        if mode=="die": os._exit(5)
        if mode!="missing":
            a=self.assembly.model_copy(update={"model":"foreign"}) if mode=="wrong" and number==2 else self.assembly
            self.send.fact("assembly",a,turn=number,run=run)
            if mode=="wrong" and number==2:
                assert not self.cancelled.wait(0.18)
        if mode=="stall":
            assert self.cancelled.wait(4)
        else:
            status=self.ask()
            if status==403:
                assert self.cancelled.wait(2)
        Path("work/draft").write_text(text) if mode!="link" else None
        state="cancelled" if self.cancelled.is_set() else "completed"
        self.send.fact("run.end",s.RunEndBody(status=state),turn=number,run=run)
        return s.TurnEnd(run=run,status=state)
    def cancel(self):
        self.cancelled.set()
    def finish(self):
        Path("native/journal").write_text("finished")
        return tuple(self.runs),True,self.loaded
    def translate(self,native):
        assert (native/"journal").read_text()=="finished"
        if mode=="unsupported": raise peer.Refused("unsupported")
fake=Fake()
peer.serve(lambda:fake)
if mode=="late" and hasattr(fake,"runs"):
    fake.send.fact("assembly",fake.assembly,turn=2)
"""


def library(root, kind="setting", reps=1, extra=""):
    (root / "tasks/a/files").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "tasks/a/files/now").write_text("A")
    (root / "tasks/a/files/later").write_text("B")
    (root / "tasks/a/task.yaml").write_text(
        """
id: a
budget: {wall_seconds: 5}
turns:
  - {text: 'one {inputs}', files: [now], snapshots: [work/draft, deliver/missing]}
  - {text: two, files: [later], snapshots: [work/draft]}
checks:
  - id: c
    type: file_exists
    path: work/draft
    needs: [{tap: issue, level: observed, fields: [cause]}, {tap: issue, fields: [code]}]
"""
        + extra
    )
    (root / "scripts/a.yaml").write_text("turns: [[{text: first}], [{text: last}]]")
    change, control, treatment = {
        "setting": ({"lever": "switch"}, {"value": 0}, {"value": False}),
        "skill": ({"name": "memo"}, {"revision": "v1"}, {"revision": "v2"}),
        "source": ({"revision": "rev"}, {"patch": None}, {"patch": "change.patch"}),
    }[kind]
    (root / "change.patch").write_text("--- a/lib/a.txt\n+++ b/lib/a.txt\n@@ -1 +1 @@\n-a\n+b\n")
    path = root / "experiment.yaml"
    path.write_text(json.dumps(dict(chp=1, name="example", tasks=["a"], trials=reps, change=dict(kind=kind, **change), arms=dict(control=control, treatment=treatment))))
    (root / "fake.py").write_text(FAKE)
    return path


def host(root, mode="ok"):
    return [sys.executable, str(root / "fake.py"), mode]


def test_plan_negotiates_and_freezes(tmp_path):
    out = tmp_path / "out"
    frozen = plan(library(tmp_path, reps=2), host(tmp_path), out, timeout=3)
    assert Plan.model_validate_json((out / "plan.json").read_bytes()) == frozen and tree(out / "staged") == frozen.staged
    assert [s.arm for s in frozen.schedule] == ["control", "treatment", "treatment", "control"]
    assert frozen.changed["leaves"] == [["x"]] and not frozen.changed["host_specific"]
    issues = next(n for n in frozen.selected if n.tap == "issue")
    assert issues.level == "closed" and issues.fields == ("cause", "code")
    assert "delivery" in frozen.unmet and frozen.cells[0].job.taps == frozen.cells[1].job.taps
    assert frozen.cells[0].job.texts == ("one /inputs", "two") and not (out / "trials").exists()


@pytest.mark.parametrize(("kind", "mode", "code"), [("setting", "request", "preview_request"), ("setting", "unchanged", "unchanged"), ("source", "bad-patch", "patch"), ("skill", "header", "skill")])
def test_refused_before_trials(tmp_path, kind, mode, code):
    out = tmp_path / "out"
    with pytest.raises(PlanRefused) as error:
        plan(library(tmp_path, kind), host(tmp_path, mode), out, timeout=3)
    assert error.value.code == code
    assert {p.name for p in out.iterdir()} == {"places.jsonl"}
    rows = [json.loads(line) for line in (out / "places.jsonl").read_text().splitlines()]
    assert {r["generation"] for r in rows if r["state"] == "owned"} == {r["generation"] for r in rows if r.get("clean")}


def test_missing_required_tap(tmp_path):
    path = library(tmp_path)
    task = tmp_path / "tasks/a/task.yaml"
    task.write_text(task.read_text().replace("tap: issue", "tap: context.pass"))
    with pytest.raises(PlanRefused, match="missing_tap: context.pass"):
        plan(path, host(tmp_path), tmp_path / "out", timeout=2)


@pytest.mark.parametrize("kind", ["source", "skill"])
def test_verified_materials(tmp_path, kind):
    frozen = plan(library(tmp_path, kind), host(tmp_path), tmp_path / "out", timeout=3)
    left, right = frozen.cells
    assert frozen.changed["trees"]["control"] != frozen.changed["trees"]["treatment"]
    if kind == "source":
        assert frozen.changed["files"] == ["a.txt"] and left.fingerprint == right.fingerprint
        assert right.preview.loaded.tree_sha256 == frozen.changed["trees"]["treatment"]
    else:
        assert frozen.changed["files"] == ["SKILL.md"] and left.fingerprint != right.fingerprint
        assert right.preview.assembly.skills["memo"] == frozen.changed["text_sha256"]["treatment"]


def test_assembly_diff_is_canonical_and_names_are_unique():
    from candle.chp.plan import assembly_diff
    from candle.chp.schema import Assembly, Layer, ToolDef

    a, b = Layer(name="a"), Layer(name="b")
    t, u = ToolDef(name="t"), ToolDef(name="u")
    first = Assembly(level="effective", model="m", tools=(t, u), layers=(a, b), settings={"absent": None, "nested": {"a.b": False}})
    second = first.model_copy(update={"tools": (u, t), "layers": (b, a), "settings": {"nested": {"a.b": 0}, "new": None}, "native": {"x": "changed"}})
    assert assembly_diff(first, second) == [
        dict(kind="changed", path=["layer_order"]),
        dict(kind="removed", path=["settings", "absent"]),
        dict(kind="changed", path=["settings", "nested", "a.b"]),
        dict(kind="added", path=["settings", "new"]),
    ]
    assert assembly_diff(first, first.model_copy(update={"tools": (u, t)})) == []
    for bad in ({"tools": (t, t)}, {"layers": (a, a)}, {"layers": (Layer(name=""),)}):
        with pytest.raises(PlanRefused, match="unique"):
            assembly_diff(first, first.model_copy(update=bad))


@pytest.mark.parametrize("kind", ["setting", "skill"])
def test_fixed_catalog_in_preview_and_execution(tmp_path, kind):
    from candle.chp import archive, grade, rules, run
    from candle.chp.dialects import digest

    path = library(tmp_path)
    (tmp_path / "tasks/a/task.yaml").write_text("id: a\nturns: [{text: First, files: [now]}, {text: Again, files: [later]}]\nchecks: [{id: ok, type: file_exists, path: inputs/later}]")
    config = json.loads(path.read_text())
    config["skills"] = [dict(name="tables", revision="v2")]
    if kind == "setting":
        config["skills"].append(dict(name="notes", revision="v1"))
        config.update(change=dict(kind=kind, lever="tools.output_limit"), arms=dict(control=dict(value=40), treatment=dict(value=80)))
    else:
        config.update(change=dict(kind=kind, name="notes"), arms=dict(control=dict(revision="v1"), treatment=dict(revision="v2")))
    path.write_text(json.dumps(config))
    out = tmp_path / "out"
    command = [sys.executable, "-m", "candle.hosts.reference"]
    frozen = plan(path, command, out, timeout=6)
    paths = [change["path"] for change in frozen.changed["assembly"]["a"]]
    assert paths == ([["settings", "output_limit"]] if kind == "setting" else [["policies", "skill_trees", "notes"], ["skills", "notes"]])
    for cell in frozen.cells:
        assert [s.name for s in cell.job.skills] == sorted(i["name"] for i in config["skills"])
        assert set(cell.preview.assembly.skills) == {"tables", "notes"}
        for name in ("tables", "notes"):
            folder = out / "staged" / cell.job.material[f"skill:{name}"]
            assert "examples/example.txt" in tree(folder)
            assert cell.preview.assembly.policies["skill_trees"][name] == digest(tree(folder))
    assert len(run.run(out, command)) == 2
    for slot in frozen.schedule:
        t = archive.read_trial(out, slot)
        assert rules.access(t).fields["skills"] == "agree"
        assert grade.grade_trial(out, frozen, slot)["passed"]
        assert t.data["files/inputs/now"] == b"A" and t.data["files/inputs/later"] == b"B"


@pytest.mark.parametrize("fault", ["extra-skill", "missing", "helper", "rename", "no-receipt"])
def test_catalog_compares_all_installed_bytes(tmp_path, fault):
    from io import BytesIO

    from candle.chp import peer
    from candle.chp import schema as s
    from candle.chp.plan import _check_catalog
    from candle.hosts.reference.__main__ import Reference

    agent = Reference("extra-skill" if fault == "extra-skill" else None)
    agent.send = peer.Sender(BytesIO())
    manifest = agent.hello()
    skills = tuple(s.SkillText(name=n, revision="v1") for n in ("notes", "tables"))
    staged = tmp_path / "staged"
    staged.mkdir()
    grant = s.Grant(home=str(staged), drop=str(staged / "in"), native=str(staged / "native"))
    paths = {f"skill:{skill.name}": agent.stage(skill, grant).root for skill in skills}
    frozen = tree(staged)
    job = s.Job(task="x", texts=("x",), taps=tuple(t.tap for t in manifest.taps), skills=skills, material=paths, change=s.Setting(lever="tools.output_limit", path=("output_limit",), value=3))
    home = tmp_path / "home"
    home.mkdir()
    model = s.Model(base_url="http://127.0.0.1:1/v1", key="unused", dialect="openai.chat")
    private = job.model_copy(update={"material": {key: str(staged / path) for key, path in paths.items()}})
    preview = agent.preview(private, model, grant.model_copy(update={"home": str(home)})).assembly
    if fault != "extra-skill":
        _check_catalog(preview, job, frozen)
    if fault == "helper":
        (home / "installed/notes/examples/example.txt").write_text("Changed")
        preview.policies["skill_trees"] = agent._catalog()[1]
    if fault == "missing":
        del preview.skills["notes"]
    if fault == "rename":
        preview.skills["other"] = preview.skills.pop("notes")
    if fault == "no-receipt":
        del preview.policies["skill_trees"]
    with pytest.raises(PlanRefused, match="skill"):
        _check_catalog(preview, job, frozen)


def test_live_plan_pins_private_route_without_scripting(tmp_path):
    from candle.chp.dialects import digest

    path = library(tmp_path)
    (tmp_path / "scripts/a.yaml").unlink()
    data = json.loads(path.read_text())
    url = "http://127.0.0.1:1/private-route"
    data["model"] = dict(url=url, model="private-selector", key="TEST_MODEL_CREDENTIAL", dialect="openai.chat")
    path.write_text(json.dumps(data))
    out = tmp_path / "out"
    frozen = plan(path, host(tmp_path), out, timeout=5)
    assert frozen.source == "live" and frozen.experiment.model.url == "sha256:" + digest(url)
    assert all(cell.job.script == () and not cell.preview.calls for cell in frozen.cells)
    assert all(url.encode() not in p.read_bytes() for p in out.rglob("*") if p.is_file())
    assert frozen.place.kind == "process" and not frozen.place.enforced


@pytest.mark.parametrize("interrupt", [False, True])
def test_preview_timeout_or_interruption_has_a_durable_release(tmp_path, monkeypatch, interrupt):
    from pathlib import Path

    from candle.chp.session import Session

    path = library(tmp_path)
    fake = tmp_path / "fake.py"
    fake.write_text(fake.read_text().replace('if mode=="request": self.ask(True)', 'if mode=="timeout": time.sleep(6)'))
    out = tmp_path / "out"
    if interrupt:
        original = Session.call

        def interrupted(self, name, *args, **kwargs):
            if name == "preview":
                raise KeyboardInterrupt
            return original(self, name, *args, **kwargs)

        monkeypatch.setattr(Session, "call", interrupted)
    with pytest.raises(KeyboardInterrupt if interrupt else PlanRefused, match=None if interrupt else "deadline"):
        plan(path, host(tmp_path, "timeout"), out, timeout=2)
    hello, release, preview, cleanup = [json.loads(line) for line in (out / "places.jsonl").read_text().splitlines()]
    assert release["clean"] and hello["generation"] != preview["generation"]
    assert cleanup["state"] == "released" and cleanup["clean"] and cleanup["generation"] == preview["generation"]
    assert not Path(preview["home"]).exists() and not (out / "plan.json").exists()
