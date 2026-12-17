"""Datasheet facts loader (traceable device parameters supplied by the user).

Schema (schema_version 1 or 2)::

    {"schema_version": 2, "facts": [{
        "id": "DS-001", "mpn": "PART", "pin": "5" | null,
        "property": "pin.abs_max_voltage",
        "value": 3.6 | {"min": .., "max": ..} | {...},
        "unit": "V" | "A" | "mA" | "ms" | "C" | "ohm" | "bool" | null,
        "condition": {"temperature_c": [..], "pulse": "8/20us", "current_a": 5},
        "kind": "guaranteed" | "typical",
        "source": {"file": "x.pdf", "sha256": "<64 hex>", "revision": "A",
                   "page": 7, "quote": "..."}
    }]}

Validation is intentionally strict: duplicate ids, non-hex digests, unknown
units or missing provenance are rejected so a malformed fact file cannot
silently weaken a conclusion. ``kind="typical"`` marks typical/estimated
values; rules must never raise a P0 from a typical fact.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

_ALLOWED_UNITS = (None, "", "V", "A", "mA", "ms", "C", "ohm", "bool")
_ALLOWED_KINDS = ("guaranteed", "typical")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _msg(path, index, text):
    return f"{path}: facts[{index}] {text}"


def _nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def load_datasheet(path) -> dict:
    """Load and validate a datasheet_facts.json file."""
    file_path = Path(path)
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{file_path}: 无法读取或不是合法 JSON ({exc})") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("facts"), list):
        raise ValueError(f"{file_path}: 顶层必须是含 facts 数组的对象")
    version = raw.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int) or version not in (1, 2):
        raise ValueError(f"{file_path}: schema_version 必须是 1 或 2")
    digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
    facts = []
    seen_ids = {}
    for index, entry in enumerate(raw["facts"]):
        if not isinstance(entry, dict):
            raise ValueError(f"{file_path}: facts[{index}] 必须是对象")
        for key in ("id", "mpn", "property", "value", "source"):
            if key not in entry:
                raise ValueError(f"{file_path}: facts[{index}] 缺少 {key}")
        fact_id = entry.get("id")
        if not _nonempty_str(fact_id):
            raise ValueError(_msg(file_path, index, "id 必须是非空字符串"))
        if fact_id in seen_ids:
            raise ValueError(_msg(file_path, index, f"id {fact_id!r} 与 facts[{seen_ids[fact_id]}] 重复"))
        seen_ids[fact_id] = index
        if not _nonempty_str(entry.get("mpn")):
            raise ValueError(_msg(file_path, index, "mpn 必须是非空字符串"))
        if not _nonempty_str(entry.get("property")):
            raise ValueError(_msg(file_path, index, "property 必须是非空字符串"))
        pin = entry.get("pin")
        if pin is not None and (isinstance(pin, bool) or not isinstance(pin, (str, int)) or str(pin).strip() == ""):
            raise ValueError(_msg(file_path, index, "pin 必须是非空字符串/整数或 null"))
        if entry.get("value") is None:
            raise ValueError(_msg(file_path, index, "value 不能为空"))
        if entry.get("unit") not in _ALLOWED_UNITS:
            raise ValueError(_msg(file_path, index, "unit 不受支持"))
        kind = entry.get("kind")
        if kind is not None:
            if not isinstance(kind, str) or kind.lower() not in _ALLOWED_KINDS:
                raise ValueError(_msg(file_path, index, "kind 只能是 guaranteed 或 typical"))
        condition = entry.get("condition")
        if condition is not None and not isinstance(condition, dict):
            raise ValueError(_msg(file_path, index, "condition 必须是对象"))
        source = entry.get("source")
        if not isinstance(source, dict):
            raise ValueError(_msg(file_path, index, "source 必须是含 file/sha256/revision/page/quote 的对象"))
        for key in ("file", "sha256", "revision", "quote"):
            if not _nonempty_str(source.get(key)):
                raise ValueError(_msg(file_path, index, f"source.{key} 必须是非空字符串"))
        if not _SHA256_RE.match(str(source.get("sha256"))):
            raise ValueError(_msg(file_path, index, "source.sha256 必须是 64 位十六进制字符串"))
        page = source.get("page")
        if isinstance(page, bool) or not isinstance(page, (int, str)) or str(page).strip() == "":
            raise ValueError(_msg(file_path, index, "source.page 必须是非空页码"))
        fact = dict(entry)
        fact["pin"] = None if pin is None else str(pin)
        fact["kind"] = (kind or "guaranteed").lower()
        facts.append(fact)
    return {"path": file_path.as_posix(), "sha256": digest, "schema_version": version, "facts": facts}


def lookup_all(datasheet, mpns, pin, prop):
    """Return every fact matching (mpn in mpns, pin, property).

    Pin matching is exact: a pin-specific lookup only matches facts carrying
    that pin; a component-level lookup (pin=None) only matches facts without
    a pin, so a component-wide fact can never silently satisfy a per-pin rule.
    """
    if not datasheet:
        return []
    hits = []
    for fact in datasheet.get("facts", []):
        if fact.get("property") != prop or fact.get("mpn") not in mpns:
            continue
        fact_pin = fact.get("pin")
        if pin is None:
            if fact_pin not in (None, ""):
                continue
        elif str(fact_pin) != str(pin):
            continue
        hits.append(fact)
    return hits


def _fact_signature(fact):
    return json.dumps(
        {
            "value": fact.get("value"),
            "unit": fact.get("unit"),
            "condition": fact.get("condition") or {},
            "kind": fact.get("kind") or "guaranteed",
        },
        sort_keys=True,
        ensure_ascii=False,
    )


def lookup(datasheet, mpns, pin, prop):
    """Look up (mpn in mpns, pin, property).

    Returns ("ok", fact), ("conflict", facts) or ("missing", None).
    Facts differing in value, unit, condition or kind are a conflict.
    """
    hits = lookup_all(datasheet, mpns, pin, prop)
    if not hits:
        return "missing", None
    signatures = {_fact_signature(f) for f in hits}
    if len(signatures) > 1:
        return "conflict", hits
    ordered = sorted(hits, key=lambda f: str(f.get("id")))
    return "ok", ordered[0]
