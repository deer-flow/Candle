"""Negotiate and freeze every cell before launching any trial."""

from __future__ import annotations

import hashlib
import re
import socketserver
import tempfile
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from candle.chp import define, evidence, place, rehearse, relay, seal
from candle.chp.dialects import DIALECTS, canonical, digest
from candle.chp.egress import Outside
from candle.chp.peer import plain
from candle.chp.records import LEVELS, Arm, Cell, Experiment, Need, Place, Plan, Slot, Task
from candle.chp.schema import ROOTS, RUNNER_TAPS, TAPS, Assembly, Change, Files, Job, Loaded, Manifest, Model, Preview, Problem, Setting, SkillText, SourcePatch
from candle.chp.session import Command, Session

ARMS: tuple[Arm, ...] = ("control", "treatment")


class PlanRefused(ValueError):
    def __init__(self, code: str, detail: str):
        self.code, self.detail = code, detail
        super().__init__(f"{code}: {detail}")


def require(ok: object, code: str, detail: str) -> None:
    if not ok:
        raise PlanRefused(code, detail)


def runner_sha256() -> str:
    # Pin the online executable and its protocol. Offline checks have their own identity.
    modules = ("__init__", "__main__", "define", "plan", "run", "session", "seal", "schema", "peer", "records", "endpoint", "dialects", "egress", "place", "progress", "relay")
    return digest({name: hashlib.sha256(seal.read_file(Path(__file__).parent, name + ".py")).hexdigest() for name in modules})


def schedule(exp: Experiment) -> tuple[Slot, ...]:
    slots = []
    for task in exp.tasks:
        for rep in range(1, exp.trials + 1):
            for arm in ARMS if rep % 2 else ARMS[::-1]:
                slots.append(Slot(task=task, rep=rep, arm=arm, order=len(slots)))
    return tuple(slots)


def dialect(manifest: Manifest) -> str:
    for name in manifest.dialects:
        if name in DIALECTS.values():
            return name
    raise PlanRefused("dialect", "no shared model dialect")


def resolve_needs(tasks: dict[str, Task], manifest: Manifest, kind: str) -> tuple[tuple[Need, ...], dict[str, str]]:
    required = [Need(tap=name) for name in ("assembly", "run.end", "model.answer", "conversation")]
    required.extend(Need(tap=name, level="independent") for name in RUNNER_TAPS)
    if kind == "source":
        required.append(Need(tap="loaded"))
    if kind == "skill":
        required.append(Need(tap="skill.activation"))
    for task in tasks.values():
        if task.budget.steps:
            require(task.budget.steps[0] in manifest.step_units, "step_unit", task.budget.steps[0])
        for name in task.requires:
            require(name in (*manifest.extensions, *manifest.capabilities, *rehearse.wanted((name,))), "requirement", name)
            if name in manifest.extensions:
                required.append(Need(tap="note"))
        for check in task.checks:
            for need in check.needs:
                unknown = set(need.claims) - evidence.claimable(need.tap)
                require(not unknown, "claims", f"{need.tap} has nothing to accept in {', '.join(sorted(unknown))}")
                require(not need.fields or set(need.fields) - set(need.claims), "claims", f"a check that accepts every field of {need.tap} on the host's word asks for it at closed")
            required.extend(check.needs)
            implicit = {"delivered": "delivery", "note_count": "note"}.get(check.type)
            if implicit and not any(need.tap == implicit for need in check.needs):
                required.append(Need(tap=implicit))
    selected = {}
    for need in required:
        name = need.tap
        if name == "native":
            require(need.level == "observed", "level", "native records are observations only")
        elif name not in RUNNER_TAPS:
            tap = manifest.tap(name)
            require(tap, "missing_tap", name)
            require("main" in tap.scope, "scope", name)
        previous = selected.get(name)
        if previous:
            fields = tuple(sorted(set(previous.fields + need.fields))) if previous.fields and need.fields else ()
            need = Need(tap=name, level=max(previous.level, need.level, key=LEVELS.index), fields=fields)
        selected[name] = need
    unmet = {}
    for name in TAPS:
        if not manifest.tap(name):
            unmet[name] = "not advertised"
        else:
            selected.setdefault(name, Need(tap=name, level="observed"))
    return tuple(selected.values()), unmet


