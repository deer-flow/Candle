"""Inventories and seals are made from the runner's own reads."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from candle.chp.dialects import canonical
from candle.chp.records import Seal, TrialRecord
from candle.chp.schema import Files, Problem, Shape

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_LIMIT = 256 * 1024 * 1024


def write(path: Path, record: Shape) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(canonical(record.model_dump(mode="json")) + "\n")


@contextmanager
def _directory(root: Path, sub: Path) -> Iterator[int]:
    fd = os.open(root, _DIR)
    try:
        for name in sub.parts:
            if name in ("..", "/"):
                raise ValueError("path leaves the granted directory")
            child = os.open(name, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read(parent: int, name: str, limit: int) -> bytes:
    # A check by pathname followed by open would race a replacement link or FIFO.
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"linked or special file {name!r}")
    with os.fdopen(os.open(name, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK, dir_fd=parent), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or opened.st_size > limit:
            raise ValueError(f"changed or oversized file {name!r}")
        data = stream.read(opened.st_size + 1)
        if len(data) != opened.st_size or opened.st_mtime_ns != os.fstat(stream.fileno()).st_mtime_ns:
            raise ValueError(f"file changed during collection: {name!r}")
        return data


def read_file(root: Path, name: str) -> bytes:
    path = Path(name)
    with _directory(root, path.parent) as fd:
        return _read(fd, path.name, _LIMIT)


def tree(root: Path, dest: Path | None = None, *, sub: Path = Path("."), readonly: bool = False, archive: bool = False) -> Files:
    """Hash regular files and optionally copy the very same bytes into a fresh tree."""
    files = {}
    remaining = _LIMIT
    entries = 0

    def visit(fd: int, prefix: Path) -> None:
        nonlocal remaining, entries
        if not archive and len(prefix.parts) > 100:
            raise ValueError("tree too deep")
        if dest is not None:
            (dest / prefix).mkdir(parents=True, exist_ok=True)
        with os.scandir(fd) as children:
            for child in children:
                entries += 1
                if not archive and entries > 100_000:
                    raise ValueError("tree too large")
                name = child.name
                name.encode("utf-8")
                path = prefix / name
                if child.is_dir(follow_symlinks=False):
                    directory = os.open(name, _DIR, dir_fd=fd)
                    try:
                        visit(directory, path)
                    finally:
                        os.close(directory)
                    continue
                data = _read(fd, name, remaining)
                # A trial can contain several independently bounded inventories.
                if not archive:
                    remaining -= len(data)
                files[path.as_posix()] = hashlib.sha256(data).hexdigest()
                if dest is not None:
                    with (dest / path).open("xb") as target:
                        target.write(data)
                    if readonly:
                        (dest / path).chmod(0o400)

    with _directory(root, sub) as fd:
        visit(fd, Path("."))
    return dict(sorted(files.items()))


def secrets(names: Iterator[str] | list[str] | tuple[str, ...] = ()) -> dict[str, str]:
    """Only credentials explicitly bound for this launch enter the redaction set."""
    from candle.chp.relay import resolve

    return resolve(names)


def redact(directory: Path, values: Mapping[str, str]) -> tuple[str, ...]:
    from candle.chp.relay import replacements

    forms = replacements(values)
    if not forms:
        return ()
    pattern = re.compile(b"|".join(re.escape(k) for k in sorted(forms, key=len, reverse=True)))
    inventory: dict[str, set[str]] = {}

    def clean(data: bytes, found: set[str]) -> bytes:
        def replace(match: re.Match[bytes]) -> bytes:
            name = forms[match[0]]
            found.add(name)
            return f"${name}".encode()

        return pattern.sub(replace, data)

    def visit(root: Path, inherited: set[str]) -> None:
        for path in sorted(root.iterdir()):
            found = inherited.copy()
            name = clean(path.name.encode(), found).decode()
            if name != path.name:
                target = root / name
                number = 0
                while len(target.name.encode()) > 240 or target.exists():
                    number += 1
                    target = root / f"redacted-{number}"
                path = path.rename(target)
            if path.is_dir():
                visit(path, found)
                continue
            data = path.read_bytes()
            changed = clean(data, found)
            if data != changed:
                path.write_bytes(changed)
            for label in found:
                inventory.setdefault(label, set()).add(path.relative_to(directory).as_posix())

    tree(directory, archive=True)  # Refuse links and special files before writing any member.
    visit(directory, set())
    if inventory:
        with (directory / "redactions.json").open("x", encoding="utf-8") as handle:
            json.dump({key: sorted(paths) for key, paths in inventory.items()}, handle, sort_keys=True)
            handle.write("\n")
    return tuple(sorted({name for paths in inventory.values() for name in paths}))


def seal(directory: Path, record: TrialRecord, values: Mapping[str, str] | None = None) -> TrialRecord:
    """Close all writers first. The seal must be the very last write."""
    write(directory / "trial.json", record)
    changed = redact(directory, values or {})
    if changed:
        path = directory / "trial.json"
        try:
            record = TrialRecord.model_validate_json(path.read_bytes())
        except ValueError:
            # Substitution can invalidate a bounded field. Never restore its raw bytes.
            record = TrialRecord(
                slot=record.slot,
                execution_id=record.execution_id,
                plan_sha256=record.plan_sha256,
                outcome="fault",
                phase="cleanup",
                problem=Problem(code="isolation", detail="redacted trial metadata"),
                started_utc=record.started_utc,
                wall_ms=record.wall_ms,
            )
        record = record.model_copy(update={"redacted": changed})
        path.write_text(canonical(record.model_dump(mode="json")) + "\n", encoding="utf-8")
    manifest = Seal(execution_id=record.execution_id, slot=record.slot, plan_sha256=record.plan_sha256, files=tree(directory, archive=True))
    write(directory / "seal.json", manifest)
    return record
