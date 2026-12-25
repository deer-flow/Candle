"""Where the runner runs a host, what that place enforces, and what is left of it.

A place never says what it was asked to do. Before a host starts, a probe runs in
the same place and tries what must not work; ``Attested.enforced`` is what failed.

``process``   a private home and a process group. It enforces nothing.
``seatbelt``  macOS's own sandbox: writes only in the session's home, no address but
              loopback, no reads of the archive, the bundled library or the user's
              home except what the host is made of.
``docker``    has a shape in the plan and no driver yet, so it is refused.

What a session left behind is looked for by the runner. Under ``seatbelt`` the
sandbox is the mark: each session's rules forbid one file that no other sandbox
forbids, every descendant keeps those rules, and the system can be asked about any
process. In a plain process only marks that a program can drop are there: the
generation in its environment (which macOS hides for its own programs), the
session's home in its command line, or its working directory. ``Released.by`` says
which it was.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Collection, Sequence
from pathlib import Path

from candle.chp import peer, seal
from candle.chp.dialects import digest
from candle.chp.records import Attested, Place, Released, TrialRecord

LEDGER = "places.jsonl"
SCRATCH = "chp-"  # how a session's own temporary directory begins
MARK = "generation"
RULES = "place.sb"
GENERATION, ENFORCED = "CHP_GENERATION", "CHP_PLACE"
SANDBOX = "/usr/bin/sandbox-exec"
GRACE = 2.0
NAMES = {"writes", "reads", "network", "file_size", "cpu"}

# Runs inside the place with the runner's own interpreter. 192.0.2.1 is reserved for documentation and reaches nobody.
PROBE = """
import json, resource, socket, sys
home, outside, sealed, port = sys.argv[1:]
def works(act):
    try:
        act()
        return True
    except OSError:
        return False
def reach(kind, address, seconds=0.3):
    with socket.socket(socket.AF_INET, kind) as link:
        link.settimeout(seconds)
        link.connect(address)
        if kind == socket.SOCK_DGRAM:
            link.send(b"x")
def refused(kind):
    try:
        reach(kind, ("192.0.2.1", 9))
    except PermissionError:
        return True
    except OSError:
        return False
    return False
def write(path):
    with open(path, "w"):
        pass
def read(path):
    with open(path) as handle:
        handle.read(1)
print(json.dumps({
    "inside": works(lambda: write(home + "/tmp/.probe")) and works(lambda: reach(socket.SOCK_STREAM, ("127.0.0.1", int(port)), 5)),
    "writes": not works(lambda: write(outside + "/.probe")),
    "reads": not works(lambda: read(sealed)),
    "network": refused(socket.SOCK_STREAM) and refused(socket.SOCK_DGRAM),
    "file_size": resource.getrlimit(resource.RLIMIT_FSIZE)[1],
    "cpu": resource.getrlimit(resource.RLIMIT_CPU)[1],
}))
"""

# ``ulimit`` counts files in blocks whose size depends on the shell.
LIMIT = """
import os, resource, sys
for name, value in ((resource.RLIMIT_FSIZE, int(sys.argv[1])), (resource.RLIMIT_CPU, int(sys.argv[2]))):
    if value:
        resource.setrlimit(name, (value, value))
os.execvp(sys.argv[3], sys.argv[3:])
"""


class PlaceError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def _within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _made_of(argv: Sequence[str]) -> list[Path]:
    """What a host needs to read of the user's files: this interpreter, this package and what its command names."""
    paths = [Path(sys.prefix), Path(sys.base_prefix), Path(__file__).resolve().parents[2]]
    user = Path.home().resolve()
    for word in argv:
        path = Path(word.partition("=")[2] if word.startswith("-") else word)
        if path.is_absolute() and path.exists():
            # A program comes with the files beside it, but never the whole home of the user.
            paths += [path if path.is_dir() or path.resolve().parent == user else path.parent, path.resolve() if path.is_dir() or path.resolve().parent == user else path.resolve().parent]
    return sorted({one for path in paths for one in (path, path.resolve()) if not _within(user, one)})