def _checked(reply):
    if isinstance(reply, Problem):
        raise PlanRefused(reply.code, reply.detail)
    return reply


@contextmanager
def _visit(host: Command, timeout: float, profile: Place, owners: Path, manifest: Manifest | None, prepare=None) -> Iterator[Session]:
    with tempfile.TemporaryDirectory() as temp, Outside(Path(temp) / "egress.jsonl") as outside, Session(host, Path(temp), timeout=timeout, prepare=prepare, env=outside.env, place=profile, owners=owners) as session:
        hello = _checked(session.call("hello"))
        require(not manifest or hello.sha256 == manifest.sha256, "drift", "manifest changed")
        yield session
        _checked(session.close())


@contextmanager
def _spy(chosen: str) -> Iterator[Model]:
    # Count even requests that a model endpoint would discard before authentication.
    seen = threading.Event()

    class Spy(socketserver.BaseRequestHandler):
        def handle(self):
            seen.set()
            self.request.settimeout(0.2)
            try:
                self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass

    with socketserver.TCPServer(("127.0.0.1", 0), Spy) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield Model(base_url=f"http://127.0.0.1:{server.server_address[1]}/v1", key=uuid.uuid4().hex, dialect=chosen)
        finally:
            server.shutdown()
            thread.join(timeout=1)
            require(not seen.is_set(), "preview_request", "model contacted during preview")


def _copy_file(root: Path, name: str, dest: Path) -> None:
    data = seal.read_file(root, define.relative(name))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as stream:
        stream.write(data)


def _freeze(path: Path, staged: Path, exp: Experiment) -> tuple[dict[str, Task], dict[str, define.ScriptSpec]]:
    library = path.parent.parent if path.parent.name == "experiments" else path.parent
    tasks, scripts = {}, {}
    for name in exp.tasks:
        source, dest = library / "tasks" / name, staged / "tasks" / name
        _copy_file(library, f"tasks/{name}/task.yaml", dest / "task.yaml")
        task = define.load_task(dest / "task.yaml")
        require(task.id == name, "task", f"expected {name}, got {task.id}")
        uploads = {}
        for directory in ("files", "hidden"):
            if (source / directory).exists() or (source / directory).is_symlink():
                copied = seal.tree(source, dest / directory, sub=Path(directory))
                if directory == "files":
                    uploads = copied
        if (source / "probe.py").exists() or any(check.type == "probe" for check in task.checks):
            _copy_file(source, "probe.py", dest / "probe.py")
        for turn in task.turns:
            for item in turn.files:
                require(item in uploads, "upload", item)
        tasks[name] = task
        if exp.model:
            continue
        target = staged / "scripts" / f"{name}.yaml"
        _copy_file(library, f"scripts/{name}.yaml", target)
        script = define.load_script(target)
        require(len(script.turns) == len(task.turns), "script", f"wrong number of turns for {name}")
        scripts[name] = script
    return tasks, scripts


def _leaves(value, path=()):
    if isinstance(value, dict) and value:
        return {leaf: data for key, item in value.items() for leaf, data in _leaves(item, (*path, key)).items()}
    return {path: canonical(value)}


def _setting(left: Setting, right: Setting) -> dict:
    a, b = (_leaves(s.value, s.path) if s.present else {} for s in (left, right))
    paths = sorted(path for path in a.keys() | b.keys() if a.get(path) != b.get(path))
    require(paths, "unchanged", "no typed leaf changed")
    return {"kind": "setting", "section": left.section, "path": list(left.path), "leaves": [list(p) for p in paths]}


def _descriptor(assembly: Assembly) -> dict:
    body = assembly.model_dump(mode="json", exclude={"native"})
    for key in ("tools", "layers"):
        entries = body[key]
        if entries is not None:
            index = {entry["name"]: entry for entry in entries}
            require(len(index) == len(entries) and all(name.strip() for name in index), "assembly", f"expected unique nonempty {key} names")
            body[key] = index
            if key == "layers":
                body["layer_order"] = list(index)
    return body


