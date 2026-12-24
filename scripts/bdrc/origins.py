"""Declaration origins (observed vs required), stable IDs and migration.

``observed`` entries describe what the current board happens to contain and
never declare an independent requirement.  ``required`` entries come from an
explicit specification (``intent --requirements`` or hand-written params) and
are the only entries counted in the requirement denominator.

Legacy automatically derived pull-ups (v0.22 and earlier) had no ``origin``;
when their generated section hash still matches they are migrated to
``observed``, while ambiguous/modified legacy generated files are rejected so
the missing origin is never silently promoted into a requirement.
"""
from __future__ import annotations

import hashlib
import json
import re

_REQUIREMENT_FIELDS = ("net", "rail", "min_ohm", "max_ohm", "quote", "source")


def canonical(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def section_hash(value) -> str:
    return "sha256:" + hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def _version_tuple(text):
    match = re.match(r"^\s*(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    if not match:
        return None
    return tuple(int(g or 0) for g in match.groups())


def pullup_requirement_id(net, rail, explicit=None) -> str:
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    return f"REQ:PULLUP:{net}->{rail}"


def pullup_observation_id(net, rail, explicit=None) -> str:
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    return f"OBS:PULLUP:{net}->{rail}"


def requirement_public(entry) -> dict:
    item = {
        "id": entry.get("id") or entry.get("_requirement_id"),
        "net": entry.get("net"),
        "rail": entry.get("rail"),
        "min_ohm": entry.get("min_ohm"),
        "max_ohm": entry.get("max_ohm"),
        "quote": entry.get("quote"),
        "source": entry.get("source"),
    }
    return item


def requirements_snapshot(entries) -> list:
    """Public, order-independent snapshot used to bind answers to a spec version."""
    snapshot = [requirement_public(e) for e in (entries or []) if isinstance(e, dict)]
    snapshot.sort(
        key=lambda item: (
            str(item.get("id") or ""),
            canonical(item),
        )
    )
    return snapshot


def requirement_spec_digest(entries) -> str:
    return section_hash(requirements_snapshot(entries))


def requirement_signature(entry) -> str:
    return canonical(
        {
            key: entry.get(key)
            for key in _REQUIREMENT_FIELDS
        }
    )


def _origin_from_legacy(entry, gen, hash_ok, skill_version, index, where):
    if gen is None:
        return "required", "legacy_handwritten_default_required"
    version = _version_tuple(skill_version)
    src_label = str((gen.get("section_sources") or {}).get("pullups") or "")
    if version is None or version < (0, 23):
        if gen.get("section_hashes") is not None and not hash_ok:
            raise ValueError(
                f"{where}[{index}]: 旧版 intent 生成物的 pullups 与生成摘要不一致（可能被手工改动），"
                "无法判断各条目是自动观察还是独立要求；请重新运行 intent 生成"
            )
        if (
            entry.get("_from")
            and "min_ohm" not in entry
            and "max_ohm" not in entry
            and "quote" not in entry
            and "id" not in entry
            and ("工程观察" in src_label or not src_label)
        ):
            return "observed", "migrated_legacy_intent_observed"
        raise ValueError(
            f"{where}[{index}]: 旧版 intent 生成物的 pullups 条目缺少 origin 且含非派生字段，"
            "无法确认来源；请重新运行 intent 生成"
        )
    # v0.23+ generated files always tag auto-derived entries; a missing origin
    # therefore marks a hand-added declaration (kept as required and labelled).
    return "required", "manual_extension_required"


def normalize_declared_origins(params):
    """Normalize pull-up origins before rules run (never mutates ``params``).

    Returns ``(normalized_params, info)``.  ``info`` reports migrations,
    deduplication and conflicts for transparent reporting.
    """
    info = {
        "generated": False,
        "skill_version": None,
        "migrated_observed": 0,
        "legacy_handwritten_required": 0,
        "manual_extension_required": 0,
        "explicit": 0,
        "deduplicated": 0,
        "conflicts": [],
    }
    if not isinstance(params, dict):
        return params, info
    raw = params.get("pullups")
    if not isinstance(raw, list):
        return params, info
    gen = params.get("_generated") if isinstance(params.get("_generated"), dict) else None
    info["generated"] = gen is not None
    if gen is not None:
        info["skill_version"] = gen.get("skill_version")
        section_hashes = gen.get("section_hashes")
        expected = (
            section_hashes.get("pullups")
            if isinstance(section_hashes, dict)
            else None
        )
        hash_ok = expected is not None and section_hash(raw) == expected
    else:
        hash_ok = False

    resolved = []
    for index, spec in enumerate(raw):
        if not isinstance(spec, dict):
            resolved.append(spec)
            continue
        entry = dict(spec)
        entry["_origin_index"] = index
        where = "pullups"
        origin = entry.get("origin")
        if origin in ("required", "observed"):
            entry["_origin_basis"] = "explicit"
            info["explicit"] += 1
        elif origin is not None:
            # schema validation normally rejects this earlier; keep defensive
            raise ValueError(f"pullups[{index}].origin={origin!r} 非法")
        else:
            origin, basis = _origin_from_legacy(
                entry, gen, hash_ok, info["skill_version"], index, where
            )
            entry["origin"] = origin
            entry["_origin_basis"] = basis
            if basis == "migrated_legacy_intent_observed":
                info["migrated_observed"] += 1
            elif basis == "legacy_handwritten_default_required":
                info["legacy_handwritten_required"] += 1
            elif basis == "manual_extension_required":
                info["manual_extension_required"] += 1
        if entry["origin"] == "observed" and (
            entry.get("min_ohm") is not None or entry.get("max_ohm") is not None
        ):
            raise ValueError(
                f"pullups[{index}]: origin=observed 只记录现状，不能声明 min_ohm/max_ohm"
            )
        net, rail = entry.get("net"), entry.get("rail")
        if entry["origin"] == "required":
            explicit_id = entry.get("id") if isinstance(entry.get("id"), str) else None
            entry["_requirement_id"] = pullup_requirement_id(
                net, rail, explicit_id or entry.get("_requirement_id")
            )
        else:
            entry["_observation_id"] = pullup_observation_id(
                net, rail, entry.get("_observation_id")
            )
        resolved.append(entry)

    # deduplicate required declarations by requirement id; conflicting
    # versions with the same id are collapsed into one conflicting item.
    deduped = []
    req_index = {}
    obs_index = {}
    for entry in resolved:
        if not isinstance(entry, dict):
            deduped.append(entry)
            continue
        if entry.get("origin") == "observed":
            key = entry.get("_observation_id")
            prev_pos = obs_index.get(key)
            if prev_pos is None:
                obs_index[key] = len(deduped)
                deduped.append(entry)
            else:
                prev = deduped[prev_pos]
                sources = []
                for item in (prev, entry):
                    src = item.get("_from")
                    if isinstance(src, str) and src and src not in sources:
                        sources.append(src)
                if sources:
                    prev["_from"] = "、".join(sources)
                if len(deduped) and entry is not prev:
                    info["deduplicated"] += 1
            continue
        rid = entry.get("_requirement_id")
        prev_pos = req_index.get(rid)
        if prev_pos is None:
            req_index[rid] = len(deduped)
            deduped.append(entry)
            continue
        prev = deduped[prev_pos]
        if requirement_signature(prev) == requirement_signature(entry):
            info["deduplicated"] += 1
            continue
        versions = prev.setdefault("_requirement_versions", [requirement_public(prev)])
        public = requirement_public(entry)
        if public not in versions:
            versions.append(public)
        prev["_requirement_conflict"] = True
        if rid not in info["conflicts"]:
            info["conflicts"].append(rid)
        info["deduplicated"] += 1

    normalized = dict(params)
    normalized["pullups"] = deduped
    return normalized, info
