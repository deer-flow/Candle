"""Isolated crash-boundary and archive-copy tests. No host or process left running."""

import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from cases import HERE, command, experiment, setup

from candle.chp import archive, grade, place, plan, progress, report, run


def failure(root):
    try:
        report.verify(root)
    except (OSError, ValueError) as exc:
        return str(exc)
    raise AssertionError("expected verification to fail")


def stages(base):
    rows, _, _, first = experiment(base, "normal")
    assert first["quality_pairs"] == 1 and all(r["passed"] for r in rows)
    root = base / "archive"
    copy = shutil.copytree(root, base / "partial")
    write = grade.write_new

    def stop_before_receipt(path, data):
        if path.name == "grades.seal.json":
            raise OSError("simulated interruption")
        return write(path, data)

    with patch.object(grade, "write_new", stop_before_receipt):
        try:
            grade.grade(copy)
        except OSError as exc:
            assert str(exc) == "simulated interruption"
    partial = grade.versions(copy)[-1]
    assert (partial / "grades.jsonl").exists() and not (partial / "grades.seal.json").exists()
    grade.grade(copy)
    last = report.report(copy)
    print(f"partial: v1_verified={first['version'] == 1} v2_receipt=False retry=v{last['version']} pairs={len(last['included'])} verify={failure(copy)}")

    grade.grade(root)
    report.report(root)
    second = report.verify(root)
    assert second["version"] == 2

    def omit_first(directory, files):
        return {"report.json", "report.seal.json"} if Path(directory) == root else set()

    earlier = shutil.copytree(root, base / "without-first-report", ignore=omit_first)
    checked = report.verify(earlier)
    same = all(checked[k] == second[k] for k in ("execution_id", "plan_sha256", "report_seal_sha256"))
    print(f"history: v1_report_missing={not (earlier / 'report.json').exists()} verify=v{checked['version']} same_latest_identity={same}")
    for name in ("grades.jsonl", "report.json"):
        changed = shutil.copytree(root, base / ("changed-" + name))
        member = changed / name
        member.write_bytes(b" " + member.read_bytes())
        print(f"changed {name}: {failure(changed)}")
    changed = shutil.copytree(root, base / "changed-input")
    with (changed / "staged/tasks/fixture/probe.py").open("ab") as stream:
        stream.write(b"\n")
    print(f"changed staged probe: report_pairs={len(report.report(changed)['included'])} verify={failure(changed)}")


def resume(base):
    root = base / "archive"
    host = command("normal")
    plan.plan(setup(base, "normal"), host, root)
    clear = place._clear
    append = progress.Journal.append
    calls = 0

    def uncertain_translation(*args):
        nonlocal calls
        calls += 1
        result = clear(*args)
        assert result == (True, ())
        if calls == 2:
            raise OSError("simulated unavailable cleanup observation")
        return result

    def interrupted_end(journal, stream, event, slot=None, *, reason=None):
        if event == "ended":
            assert reason == "cleanup"
            raise OSError("simulated interruption before end marker")
        return append(journal, stream, event, slot, reason=reason)

    with patch.object(place, "_clear", uncertain_translation), patch.object(progress.Journal, "append", interrupted_end):
        try:
            run.run(root, host)
        except OSError as exc:
            assert str(exc) == "simulated interruption before end marker"
    info = progress.progress(root)
    first = root / "trials/fixture/control/1"
    record = json.loads((first / "trial.json").read_bytes())
    releases = [json.loads(line) for line in (first / "places.jsonl").read_text().splitlines()]
    clean = [r["clean"] for r in releases if r["state"] == "released"]
    assert clean == [True, None] and info["never_started_orders"] == [1]
    marker = shutil.copytree(root, base / "with-marker")
    with progress.writer(marker, plan=archive.load_plan(marker), resume=True) as (state, stream):
        state.append(stream, "ended", reason="cleanup")
    saved = (first / "seal.json").read_bytes()
    more = run.run(root, host, resume=True)
    grades = grade.grade(root)
    print(f"resume: places.clean={clean} trial.clean={record['released']['clean']} before={info['state']} ran={[r.slot.order for r in more]} second={grades[1]['triage']} after={progress.progress(root)['state']}")
    assert (first / "seal.json").read_bytes() == saved
    repeat = run.run(root, host, resume=True)
    print(f"repeat: ran={len(repeat)} first_seal_unchanged=True")
    # The copy has the same first slot and a durable terminal cleanup marker.
    try:
        run.run(marker, host, resume=True)
    except ValueError as exc:
        print(f"durable cleanup marker: {exc}")
    else:
        raise AssertionError("expected refusal")


if __name__ == "__main__":
    for test in (stages, resume):
        with tempfile.TemporaryDirectory(dir=HERE) as sandbox:
            test(Path(sandbox))
