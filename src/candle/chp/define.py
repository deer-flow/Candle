"""Load the closed YAML shapes and bind them to one manifest."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import Field, model_validator

from candle.chp.dialects import canonical
from candle.chp.endpoint import Reply, Script
from candle.chp.records import Arm, Condition, Experiment, Task
from candle.chp.schema import Change, Intent, Lever, Manifest, NativeCall, Nth, Setting, Shape, SkillText, SourcePatch, logical


class _Loader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are not allowed")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            name = self.construct_object(key)
            if not isinstance(name, str) or name in seen:
                raise ValueError(f"expected a unique string key, got {name!r}")
            seen.add(name)
        return super().construct_mapping(node, deep)


def yaml_data(text: str) -> Any:
    return yaml.load(text, Loader=_Loader)


def load[T: Shape](path: Path, shape: type[T]) -> T:
    return _parse(path, shape, path.read_bytes())


def _parse[T: Shape](path: Path, shape: type[T], raw: bytes) -> T:
    try:
        data = yaml_data(raw.decode())
        if shape is Experiment and isinstance(data, dict) and type(data.get("chp")) is not int:
            raise ValueError("chp must be an integer")
        return shape.model_validate_json(canonical(data))
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as error:
        raise ValueError(f"{path}: {error}") from error


def relative(name: str) -> str:
    logical(f"inputs/{name}")
    return name


def identifier(name: str) -> str:
    if "/" in relative(name):
        raise ValueError(f"expected one path component: {name!r}")
    return name


def load_experiment(path: Path, *, raw: bytes | None = None) -> Experiment:
    exp = load(path, Experiment) if raw is None else _parse(path, Experiment, raw)
    if len(set(exp.tasks)) != len(exp.tasks) or set(exp.arms) != {"control", "treatment"}:
        raise ValueError("expected distinct tasks and both arms")
    for name in exp.tasks:
        identifier(name)
    for arm in exp.arms:
        change(exp, arm, None)
    catalog(exp)
    if exp.tools is not None and (len(set(exp.tools)) != len(exp.tools) or any(not name.strip() for name in exp.tools)):
        raise ValueError("expected distinct nonempty tool names")
    _conditions(exp.conditions)
    return exp


def catalog(exp: Experiment) -> tuple[SkillText, ...]:
    names = {exp.change["name"].casefold()} if exp.change["kind"] == "skill" else set()
    fixed = []
    for item in exp.skills:
        if set(item) != {"name", "revision"} or not item["revision"].strip():
            raise ValueError("a catalog entry needs name and revision")
        name = identifier(item["name"]).casefold()
        if name in names:
            raise ValueError("duplicate or changing skill in fixed catalog")
        names.add(name)
        fixed.append(SkillText(**item))
    return tuple(sorted(fixed, key=lambda s: s.name))


def upload_name(name: str) -> str:
    relative(name)
    if not unicodedata.is_normalized("NFC", name) or len(name.encode()) > 200 or any(unicodedata.category(c) == "Cc" for c in name):
        raise ValueError(f"invalid upload name {name!r}")
    return name.casefold()


def load_task(path: Path) -> Task:
    task = load(path, Task)
    _conditions(task.conditions)
    identifier(task.id)
    if len({check.id for check in task.checks}) != len(task.checks):
        raise ValueError("duplicate check id")
    checks = []
    for check in task.checks:
        needs = []
        for need in check.needs:
            if need.tap == "native":
                if check.type != "probe" or "level" in need.model_fields_set and need.level != "observed":
                    raise ValueError("native records support observed probes only")
                for name in need.fields:
                    relative(name)
                need = need.model_copy(update={"level": "observed"})
            needs.append(need)
        checks.append(check.model_copy(update={"needs": tuple(needs)}))
        if "publish" in check.params:
            fields = check.params["publish"]
            if check.type != "probe" or not isinstance(fields, list) or not all(isinstance(k, str) and all(k.split(".")) for k in fields) or len(fields) != len(set(fields)):
                raise ValueError("publish needs distinct probe field paths")
        if check.path is not None:
            logical(check.path)
        if check.type == "probe" and (not check.run or not re.fullmatch(r"probe\.py:[a-zA-Z_]\w*", check.run)):
            raise ValueError("a probe needs probe.py:function")
        if check.type in {"json_file", "file_exists"} and not check.path:
            raise ValueError("a file check needs a path")
    uploads = set()
    for turn in task.turns:
        for name in turn.files:
            key = upload_name(name)
            if key in uploads:
                raise ValueError(f"duplicate upload {name!r}")
            uploads.add(key)
        for name in turn.snapshots:
            logical(name)
        if len(set(turn.snapshots)) != len(turn.snapshots):
            raise ValueError("duplicate snapshot")
    return task.model_copy(update={"checks": tuple(checks)})


def substitute(value: Any, roots: dict[str, str]) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{(inputs|work|deliver)\}", lambda m: roots[m[1]], value)
    if isinstance(value, dict):
        return {key: substitute(item, roots) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, roots) for item in value]
    return value


def _lever(name: str, manifest: Manifest | None) -> Lever:
    if not name or not all(name.split(".")):
        raise ValueError("empty lever or path component")
    if manifest and name in manifest.levers:
        lever = manifest.levers[name]
    else:
        parts = name.split(".")
        section = parts.pop(0) if parts[0] in ("config", "context") else "config"
        lever = Lever(path=tuple(parts), section=section)
    if not lever.path or not all(lever.path):
        raise ValueError("empty lever path")
    return lever


def change(exp: Experiment, arm: Arm, manifest: Manifest | None) -> Change:
    design, spec = exp.change, exp.arms[arm]
    kind = design.get("kind")
    if kind == "setting" and set(design) == {"kind", "lever"} and isinstance(design["lever"], str):
        if set(spec) != {"value"} and not (set(spec) == {"absent"} and spec["absent"] is True):
            raise ValueError("a setting arm needs value or absent: true")
        lever = _lever(design["lever"], manifest)
        return Setting(lever=design["lever"], path=lever.path, section=lever.section, value=spec.get("value"), present="value" in spec)
    if kind == "source" and set(design) == {"kind", "revision"} and set(spec) == {"patch"}:
        source = SourcePatch(**design, **spec)
        if source.patch is not None:
            relative(source.patch)
        if source.revision:
            return source
    if kind == "skill" and set(design) == {"kind", "name"} and set(spec) == {"revision"}:
        skill = SkillText(**design, **spec)
        identifier(skill.name)
        if skill.revision:
            return skill
    raise ValueError(f"invalid change or {arm} arm")


def _conditions(conditions):
    for condition in conditions:
        for option in condition.any:
            if set(option) != {"lever", "value"} or not isinstance(option["lever"], str) or not option["lever"]:
                raise ValueError("a condition alternative needs lever and value")


def settings(conditions: tuple[Condition, ...], manifest: Manifest, changing: Change) -> dict[str, dict[str, Any]]:
    _conditions(conditions)
    result = {}
    paths = [(changing.section, *changing.path)] if isinstance(changing, Setting) else []
    for condition in conditions:
        selected = next((item for item in condition.any if item["lever"] in manifest.levers), None)
        if selected is None:
            raise ValueError(f"no supported condition among {[item['lever'] for item in condition.any]}")
        lever = _lever(selected["lever"], manifest)
        key = (lever.section, *lever.path)
        if any(key[: len(other)] == other or other[: len(key)] == key for other in paths):
            raise ValueError(f"overlapping settings at {key}")
        paths.append(key)
        target = result
        for part in key[:-1]:
            target = target.setdefault(part, {})
        target[key[-1]] = selected["value"]
    return result


class Failure(Shape):
    status: int | None = Field(default=None, ge=400, le=599)
    drop: bool = False
    times: Nth | None = None
    code: str | None = None
    message: str = "scripted provider failure"

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.status is not None) == self.drop:
            raise ValueError("specify a failure status or drop")
        return self


class Step(Shape):
    text: str = ""
    tools: tuple[Intent, ...] = ()
    block: bool = False
    fail: Failure | None = None


class Summary(Shape):
    text: str
    markers: dict[str, str] = Field(default_factory=dict)


class ScriptSpec(Shape):
    turns: tuple[tuple[Step, ...], ...]
    summary: Summary | None = None

    def intents(self, roots: dict[str, str]) -> tuple[tuple[tuple[Intent, ...], ...], ...]:
        def bind(item: Intent) -> Intent:
            return Intent(intent=item.intent, args=substitute(item.args, roots))

        return tuple(tuple(tuple(bind(item) for item in step.tools) for step in turn) for turn in self.turns)

    def lower(self, roots: dict[str, str], calls: tuple[tuple[tuple[NativeCall, ...], ...], ...]) -> Script:
        def reply(step: Step, native: tuple[NativeCall, ...]) -> Reply:
            if bool(step.tools) != bool(native):
                raise ValueError("preview changed a step with or without tools")
            return Reply(text=substitute(step.text, roots), calls=tuple((call.name, call.args) for call in native), block=step.block, **(step.fail.model_dump() if step.fail else {}))

        actors = {"system:compaction": Reply(text=substitute(self.summary.text, roots))} if self.summary else {}
        turns = tuple(tuple(reply(step, tools) for step, tools in zip(turn, lowered, strict=True)) for turn, lowered in zip(self.turns, calls, strict=True))
        return Script(turns=turns, actors=actors)


def load_script(path: Path) -> ScriptSpec:
    script = load(path, ScriptSpec)
    for turn in script.turns:
        for step in turn:
            if step.block and step.fail:
                raise ValueError("a step cannot both block and fail")
            if any(not tool.intent for tool in step.tools):
                raise ValueError("empty intent")
    return script
