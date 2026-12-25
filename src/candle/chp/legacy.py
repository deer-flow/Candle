"""Read one pre-protocol trial for diagnosis. Its original reader owns verification and scoring."""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from candle.chp import seal
from candle.chp.archive import parse
from candle.chp.schema import Fact


@dataclass(frozen=True)
class Diagnosis:
    facts: tuple[Fact, ...]
    records: Mapping[str, bytes]
    provenance: Literal["unplanned"] = field(default="unplanned", init=False)


def read(directory: Path, translate: Callable[[Path], Iterable[Fact]]) -> Diagnosis:
    """Use a caller-selected native translator on private copies. Never select code from an archive."""
    root = Path(directory)
    if any((root / name).exists() or (root / name).is_symlink() for name in ("frames.jsonl", "wire.jsonl", "plan.json", "plan.sha256", "native")):
        raise ValueError("protocol evidence requires its plan")
    raw = seal.read_file(root, "trial.json")
    trial = parse(raw)
    if not isinstance(trial, dict) or {"chp", "plan_sha256", "slot"} & trial.keys() or not {"task_id", "arm", "rep", "status"} <= trial.keys():
        raise ValueError("unrecognized historical trial")
    records = {"trial.json": raw}
    for name in ("environment.json", "seal.json", "runs.json", "events.jsonl", "assembly.json", "state.json"):
        if (root / name).exists() or (root / name).is_symlink():
            records[name] = seal.read_file(root, name)
    if "seal.json" in records:
        receipt = parse(records["seal.json"])
        if not isinstance(receipt, dict) or {"chp", "plan_sha256", "slot"} & receipt.keys() or "experiment_sha256" not in receipt:
            raise ValueError("unrecognized historical seal")
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp)
        for name, data in records.items():
            (copy / name).write_bytes(data)
        if (root / "observations").exists() or (root / "observations").is_symlink():
            files = seal.tree(root, copy / "observations", sub=Path("observations"))
            for name in files:
                key = "observations/" + name
                records[key] = seal.read_file(copy, key)
        facts = tuple(translate(copy))
    if any(not isinstance(f, Fact) or not f.src or f.src.file not in records for f in facts):
        raise ValueError("a diagnosis needs native sources")
    return Diagnosis(facts, MappingProxyType(records))