def assembly_diff(left: Assembly, right: Assembly) -> list[dict]:
    """Compare the same fields as the fingerprint. Path segments keep dotted names unambiguous."""
    changes = []

    def visit(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(a.keys() | b.keys()):
                if key in a and key in b:
                    visit(a[key], b[key], [*path, key])
                else:
                    changes.append({"path": [*path, key], "kind": "added" if key in b else "removed"})
        elif canonical(a) != canonical(b):
            changes.append({"path": path, "kind": "changed"})

    visit(_descriptor(left), _descriptor(right), [])
    return changes


def _replay(base: Path, files: Files, patch: bytes) -> Files:
    """Exact unified hunks. Never execute a tool or use a patch path as a destination."""
    lines = patch.splitlines(keepends=True)
    result = files.copy()
    index = 0
    prefix = None
    while index < len(lines):
        if lines[index].startswith(b"diff --git "):
            index += 1
        if lines[index].startswith(b"index "):
            index += 1
        old, new = lines[index : index + 2]
        require(old.startswith(b"--- ") and new.startswith(b"+++ "), "patch", "expected unified diff headers")
        a, b = (define.relative(line[4:].split(b"\t")[0].rstrip().decode().removeprefix(side)) for line, side in ((old, "a/"), (new, "b/")))
        matches = [a] if a in files else [path for path in files if a.endswith("/" + path)]
        require(a == b and len(matches) == 1, "patch", f"ambiguous, missing or renamed member {a}")
        name = matches[0]
        directory = a.removesuffix(name)
        require(prefix in (None, directory) and result[name] == files[name], "patch", "inconsistent prefix or repeated member")
        prefix = directory
        before = seal.read_file(base, name).splitlines(keepends=True)
        after, cursor = [], 0
        index += 2
        while index < len(lines) and lines[index].startswith(b"@@ "):
            hunk = re.match(rb"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", lines[index])
            require(hunk, "patch", "bad hunk")
            first, count, target, total = map(int, hunk.groups(b"1"))
            first -= bool(count)
            require(cursor <= first <= len(before) and len(after) + first - cursor == target - bool(total), "patch", "bad hunk position")
            after.extend(before[cursor:first])
            cursor, index = first, index + 1
            removed = added = 0
            while (removed, added) != (count, total):
                line = lines[index]
                index += 1
                tag, data = line[:1], line[1:]
                if index < len(lines) and lines[index].startswith(b"\\ No newline at end of file"):
                    data = data.removesuffix(b"\n")
                    index += 1
                require(tag in (b" ", b"-", b"+"), "patch", "bad hunk line")
                if tag != b"+":
                    require(cursor < len(before) and before[cursor] == data, "patch", f"context mismatch in {name}")
                    cursor += 1
                    removed += 1
                if tag != b"-":
                    after.append(data)
                    added += 1
                require(removed <= count and added <= total, "patch", "bad hunk size")
        result[name] = hashlib.sha256(b"".join(after + before[cursor:])).hexdigest()
        require(result[name] != files[name], "patch", f"unchanged {name}")
    require(result != files, "patch", "empty patch")
    return result


def _skill_header(root: Path, name: str) -> bytes:
    raw = seal.read_file(root, "SKILL.md")
    raw.decode("utf-8")
    header, sep, body = raw.partition(b"\n---\n")
    require(header.startswith(b"---\n") and sep and body.strip(), "skill", "missing skill header or body")
    fields = define.yaml_data(header[4:].decode())
    require(isinstance(fields, dict) and fields.get("name") == name, "skill", "wrong skill name")
    return header


def _fixed(visit, manifest: Manifest, staged: Path, skills: tuple[SkillText, ...]) -> dict[str, str]:
    material = {}
    for skill in skills:
        root = staged / "materials/catalog" / skill.name
        with visit(manifest) as session:
            result = _checked(session.call("stage", {"grant": plain(session.grant), "change": plain(skill)}))
            _checked(session.close())
            files = seal.tree(session.home, root, sub=Path(define.relative(result.root)))
        require("SKILL.md" in files, "skill", "missing skill text")
        _skill_header(root, skill.name)
        material[f"skill:{skill.name}"] = root.relative_to(staged).as_posix()
    return material


def _stage(visit, manifest: Manifest, staged: Path, changes: dict[Arm, Change], path: Path) -> tuple[dict, dict]:
    left, right = changes.values()
    if isinstance(left, Setting):
        info = _setting(left, right)
        info["host_specific"] = left.lever not in manifest.levers
        return {arm: {} for arm in ARMS}, info
    if isinstance(left, SourcePatch):
        require(bool(left.patch) != bool(right.patch), "patch", "expected one patched arm")
    else:
        require(left.revision != right.revision, "skill", "expected different revisions")
    materials, trees, roots = {}, {}, {}
    base = staged / "materials/base"
    for arm, change in changes.items():
        root = staged / "materials" / arm / change.kind
        key = "source" if isinstance(change, SourcePatch) else f"skill:{change.name}"
        materials[arm] = {key: root.relative_to(staged).as_posix()}
        roots[arm] = root
        prepare = None
        if isinstance(change, SourcePatch) and change.patch:
            patch = staged / "patches" / change.patch
            _copy_file(path.parent, change.patch, patch)

            def prepare(home, name=change.patch):
                _copy_file(staged / "patches", name, home / "in" / name)

        with visit(manifest, prepare) as session:
            result = _checked(session.call("stage", {"grant": plain(session.grant), "change": plain(change)}))
            _checked(session.close())
            trees[arm] = seal.tree(session.home, root, sub=Path(define.relative(result.root)))
            require(trees[arm], "stage", "empty export")
            if isinstance(change, SourcePatch) and change.patch:
                require(result.base, "patch", "missing unpatched export")
                baseline = seal.tree(session.home, base, sub=Path(define.relative(result.base)))
    a, b = trees.values()
    diff = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    changed = {"kind": left.kind, "files": diff, "trees": {k: digest(v) for k, v in trees.items()}}
    if isinstance(left, SourcePatch):
        original, patched = (b, a) if left.patch else (a, b)
        changed["base_sha256"] = digest(baseline)
        require(original == baseline, "baseline", "different unpatched trees")
        try:
            replayed = _replay(base, baseline, patch.read_bytes())
        except (ValueError, IndexError) as error:
            raise PlanRefused("patch", str(error)) from error
        require(replayed == patched, "patch", "export disagrees with patch replay")
    else:
        require(diff == ["SKILL.md"] and "SKILL.md" in a and "SKILL.md" in b, "skill", "only SKILL.md may change")
        headers = [_skill_header(root, left.name) for root in roots.values()]
        texts = {arm: files["SKILL.md"] for arm, files in trees.items()}
        require(headers[0] == headers[1], "skill", "front matter changed")
        changed.update(name=left.name, text_sha256=texts)
    return materials, changed


def install(job: Job, staged: Path, home: Path) -> None:
    for key, dest in bind(job, home).material.items():
        seal.tree(staged, Path(dest), sub=Path(define.relative(job.material[key])), readonly=True)


def bind(job: Job, home: Path) -> Job:
    paths = {}
    for key in job.material:
        target = "source" if key == "source" else "skills/" + define.identifier(key.removeprefix("skill:"))
        paths[key] = str(home / "material" / target)
    return job.model_copy(update={"material": paths})


def _check_catalog(assembly: Assembly, job: Job, staged: Files) -> None:
    texts, trees = {}, {}
    for key, root in job.material.items():
        if key.startswith("skill:"):
            name = key.removeprefix("skill:")
            files = {path[len(root) + 1 :]: sha for path, sha in staged.items() if path.startswith(root + "/")}
            texts[name], trees[name] = files["SKILL.md"], digest(files)
    require(assembly.skills == texts, "skill", "installed skill names or text differ from the plan")
    require(assembly.policies.get("skill_trees", {}) == trees, "skill", "installed skill trees differ from the plan")


def check_loaded(loaded: Loaded | None, files: Files, changed: dict) -> None:
    require(loaded and loaded.tree_sha256 == digest(files), "loaded", "source tree differs")
    require(all(files.get(path) == sha for path, sha in loaded.files.items()), "loaded", "source file differs")
    targets = set(changed["files"]) if loaded.tree_sha256 != changed["base_sha256"] else set()
    require(sorted(loaded.unloaded) == sorted(targets - loaded.files.keys()), "loaded", "wrong unloaded list")


def _compare(cells: list[Cell], changed: dict) -> None:
    left, right = cells
    a, b = left.preview, right.preview
    differences = assembly_diff(a.assembly, b.assembly)
    require(canonical(plain(a)["calls"]) == canonical(plain(b)["calls"]) and a.summary == b.summary, "lowering", "arms lower the script differently")
    if changed["kind"] == "source":
        require(a.loaded.settings_sha256 == b.loaded.settings_sha256 and canonical(a.assembly.settings) == canonical(b.assembly.settings), "settings", "source settings differ")
    elif changed["kind"] == "skill":
        allowed = [["skills", changed["name"]], ["policies", "skill_trees", changed["name"]]]
        require([d["path"] for d in differences] == sorted(allowed), "skill", "assembly changed beyond skill")
    else:
        require(left.fingerprint != right.fingerprint, "unchanged", "identical setting previews")
    changed.setdefault("assembly", {})[left.task] = differences


def _build(path: Path, host: Command, staged: Path, timeout: float, owners: Path) -> Plan:
    raw = seal.read_file(path.parent, path.name)
    exp = define.load_experiment(path, raw=raw)
    if exp.model:
        relay.check_upstream(exp.model)
        upstream = exp.model.model_copy(update={"url": "sha256:" + digest(exp.model.url)})
        exp = exp.model_copy(update={"model": upstream})
        raw = canonical(plain(exp)).encode()
    staged.mkdir()
    (staged / "experiment.yaml").write_bytes(raw)
    tasks, scripts = _freeze(path, staged, exp)
    visit = partial(_visit, host, timeout, exp.place, owners)
    with visit(None) as hello:
        manifest = hello.manifest
    kind = exp.change["kind"]
    require(kind in manifest.changes, "unsupported", kind)
    require(set(manifest.roots) == set(ROOTS) and all(manifest.roots.values()), "roots", "incomplete roots")
    require("interactive" in manifest.interactions, "interaction", "interactive")
    chosen = exp.model.dialect if exp.model else dialect(manifest)
    require(chosen in manifest.dialects, "dialect", "host lacks requested dialect")
    selected, unmet = resolve_needs(tasks, manifest, kind)
    taps = tuple(need.tap for need in selected if need.tap in TAPS)
    changes = {arm: define.change(exp, arm, manifest) for arm in ARMS}
    material, changed = _stage(visit, manifest, staged, changes, path)
    skills = define.catalog(exp)
    common_material = _fixed(visit, manifest, staged, skills)
    attested = None
    frozen = seal.tree(staged)
    inputs, graders, cells, shown = {}, {}, [], {}
    offline = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in Path(__file__).parent.glob("*.py") if file.stem in ("grade", "verdict", "measure", "rules", "evidence", "view", "archive")}
    for name, task in tasks.items():
        spec = scripts.get(name)
        intents = spec.intents(manifest.roots) if spec else ()
        for turn in intents:
            for step in turn:
                for item in step:
                    require(item.intent in manifest.intents, "intent", item.intent)
        markers = dict(task.markers)
        if spec and spec.summary:
            for key, value in spec.summary.markers.items():
                require(markers.setdefault(key, value) == value, "markers", key)
        prefix = f"tasks/{name}/"
        inputs[name] = digest([plain(task)["turns"], plain(task)["budget"], frozen.get(f"scripts/{name}.yaml"), {k: v for k, v in frozen.items() if k.startswith((prefix + "files/", "materials/catalog/"))}])
        graders[name] = digest([offline, plain(task)["checks"], markers, {k: v for k, v in frozen.items() if k.startswith(prefix + "hidden/") or k == prefix + "probe.py"}])
        try:
            common = define.settings(exp.conditions + task.conditions, manifest, changes["control"])
        except ValueError as error:
            raise PlanRefused("condition", str(error)) from error
        for arm in ARMS:
            job = Job(
                task=name,
                settings=common,
                change=changes[arm],
                taps=taps,
                markers=markers,
                steps=task.budget.steps,
                texts=tuple(define.substitute(turn.text, manifest.roots) for turn in task.turns),
                script=intents,
                skills=skills,
                material=common_material | material[arm],
            )
            relay.check_settings(job)
            with _spy(chosen) as model, visit(manifest, lambda home: install(job, staged, home)) as session:
                require(session.attested, "isolation", "no preview attestation")
                if attested and (problem := place.weaker(attested, session.attested) or place.weaker(session.attested, attested)):
                    raise PlanRefused("drift", problem)
                attested = attested or session.attested
                private = bind(job, session.home)
                preview: Preview = _checked(session.call("preview", {"grant": plain(session.grant), "model": plain(model), "job": plain(private)}))
                _checked(session.close())
                for key, target in private.material.items():
                    files = seal.tree(session.home, sub=Path(target).relative_to(session.home))
                    require(files == seal.tree(staged, sub=Path(job.material[key])), "drift", "preview changed materials")
            require(preview.assembly.level == manifest.assembly, "assembly", "wrong assembly level")
            _check_catalog(preview.assembly, job, frozen)
            if spec:
                require(not spec.summary or preview.summary, "summary", "summary calls unsupported")
                spec.lower(manifest.roots, preview.calls)
            else:
                require(not preview.calls, "lowering", "unexpected live script")
            if kind == "source":
                check_loaded(preview.loaded, seal.tree(staged / material[arm]["source"]), changed)
            cells.append(Cell(task=name, arm=arm, job=job, preview=preview, fingerprint=preview.assembly.fingerprint))
            if names := rehearse.wanted(task.requires):
                try:
                    shown[f"{name}/{arm}"] = rehearse.rehearse(names, job, manifest, chosen, partial(visit, manifest, lambda home: install(job, staged, home)), bind)
                except rehearse.Lacking as error:
                    raise PlanRefused(error.code, error.detail) from error
        _compare(cells[-2:], changed)
    require(frozen == seal.tree(staged), "drift", "staged files changed")
    return Plan(
        execution_id=uuid.uuid4().hex,
        experiment=exp,
        tasks=tasks,
        manifest=manifest,
        runner_sha256=runner_sha256(),
        staged=frozen,
        input_sha256=inputs,
        grader_sha256=graders,
        selected=selected,
        unmet=unmet,
        cells=tuple(cells),
        changed=changed,
        effect="source" if kind == "source" else "launch" if manifest.assembly == "launch" else "assembly",
        schedule=schedule(exp),
        place=attested,
        rehearsed=shown,
        source="live" if exp.model else "scripted",
    )


def plan(experiment: str | Path, host: Command, out: str | Path, *, timeout: float = 30) -> Plan:
    try:
        path, directory = Path(experiment), Path(out)
        if not path.exists() and path.name == str(experiment):
            path = Path(__file__).parent / "library/experiments" / f"{experiment}.yaml"
        directory.mkdir(parents=True, exist_ok=True)
        require(not any((directory / name).exists() for name in ("staged", "plan.json", "plan.sha256", "trials")), "exists", "archive already exists")
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            work = Path(temp)
            result = _build(path, host, work / "staged", timeout, directory)
            seal.write(work / "plan.json", result)
            (work / "plan.sha256").write_text(result.sha256 + "\n", encoding="ascii")
            (work / "staged").rename(directory / "staged")
            (work / "plan.sha256").rename(directory / "plan.sha256")
            (work / "plan.json").rename(directory / "plan.json")
            return result
    except PlanRefused:
        raise
    except Exception as error:
        raise PlanRefused("invalid", str(error)) from error
