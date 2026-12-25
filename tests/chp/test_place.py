"""A place is what a probe found it to be. The seatbelt cases run macOS's real sandbox and need no container engine."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

from candle.chp import place as places
from candle.chp.place import Held, PlaceError, owned, reclaim, weaker
from candle.chp.records import Limits, Place
from candle.chp.session import Session

HOST = [sys.executable, "-m", "candle.hosts.reference"]


@cache
def _nested() -> bool:
    return subprocess.run([places.SANDBOX, "-p", "(version 1)(allow default)", "/usr/bin/true"], capture_output=True, timeout=5).returncode != 0


seatbelt = pytest.mark.skipif('sys.platform != "darwin" or _nested()', reason="needs macOS's sandbox, which does not nest")
BELT = Place(kind="seatbelt")


@pytest.fixture
def hold(tmp_path):
    made = []

    def make(place: Place, argv=()) -> Held:
        directory, home = tmp_path / "archive/trial", tmp_path / f"chp-{len(made)}/home"
        directory.mkdir(parents=True, exist_ok=True)
        for name in ("tmp", "in", "native"):
            (home / name).mkdir(parents=True)
        made.append(Held(place, directory, home, argv))
        made[-1].enter(directory)
        return made[-1]

    yield make
    for one in made:
        one.release()


def run(held: Held, code: str, *args: str) -> str:
    done = subprocess.run(held.command([sys.executable, "-I", "-S", "-c", code, *args]), capture_output=True, text=True, timeout=20, cwd=held.home, env={"PATH": os.defpath, **held.env})
    return done.stdout.strip() or done.stderr[-300:]


READ = "import sys\ntry: print(open(sys.argv[1]).read())\nexcept OSError as e: print(type(e).__name__)"


def test_a_plain_process_claims_nothing(hold):
    assert hold(Place()).attested.enforced == ()


@pytest.mark.parametrize("limits", [Limits(memory_mb=100), Limits(processes=5)])
def test_a_limit_nobody_enforces_is_refused(hold, limits):
    with pytest.raises(PlaceError, match="cannot limit"):
        hold(Place(limits=limits))


def test_a_container_without_a_driver_is_refused(hold):
    with pytest.raises(PlaceError, match="no container driver"):
        hold(Place(kind="docker", image="x@sha256:0"))


def test_limits_are_read_back_and_end_the_program(hold):
    held = hold(Place(limits=Limits(file_mb=1, cpu_seconds=30)))
    assert held.attested.enforced == ("cpu", "file_size")
    code = "import signal,sys\nsignal.signal(signal.SIGXFSZ, signal.SIG_IGN)\ntry:\n  with open('big','wb') as f: f.write(b'x'*2_000_000)\n  print('written')\nexcept OSError: print('refused')"
    assert run(held, code) == "refused"


@seatbelt
def test_the_sandbox_keeps_the_archive_the_library_and_the_users_home(hold, tmp_path):
    held = hold(BELT)
    assert held.attested.enforced == ("network", "reads", "writes")
    (tmp_path / "archive/trial/hidden.json").write_text("answer")
    library = next(Path(places.__file__).with_name("library").rglob("task.yaml"))
    for secret in (tmp_path / "archive/trial/hidden.json", library, *[path for path in [Path.home() / ".zshrc", Path.home() / ".gitconfig"] if path.exists()]):
        assert run(held, READ, str(secret)) == "PermissionError"
    assert run(held, READ, places.__file__).startswith('"""Where the runner')


@seatbelt
def test_the_whole_archive_is_closed_to_a_trial(tmp_path):
    root, home = tmp_path / "out", tmp_path / "chp-x/home"
    trial = root / "trials/t/control/1"
    trial.mkdir(parents=True)
    (home / "tmp").mkdir(parents=True)
    (root / "plan.json").write_text("{}")
    held = Held(BELT, trial, home, ())
    held.enter(trial)
    assert run(held, READ, str(root / "plan.json")) == "PermissionError"
    held.release()


@seatbelt
def test_a_place_that_does_not_hold_is_not_attested(hold, monkeypatch):
    real = places._profile
    monkeypatch.setattr(places, "_profile", lambda *args: real(*args) + "(allow network-outbound)\n")
    with pytest.raises(PlaceError, match="does not enforce network"):
        hold(BELT)