def _rule(action: str, what: str, paths: Sequence[Path]) -> str:
    return f"({action} {what} {' '.join(f'(subpath {json.dumps(str(path))})' for path in paths)})\n" if paths else ""


def _profile(home: Path, readable: Sequence[Path], sealed: Sequence[Path]) -> str:
    """The last matching rule wins. The very last one is this session's mark."""
    devices = " ".join(f'(literal "/dev/{name}")' for name in ("null", "zero", "tty", "dtracehelper"))
    return (
        "(version 1)\n(allow default)\n(deny network*)\n"
        '(allow network-bind network-inbound (local ip "localhost:*"))\n(allow network-outbound (remote ip "localhost:*"))\n'
        + _rule("allow", "network-bind network-inbound network-outbound", [home])
        + "(deny file-write*)\n"
        + f'(allow file-write* {devices} (subpath "/dev/fd"))\n'
        + _rule("allow", "file-write*", [home])
        + _rule("deny", "file-read-data", [Path.home().resolve()])
        + _rule("allow", "file-read-data", readable)
        + _rule("deny", "file-read-data", sealed)
        + _rule("allow", "file-read-data", [home, home.parent / RULES])
        + _rule("deny", "file-read-data", [home.parent / MARK])
    )


def _archive(directory: Path) -> Path:
    """The whole archive of a trial, not only its own directory: the script and the hidden files are beside it."""
    return next((path for path in directory.parents if (path / "plan.json").is_file()), directory)


class _Mac:
    """The system's own answers about processes. ``ps`` would do, but a runner that is itself confined may not start it."""

    def __init__(self) -> None:
        self.proc = ctypes.CDLL("/usr/lib/libproc.dylib")
        self.system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        self.check = ctypes.CDLL("/usr/lib/system/libsystem_sandbox.dylib").sandbox_check
        # Variadic: without the fixed types the path would be passed in the wrong place on Apple silicon.
        self.check.argtypes, self.check.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int

    def pids(self) -> list[int]:
        pids = (ctypes.c_int * (self.proc.proc_listallpids(None, 0) + 256))()
        return [pid for pid in pids[: self.proc.proc_listallpids(pids, ctypes.sizeof(pids))] if pid > 0]

    def name(self, pid: int) -> str | None:
        data = ctypes.create_string_buffer(256)
        return data.value.decode(errors="replace") if self.proc.proc_name(pid, data, 256) > 0 else None

    def words(self, pid: int) -> bytes:
        """Arguments and environment. The system leaves the environment out for its own programs."""
        query, size = (ctypes.c_int * 3)(1, 49, pid), ctypes.c_size_t(1024 * 1024)  # KERN_PROCARGS2
        data = ctypes.create_string_buffer(size.value)
        return data.raw[: size.value] if self.system.sysctl(query, 3, data, ctypes.byref(size), None, 0) == 0 else b""

    def cwd(self, pid: int) -> bytes | None:
        size, start = 2352, 152  # struct proc_vnodepathinfo and its first path
        data = ctypes.create_string_buffer(size)
        return data.raw[start : start + 1024].split(b"\0")[0] if self.proc.proc_pidinfo(pid, 9, ctypes.c_uint64(0), data, size) == size else None

    def denied(self, pid: int, path: Path) -> bool:
        return self.check(pid, b"file-read-data", 1 | 0x40000000, ctypes.c_char_p(os.fsencode(path))) == 1  # a path filter, without a log line


class _Linux:
    def pids(self) -> list[int]:
        return [int(entry.name) for entry in Path("/proc").iterdir() if entry.name.isdigit()]

    def _read(self, pid: int, name: str) -> bytes:
        try:
            return Path(f"/proc/{pid}/{name}").read_bytes()
        except OSError:
            return b""

    def name(self, pid: int) -> str | None:
        return self._read(pid, "comm").decode(errors="replace").strip() or None

    def words(self, pid: int) -> bytes:
        return self._read(pid, "cmdline") + b"\0" + self._read(pid, "environ")

    def cwd(self, pid: int) -> bytes | None:
        try:
            return os.fsencode(os.readlink(f"/proc/{pid}/cwd"))
        except OSError:
            return None


