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
from decimal import Decimal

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


def normalize_number(value):
    """Canonical JSON number for equivalence: 1000 and 1000.0 are equal.

    Format-only adjustments to numeric bounds must not turn one requirement
    into a conflicting version or change its spec digest.
    """
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        try:
            dec = Decimal(str(value))
        except Exception:
            return value
        if dec == dec.to_integral_value():
            return int(dec)
        return float(value)
    return value


def requirement_public(entry) -> dict:
    item = {
        "id": entry.get("id") or entry.get("_requirement_id"),
        "net": entry.get("net"),
        "rail": entry.get("rail"),
        "min_ohm": normalize_number(entry.get("min_ohm")),
        "max_ohm": normalize_number(entry.get("max_ohm")),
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
    payload = {}
    for key in _REQUIREMENT_FIELDS:
        value = entry.get(key)
        if key in ("min_ohm", "max_ohm"):
            value = normalize_number(value)
        payload[key] = value
    return canonical(payload)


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


def verify_generated_requirements(params):
    """Verify the independent requirements bound in a generated intent.

    Sums digest/snapshot pairing, self-consistency and that every originally
    bound requirement is still present and unchanged.  Explicitly added
    hand-written requirements are allowed and recorded (they remain labelled
    as external additions); removing or modifying bound requirements is
    rejected so a bound spec cannot silently disappear at review time.
    Returns None for hand-written params without ``_generated``.
    """
    if not isinstance(params, dict):
        return None
    gen = params.get("_generated")
    if not isinstance(gen, dict):
        return None
    has_snap = "requirements_snapshot" in gen
    has_dig = "requirements_digest" in gen
    version = _version_tuple(gen.get("skill_version"))
    if not has_snap and not has_dig:
        if version is not None and version >= (0, 24):
            raise ValueError(
                "生成记录缺少 requirements_digest/requirements_snapshot（v0.24+ 生成物应成对携带）："
                "无法核对原绑定独立要求是否完整；请重新运行 intent 生成"
            )
        return {
            "bound": False,
            "verified": None,
            "reason": "legacy_generated_without_snapshot",
            "snapshot_count": None,
            "current_required": None,
            "removed": [],
            "changed": [],
            "added": [],
            "summary": "旧版生成物未携带规格绑定快照，本轮无法验证原独立要求是否完整保留",
        }
    if has_snap != has_dig:
        missing = "requirements_digest" if not has_dig else "requirements_snapshot"
        raise ValueError(
            f"生成记录的 requirements_digest 与 requirements_snapshot 未成对提供（缺少 {missing}）："
            "请重新运行 intent 生成"
        )
    snapshot = gen.get("requirements_snapshot")
    if not isinstance(snapshot, list):
        raise ValueError("生成记录 requirements_snapshot 必须是数组；请重新运行 intent 生成")
    for index, item in enumerate(snapshot):
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item.get("id").strip():
            raise ValueError(
                f"生成记录 requirements_snapshot[{index}] 必须含非空 id；请重新运行 intent 生成"
            )
    snap_digest = requirement_spec_digest(snapshot)
    declared_digest = gen.get("requirements_digest")
    if not isinstance(declared_digest, str) or declared_digest != snap_digest:
        raise ValueError(
            "生成记录内 requirements_digest 与 requirements_snapshot 不一致："
            "规格快照可能被手工改动；请重新运行 intent 生成"
        )
    normalized, origin_info = normalize_declared_origins(params)
    entries = [
        item for item in (normalized.get("pullups") or []) if isinstance(item, dict)
    ]
    current_required = [item for item in entries if item.get("origin") == "required"]
    old_map = {
        item["id"]: requirement_public(item)
        for item in snapshot
    }
    new_map = {}
    for item in current_required:
        public = requirement_public(item)
        rid = item.get("_requirement_id") or public.get("id")
        public["id"] = rid
        new_map[rid] = public
    removed = sorted(k for k in old_map if k not in new_map)
    added = sorted(k for k in new_map if k not in old_map)
    changed = sorted(
        k for k in old_map
        if k in new_map and canonical(old_map[k]) != canonical(new_map[k])
    )
    if removed or changed:
        parts = []
        if removed:
            parts.append("移除 " + "、".join(removed))
        if changed:
            parts.append("修改 " + "、".join(changed))
        raise ValueError(
            "生成意图中已绑定的独立要求被删改（" + "；".join(parts) + "）："
            f"原规格快照 {len(old_map)} 条，当前 required {len(new_map)} 条；"
            "不得直接编辑已绑定要求（请用 intent --requirements <规格文件> 重新生成草案并明确确认变更）"
        )
    if added:
        summary = (
            f"原绑定独立要求 {len(old_map)} 条完整保留；另有显式补充 "
            f"{len(added)} 条（{'、'.join(added)}），按外部补充保留来源"
        )
    elif old_map:
        summary = f"原绑定独立要求 {len(old_map)} 条完整保留（ID：{'、'.join(sorted(old_map))}）"
    else:
        summary = "原意图未绑定独立要求（快照为空）"
    return {
        "bound": True,
        "verified": True,
        "snapshot_count": len(old_map),
        "current_required": len(new_map),
        "removed": removed,
        "changed": changed,
        "added": added,
        "snapshot_ids": sorted(old_map),
        "snapshot_digest": snap_digest,
        "declared_digest": declared_digest,
        "origin_notes": {
            "explicit": origin_info.get("explicit", 0),
            "manual_extension_required": origin_info.get("manual_extension_required", 0),
            "legacy_handwritten_required": origin_info.get("legacy_handwritten_required", 0),
        },
        "summary": summary,
    }


def compare_observed_projection(params):
    """Project params for ``--compare-observed`` onto observed pull-up entries.

    Only the old board's observed pull-up entries are passed to rule execution;
    every other section (rc_models/timing/rails/...) is omitted and listed as
    ignored so old parameters can never drive current-board conclusions.
    Mixed inputs with required entries are rejected.
    """
    if not isinstance(params, dict):
        raise ValueError("--compare-observed 需要 params JSON 对象")
    normalized, _ = normalize_declared_origins(params)
    entries = [
        item for item in (normalized.get("pullups") or []) if isinstance(item, dict)
    ]
    if not entries:
        raise ValueError(
            "--compare-observed 仅适用于纯工程观察的旧意图：params 中没有 pullups 观察条目"
        )
    non_observed = [item for item in entries if item.get("origin") != "observed"]
    if non_observed:
        ids = [
            str(item.get("_requirement_id") or item.get("id") or item.get("net"))
            for item in non_observed[:6]
        ]
        raise ValueError(
            "--compare-observed 仅适用于纯工程观察的旧意图（不含 required 独立要求或混合条目）："
            f"当前含 required 条目 {', '.join(ids)}；独立要求请针对当前工程重新运行 intent --requirements 核对"
        )
    projected_entries = []
    for item in entries:
        entry = {
            "net": item.get("net"),
            "rail": item.get("rail"),
            "origin": "observed",
        }
        for key in ("_observation_id", "_from"):
            if item.get(key) is not None:
                entry[key] = item[key]
        projected_entries.append(entry)
    ignored_sections = sorted(
        key for key in params
        if not str(key).startswith("_") and key not in ("schema_version", "pullups")
    )
    ignored_counts = {
        key: (len(params[key]) if isinstance(params[key], (list, dict)) else 1)
        for key in ignored_sections
    }
    projected = {
        "schema_version": params.get("schema_version", 2),
        "pullups": projected_entries,
    }
    info = {
        "mode": "observed_branch_drift",
        "mode_label": "上拉支路缺失/阻值/路径对比（仅 observed）",
        "projection": {
            "sections": ["pullups"],
            "entry_count": len(projected_entries),
            "ignored_sections": ignored_sections,
            "ignored_field_counts": ignored_counts,
        },
        "note": (
            "比较模式仅把 observed 上拉观察传入规则（支路缺失/阻值/路径漂移）；"
            + (
                f"以下参数段被忽略、不参与任何规则执行：{', '.join(ignored_sections)}"
                if ignored_sections
                else "没有其他参数段"
            )
        ),
    }
    return projected, info
