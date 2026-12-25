"""Deterministic value probe for ``deliver-csv-summary``."""

from __future__ import annotations

import json
import math
from decimal import Decimal
from typing import Any

from candle.chp.view import View


def _constant(token: str):
    raise ValueError(f"non-JSON constant {token}")


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate key")
    return result


def _parse(raw: bytes, *, exact: bool = True) -> Any:
    if len(raw) > 65536:
        raise ValueError("summary exceeds 64 KiB")
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant, parse_float=_plain_decimal if exact else _finite)
    pending = [(value, 1)]
    while pending:
        node, depth = pending.pop()
        if isinstance(node, (dict, list)):
            if depth > 64:
                raise ValueError("summary exceeds 64 levels")
            pending.extend((child, depth + 1) for child in (node.values() if isinstance(node, dict) else node))
    return value


def _finite(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    return value


def delivered(view: View) -> dict:
    path = "deliver/summary.json"
    deliveries = [f.body for f in view.facts("delivery", actor=None)]
    presented = sorted({p for d in deliveries for p in d.presented})
    produced = sorted({p for d in deliveries for p in d.produced}) if deliveries and all(d.produced is not None for d in deliveries) else None
    return {"passed": path in presented, "fields": {"expected_path": path, "delivered_paths": presented, "produced_paths": produced}}


def parses(view: View) -> dict:
    path = "deliver/summary.json"
    content = view.file(path)
    root = None
    if content is not None:
        try:
            root = type(_parse(content, exact=False)).__name__
        except (ValueError, RecursionError):
            pass
    valid = root is not None
    return {"passed": valid, "fields": {"path": path, "exists": content is not None, "valid_json": valid, "root_type": root}}


def _plain_decimal(token: str) -> Decimal:
    if "e" in token.lower():
        raise ValueError("write totals in plain decimal notation")
    return Decimal(token)


def _matches(value: Any, expected: int) -> bool:
    return type(value) in (int, Decimal) and value == expected


def check_totals(ctx: View) -> dict[str, Any]:
    """Compare sums without rounding the answer through a binary float."""
    expected = json.loads((ctx.hidden / "expected.json").read_text(encoding="utf-8"))
    totals = expected["totals"]
    raw = ctx.file("deliver/summary.json")
    if raw is None:
        return {"passed": False, "fields": {"exists": False}, "detail": "summary.json does not exist"}
    try:
        actual = _parse(raw)
    except (ValueError, RecursionError) as exc:
        return {"passed": False, "fields": {"exists": True}, "detail": f"invalid summary: {exc}"}
    if not isinstance(actual, dict) or not isinstance(actual.get("totals"), dict):
        return {"passed": False, "fields": {"exists": True}, "detail": "expected a JSON object with a 'totals' object"}

    observed = actual["totals"]
    missing = sorted(totals.keys() - observed.keys())
    extra = sorted(observed.keys() - totals.keys())
    extra_keys = sorted(actual.keys() - {"totals", "grand_total"})
    wrong = sorted(region for region in totals.keys() & observed.keys() if not _matches(observed[region], totals[region]))
    grand_ok = _matches(actual.get("grand_total"), expected["grand_total"])
    passed = grand_ok and not missing and not extra and not extra_keys and not wrong

    issues = []
    if missing:
        issues.append(f"missing regions: {', '.join(missing)}")
    if extra:
        issues.append(f"{len(extra)} extra regions")
    if extra_keys:
        issues.append(f"{len(extra_keys)} extra top-level keys")
    if wrong:
        issues.append(f"wrong region totals: {', '.join(wrong)}")
    if not grand_ok:
        issues.append("wrong grand_total")

    return {
        "passed": passed,
        "fields": {"exists": True, "grand_total_correct": grand_ok, "missing_regions": missing, "extra_regions": extra, "extra_keys": extra_keys, "wrong_regions": wrong},
        "detail": "ok" if passed else ", ".join(issues),
    }
