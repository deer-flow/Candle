import json
import os
import sys
import time

import pytest

from candle.chp import peer
from candle.chp.schema import Manifest, Problem
from candle.chp.session import Session

HELLO = """
import os,sys,time,subprocess
from candle.chp import peer, schema as s
class Fake(peer.Host):
    def hello(self):
        print(os.environ["HOME"],os.getenv("INHERITED"),os.getpid(),os.getpgrp())
        return s.Manifest(protocol="chp/1",host="x",version="1",build={},taps=(),changes=(),roots={},dialects=(),assembly="launch")
peer.serve(Fake)
"""


def test_private_group_environment_and_journal(tmp_path, monkeypatch):
    monkeypatch.setenv("INHERITED", "private")
    with Session([sys.executable, "-c", HELLO], tmp_path, timeout=2) as session:
        hello = session.call("hello")
        assert isinstance(hello, Manifest)
        assert session.close() is None
        home, var, pid, pgid = (tmp_path / "host.log").read_text().split()
        assert var == "None" and pid == pgid and str(session.home) == home
        lines = [json.loads(line) for line in (tmp_path / "frames.jsonl").read_text().splitlines()]
        assert [line["way"] for line in lines] == ["out", "in"]
        assert lines[1]["frame"] == {"q": 1, "ok": peer.plain(hello)}
    assert not session.home.exists() and session.exit_code == 0


@pytest.mark.parametrize(
    ("action", "code"),
    [
        ("os._exit(3)", "infrastructure"),
        ("os.write(1,b'{')", "protocol"),
        ('os.write(1,b\'{"q":1,"q":1}\\n\')', "protocol"),
        ("os.write(1,b'x'*17000000)", "protocol"),
        ("os.write(2,b'x'*5000000)", "protocol"),
        ("time.sleep(8)", "deadline"),
        ('os.write(1,b\'{"q":true,"ok":{}}\\n\')', "protocol"),
    ],
)
def test_hostile_pipe(tmp_path, action, code):
    start = time.monotonic()
    with Session([sys.executable, "-c", "import sys, time, os;sys.stdin.readline();" + action], tmp_path, timeout=1) as session:
        result = session.call("hello")
        assert isinstance(result, Problem) and result.code == code
    assert session.exit_code is not None and time.monotonic() - start < 3


def test_duplicate_reply(tmp_path):
    code = HELLO.replace("peer.serve(Fake)", 'sys.stdin.readline(); frame = peer.encode({"q":1,"ok":peer.plain(Fake().hello())});os.write(1,frame*2)').replace("os.getpgrp())", "os.getpgrp(),file=sys.stderr)")
    with Session([sys.executable, "-c", code], tmp_path, timeout=2) as session:
        session.call("hello")
        assert session.close().code == "protocol"
        assert len((tmp_path / "frames.jsonl").read_text().splitlines()) == 3


def test_child_is_reclaimed(tmp_path):
    spawn = 'child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(15)"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);print(child.pid)'
    with Session([sys.executable, "-c", HELLO.replace("print(os.environ", spawn + ";print(os.environ")], tmp_path, timeout=2) as session:
        session.call("hello")
        assert session.close().code == "isolation" and session.leftover
    child = int((tmp_path / "host.log").read_text().split()[0])
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.02)
    else:
        pytest.fail("surviving child")


def test_clock_bounds_write_to_host_that_stops_reading(tmp_path):
    code = HELLO.replace("peer.serve(Fake)", 'sys.stdin.readline();os.write(1,peer.encode({"q":1,"ok":peer.plain(Fake().hello())}));time.sleep(10)').replace("os.getpgrp())", "os.getpgrp(),file=sys.stderr)")
    with Session([sys.executable, "-c", code], tmp_path, timeout=0.8) as session:
        assert isinstance(session.call("hello"), Manifest)
        assert session.call("open", {"payload": "x" * 500000}).code == "deadline"
    assert session.killed


def test_a_host_that_ends_just_before_the_kill_is_still_reaped(tmp_path, monkeypatch):
    """macOS answers EPERM for a group whose last member has exited and is not reaped yet."""

    def gone(*_):
        raise PermissionError

    with Session([sys.executable, "-c", HELLO], tmp_path, timeout=3) as session:
        session.call("hello")
        monkeypatch.setattr("candle.chp.session.os.killpg", gone)
        assert session.close() is None
    assert session.exit_code == 0 and session.released.clean


@pytest.mark.parametrize(("late", "timed_out"), [(0.0, False), (0.001, True)])
def test_a_turn_that_ends_with_the_deadline_is_judged_by_when_its_reply_was_read(tmp_path, late, timed_out):
    with Session([sys.executable, "-c", HELLO], tmp_path, timeout=5) as session:
        session.call("hello")
        session._state = "live"

        def reply(until):
            session._arrived[2], session._replies[2] = session.deadline + late, "ended"
            session._pending.clear()

        session._pump, session._send = reply, lambda name, args: session._pending.setdefault(2, name) and 2
        assert session.call("turn", {}) == "ended" and session.timed_out is timed_out
        del session._pump, session._send
