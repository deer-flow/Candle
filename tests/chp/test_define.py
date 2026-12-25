import pytest

from candle.chp import define
from candle.chp.records import Condition
from candle.chp.schema import Lever, Manifest, NativeCall, Setting


def test_strict_yaml(tmp_path):
    path = tmp_path / "task.yaml"
    base = "id: a\nchecks: [{id: a, type: delivered}]\nturns: [{text: ok}]\n"
    path.write_text(base)
    assert define.load_task(path).id == "a"
    for invalid in ("id: b", "junk: false", "budget: {wall_seconds: '2'}", "markers: {a: &x 1, b: *x}", "conditions: [{any: [{lever: path}]}]"):
        path.write_text(base + invalid)
        with pytest.raises(ValueError):
            define.load_task(path)


def test_lever_alternatives_and_overlap(tmp_path):
    host = Manifest(protocol="chp/1", host="fake", version="1", build={}, taps=(), roots={}, changes=("setting",), dialects=(), assembly="effective", levers={"a.b": Lever(path=("v",), section="context"), "other": Lever(path=("a", "x"))})
    path = tmp_path / "exp.yaml"
    path.write_text("chp: 1\nname: x\ntasks: [x]\nchange: {kind: setting, lever: a.b}\narms: {control: {absent: true}, treatment: {value: null}}")
    exp = define.load_experiment(path)
    a, b = (define.change(exp, arm, host) for arm in ("control", "treatment"))
    assert a.path == ("v",) and a.section == "context" and not a.present and b.present and b.value is None
    host_path = define.change(exp, "control", host.model_copy(update={"levers": {}}))
    assert host_path.path == ("a", "b")
    conditions = (Condition(any=({"lever": "missing", "value": 1}, {"lever": "other", "value": False})),)
    assert define.settings(conditions, host, a) == {"config": {"a": {"x": False}}}
    with pytest.raises(ValueError, match="overlap"):
        define.settings(conditions, host, Setting(lever="a", path=("a",)))
    with pytest.raises(ValueError, match="no supported"):
        define.settings((Condition(any=({"lever": "a.x", "value": 0},)),), host, a)


def test_script_lowering_and_placeholders(tmp_path):
    path = tmp_path / "script.yaml"
    path.write_text("""
turns:
  - - tools: [{intent: deliver, args: {paths: ["{deliver}/a"]}}]
      fail: {status: 429, times: 1, code: slow, message: retry}
    - text: "{work} {keep}"
    - fail: {drop: true}
    - block: true
summary: {text: "{inputs}", markers: {m: foo}}
""")
    spec = define.load_script(path)
    roots = dict(inputs="i", work="w", deliver="d")
    assert spec.intents(roots)[0][0][0].args == {"paths": ["d/a"]}
    script = spec.lower(roots, (((NativeCall(name="x", args={"file": "a"}),), (), (), ()),))
    first, second, third, last = script.turns[0]
    assert first.calls == (("x", {"file": "a"}),) and (first.status, first.times, first.code, first.message) == (429, 1, "slow", "retry")
    assert second.text == "w {keep}" and third.drop and last.block and script.actors["system:compaction"].text == "i"
    path.write_text("turns: [[{fail: {status: 500, drop: true}}]]")
    with pytest.raises(ValueError):
        define.load_script(path)


def test_upload_names_are_portable_across_turns(tmp_path):
    import json

    path = tmp_path / "task.yaml"

    def load(*names):
        path.write_text(json.dumps(dict(id="x", checks=[dict(id="c", type="delivered")], turns=[dict(text="x", files=[name]) for name in names])))
        return define.load_task(path)

    assert load("é" * 100, "B").turns[0].files == ("é" * 100,)
    for names in [("é" * 100 + "a",), ("e\u0301",), ("a\x7f",), ("b\x85",), ("b\n",), ("Straße", "STRASSE"), ("x", "x"), ("X", "x")]:
        with pytest.raises(ValueError):
            load(*names)


def test_catalog_and_publish_declarations(tmp_path):
    import json

    from test_plan import library

    path = library(tmp_path, "skill")
    base = json.loads(path.read_text())
    first = dict(name="manual", revision="v1")
    for bad in ([first, first], [dict(first, name="memo")], [dict(first, revision=" ")], [dict(first, name="../x")], [dict(first, extra="missing")]):
        path.write_text(json.dumps(dict(base, skills=bad)))
        with pytest.raises(ValueError):
            define.load_experiment(path)
    path.write_text(json.dumps(dict(base, tools=["a", "a"])))
    with pytest.raises(ValueError):
        define.load_experiment(path)
    check = dict(id="x", type="probe", run="probe.py:x", needs=[dict(tap="native")])
    for publish in (["c.count"], "x", ["x", "x"], [1], ["a..b"]):
        path.write_text(json.dumps(dict(id="a", turns=[dict(text="t")], checks=[dict(check, params=dict(publish=publish))])))
        if publish == ["c.count"]:
            assert define.load_task(path).checks[0].needs[0].level == "observed"
        else:
            with pytest.raises(ValueError):
                define.load_task(path)