def owned(generation: str, home: Path, kind: str = "process") -> dict[int, str]:
    """Live processes of this session: pid -> program. Raises when it cannot look."""
    system = _Mac() if sys.platform == "darwin" else _Linux()
    pids, me = system.pids(), os.getpid()
    if me not in pids or not system.words(me):
        raise OSError("processes cannot be listed")
    if kind == "seatbelt":
        mark, control = home.parent / MARK, home.parent / RULES
        if not mark.is_file() or not control.is_file():
            raise OSError("the files that mark this sandbox are gone")
        found = [pid for pid in pids if system.denied(pid, mark) and not system.denied(pid, control)]
    else:
        root = os.fsencode(home.resolve())
        marks = (f"{GENERATION}={generation}".encode(), os.fsencode(home))

        def ours(pid: int) -> bool:
            where = system.cwd(pid)
            return where is not None and (where == root or where.startswith(root + b"/")) or any(mark in system.words(pid) for mark in marks)

        found = [pid for pid in pids if pid != me and ours(pid)]
    # A process without a name has ended and is only waiting for its parent.
    return {pid: name for pid in found if (name := system.name(pid))}


def _clear(generation: str, home: Path, kind: str) -> tuple[bool, tuple[str, ...]]:
    """Kill what is left and look again. True when a last look found nothing."""
    seen: dict[int, str] = {}
    until = time.monotonic() + GRACE
    while left := owned(generation, home, kind):
        seen |= left
        for pid in left:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if time.monotonic() > until:
            return False, tuple(sorted(seen.values()))
        time.sleep(0.02)
    return True, tuple(sorted(seen.values()))


def _identified(generation: str, home: Path, kind: str) -> bool:
    if home.is_symlink() or not home.is_dir() or home.parent.is_symlink():
        return False
    try:
        if seal.read_file(home.parent, MARK) != generation.encode():
            return False
        return kind != "seatbelt" or bool(seal.read_file(home.parent, RULES))
    except (OSError, ValueError):
        return False


def _end(generation: str, home: Path, kind: str) -> Released:
    clean, found = None, ()
    if _identified(generation, home, kind):
        try:
            empty, found = _clear(generation, home, kind)
            if empty and _identified(generation, home, kind):
                clean = True
        except (OSError, subprocess.SubprocessError):
            pass  # Could not look, so nothing is known.
    return Released(generation=generation, clean=clean, found=found, by="sandbox" if kind == "seatbelt" else "marks")


def _append(ledger: Path, entry: dict) -> None:
    with ledger.open("a+b") as handle:
        # A retry must not join a new reclaim receipt to a torn one.
        if ledger.name == "reclaimed.jsonl" and handle.tell():
            handle.seek(-1, os.SEEK_END)
            if handle.read() != b"\n":
                handle.seek(0)
                handle.truncate(handle.read().rfind(b"\n") + 1)
        handle.write(peer.encode(entry))
        handle.flush()
        os.fsync(handle.fileno())


