"""Datasheet facts loader (traceable device parameters supplied by the user).

Schema (schema_version 1, 2 or 3)::

    {"schema_version": 3, "facts": [{
        "id": "DS-001", "mpn": "PART", "pin": "5" | null,
        "property": "pin.abs_max_voltage",
        "value": 3.6 | {"min": .., "max": ..} | {...model...},
        "unit": "V" | "A" | "mA" | "ms" | "C" | "ohm" | "bool" | null,
        "condition": {"temperature_c": [..], "pulse": "8/20us", "current_a": 5},
        "kind": "guaranteed" | "typical" | "recommended" | "assumed" | "unspecified",
        "source": {"file": "x.pdf", "sha256": "<64 hex>", "revision": "A",
                   "page": 7, "quote": "..."}
    }]}

Every fact carries an explicit strength (``kind``). Missing ``kind`` is
loaded as ``unspecified`` and can never support a P0 conclusion. ``guaranteed``
means a datasheet maximum/limit rating under the stated condition;
``recommended`` is a recommended operating range; ``typical`` is a typical
value; ``assumed`` is a modelling assumption (for example a rail-relative ESD
diode turn-on boundary used as a clamp model, not a guaranteed forward drop).
Only ``guaranteed`` facts with no unverified environmental condition may back
a P0 finding.

Validation is strict: duplicate ids, non-hex digests, inverted or non-finite
ranges, unknown kinds/units and missing provenance are rejected so a malformed
fact file cannot silently weaken a conclusion.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

_ALLOWED_UNITS = (None, "", "V", "A", "mA", "ms", "C", "ohm", "bool", "µs", "us")
_ALLOWED_KINDS = ("guaranteed", "typical", "recommended", "assumed", "unspecified")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_UNIT_BY_PROPERTY = {
    "pin.abs_max_voltage": ("V",),
    "pin.max_offset_from_supply": ("V",),
    "pin.injection_current_max": ("A", "mA"),
    "pin.power_off_tolerant": ("bool", None, ""),
    "pin.clamp_model": (None, ""),
    "regulator.output_current_max": ("A", "mA"),
    "tvs.vrwm": ("V",),
    "tvs.clamping_voltage": ("V",),
    "fuse.rated_voltage": ("V",),
    "fuse.breaking_capacity": ("A", "mA"),
    "fuse.trip_time": ("ms",),
    "ptc.max_fault_current": ("A", "mA"),
    "ptc.rated_voltage": ("V",),
}


def _msg(path, index, text):
    return f"{path}: facts[{index}] {text}"


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _reject_constant(token):
    raise ValueError(f"JSON 不允许非有限数值 {token}")


def _validate_numeric_value(value, where: str) -> None:
    if _is_number(value):
        return
    if isinstance(value, dict):
        lo = value.get("min")
        hi = value.get("max")
        if lo is not None and not _is_number(lo):
            raise ValueError(f"{where}: value.min 必须是有限数值")
        if hi is not None and not _is_number(hi):
            raise ValueError(f"{where}: value.max 必须是有限数值")
        if lo is None and hi is None:
            raise ValueError(f"{where}: value 对象至少需要数值字段 min 或 max")
        if lo is not None and hi is not None and float(lo) > float(hi):
            raise ValueError(f"{where}: value.min 不能大于 value.max")
        for key, raw in value.items():
            if key not in ("min", "max") and isinstance(raw, (int, float)) and not isinstance(raw, bool):
                if not math.isfinite(float(raw)):
                    raise ValueError(f"{where}: {key} 必须有限")
        return
    raise ValueError(f"{where}: value 必须是有限数值或 {min,max} 区间对象")


def _validate_value(property_name: str, unit, value, where: str) -> None:
    allowed_units = _UNIT_BY_PROPERTY.get(property_name)
    if allowed_units is not None and unit not in allowed_units:
        raise ValueError(f"{where}: 属性 {property_name} 的单位必须是 {list(allowed_units)}，实际 {unit!r}")
    if property_name == "pin.power_off_tolerant":
        if not isinstance(value, bool):
            raise ValueError(f"{where}: pin.power_off_tolerant 的值必须是 true/false")
        return
    if property_name == "pin.clamp_model":
        if isinstance(value, str):
            if not value.strip():
                raise ValueError(f"{where}: clamp_model 类型不能为空")
            return
        if not isinstance(value, dict):
            raise ValueError(f"{where}: clamp_model 必须是对象或类型字符串")
        model_type = value.get("type")
        if not isinstance(model_type, str) or not model_type.strip():
            raise ValueError(f"{where}: clamp_model.type 必须是非空字符串")
        for key in ("vf_v", "vt_v", "r_on_ohm"):
            if key in value and value[key] is not None:
                raw = value[key]
                if isinstance(raw, (list, tuple)):
                    if len(raw) != 2 or not all(_is_number(x) for x in raw) or float(raw[0]) > float(raw[1]):
                        raise ValueError(f"{where}: clamp_model.{key} 必须是递增数值区间")
                elif not _is_number(raw):
                    raise ValueError(f"{where}: clamp_model.{key} 必须是有限数值")
        return
    _validate_numeric_value(value, where)


def load_datasheet(path) -> dict:
    """Load and validate a datasheet_facts.json file."""
    file_path = Path(path)
    try:
        raw = json.loads(
            file_path.read_text(encoding="utf-8"),
            parse_constant=_reject_constant,
        )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"{file_path}: 无法读取或不是合法 JSON ({exc})") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("facts"), list):
        raise ValueError(f"{file_path}: 顶层必须是含 facts 数组的对象")
    version = raw.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int) or version not in (1, 2, 3):
        raise ValueError(f"{file_path}: schema_version 必须是 1、2 或 3")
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
        if not isinstance(fact_id, str) or not fact_id.strip():
            raise ValueError(_msg(file_path, index, "id 必须是非空字符串"))
        if fact_id in seen_ids:
            raise ValueError(_msg(file_path, index, f"id {fact_id!r} 与 facts[{seen_ids[fact_id]}] 重复"))
        seen_ids[fact_id] = index
        if not isinstance(entry.get("mpn"), str) or not entry["mpn"].strip():
            raise ValueError(_msg(file_path, index, "mpn 必须是非空字符串"))
        property_name = entry.get("property")
        if not isinstance(property_name, str) or not property_name.strip():
            raise ValueError(_msg(file_path, index, "property 必须是非空字符串"))
        pin = entry.get("pin")
        if pin is not None and (isinstance(pin, bool) or not isinstance(pin, (str, int)) or str(pin).strip() == ""):
            raise ValueError(_msg(file_path, index, "pin 必须是非空字符串/整数或 null"))
        if entry.get("value") is None:
            raise ValueError(_msg(file_path, index, "value 不能为空"))
        unit = entry.get("unit")
        if unit not in _ALLOWED_UNITS:
            raise ValueError(_msg(file_path, index, "unit 不受支持"))
        kind = entry.get("kind")
        if kind is None:
            kind_value = "unspecified"
        elif isinstance(kind, str) and kind.strip().lower() in _ALLOWED_KINDS:
            kind_value = kind.strip().lower()
        else:
            raise ValueError(
                _msg(file_path, index, f"kind 必须是 {list(_ALLOWED_KINDS)} 之一；未声明按 unspecified 处理")
            )
        if version >= 3 and kind is None:
            raise ValueError(_msg(file_path, index, "schema_version 3 要求每条事实显式声明 kind"))
        condition = entry.get("condition")
        if condition is not None and not isinstance(condition, dict):
            raise ValueError(_msg(file_path, index, "condition 必须是对象"))
        if isinstance(condition, dict):
            for ckey, cval in condition.items():
                if not isinstance(ckey, str) or not ckey.strip():
                    raise ValueError(_msg(file_path, index, "condition 键必须是非空字符串"))
                if isinstance(cval, (int, float)) and not isinstance(cval, bool) and not math.isfinite(float(cval)):
                    raise ValueError(_msg(file_path, index, f"condition.{ckey} 必须有限"))
                if isinstance(cval, (list, tuple)) and any(
                    isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isfinite(float(x)) for x in cval
                ):
                    raise ValueError(_msg(file_path, index, f"condition.{ckey} 含非有限数值"))
        source = entry.get("source")
        if not isinstance(source, dict):
            raise ValueError(_msg(file_path, index, "source 必须是含 file/sha256/revision/page/quote 的对象"))
        for key in ("file", "sha256", "revision", "quote"):
            if not isinstance(source.get(key), str) or not source[key].strip():
                raise ValueError(_msg(file_path, index, f"source.{key} 必须是非空字符串"))
        if not _SHA256_RE.match(str(source.get("sha256"))):
            raise ValueError(_msg(file_path, index, "source.sha256 必须是 64 位十六进制字符串"))
        page = source.get("page")
        if isinstance(page, bool) or not isinstance(page, (int, str)) or str(page).strip() == "":
            raise ValueError(_msg(file_path, index, "source.page 必须是非空页码"))
        _validate_value(property_name, unit, entry.get("value"), _msg(file_path, index, f"{property_name}.value"))
        if "rating_class" in entry and entry["rating_class"] is not None:
            if not isinstance(entry["rating_class"], str) or not entry["rating_class"].strip():
                raise ValueError(_msg(file_path, index, "rating_class 必须是非空字符串"))
        fact = dict(entry)
        fact["pin"] = None if pin is None else str(pin)
        fact["kind"] = kind_value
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


def _canon(value):
    """Canonical JSON-compatible structure; 1 and 1.0 compare equal."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        number = float(value)
        return int(number) if number.is_integer() else number
    if isinstance(value, dict):
        return {str(k): _canon(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canon(v) for v in value]
    return str(value)


def _fact_signature(fact):
    return json.dumps(
        {
            "value": _canon(fact.get("value")),
            "unit": fact.get("unit"),
            "condition": _canon(fact.get("condition") or {}),
            "kind": fact.get("kind") or "unspecified",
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
