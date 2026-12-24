"""Turn a confirmed board-function hypothesis into a reviewable intent (--params).

Chain: describe -> confirm -> intent -> review --params intent.json.

``build_intent_plan`` derives everything the project itself can answer
(pull-up branches, RC reset topology, which ICs sit on several rails, digital
signal nets) and emits only the questions whose answers are genuinely design
intent (rail voltage windows, signal high level, RC thresholds, reference
supply domain per IC).  ``build_intent`` merges the user's answers into a
schema-valid ``--params`` file; skipped questions stay undeclared and the
corresponding rules remain not_configured instead of being guessed.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from . import __version__
from .describe import (
    _is_ground,
    _norm_pin,
    _role,
    focus_intent_kinds,
    focus_rules_from_bf,
    project_digest,
)
from .eprj3 import natural_key
from .origins import (
    pullup_observation_id,
    requirement_spec_digest,
    requirements_snapshot,
)
from .rules import validate_params

SCHEMA_VERSION = "1.0"
KIND = "intent_answers"
DIGITAL_ROLES = {"spi", "i2c", "uart", "usb", "swd", "gpio", "reset", "enable"}
_RC_VALUE_KEYS = {"vstep_v", "vth_v", "r_tolerance", "c_tolerance", "min_release_ms", "max_release_ms"}
_RC_DERIVED_KEYS = {"name", "target", "resistor", "capacitor"}
_ANSWER_TOP_KEYS = {
    "schema_version", "project", "board_function", "answers", "_status", "_note",
    "requirements_digest", "requirements_snapshot",
}


def _canonical(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _component_nets(comp):
    seen = []
    for pin in comp.get("pins") or []:
        net = pin.get("net")
        if net and net not in seen:
            seen.append(net)
    return seen


def _resolve_confirmed(bf) -> dict:
    if not isinstance(bf, dict) or not bf.get("confirmed"):
        raise ValueError("功能假设尚未经用户确认（confirmed=false）：请先对 describe 的问题收集答复并运行 confirm")
    confirmation = bf.get("confirmation") or {}
    if confirmation.get("status") != "confirmed":
        unresolved = confirmation.get("unresolved_blocks") or []
        raise ValueError(
            "功能假设只是已答复，尚未达成一致（status=revised"
            + (f"，未解决块：{', '.join(unresolved)}" if unresolved else "")
            + "）：旧假设不能继续生成意图；请先按不一致项运行 correct 提交结构化更正，"
            "并对更正后的假设重新 confirm"
        )
    return confirmation


_REQUIREMENTS_KEYS = {"schema_version", "pullups", "note", "description", "name", "_note"}
_REQUIREMENT_ITEM_KEYS = {"net", "rail", "min_ohm", "max_ohm", "quote", "source", "id"}
_REQUIREMENT_RECORD_KEYS = _REQUIREMENT_ITEM_KEYS | {"origin", "_requirement_id"}


def normalize_requirements(doc) -> list:
    """Validate an independent requirements file (required pullups).

    A requirement is declared independently of the current board facts, so it
    survives component deletion; every entry must keep the user's/spec's quote.
    """
    if doc is None:
        return []
    if not isinstance(doc, dict):
        raise ValueError("requirements 顶层必须是 JSON 对象")
    extra = set(doc) - _REQUIREMENTS_KEYS
    if extra:
        raise ValueError(f"requirements 文件含未知字段：{sorted(extra)}")
    if doc.get("schema_version") is not None and doc.get("schema_version") != "1.0":
        raise ValueError('requirements.schema_version 必须为 "1.0"')
    if "pullups" not in doc:
        raise ValueError("requirements 文件必须含 pullups 数组（可空）")
    raw = doc.get("pullups")
    if not isinstance(raw, list):
        raise ValueError("requirements.pullups 必须是数组")
    normalized = []
    for index, spec in enumerate(raw):
        where = f"requirements.pullups[{index}]"
        if not isinstance(spec, dict):
            raise ValueError(f"{where} 必须是对象")
        bad = set(spec) - _REQUIREMENT_ITEM_KEYS
        if bad:
            raise ValueError(f"{where} 含未知字段：{sorted(bad)}")
        for key in ("net", "rail"):
            value = spec.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{where}.{key} 必须是非空字符串")
        quote = spec.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            raise ValueError(
                f"{where}.quote 必须保留用户/规格原话（非空字符串），不能只给无出处的要求"
            )
        source = spec.get("source", "user_spec")
        if not isinstance(source, str) or not source.strip():
            raise ValueError(f"{where}.source 必须是非空字符串")
        explicit_id = spec.get("id")
        if explicit_id is not None and (not isinstance(explicit_id, str) or not explicit_id.strip()):
            raise ValueError(f"{where}.id 必须是非空字符串")
        net, rail = spec["net"].strip(), spec["rail"].strip()
        record = {
            "net": net,
            "rail": rail,
            "origin": "required",
            "quote": quote.strip(),
            "source": source.strip(),
            "_requirement_id": (
                explicit_id.strip() if isinstance(explicit_id, str) and explicit_id.strip()
                else f"REQ:PULLUP:{net}->{rail}"
            ),
        }
        bounds = {}
        for key in ("min_ohm", "max_ohm"):
            if spec.get(key) is None:
                continue
            value = spec[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{where}.{key} 必须是正数")
            number = float(value)
            if not math.isfinite(number) or number <= 0:
                raise ValueError(f"{where}.{key} 必须是正的有限数值")
            bounds[key] = value
            record[key] = value
        if "min_ohm" in bounds and "max_ohm" in bounds and bounds["min_ohm"] > bounds["max_ohm"]:
            raise ValueError(f"{where}.min_ohm 不能大于 max_ohm")
        normalized.append(record)
    return normalized


def _merge_pullup_declarations(required, observed):
    """Keep required and observed declarations as separate entries.

    Required entries (from --requirements) come first and are the only ones
    counted in the requirement denominator; observed entries stay tagged
    ``origin=observed`` with their source designator and never declare ohm
    bounds.  Both can target the same (net, rail) without collapsing, so the
    report shows independent requirements and current board state separately.
    """
    merged = []
    for item in required or []:
        entry = {k: v for k, v in item.items() if k in _REQUIREMENT_RECORD_KEYS}
        entry["origin"] = "required"
        entry.setdefault("_requirement_id", f"REQ:PULLUP:{entry.get('net')}->{entry.get('rail')}")
        merged.append(entry)
    for item in observed or []:
        entry = {
            "net": item["net"],
            "rail": item["rail"],
            "origin": "observed",
            "_observation_id": item.get("_observation_id")
            or pullup_observation_id(item["net"], item["rail"]),
        }
        if item.get("_from"):
            entry["_from"] = item["_from"]
        merged.append(entry)
    return merged


def _pullup_origin_counts(items):
    required = sum(1 for p in items or [] if p.get("origin", "required") == "required")
    observed = sum(1 for p in items or [] if p.get("origin") == "observed")
    return {"required": required, "observed": observed}


def build_intent_plan(facts, bf, requirements=None) -> dict:
    """Derive intent sections + questions from a confirmed board function."""
    confirmation = _resolve_confirmed(bf)
    comps = {c["designator"]: c for c in (facts.get("components") or [])}
    roles = {d: _role(d) for d in comps}
    power = bf.get("power") or {}
    rail_objs = power.get("rails") or []
    rail_by_net = {r["net"]: r for r in rail_objs}
    external = sorted(
        (r for r in rail_objs if r.get("class") == "external"), key=lambda r: natural_key(r["net"])
    )
    external_names = [r["net"] for r in external]
    required_pullups = normalize_requirements(requirements)
    req_digest = requirement_spec_digest(required_pullups)
    req_snapshot = requirements_snapshot(required_pullups)

    # --- observed: pull-up topology currently present on the board ---------
    pullups = []
    by_pair = {}
    for item in (bf.get("passives") or {}).get("pullups") or []:
        key = (item.get("net"), item.get("rail"))
        source_text = (
            f"{item['designator']} {item.get('value') or ''}".strip()
            if item.get("designator")
            else ""
        )
        if key in by_pair:
            existing = by_pair[key]
            if source_text:
                previous = existing.get("_from") or ""
                if source_text not in previous.split("、"):
                    existing["_from"] = "、".join(x for x in (previous, source_text) if x)
            continue
        entry = {
            "net": item["net"],
            "rail": item["rail"],
            "origin": "observed",
            "_observation_id": pullup_observation_id(item["net"], item["rail"]),
        }
        if source_text:
            entry["_from"] = source_text
        by_pair[key] = entry
        pullups.append(entry)

    # --- derived: digital/mixed signal nets --------------------------------
    signal_roles = {}
    for interface in bf.get("interfaces") or []:
        for signal in interface.get("signals") or []:
            if signal.get("role") in DIGITAL_ROLES:
                signal_roles[signal["net"]] = signal["role"]
    for item in bf.get("control_nets") or []:
        if item.get("net") not in signal_roles:
            signal_roles[item["net"]] = item.get("role") or "control"
    rail_any = set(rail_by_net)
    series = (bf.get("passives") or {}).get("series") or []
    changed = True
    while changed:
        changed = False
        for item in series:
            nets = item.get("nets") or []
            if len(nets) != 2:
                continue
            a, b = nets
            for known, other in ((a, b), (b, a)):
                if (
                    known in signal_roles
                    and other not in signal_roles
                    and other not in rail_any
                    and not _is_ground(other)
                ):
                    signal_roles[other] = "series"
                    changed = True
    signal_nets = sorted(signal_roles, key=natural_key)
    signal_set = set(signal_nets)

    # --- derived: capacitor-to-ground lookup -------------------------------
    caps_to_ground = {}
    for designator in sorted(comps, key=natural_key):
        if roles[designator] != "capacitor":
            continue
        nets = _component_nets(comps[designator])
        if len(nets) != 2 or not any(_is_ground(n) for n in nets):
            continue
        other = [n for n in nets if not _is_ground(n)]
        if len(other) == 1:
            caps_to_ground.setdefault(other[0], []).append(designator)

    def ic_pins(net):
        found = []
        for designator in sorted(comps, key=natural_key):
            if roles[designator] != "ic":
                continue
            for pin in comps[designator].get("pins") or []:
                if pin.get("net") == net:
                    found.append(
                        {
                            "designator": designator,
                            "pad": str(pin.get("pad")),
                            "pin": pin.get("pin") or str(pin.get("pad")),
                        }
                    )
        return found

    # --- derived: RC reset candidates --------------------------------------
    rc_candidates = []
    for item in bf.get("control_nets") or []:
        if item.get("role") != "reset":
            continue
        net = item["net"]
        resistors = [
            p for p in (bf.get("passives") or {}).get("pullups") or [] if p.get("net") == net
        ]
        caps = caps_to_ground.get(net) or []
        targets = ic_pins(net)
        if len(resistors) != 1 or len(caps) != 1 or len(targets) != 1:
            continue
        target = targets[0]
        rc_candidates.append(
            {
                "net": net,
                "name": f"rc_{net}",
                "target": f"{target['designator']}.{target['pad']}",
                "target_label": f"{target['designator']}.{target['pin']}",
                "resistor": resistors[0]["designator"],
                "resistor_value": resistors[0].get("value"),
                "rail": resistors[0].get("rail"),
                "capacitor": caps[0],
                "capacitor_value": comps[caps[0]].get("value"),
                "evidence": list(item.get("evidence") or []),
            }
        )
    rc_candidates.sort(key=lambda r: natural_key(r["net"]))
    rc_by_net = {c["net"]: c for c in rc_candidates}

    # --- derived: multi-rail ICs whose signal pads need a supply domain ----
    domain_targets = []
    for designator in sorted(comps, key=natural_key):
        if roles[designator] != "ic":
            continue
        pins = comps[designator].get("pins") or []
        sig_pins = [p for p in pins if p.get("net") in signal_set]
        if not sig_pins:
            continue
        attached = [
            r for r in external_names if any(p.get("net") == r for p in pins)
        ]
        if len(attached) < 2:
            continue
        domain_targets.append(
            {
                "designator": designator,
                "rails": attached,
                "pads": [str(p.get("pad")) for p in sig_pins],
                "pin_names": [p.get("pin") or str(p.get("pad")) for p in sig_pins],
            }
        )
    domain_by_designator = {d["designator"]: d for d in domain_targets}

    # --- signal groups (observable topology, not a claim about driver) -----
    connector_nets = set()
    for designator in sorted(comps, key=natural_key):
        if roles[designator] not in ("connector", "header"):
            continue
        for pin in comps[designator].get("pins") or []:
            if pin.get("net") in signal_set:
                connector_nets.add(pin["net"])
    far_nets = set()
    series_pairs = []
    for item in series:
        nets = item.get("nets") or []
        if len(nets) != 2:
            continue
        a, b = nets
        if a in signal_set and b in connector_nets:
            far_nets.add(a)
            series_pairs.append((a, b))
        elif b in signal_set and a in connector_nets:
            far_nets.add(b)
            series_pairs.append((b, a))
    clock_nets = {
        net for clock in (bf.get("clocks") or []) for net in (clock.get("nets") or [])
        if net in signal_set
    }
    control_nets = {
        item.get("net") for item in (bf.get("control_nets") or [])
        if item.get("net") in signal_set
    }
    signal_groups = []
    remaining = set(signal_nets)

    def add_group(group_id, label, why, selected, note):
        selected = set(selected) & remaining
        ordered = [n for n in signal_nets if n in selected]
        if not ordered:
            return
        signal_groups.append(
            {
                "id": group_id,
                "label": label,
                "why": why,
                "nets": ordered,
                "note": note,
            }
        )
        remaining.difference_update(ordered)

    add_group(
        "connector_side",
        "连接器侧信号",
        "这些网络直接出现在连接器/排针引脚上"
        + ("（" + "、".join(sorted(connector_nets, key=natural_key)) + "）" if connector_nets else ""),
        connector_nets,
        "连接器侧高电平范围可能来自外部主机；若从板上断电/主机上电等状态不同，请使用 exceptions 或 unknown 区分，不要默认共用。",
    )
    add_group(
        "device_side_after_series",
        "器件侧（串阻后）信号",
        "这些网络位于串阻的器件侧"
        + (
            "（" + "、".join(f"{a}←{comp_of(item)}" for a, b in series_pairs for item in [b]) + "）"
            if False
            else (
                "（" + "、".join(f"{a}/{b}" for a, b in series_pairs) + "）"
                if series_pairs
                else ""
            )
        ),
        far_nets,
        "器件侧网络可能属于不同电源域或经电平转换器相连；请按实际参考域确认，必要时用 exceptions/unknown 单独列出。",
    )
    add_group(
        "onboard_control_clock",
        "板内控制/时钟信号",
        "使能/复位等控制网络与晶振网络",
        (control_nets | clock_nets),
        "控制/时钟网的高电平通常由本地供电轨决定；若某网由其他域驱动，请用 exceptions 或 unknown 标注。",
    )
    add_group(
        "other_signals",
        "其余信号网络",
        "未归入连接器侧/串阻后/控制时钟的其他数字或控制网络",
        remaining,
        "双向引脚或运行状态会改变方向的网络，不要默认共用同一电平范围；请用 exceptions/unknown 明确。",
    )

    # --- questions ---------------------------------------------------------
    questions = []

    def add_question(kind, target, value_type, question, effect, **extra):
        entry = {
            "id": f"I-{len(questions) + 1:02d}",
            "kind": kind,
            "target": target,
            "value_type": value_type,
            "question": question,
            "effect": effect,
        }
        entry.update(extra)
        questions.append(entry)

    for rail in external:
        hint = rail.get("voltage_hint")
        hint_text = (
            f"（网名提示约 {hint['value_v']}V，仅供参考，需你确认）" if isinstance(hint, dict) else ""
        )
        add_question(
            "rail_voltage",
            rail["net"],
            "range_v",
            f"电源轨 {rail['net']} 的允许电压范围（V）？回答如 [3.0, 3.6]{hint_text}；"
            f"回答后写入 rails.{rail['net']}.voltage_v（启用 R-005，并可与 signals 一起启用 R-006）；"
            "不知道可 skip（该轨保持未声明）。",
            f"写入 rails.{rail['net']}.voltage_v",
            value_hint=hint,
            evidence=rail.get("evidence") or [],
        )

    for group in signal_groups:
        preview = "、".join(group["nets"])
        add_question(
            "signal_high_v",
            group["id"],
            "range_v",
            f"信号组「{group['label']}」共 {len(group['nets'])} 个网络（{preview}）的高电平范围（V）？"
            "回答如 [3.0, 3.6]，只写入本组列出网络；如组内个别网络不同，可回答 "
            '{"value":[3.0,3.6],"exceptions":{"NET":[1.8,1.8]},"unknown":["NET2"]}；'
            "skip 则本组不声明。组依据："
            + group["why"]
            + "。注意："
            + group["note"],
            f"写入 signals.<{group['id']} 组内网络>.high_v（启用 R-006 相对供电偏移）",
            evidence=[],
            group=group["id"],
            nets=group["nets"],
            label=group["label"],
            note=group["note"],
        )

    for rc in rc_candidates:
        add_question(
            "rc_reset",
            rc["net"],
            "object",
            f"RC 复位网络 {rc['net']}（{rc['resistor']} {rc['resistor_value'] or '值未知'} 上拉至 {rc['rail']}，"
            f"{rc['capacitor']} {rc['capacitor_value'] or '值未知'} 对地，目标 {rc['target_label']}）："
            '请给出 {"vstep_v":[min,max], "vth_v":[min,max], "min_release_ms":n, "max_release_ms":n}'
            "（V 与 ms；可选 r_tolerance/c_tolerance 0≤x<1）；skip 则不做 R-011。",
            "写入 rc_models（target/resistor/capacitor 取自工程）",
            evidence=rc.get("evidence") or [],
        )

    for domain in domain_targets:
        add_question(
            "role_supply_domain",
            domain["designator"],
            "rail_net",
            f"{domain['designator']} 同时挂在多个电源轨 {domain['rails']} 上；其信号引脚 "
            f"[{'、'.join(domain['pin_names'])}] 的参考供电域是哪一个（回答轨名，如 IOVDD）？"
            "回答后写入 roles.<位号>.supply_by_pad；skip 则 R-006 对这些引脚报未绑定未知项。",
            f"写入 roles.{domain['designator']}.supply_by_pad（{len(domain['pads'])} 个信号焊盘）",
            options=domain["rails"],
            evidence=[],
        )

    # Focused (single-item) confirmation only asks questions relevant to its
    # target rules; e.g. R-004 needs no numeric intent questions because the
    # pull-up topology is derived and the requirements come from --requirements.
    scope_rules = focus_rules_from_bf(bf)
    scope_summary = None
    if scope_rules:
        allowed_kinds = focus_intent_kinds(scope_rules)
        if allowed_kinds is not None:
            questions = [q for q in questions if q.get("kind") in allowed_kinds]
            for idx, question in enumerate(questions, 1):
                question["id"] = f"I-{idx:02d}"
        scope_raw = bf.get("confirmation_scope") or {}
        scope_target_nets = list(scope_raw.get("target_nets") or [])
        scope_summary = {
            "mode": "rule_focus",
            "rules": list(scope_rules),
            "label": scope_raw.get("label"),
            "partial": True,
            "whole_board_confirmed": False,
            "target_nets": scope_target_nets,
        }
        if scope_target_nets:
            # Single-item target check: only derive observed pull-ups on the
            # requested target net(s); other nets stay out of this run.
            target_set = set(scope_target_nets)
            pullups = [p for p in pullups if p.get("net") in target_set]

    # --- candidates (not auto-declared; shown for manual completion) --------
    roles_supply = {}
    for rail in external:
        for pin in ic_pins(rail["net"]):
            norm = _norm_pin(pin["pin"])
            if any(tok in norm for tok in ("VDD", "VCC", "VIN", "VOUT", "VREF", "VBAT", "VBUS")):
                roles_supply.setdefault(pin["designator"], {})[pin["pad"]] = rail["net"]

    decoupling = []
    for rail in external:
        targets = [
            f"{c['designator']}.{c['pin']}"
            for c in (rail.get("consumers") or [])
        ]
        for cap in rail.get("decoupling") or []:
            decoupling.append(
                {
                    "rail": rail["net"],
                    "capacitor": cap["designator"],
                    "value": cap.get("value"),
                    "target_candidates": targets,
                }
            )

    thermal_pad = []
    for designator in sorted(comps, key=natural_key):
        if roles[designator] != "ic":
            continue
        for pin in comps[designator].get("pins") or []:
            norm = _norm_pin(pin.get("pin"))
            if norm in {"EP", "EPAD", "EXPOSEDPAD", "PAD", "THERMALPAD", "THERMAL"} and pin.get("net"):
                thermal_pad.append(
                    {"designator": designator, "pad": str(pin.get("pad")), "net": pin.get("net")}
                )

    interlocks = []
    for item in bf.get("control_nets") or []:
        if item.get("role") != "enable":
            continue
        net = item["net"]
        pg, en = [], []
        for pin in ic_pins(net):
            norm = _norm_pin(pin["pin"])
            if norm in {"RESET", "NRST", "RST", "MR", "PG", "PGOOD", "POWERGOOD"}:
                pg.append(f"{pin['designator']}.{pin['pad']}")
            elif norm in {"ON", "EN", "ENABLE", "SHDN", "SHUTDOWN", "CE"}:
                en.append(f"{pin['designator']}.{pin['pad']}")
        if pg and en:
            interlocks.append(
                {
                    "net": net,
                    "pg_candidates": pg,
                    "en_candidates": en,
                    "note": "interlocks 需要用户确认 pg/en 有效电平（high/low）后填写，本工具不自动声明。",
                }
            )

    power_budget = []
    for rail in external:
        power_budget.append(
            {
                "rail": rail["net"],
                "source": [
                    f"{s.get('designator')}.{s.get('pin')}" if s.get("kind") == "regulator_output"
                    else f"{s.get('designator')}（连接器引脚 {s.get('pin')}）" if s.get("kind") == "connector_external"
                    else f"{s.get('from')} 经 {'+'.join(s.get('via') or [])}"
                    for s in rail.get("source") or []
                ],
                "load_pins": [f"{c['designator']}.{c['pin']}" for c in rail.get("consumers") or []],
                "note": "power_budget 需要为每个负载填写电流（mA）并 complete=true；数值须来自用户/手册事实。",
            }
        )

    hs_roles = ("spi", "i2c", "uart", "usb", "swd")
    hs_candidates = []
    for net in signal_nets:
        role = signal_roles.get(net)
        if role in hs_roles:
            hs_candidates.append({"net": net, "why": f"接口信号（{role}）"})
        elif role == "series":
            hs_candidates.append({"net": net, "why": "接口信号（串阻后）"})
    for clock in bf.get("clocks") or []:
        for net in clock.get("nets") or []:
            if not any(item["net"] == net for item in hs_candidates):
                hs_candidates.append({"net": net, "why": f"时钟 {clock['designator']}"})

    length_group_candidates = []
    seen_groups = set()

    def add_group(why, group_nets):
        key = frozenset(group_nets)
        if len(group_nets) >= 2 and key not in seen_groups:
            seen_groups.add(key)
            length_group_candidates.append({"why": why, "nets": list(group_nets)})

    for interface in bf.get("interfaces") or []:
        base = [
            signal["net"]
            for signal in (interface.get("signals") or [])
            if signal.get("role") in hs_roles
        ]
        if len(base) >= 2:
            add_group(f"接口 {interface['designator']} 的 {len(base)} 个高速信号（连接器侧）", base)
            base_set = set(base)
            far = []
            for item in series:
                nets = item.get("nets") or []
                if len(nets) != 2:
                    continue
                a, b = nets
                if a in base_set and b not in far:
                    far.append(b)
                elif b in base_set and a not in far:
                    far.append(a)
            if len(far) >= 2:
                add_group(f"接口 {interface['designator']} 信号经串阻后的网络", far)

    candidates = {
        "roles_supply": roles_supply,
        "decoupling_targets": decoupling,
        "thermal_pad": thermal_pad,
        "interlocks": interlocks,
        "power_budget": power_budget,
        "protection": (bf.get("protection") or {}).get("candidates") or [],
        "signal_nets": signal_nets,
        "routing": {
            "high_speed_candidates": hs_candidates,
            "differential_pairs": [
                {"p": item["pair"][0], "n": item["pair"][1]}
                for item in (bf.get("differential_pairs") or [])
            ],
            "length_group_candidates": length_group_candidates,
            "note": (
                "routing 约束（max_length_mm/max_vias/layers/线宽/max_skew_mm/coupled/"
                "reference_nets/max_plane_gap_mm/max_stub_mm/topology/meander/corner/amplitude/length_groups 的 max_delta_mm）"
                "必须由用户声明数值，本工具不自动填写；格式见 examples/routing.example.json"
            ),
        },
        "rc_reset": [
            {k: rc[k] for k in ("net", "name", "target", "target_label", "resistor", "resistor_value", "rail", "capacitor", "capacitor_value")}
            for rc in rc_candidates
        ],
    }

    return {
        "project_digest": project_digest(facts),
        "bf_confirmation_digest": (confirmation or {}).get("digest"),
        "derived_pullups": pullups,
        "observed_pullups": pullups,
        "required_pullups": required_pullups,
        "requirements_digest": req_digest,
        "requirements_snapshot": req_snapshot,
        "questions": questions,
        "confirmation_scope": scope_summary,
        "signal_nets": signal_nets,
        "signal_groups": signal_groups,
        "external_rails": external_names,
        "rc_by_net": rc_by_net,
        "domain_by_designator": domain_by_designator,
        "candidates": candidates,
    }


# ---------------------------------------------------------------------------
# draft / answers / final intent


def build_intent_draft(plan: dict) -> dict:
    draft = {
        "schema_version": 2,
        "_status": "unconfirmed_template",
        "_note": (
            "意图参数草案：只包含由已确认功能假设直接推出的拓扑声明（如 pullups），"
            "数值型意图在 _questions 中待用户回答。请运行 intent ... --answers answers.json 生成 intent.json；"
            "本草案带 _status=unconfirmed_template，validate_params 会拒绝其用于 review。"
        ),
        "_generated": {
            "by": "beyond-drc intent",
            "skill_version": __version__,
            "project_digest": plan["project_digest"],
            "board_function_confirmation_digest": plan["bf_confirmation_digest"],
            "derived": {
                "pullups": len(plan["derived_pullups"]),
                "required_pullups": len(plan.get("required_pullups") or []),
            },
            "requirements_digest": plan["requirements_digest"],
            "requirements_snapshot": plan["requirements_snapshot"],
        },
        "_questions": plan["questions"],
        "_candidates": plan["candidates"],
    }
    if plan.get("confirmation_scope"):
        draft["_scope"] = plan["confirmation_scope"]
        draft["_generated"]["scope"] = plan["confirmation_scope"]
    merged = _merge_pullup_declarations(
        plan.get("required_pullups") or [], plan["derived_pullups"]
    )
    if merged:
        draft["pullups"] = merged
    return draft


def answers_template(plan: dict) -> dict:
    command = (
        "intent <工程> --board-function <confirmed>"
        + (
            f" --requirements {plan['requirements_path']}"
            if plan.get("requirements_path")
            else (" --requirements <requirements.json>" if plan.get("required_pullups") else "")
        )
        + " --answers <本文件> --out out/intent"
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "project": {"digest": plan["project_digest"]},
        "board_function": {"confirmation_digest": plan["bf_confirmation_digest"]},
        "requirements_digest": plan["requirements_digest"],
        "requirements_snapshot": plan["requirements_snapshot"],
        "answers": {q["id"]: {"value": None} for q in plan["questions"]},
        "_note": (
            "逐条回答：把 value 填成问题要求的值（例如电压范围 [3.0, 3.6]），"
            "不想声明就把该条改为 {\"skip\": true}，保存后运行 "
            + command
            + "。requirements_digest/requirements_snapshot 绑定本次独立要求版本，请勿修改；"
            "已声明要求若被删/改范围/换轨须重新生成草案并重答。"
        ),
    }


def _requirements_change(plan: dict, answers: dict):
    """Validate answers binding to the draft's requirement version.

    Returns None when matching, an additive change record when a no-spec draft
    is later augmented with independent requirements, and raises with a diff
    when previously declared requirements would be removed/changed silently.
    """
    expected = plan.get("requirements_digest") or requirement_spec_digest([])
    empty_digest = requirement_spec_digest([])
    digest_present = "requirements_digest" in answers
    snapshot_present = "requirements_snapshot" in answers
    new_snapshot = plan.get("requirements_snapshot") or []
    if not digest_present and not snapshot_present:
        # Only a legacy unbound answers file for a draft without independent
        # requirements may omit both fields; a draft with requirements rejects it.
        if expected == empty_digest:
            return None
        raise ValueError(
            "答卷未绑定独立要求版本（缺少 requirements_digest 与 requirements_snapshot）："
            f"当前草案声明了 {len(plan.get('required_pullups') or [])} 条独立要求，"
            "请使用当前 answers.template.json 重新回答，避免已声明要求无提示丢失"
        )
    if digest_present != snapshot_present:
        missing = "requirements_snapshot" if digest_present else "requirements_digest"
        raise ValueError(
            "答卷的 requirements_digest 与 requirements_snapshot 必须成对提供"
            f"（缺少 {missing}）：请使用当前 answers.template.json 重新生成答卷，"
            "不能用只保留其中一个字段的旧/裁剪答卷继续确认规格"
        )
    provided = answers.get("requirements_digest")
    snapshot = answers.get("requirements_snapshot")
    if not isinstance(provided, str) or not provided.strip():
        raise ValueError("answers.requirements_digest 必须是非空字符串（sha256:...）")
    if not isinstance(snapshot, list):
        raise ValueError("answers.requirements_snapshot 必须是数组")
    if requirement_spec_digest(snapshot) != provided:
        raise ValueError(
            "answers.requirements_snapshot 与 requirements_digest 不一致：请重新生成草案模板"
        )
    if provided == expected:
        return None
    old_snap = snapshot
    old_empty = provided == empty_digest or (old_snap is not None and len(old_snap) == 0)
    new_empty = len(new_snapshot) == 0
    if old_empty and not new_empty:
        return {
            "kind": "added",
            "from_digest": provided,
            "to_digest": expected,
            "added": [item.get("id") for item in new_snapshot],
            "removed": [],
            "changed": [],
            "note": (
                "原草案未声明独立要求，本次补充独立要求并计入已核对分母；"
                "新增条目：" + "、".join(str(x.get("id")) for x in new_snapshot)
            ),
        }
    if old_snap is not None:
        old_map = {item.get("id"): item for item in old_snap}
        new_map = {item.get("id"): item for item in new_snapshot}
        removed = sorted(k for k in old_map if k not in new_map)
        added = sorted(k for k in new_map if k not in old_map)
        changed = sorted(
            k for k in old_map if k in new_map and _canonical(old_map[k]) != _canonical(new_map[k])
        )
        detail = f"移除 {removed or '无'}、新增 {added or '无'}、修改 {changed or '无'}"
    else:
        detail = f"原规格摘要 {str(provided)[:14]}… → 新摘要 {expected[:14]}…（无旧快照，无法逐条定位）"
    raise ValueError(
        f"答卷绑定的独立要求版本与本次 --requirements 不一致（{detail}）："
        "已声明要求不能无提示删除/换轨/改范围/改来源；请重新运行 intent --requirements <新文件>"
        "（不带 --answers）生成新草案并重新回答，以明确确认变更"
    )


def validate_intent_answers(plan: dict, answers) -> dict:
    if not isinstance(answers, dict):
        raise ValueError("answers 顶层必须是 JSON 对象")
    extra = set(answers) - _ANSWER_TOP_KEYS
    if extra:
        raise ValueError(f"answers 文件含未知字段：{sorted(extra)}")
    if answers.get("_status") == "unconfirmed_template":
        raise ValueError("answers 仍是未填写的模板（_status=unconfirmed_template）")
    _requirements_change(plan, answers)
    project = answers.get("project")
    if not isinstance(project, dict) or project.get("digest") != plan["project_digest"]:
        raise ValueError("answers.project.digest 与当前工程不一致（工程已变化或 answers 来自其他工程）")
    board_function = answers.get("board_function")
    if not isinstance(board_function, dict) or board_function.get("confirmation_digest") != plan["bf_confirmation_digest"]:
        raise ValueError(
            "answers.board_function.confirmation_digest 与当前确认的功能假设不一致：请用当前已确认文件重新生成模板"
        )
    raw = answers.get("answers")
    if not isinstance(raw, dict):
        raise ValueError("answers 文件必须含 answers 对象")
    q_by_id = {q["id"]: q for q in plan["questions"]}
    unknown = sorted(set(raw) - set(q_by_id))
    if unknown:
        raise ValueError(f"answers 含未知问题编号：{unknown}")
    normalized = {}
    missing = []
    for qid in q_by_id:
        item = raw.get(qid)
        if item is None:
            missing.append(qid)
            continue
        if not isinstance(item, dict):
            raise ValueError(f"{qid}: 答复必须是对象（例如 {{\"value\": [3.0, 3.6]}} 或 {{\"skip\": true}}）")
        bad = set(item) - {"value", "skip", "exceptions", "unknown"}
        if bad:
            raise ValueError(f"{qid}: 未知字段 {sorted(bad)}")
        skip = item.get("skip")
        if skip is not None and not isinstance(skip, bool):
            raise ValueError(f"{qid}: skip 必须是 true 或 false")
        if skip is True:
            if any(item.get(k) is not None for k in ("value", "exceptions", "unknown")):
                raise ValueError(f"{qid}: skip=true 时不能再给出 value/exceptions/unknown")
            normalized[qid] = {"skip": True}
            continue
        if "value" not in item or item["value"] is None:
            raise ValueError(f"{qid}: 未回答（请填 value，或写 {{\"skip\": true}} 表示不声明）")
        if isinstance(item["value"], str) and not item["value"].strip():
            raise ValueError(f"{qid}: value 不能是空字符串")
        question = q_by_id[qid]
        exceptions = item.get("exceptions")
        unknown = item.get("unknown")
        if exceptions is not None or unknown is not None:
            if question.get("kind") != "signal_high_v":
                raise ValueError(f"{qid}: 只有 signal_high_v 分组问题支持 exceptions/unknown")
        normalized_item = {"skip": False, "value": item["value"]}
        allowed_nets = set(question.get("nets") or plan.get("signal_nets") or [])
        if exceptions is not None:
            if not isinstance(exceptions, dict) or not exceptions:
                raise ValueError(f"{qid}: exceptions 必须是非空对象（网络→高电平范围）")
            bad_nets = sorted(set(exceptions) - allowed_nets)
            if bad_nets:
                raise ValueError(f"{qid}: exceptions 含本组之外的网络 {bad_nets}")
            for net, val in sorted(exceptions.items()):
                if isinstance(val, str) and not val.strip():
                    raise ValueError(f"{qid}: exceptions[{net}] 不能是空字符串")
                if val is None:
                    raise ValueError(f"{qid}: exceptions[{net}] 不能为 null")
            normalized_item["exceptions"] = exceptions
        if unknown is not None:
            if not isinstance(unknown, list) or any(not isinstance(x, str) for x in unknown):
                raise ValueError(f"{qid}: unknown 必须是网络名数组")
            bad_nets = sorted(set(unknown) - allowed_nets)
            if bad_nets:
                raise ValueError(f"{qid}: unknown 含本组之外的网络 {bad_nets}")
            if exceptions is not None:
                both = sorted(set(unknown) & set(exceptions))
                if both:
                    raise ValueError(f"{qid}: unknown 与 exceptions 不能同时包含网络 {both}")
            if unknown:
                normalized_item["unknown"] = unknown
        normalized[qid] = normalized_item
    if missing:
        raise ValueError("以下问题未回答：" + ", ".join(missing))
    return normalized


def build_intent(facts, bf, answers, plan=None) -> dict:
    plan = plan or build_intent_plan(facts, bf)
    normalized = validate_intent_answers(plan, answers)
    requirements_change = _requirements_change(plan, answers)
    params = {"schema_version": 2}
    merged_pullups = _merge_pullup_declarations(
        plan.get("required_pullups") or [], plan["derived_pullups"]
    )
    if merged_pullups:
        params["pullups"] = merged_pullups

    rails, signals, rc_models, roles = {}, {}, [], {}
    answered, skipped = [], []
    for question in plan["questions"]:
        qid = question["id"]
        answer = normalized[qid]
        if answer["skip"]:
            skipped.append({"id": qid, "kind": question["kind"], "target": question["target"]})
            continue
        value = answer["value"]
        kind = question["kind"]
        if kind == "rail_voltage":
            rails[question["target"]] = {"voltage_v": value}
        elif kind == "signal_high_v":
            group_nets = question.get("nets") or plan["signal_nets"]
            unknown_nets = set(answer.get("unknown") or [])
            exceptions = answer.get("exceptions") or {}
            for net in group_nets:
                if net in unknown_nets:
                    continue
                signals[net] = {"high_v": exceptions.get(net, value)}
        elif kind == "rc_reset":
            rc = plan["rc_by_net"][question["target"]]
            if not isinstance(value, dict):
                raise ValueError(
                    f"{qid}（rc_reset）: value 必须是对象，含 vstep_v/vth_v 以及 min_release_ms/max_release_ms"
                )
            bad = sorted(set(value) - _RC_VALUE_KEYS)
            if bad:
                raise ValueError(f"{qid}（rc_reset）: 未知字段 {bad}；仅允许 {sorted(_RC_VALUE_KEYS)}")
            entry = {
                "name": rc["name"],
                "target": rc["target"],
                "resistor": rc["resistor"],
                "capacitor": rc["capacitor"],
            }
            entry.update(value)
            rc_models.append(entry)
        elif kind == "role_supply_domain":
            rail = str(value)
            if rail not in rails:
                raise ValueError(
                    f"{qid}（{question['target']}）: 参考轨 {rail!r} 不在已声明的 rails 中"
                    "（对应电压问题被 skip 或未作答）：请先回答该轨电压，或把本问题改为 skip"
                )
            domain = plan["domain_by_designator"][question["target"]]
            roles.setdefault(question["target"], {})["supply_by_pad"] = {
                pad: rail for pad in domain["pads"]
            }
        answered_entry = {"id": qid, "kind": kind, "target": question["target"], "value": value}
        if kind == "signal_high_v":
            applied = [
                net for net in (question.get("nets") or plan["signal_nets"])
                if net not in set(answer.get("unknown") or [])
            ]
            answered_entry["applied_nets"] = applied
            if answer.get("unknown"):
                answered_entry["unknown_nets"] = list(answer["unknown"])
            if answer.get("exceptions"):
                answered_entry["exceptions"] = dict(answer["exceptions"])
        answered.append(answered_entry)

    if rails:
        params["rails"] = {k: rails[k] for k in sorted(rails, key=natural_key)}
    if signals:
        params["signals"] = {k: signals[k] for k in sorted(signals, key=natural_key)}
    if rc_models:
        params["rc_models"] = rc_models
    if roles:
        params["roles"] = {k: roles[k] for k in sorted(roles, key=natural_key)}
    try:
        validate_params(params)
    except ValueError as exc:
        raise ValueError(f"answers 合并后的意图参数未通过 schema 校验：{exc}") from exc

    answers_digest = "sha256:" + _sha256_text(
        _canonical(
            {
                "project": plan["project_digest"],
                "board_function": plan["bf_confirmation_digest"],
                "requirements": plan["requirements_digest"],
                "answers": normalized,
            }
        )
    )
    generated = {
        "by": "beyond-drc intent",
        "skill_version": __version__,
        "project_digest": plan["project_digest"],
        "board_function_confirmation_digest": plan["bf_confirmation_digest"],
        "answers_digest": answers_digest,
        "requirements_digest": plan["requirements_digest"],
        "requirements_snapshot": plan["requirements_snapshot"],
        "requirements_change": requirements_change,
        "answered": [a["id"] for a in answered],
        "skipped": [s["id"] for s in skipped],
        "derived": {
            "pullups": len(plan["derived_pullups"]),
            "required_pullups": len(plan.get("required_pullups") or []),
        },
        "requirement_origins": {
            "pullups": _pullup_origin_counts(params.get("pullups")),
        },
        "sections": [k for k in ("pullups", "rails", "signals", "roles", "rc_models") if k in params],
        "section_sources": {
            key: (
                _pullup_source_label(params.get("pullups"))
                if key == "pullups"
                else _SECTION_SOURCES.get(key, "用户确认（intent 回答）")
            )
            for key in ("pullups", "rails", "signals", "roles", "rc_models")
            if key in params
        },
        "section_hashes": {
            key: _section_hash(params[key])
            for key in ("pullups", "rails", "signals", "roles", "rc_models")
            if key in params
        },
        "generated_params_sha256": _section_hash(_business_payload(params)),
        "note": "由已确认功能假设与用户答案生成；skipped 的问题对应段不声明，相关规则保持未配置。",
    }
    final = {"schema_version": 2, "_generated": generated}
    for key in ("pullups", "rails", "signals", "roles", "rc_models"):
        if key in params:
            final[key] = params[key]
    return {"params": final, "plan": plan, "answers": normalized, "answered": answered, "skipped": skipped, "generated": generated}


# ---------------------------------------------------------------------------
# provenance


def _pullup_source_label(pullups) -> str:
    counts = _pullup_origin_counts(pullups)
    parts = []
    if counts["required"]:
        parts.append("独立要求（用户/规格提供，计入要求分母）")
    if counts["observed"]:
        parts.append("工程观察（已确认功能假设派生，不计入分母）")
    return " + ".join(parts) if parts else "无上拉声明"


_SECTION_SOURCES = {
    "pullups": "工程观察（已确认功能假设派生）",
    "rails": "用户确认（intent 回答）",
    "signals": "用户确认（intent 回答）",
    "roles": "用户确认（intent 回答）",
    "rc_models": "用户确认（intent 回答）",
}


def _section_hash(value) -> str:
    return "sha256:" + _sha256_text(_canonical(value))


def _business_payload(params) -> dict:
    """Business parameters only: runtime metadata (``_*``) excluded everywhere."""
    return {
        key: value
        for key, value in params.items()
        if not str(key).startswith("_") and key != "schema_version"
    }


def analyze_params_provenance(params) -> dict:
    """Per-section source labels and change summary for a params file."""
    if not isinstance(params, dict):
        return {
            "generated": False,
            "source": "user_supplied",
            "verified": None,
            "sections": [],
            "modified_sections": [],
            "added_sections": [],
            "removed_sections": [],
            "summary": "params 不是 JSON 对象",
        }
    generated = params.get("_generated")
    if not isinstance(generated, dict):
        return {
            "generated": False,
            "source": "外部补充（手写 params，无生成记录）",
            "verified": None,
            "sections": [
                {"section": key, "source": "外部补充（手写 params）", "modified": True}
                for key in params
                if not str(key).startswith("_") and key != "schema_version"
            ],
            "modified_sections": sorted(
                k for k in params if not str(k).startswith("_") and k != "schema_version"
            ),
            "added_sections": sorted(
                k for k in params if not str(k).startswith("_") and k != "schema_version"
            ),
            "removed_sections": [],
            "summary": "手写参数文件：每段来源均按外部补充处理，不代表由已确认功能假设生成",
        }
    known = list(_SECTION_SOURCES)
    expected_hashes = generated.get("section_hashes") if isinstance(generated.get("section_hashes"), dict) else {}
    source_labels = generated.get("section_sources") if isinstance(generated.get("section_sources"), dict) else {}
    sections = []
    modified, added, removed = [], [], []
    known_present = []
    for key in known:
        if key not in params:
            if key in expected_hashes:
                removed.append(key)
            continue
        known_present.append(key)
        actual = _section_hash(params[key])
        expected = expected_hashes.get(key)
        if expected is None:
            verified_section = False
            label = "外部补充/无法验证（缺少生成时摘要）"
            modified.append(key)
        else:
            verified_section = actual == expected
            label = source_labels.get(key, _SECTION_SOURCES.get(key, "用户确认"))
            if not verified_section:
                label = "外部补充（手工改动，未由确认文件生成）"
                modified.append(key)
        sections.append(
            {
                "section": key,
                "source": label,
                "verified": verified_section,
                "expected_sha256": expected,
                "actual_sha256": actual,
            }
        )
    for key in params:
        if str(key).startswith("_") or key in known or key == "schema_version":
            continue
        added.append(key)
        sections.append(
            {
                "section": key,
                "source": "外部补充（手工添加）",
                "verified": False,
                "expected_sha256": None,
                "actual_sha256": _section_hash(params[key]),
            }
        )
    actual_overall = _section_hash(_business_payload(params))
    expected_overall = generated.get("generated_params_sha256")
    if expected_overall is None:
        overall_ok = False
    else:
        overall_ok = actual_overall == expected_overall
    has_section_hashes = isinstance(generated.get("section_hashes"), dict)
    verified = bool(
        overall_ok and not modified and not added and not removed and has_section_hashes
    )
    changes = []
    if modified:
        changes.append("改动段：" + ", ".join(modified))
    if added:
        changes.append("新增段：" + ", ".join(added))
    if removed:
        changes.append("移除段：" + ", ".join(removed))
    if expected_overall is not None and not overall_ok and not changes:
        changes.append("内容与生成时摘要不一致")
    if verified:
        summary_text = (
            "与生成时摘要一致（未声明业务参数段，未手工改动）"
            if not expected_hashes and not known_present
            else "与生成时摘要一致（未手工改动）"
        )
    elif changes:
        summary_text = "手工改动：" + "；".join(changes)
    else:
        summary_text = "缺少生成摘要，无法校验完整性"
    return {
        "generated": True,
        "by": generated.get("by"),
        "skill_version": generated.get("skill_version"),
        "verified": verified,
        "sections": sections,
        "sections_declared": sorted(known_present),
        "modified_sections": sorted(modified),
        "added_sections": sorted(added),
        "removed_sections": sorted(removed),
        "summary": summary_text,
        "actual_params_sha256": actual_overall,
        "generated_params_sha256": expected_overall,
    }


# ---------------------------------------------------------------------------
# markdown


def _fmt_answer(question, answer):
    if answer.get("skip"):
        return "SKIP（不声明）"
    value = answer.get("value")
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(value)
    extras = []
    if answer.get("exceptions"):
        extras.append(
            "例外："
            + "；".join(
                f"{net} = {json.dumps(val, ensure_ascii=False)}"
                for net, val in sorted(answer["exceptions"].items())
            )
        )
    if answer.get("unknown"):
        extras.append("未知（不声明）：" + "、".join(answer["unknown"]))
    if extras:
        text += "；" + "；".join(extras)
    return text


def _fmt_voltage_range(value) -> str:
    if (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value)
    ):
        return f"{value[0]}～{value[1]} V"
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def render_intent_draft_markdown(plan: dict) -> str:
    lines = ["# beyond-drc 意图草案（待回答）", ""]
    lines.append(
        "- 来源：已确认的功能假设（确认摘要 "
        f"`{plan['bf_confirmation_digest']}`）；工程摘要 `{plan['project_digest']}`"
    )
    required = plan.get("required_pullups") or []
    lines.append(
        f"- 独立要求（required，来自 --requirements；计入已核对分母）：pullups {len(required)} 条"
    )
    if not required:
        lines.append("  - （无）未提供独立规格：不能据此判断“本来应该有的上拉/约束是否齐全”")
    for item in required:
        bounds = ""
        if item.get("min_ohm") is not None or item.get("max_ohm") is not None:
            bounds = f"（{item.get('min_ohm', '—')}–{item.get('max_ohm', '—')} Ω）"
        lines.append(
            f"  - [{item.get('_requirement_id') or item.get('id')}] {item['net']} → {item['rail']}{bounds}；"
            f"原句「{item.get('quote')}」（{item.get('source')}）"
        )
    lines.append(
        f"- 工程观察（observed，仅记录现状，不计入分母）：pullups {len(plan['derived_pullups'])} 条"
    )
    for item in plan["derived_pullups"]:
        lines.append(
            f"  - [{item.get('_observation_id') or pullup_observation_id(item['net'], item['rail'])}] "
            f"{item['net']} → {item['rail']}（{item.get('_from') or '—'}）"
        )
    lines.append(
        f"- 独立要求规格摘要：`{plan['requirements_digest']}`（起草/答卷/正式意图均绑定此版本）"
        + (
            f"；文件 `{plan['requirements_path']}`"
            if plan.get("requirements_path")
            else ""
        )
    )
    lines.append("")
    lines.append("## 需要你回答的意图问题（answers.template.json）")
    lines.append("")
    if not plan["questions"]:
        lines.append("没有需要回答的问题：草案已是完整的意图声明。")
    for question in plan["questions"]:
        lines.append(f"### {question['id']} · {question['kind']} · {question['target']}")
        lines.append("")
        lines.append(question["question"])
        if question.get("options"):
            lines.append(f"- 可选值：{', '.join(question['options'])}")
        lines.append(f"- 写入：{question['effect']}")
        lines.append("")
    lines.append(
        "> 区分三件事：下列「候选」只是工程线索，不等于已声明；用户回答写入阈值；"
        "规则是否执行还取决于 schema 必需的字段是否齐全。"
    )
    lines.append("")
    lines.append("## 仍未自动声明（需手工补充为 params，或等待后续版本）")
    lines.append("")
    candidates = plan["candidates"]
    lines.append(
        f"- 去耦目标 roles.decoupling（需 geometry.decap_max_mm）：候选 {len(candidates['decoupling_targets'])} 条"
    )
    lines.append(f"- 散热焊盘 roles.thermal_pad：候选 {len(candidates['thermal_pad'])} 条")
    lines.append(f"- 互锁 interlocks（需有效电平）：候选 {len(candidates['interlocks'])} 条")
    lines.append(f"- 电源预算 power_budget（需各负载电流）：{len(candidates['power_budget'])} 条")
    lines.append(f"- 保护 protection / 保险丝 fuses：候选 {len(candidates['protection'])} 条")
    lines.append("- 注入检查 injection_checks、上电时序 timing/sequence_requirements、states、电平 clamp 等需用户/手册数值")
    routing = candidates.get("routing") or {}
    lines.append(
        f"- routing 高速/差分（需用户声明约束）：高速候选 {len(routing.get('high_speed_candidates') or [])} 个网，"
        f"差分对 {len(routing.get('differential_pairs') or [])} 对，"
        f"等长组候选 {len(routing.get('length_group_candidates') or [])} 组（格式见 examples/routing.example.json）"
    )
    lines.append("")
    merge_cmd = (
        "intent <工程> --board-function <confirmed>"
        + (
            f" --requirements {plan['requirements_path']}"
            if plan.get("requirements_path")
            else (" --requirements <requirements.json>" if plan.get("required_pullups") else "")
        )
        + " --answers answers.json --out out/intent"
    )
    lines.append(
        "本草案带 `_status=unconfirmed_template`，不能直接传给 `review --params`；"
        f"请填好 answers.json 后运行 `{merge_cmd}`（必须与本草案使用同一规格/同一 `--requirements`，"
        "否则答辩会被拒绝并列出差异；无规格草案后补充要求会记为新增项）。"
    )
    lines.append("")
    return "\n".join(lines)


def render_intent_markdown(result: dict) -> str:
    plan = result["plan"]
    generated = result["generated"]
    params = result["params"]
    lines = ["# beyond-drc 意图声明（由已确认功能假设 + 你的答案生成）", ""]
    lines.append(f"- 工程摘要：`{generated['project_digest']}`")
    lines.append(f"- 功能假设确认摘要：`{generated['board_function_confirmation_digest']}`")
    lines.append(f"- 答案摘要：`{generated['answers_digest']}`")
    lines.append(f"- 独立要求规格摘要：`{generated.get('requirements_digest') or requirement_spec_digest([])}`")
    if generated.get("requirements_change"):
        change = generated["requirements_change"]
        lines.append(f"- 规格变更：{change.get('note') or change.get('kind')}")
    lines.append(f"- 已声明的参数段：{', '.join(generated['sections']) or '（无）'}")
    lines.append(
        "- 用法：`review <工程> --params intent.json --board-function <confirmed.json> --out out/review`"
    )
    lines.append("")
    lines.append("## 回答记录")
    lines.append("")
    for question in plan["questions"]:
        answer = result["answers"][question["id"]]
        lines.append(
            f"- {question['id']}（{question['kind']} · {question['target']}）→ {_fmt_answer(question, answer)}"
        )
    lines.append("")
    lines.append("## 派生结果")
    lines.append("")
    if "pullups" in params:
        req = [p for p in params["pullups"] if p.get("origin", "required") == "required"]
        obs = [p for p in params["pullups"] if p.get("origin") == "observed"]
        lines.append(
            "- 独立要求 pullups（required，计入分母）："
            + (
                "；".join(
                    f"{p['net']}→{p['rail']}"
                    + (
                        f"[{p.get('min_ohm', '—')}–{p.get('max_ohm', '—')}Ω]"
                        if p.get("min_ohm") is not None or p.get("max_ohm") is not None
                        else "[仅存在性]"
                    )
                    + (
                        f" 原句「{p['quote']}」"
                        + (f"（{p['source']}）" if p.get("source") else "")
                        if p.get("quote")
                        else ""
                    )
                    + f"[{p.get('_requirement_id')}]"
                    for p in req
                )
                if req
                else "（无；不能据此判断上拉是否齐全）"
            )
        )
        lines.append(
            "- 工程观察 pullups（observed，不计入分母）："
            + (
                "；".join(
                    f"{p['net']}→{p['rail']}[{p.get('_observation_id') or 'OBS'}]"
                    + (f"（{p.get('_from') or '现状'}）" if p.get("_from") else "")
                    for p in obs
                )
                if obs
                else "（无）"
            )
        )
    if "rails" in params:
        lines.append(
            "- rails："
            + "；".join(f"{k} {json.dumps(v['voltage_v'], ensure_ascii=False)}" for k, v in params["rails"].items())
        )
    if "signals" in params:
        grouped = {}
        for net, item in params["signals"].items():
            key = json.dumps(item["high_v"], ensure_ascii=False)
            grouped.setdefault(key, []).append(net)
        unknown_nets = []
        for entry in result.get("answered") or []:
            if entry.get("kind") != "signal_high_v":
                continue
            for net in entry.get("unknown_nets") or []:
                if net not in unknown_nets:
                    unknown_nets.append(net)
        parts = []
        for key, nets in grouped.items():
            nets_sorted = sorted(nets, key=natural_key)
            text = _fmt_voltage_range(params["signals"][nets_sorted[0]]["high_v"])
            parts.append(f"{len(nets_sorted)} 网 {text}（{'、'.join(nets_sorted)}）")
        if unknown_nets:
            parts.append(
                f"{len(unknown_nets)} 网未知（{'、'.join(sorted(unknown_nets, key=natural_key))}）"
            )
        lines.append("- signals：按实际区间 " + "；".join(parts))
    if "rc_models" in params:
        for model in params["rc_models"]:
            lines.append(f"- rc_models：{json.dumps(model, ensure_ascii=False)}")
    if "roles" in params:
        for designator, role in params["roles"].items():
            lines.append(
                f"- roles.{designator}.supply_by_pad：{json.dumps(role['supply_by_pad'], ensure_ascii=False)}"
            )
    lines.append("")
    if result["skipped"]:
        lines.append("## 跳过（未声明）的问题")
        lines.append("")
        for item in result["skipped"]:
            lines.append(f"- {item['id']}（{item['kind']} · {item['target']}）：相关规则保持未配置")
        lines.append("")
    lines.append("## 仍未声明（未自动填充，保持未配置）")
    lines.append("")
    candidates = plan["candidates"]
    lines.append(f"- 去耦目标 roles.decoupling：候选 {len(candidates['decoupling_targets'])} 条")
    lines.append(f"- 散热焊盘 roles.thermal_pad：候选 {len(candidates['thermal_pad'])} 条")
    lines.append(f"- 互锁 interlocks：候选 {len(candidates['interlocks'])} 条")
    lines.append(f"- 电源预算 power_budget：{len(candidates['power_budget'])} 条")
    lines.append(f"- 保护 protection / 保险丝 fuses：候选 {len(candidates['protection'])} 条")
    routing = candidates.get("routing") or {}
    lines.append(
        f"- routing 高速/差分（需用户声明约束）：高速候选 {len(routing.get('high_speed_candidates') or [])} 个网，"
        f"差分对 {len(routing.get('differential_pairs') or [])} 对，"
        f"等长组候选 {len(routing.get('length_group_candidates') or [])} 组"
    )
    lines.append("")
    return "\n".join(lines)


def write_intent_draft(plan: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    draft_path = out / "intent.draft.json"
    template_path = out / "intent.answers.template.json"
    md_path = out / "intent.md"
    draft_path.write_text(
        json.dumps(build_intent_draft(plan), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    template_path.write_text(
        json.dumps(answers_template(plan), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    md_path.write_text(render_intent_draft_markdown(plan), encoding="utf-8", newline="\n")
    return [draft_path, template_path, md_path]


def write_intent(result: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    intent_path = out / "intent.json"
    md_path = out / "intent.md"
    intent_path.write_text(
        json.dumps(result["params"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    md_path.write_text(render_intent_markdown(result), encoding="utf-8", newline="\n")
    return [intent_path, md_path]