@seatbelt
def test_another_readable_path_is_another_place(hold, tmp_path):
    (tmp_path / "data").mkdir()
    one, two = hold(BELT).attested, hold(Place(kind="seatbelt", read=(str(tmp_path / "data"),))).attested
    assert weaker(one, one) is None and "readable" in weaker(one, two)
    assert "no longer enforced: network" == weaker(one, one.model_copy(update={"enforced": ("reads", "writes")}))
    assert weaker(one, None)


DETACH = """
import os, subprocess, sys
where, env = (None, None) if sys.argv[1:] != ["--unmarked"] else ("/", {})
subprocess.Popen(["/bin/sleep", "30"], start_new_session=True, cwd=where, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
from candle.hosts.reference.__main__ import main
sys.argv = ["reference"]
main()
"""


@pytest.mark.parametrize("place", [Place(), pytest.param(BELT, marks=seatbelt)], ids=["process", "seatbelt"])
def test_a_detached_child_is_found_ended_and_reported(tmp_path, place):
    with Session([sys.executable, "-c", DETACH], tmp_path / "s", place=place) as session:
        session.call("hello")
        generation, home = session.attested.generation, session.home
        assert "sleep" in owned(generation, home, place.kind).values()
        problem = session.close()
        assert owned(generation, home, place.kind) == {}
    assert (problem.code, session.leftover, session.released.clean) == ("isolation", ("sleep",), True)


@seatbelt
def test_a_child_that_dropped_every_mark_is_still_known_by_its_sandbox(tmp_path):
    with Session([sys.executable, "-c", DETACH, "--unmarked"], tmp_path / "s", place=BELT) as session:
        session.call("hello")
        assert "sleep" not in owned(session.attested.generation, session.home, "process").values()
        assert session.close().code == "isolation"
    assert (session.released.found, session.released.clean, session.released.by) == (("sleep",), True, "sandbox")


@seatbelt
def test_two_sandboxes_are_told_apart(tmp_path):
    with Session(HOST, tmp_path / "a", place=BELT) as one, Session(HOST, tmp_path / "b", place=BELT) as two:
        one.call("hello")
        two.call("hello")
        first, second = (set(owned(s.attested.generation, s.home, "seatbelt")) for s in (one, two))
        assert first and second and not first & second
        assert one.close() is None and two.call("hello") is not None


@seatbelt
def test_the_reference_host_works_in_the_sandbox(tmp_path):
    with Session(HOST, tmp_path / "s", place=BELT) as session:
        assert session.call("hello").host == "reference"
        assert session.close() is None
    assert session.released.clean and not session.released.found


KILLED = """
import os, signal, sys
from pathlib import Path
from candle.chp.session import Session
with Session([sys.executable, "-c", sys.argv[2]], Path(sys.argv[1])) as session:
    session.call("hello")
    print(session.attested.generation, session.home, flush=True)
    os.kill(os.getpid(), signal.SIGKILL)
"""


def test_what_a_killed_runner_left_is_reclaimed_by_generation(tmp_path):
    done = subprocess.run([sys.executable, "-c", KILLED, str(tmp_path / "trials/t/control/1"), DETACH], stdout=subprocess.PIPE, text=True, timeout=30)
    assert done.returncode == -signal.SIGKILL
    generation, home = done.stdout.split()
    assert "sleep" in owned(generation, Path(home)).values() and Path(home).is_dir()
    results = reclaim(tmp_path)
    assert [(one.generation, one.clean, "sleep" in one.found) for one in results] == [(generation, True, True)]
    assert owned(generation, Path(home)) == {} and not Path(home).parent.exists()
    assert reclaim(tmp_path) == ()
    ledger = tmp_path / "trials/t/control/1" / places.LEDGER
    assert '"reclaimed"' not in ledger.read_text() and '"reclaimed"' in (tmp_path / "reclaimed.jsonl").read_text()


