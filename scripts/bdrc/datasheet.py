"""Datasheet facts loader (traceable device parameters supplied by the user)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def load_datasheet(path) -> dict:
    """Load and minimally validate a datasheet_facts.json file.

    Structure: {"schema_version": 1, "facts": [{id, mpn, pin?, property,
    value, unit?, condition?, source:{file, sha256, revision, page, quote}}]}.
    Every fact must carry a non-empty source so it can be cited as evidence.
    """
    file_path = Path(path)
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{file_path}: 无法读取或不是合法 JSON ({exc})") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("facts"), list):
        raise ValueError(f"{file_path}: 顶层必须是含 facts 数组的对象")
    digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
    facts = []
    for index, entry in enumerate(raw["facts"]):
        if not isinstance(entry, dict):
            raise ValueError(f"{file_path}: facts[{index}] 必须是对象")
        for key in ("id", "mpn", "property", "value", "source"):
            if key not in entry:
                raise ValueError(f"{file_path}: facts[{index}] 缺少 {key}")
        source = entry.get("source")
        if not isinstance(source, dict) or not all(
            source.get(k) not in (None, "") for k in ("file", "sha256", "revision", "page", "quote")
        ):
            raise ValueError(_msg(file_path, index, "source 必须含 file/sha256/revision/page/quote"))
        if entry.get("unit") not in (None, "", "V", "A", "mA", "ms", "C", "ohm", "bool"):
            raise ValueError(_msg(file_path, index, "unit 不受支持"))
        facts.append(dict(entry))
    return {"path": file_path.as_posix(), "sha256": digest, "schema_version": raw.get("schema_version"), "facts": facts}


def _msg(path, index, text):
    return f"{path}: facts[{index}] {text}"


def lookup_all(datasheet, mpns, pin, prop):
    """Return every fact matching (mpn in mpns, pin, property)."""
    if not datasheet:
        return []
    hits = []
    for fact in datasheet.get("facts", []):
        if fact.get("property") != prop or fact.get("mpn") not in mpns:
            continue
        if pin is not None and fact.get("pin") not in (None, "", str(pin)):
            continue
        hits.append(fact)
    return hits


def lookup(datasheet, mpns, pin, prop):
    """Look up (mpn in mpns, pin, property).

    Returns ("ok", fact), ("conflict", facts) or ("missing", None).
    Pin matches by pad number or pin name (pin=None matches component-level facts).
    """
    hits = lookup_all(datasheet, mpns, pin, prop)
    if not hits:
        return "missing", None
    values = {json.dumps(f.get("value"), sort_keys=True, ensure_ascii=False) for f in hits}
    if len(values) > 1:
        return "conflict", hits
    return "ok", hits[0]