class Held:
    """One session's place. The ledger line is on disk before anything is made."""

    def __init__(self, place: Place, directory: Path, home: Path, argv: Sequence[str]):
        """``directory`` gets the ledger; the host cannot read there or in the archive around it."""
        self.place, self.home, self.generation = place, home, uuid.uuid4().hex
        self._ledger, self._argv = directory / LEDGER, list(argv)
        self._rules = home.parent / RULES
        self.attested: Attested | None = None
        self.released: Released | None = None
        _append(self._ledger, {"generation": self.generation, "state": "owned", "kind": place.kind, "home": str(home), "owner": os.getpid()})
        (home.parent / MARK).write_text(self.generation, encoding="utf-8")

    def _refuse_impossible(self) -> None:
        if self.place.kind == "docker":
            raise PlaceError("unsupported", "no container driver")
        if self.place.kind == "seatbelt" and not os.access(SANDBOX, os.X_OK):
            raise PlaceError("unsupported", f"{SANDBOX} is not here")
        asked = [name for name in ("memory_mb", "processes") if getattr(self.place.limits, name) is not None]
        if asked:
            raise PlaceError("unsupported", f"a {self.place.kind} place cannot limit {', '.join(asked)}")
        if self.place.read and self.place.kind == "process":
            raise PlaceError("unsupported", "a process place limits no reads, so it cannot grant one")
        for path in self.place.read:
            if not Path(path).is_absolute() or not Path(path).exists():
                raise PlaceError("invalid", f"{path} is not an existing absolute path")

    def enter(self, *closed: Path) -> None:
        """Build the place and find out what it enforces. The host cannot read below ``closed`` or in the archives around them."""
        self._refuse_impossible()
        limits, identity, mounts = self.place.limits, {"system": f"{platform.system()} {platform.release()}"}, ()
        if self.place.kind == "seatbelt":
            readable = sorted({*_made_of(self._argv), *(one for path in map(Path, self.place.read) for one in (path, path.resolve()))})
            sealed = sorted({_archive(path.resolve()) for path in closed})
            self._rules.write_text(_profile(self.home, readable, [*sealed, Path(__file__).resolve().with_name("library")]), encoding="utf-8")
            mounts = (("$HOME", "$HOME", "rw"), *((str(path), str(path), "ro") for path in readable))
            identity |= {"sandbox": "seatbelt", "rules_sha256": digest(_profile(Path("$HOME"), readable, []))}
        enforced: tuple[str, ...] = ()
        if self.place.kind != "process" or limits.file_mb or limits.cpu_seconds:
            enforced = self._probe()
        wanted = {name for name, value in (("file_size", limits.file_mb), ("cpu", limits.cpu_seconds)) if value} | ({"writes", "reads", "network"} if self.place.kind == "seatbelt" else set())
        if missing := sorted(wanted - set(enforced)):
            raise PlaceError("isolation", f"the place does not enforce {', '.join(missing)}")
        self.attested = Attested(kind=self.place.kind, generation=self.generation, enforced=enforced, identity=identity, limits=limits, mounts=mounts)

    def command(self, argv: Sequence[str]) -> list[str]:
        limits = self.place.limits
        limited = list(argv)
        if limits.file_mb or limits.cpu_seconds:
            limited = [sys.executable, "-I", "-S", "-c", LIMIT, str((limits.file_mb or 0) * 1024 * 1024), str(limits.cpu_seconds or 0), *argv]
        return [SANDBOX, "-f", str(self._rules), *limited] if self.place.kind == "seatbelt" else limited

    @property
    def env(self) -> dict[str, str]:
        return {GENERATION: self.generation, ENFORCED: ",".join(self.attested.enforced if self.attested else ())}

    def _probe(self) -> tuple[str, ...]:
        with socket.create_server(("127.0.0.1", 0)) as server:
            argv = [sys.executable, "-I", "-S", "-c", PROBE, str(self.home), str(self.home.parent), str(self._ledger.resolve()), str(server.getsockname()[1])]
            run = subprocess.run(self.command(argv), capture_output=True, text=True, timeout=20, cwd=self.home, env={"PATH": os.defpath, "HOME": str(self.home), GENERATION: self.generation})
        (self.home / "tmp/.probe").unlink(missing_ok=True)
        (self.home.parent / ".probe").unlink(missing_ok=True)
        try:
            told = json.loads(run.stdout)
        except ValueError:
            raise PlaceError("isolation", f"the place could not be probed: {run.stderr[-300:]}") from None
        if not told["inside"]:
            raise PlaceError("isolation", "a host could not work in this place: its home or loopback is closed")
        limits = self.place.limits
        found = {name for name in ("writes", "reads", "network") if told[name] is True}
        found |= {"file_size"} if limits.file_mb and told["file_size"] == limits.file_mb * 1024 * 1024 else set()
        found |= {"cpu"} if limits.cpu_seconds and told["cpu"] == limits.cpu_seconds else set()
        return tuple(sorted(found))

    def release(self) -> Released:
        """After the process group is gone. Looks for what this generation owned, not at what the host said."""
        if self.released is None:
            result = _end(self.generation, self.home, self.place.kind)
            _append(self._ledger, {"generation": self.generation, "state": "released", "clean": result.clean, "found": list(result.found)})
            self.released = result
        return self.released