@pytest.mark.parametrize(("kind", "absent"), [(kind, item) for kind in ("process", "seatbelt") for item in ("home", "generation", "wrong generation")] + [("seatbelt", "profile")])
def test_missing_or_foreign_place_files_stay_unknown(tmp_path, monkeypatch, kind, absent):
    other = tmp_path / "elsewhere/home"
    other.mkdir(parents=True)
    if absent == "home":
        other.rmdir()
    if absent != "generation":
        (other.parent / places.MARK).write_text("foreign" if absent == "wrong generation" else "g" * 32)
    if kind == "seatbelt" and absent != "profile":
        (other.parent / places.RULES).write_text("profile")
    monkeypatch.setattr(places, "_alive", lambda pid: False)
    monkeypatch.setattr(places, "_clear", lambda *_: (True, ()))
    (tmp_path / places.LEDGER).write_text(json.dumps({"generation": "g" * 32, "state": "owned", "kind": kind, "home": str(other), "owner": 123}) + "\n")
    assert reclaim(tmp_path)[0].clean is None and other.parent.is_dir()
    assert other.is_dir() == (absent != "home")
    assert reclaim(tmp_path)[0].clean is None


def test_reclaim_keeps_identity_until_clean_end_is_durable(tmp_path, monkeypatch):
    home = tmp_path / "chp-lost/home"
    home.mkdir(parents=True)
    ownership = Held(Place(), tmp_path, home, HOST)
    monkeypatch.setattr(places, "_alive", lambda pid: False)

    def fail(*_):
        raise OSError("no receipt")

    with monkeypatch.context() as patch:
        patch.setattr(places, "_append", fail)
        with pytest.raises(OSError, match="no receipt"):
            reclaim(tmp_path)
    assert (home.parent / places.MARK).read_text() == ownership.generation
    (tmp_path / "reclaimed.jsonl").write_bytes(b'{"state":"recl')
    assert reclaim(tmp_path)[0].clean is True and not home.parent.exists()
    assert reclaim(tmp_path) == ()


@pytest.mark.parametrize("name", ["work/home", "chp-mine/project"])
def test_reclaim_never_deletes_a_directory_no_session_made(tmp_path, monkeypatch, name):
    home = tmp_path / name
    home.mkdir(parents=True)
    (home / "thesis.txt").write_text("three years")
    held = Held(Place(), tmp_path, home, HOST)
    monkeypatch.setattr(places, "_alive", lambda pid: False)
    assert (reclaim(tmp_path)[0].generation, (home / "thesis.txt").read_text()) == (held.generation, "three years")


@pytest.mark.parametrize("place", [Place(), BELT])
def test_release_cannot_observe_a_missing_identity(tmp_path, monkeypatch, place):
    home = tmp_path / "chp-lost/home"
    home.mkdir(parents=True)
    held = Held(place, tmp_path, home, HOST)
    if place.kind == "process":
        (home.parent / places.MARK).unlink()
    monkeypatch.setattr(places, "_clear", lambda *_: (True, ()))
    assert held.release().clean is None


def test_a_place_with_a_living_owner_is_left_alone(tmp_path):
    with Session(HOST, tmp_path / "s", owners=tmp_path) as session:
        session.call("hello")
        assert (tmp_path / places.LEDGER).is_file() and reclaim(tmp_path) == ()
        assert session.close() is None


@pytest.mark.parametrize("place", [Place(), pytest.param(BELT, marks=seatbelt)], ids=["process", "seatbelt"])
def test_unknown_release_keeps_identity_for_reclaim(tmp_path, monkeypatch, place):
    import tempfile

    def blind(*_):
        raise OSError("no listing")

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with Session(HOST, tmp_path / "s", owners=tmp_path, place=place) as session:
        session.call("hello")
        with monkeypatch.context() as patch:
            patch.setattr(places, "owned", blind)
            problem = session.close()
    assert session.released.clean is None and problem.code == "isolation"
    directory = session.home.parent
    assert session.home.is_dir() and (directory / places.MARK).read_text() == session.attested.generation
    if place.kind == "seatbelt":
        assert (directory / places.RULES).is_file()
    monkeypatch.setattr(places, "_alive", lambda pid: False)
    (receipt,) = reclaim(tmp_path)
    assert receipt.clean is True and receipt.generation == session.attested.generation
    assert not directory.exists() and reclaim(tmp_path) == ()