def weaker(planned: Attested, actual: Attested | None) -> str | None:
    """Why a trial's place is not the previewed one, or ``None``. Paths and generation belong to one session."""
    if actual is None:
        return "no place was attested"
    if planned.kind != actual.kind or planned.limits != actual.limits:
        return "another kind of place or other limits"
    if missing := sorted(set(planned.enforced) - set(actual.enforced)):
        return f"no longer enforced: {', '.join(missing)}"
    if planned.identity != actual.identity or planned.mounts != actual.mounts:
        return "another system, other rules or other readable paths"
    return None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def ledger_bytes(directory: Path, name: str = LEDGER) -> bytes:
    try:
        return seal.read_file(directory, name)
    except FileNotFoundError:
        return b""


def _rows(data: bytes) -> list[dict]:
    # A killed runner can leave half a line. It says nothing.
    return [peer.decode(line) for line in data.splitlines(keepends=True) if line.endswith(b"\n")]


def reclaimed(root: Path) -> set[str]:
    return {row["generation"] for row in _rows(ledger_bytes(root, "reclaimed.jsonl")) if row.get("state") == "reclaimed" and row.get("clean") is True}


def all_released(data: bytes, required: Collection[str] = (), *, recovered: Collection[str] = (), translated: bool = False) -> bool:
    """Every generation needs its own end. Only recovery may use later observations."""
    owners, ends = set(), {}
    try:
        for row in _rows(data):
            generation = row["generation"]
            if not isinstance(generation, str) or not generation:
                return False
            if row["state"] == "owned" and generation not in owners:
                owners.add(generation)
            elif row["state"] == "released" and generation in owners and generation not in ends:
                ends[generation] = row.get("clean")
            else:
                return False
    except (KeyError, ValueError):
        return False
    return (not translated or len(owners) >= 2) and owners.issuperset(required) and all(ends.get(g) is True or g in recovered for g in owners)


def trial_released(record: TrialRecord, data: dict[str, bytes]) -> bool:
    receipt = record.released
    if record.place and (not receipt or receipt.generation != record.place.generation):
        return False
    if receipt and receipt.clean is not True:
        return False
    required = (receipt.generation,) if receipt else ()
    ledger = data.get(LEDGER, b"")
    if ledger and not ledger.endswith(b"\n"):
        return False
    return all_released(ledger, required, translated=bool(data.get("translate.jsonl")))


def reclaim(root: Path) -> tuple[Released, ...]:
    """End what a killed runner left of the archive ``root``. A place whose owner still lives is not touched.

    Only the runner's own ledgers are read, never a file of that name among a host's data. What was done goes to
    ``reclaimed.jsonl`` beside them, because a trial's ledger may be sealed.
    """
    log, results = root / "reclaimed.jsonl", []
    past = reclaimed(root)
    for ledger in [root / LEDGER, *sorted(root.glob(f"trials/*/*/*/{LEDGER}"))]:
        rows = _rows(ledger_bytes(ledger.parent))
        done = past | {row["generation"] for row in rows if row["state"] == "released" and row["clean"] is True}
        for row in rows:
            if row["state"] != "owned" or row["generation"] in done or _alive(row["owner"]):
                continue
            home = Path(row["home"])
            result = _end(row["generation"], home, row["kind"])
            _append(log, {"generation": result.generation, "state": "reclaimed", "clean": result.clean, "found": list(result.found)})
            # The path comes from a file. Only a directory that a session made for itself is removed; any other stays.
            if result.clean and _identified(result.generation, home, row["kind"]) and home.name == "home" and home.parent.name.startswith(SCRATCH):
                shutil.rmtree(home.parent)
            results.append(result)
    return tuple(results)
