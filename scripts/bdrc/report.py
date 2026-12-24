"""Build report.json / report.md following references/output-contract.md."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import __version__
from .describe import hypothesis_revision
from .rules import RULES, pullup_requirement_outcomes

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "INFO": 3}
_LOCAL_TZ = timezone(timedelta(hours=8))

RULE_ACTIONS = {
    "R-001": "add_or_check_decoupling",
    "R-002": "review_pin_termination",
    "R-003": "review_interface_protection",
    "R-004": "adjust_pullup_branch",
    "R-005": "change_clamp_or_rated_part",
    "R-006": "level_shift_or_clamp",
    "R-007": "add_series_resistance_or_isolation",
    "R-008": "add_backfeed_blocking",
    "R-009": "adjust_power_sequence",
    "R-010": "fix_interlock_topology",
    "R-011": "adjust_rc_reset",
    "R-012": "select_tvs_or_add_second_stage",
    "R-013": "select_fuse_or_fix_path",
    "R-014": "reduce_load_or_change_regulator",
    "R-015": "move_decap_near_pin",
    "R-016": "add_thermal_vias",
    "R-017": "clear_keepout_objects",
    "R-018": "route_or_repour_copper",
    "R-019": "review_diff_pair_routing",
    "R-020": "review_high_speed_routing",
    "R-021": "add_reference_copper_or_reroute",
    "R-022": "remove_stub_or_reroute",
    "R-023": "length_match_group",
    "R-024": "review_meander_spacing",
    "R-025": "fix_corner_or_amplitude",
}

RULE_REASON_CODES = {
    "R-001": "supply_no_decoupling_cap",
    "R-002": "floating_control_pin",
    "R-003": "connector_direct_to_ic",
    "R-004": "pullup_branch_or_range",
    "R-005": "abs_max_voltage",
    "R-006": "relative_supply_offset",
    "R-007": "backfeed_injection",
    "R-008": "backfeed_path",
    "R-009": "power_sequence_delay",
    "R-010": "enable_interlock",
    "R-011": "rc_reset_release",
    "R-012": "tvs_matching",
    "R-013": "fuse_path_or_rating",
    "R-014": "power_budget",
    "R-015": "decap_distance",
    "R-016": "thermal_via_count",
    "R-017": "keepout_clearance",
    "R-018": "copper_open",
    "R-019": "diff_pair_routing",
    "R-020": "high_speed_routing",
    "R-021": "reference_plane_gap",
    "R-022": "stub_or_branch_topology",
    "R-023": "length_group_mismatch",
    "R-024": "meander_quality",
    "R-025": "corner_amplitude_quality",
}

RULE_JUDGED_OBJECTS = {
    "R-001": "各供电轨的去耦电容支路（轨↔GND）",
    "R-002": "控制类候选引脚的悬空/端接状态",
    "R-003": "连接器引脚与 IC 引脚的直接连接路径",
    "R-004": "声明的上拉网络：电阻支路是否存在及等效阻值范围",
    "R-005": "引脚电压区间与手册绝对最大额定",
    "R-006": "引脚相对本地供电轨的偏移与手册允许值",
    "R-007": "断电轨/信号经钳位的注入电流与手册允许值",
    "R-008": "已上电轨到断电轨的反灌路径",
    "R-009": "声明上电顺序的最小时间间隔",
    "R-010": "声明的 PG→EN 硬件互锁连接",
    "R-011": "RC 复位释放时间估算与声明窗口",
    "R-012": "TVS 参数与正常电压/允许瞬态",
    "R-013": "保险丝串联路径、额定电压与分断能力",
    "R-014": "电源轨负载预算与降额后输出能力",
    "R-015": "去耦电容焊盘到目标引脚的距离与声明阈值",
    "R-016": "散热焊盘区域内同网络过孔数与声明要求",
    "R-017": "禁布区内的走线/过孔/覆铜/器件",
    "R-018": "同一网络焊盘在铜层的连通性",
    "R-019": "声明的差分对：同层/等长/过孔/线宽/耦合比例",
    "R-020": "声明的高速网：长度/过孔/层/线宽约束",
    "R-021": "高速/差分走线下方的参考平面覆盖",
    "R-022": "高速/差分网的桩线/分支与点到点拓扑",
    "R-023": "声明等长组内的走线长度差",
    "R-024": "等长绕线的自耦合间距/耦合长度/邻近间距",
    "R-025": "高速网拐角转折角与 U 形绕线支腿中心距",
}

VERDICT_TEXT = {
    "review_required": "发现需处理或核对的事项，详见下文。",
    "no_finding_within_scope": "在本版本规则与已读取数据范围内未发现问题；结论范围受覆盖与未知项限制。",
}

RULE_NEEDS = {
    "R-004": ("params.pullups", "在 --params 文件中声明需要上拉的网络、目标电源轨与阻值范围"),
    "R-005": ("params.rails/signals + datasheet_facts.json", "声明网络电压区间并在 datasheet_facts.json 中补充引脚绝对最大额定"),
    "R-006": ("params.rails + params.signals + datasheet_facts.json (+ roles.supply_pin/supply_net/supply_by_pad)", "声明供电轨与信号高电平区间，绑定信号参考的本地供电域，并补充 pin.max_offset_from_supply 手册事实"),
    "R-007": ("params.injection_checks + datasheet_facts.json", "声明断电轨电压、驱动电压与串联电阻，并补充钳位/注入电流手册事实"),
    "R-008": ("params.roles(diode/mos) + params.states", "为二极管/功率 MOS 声明方向模型与上电/断电状态"),
    "R-009": ("params.timing + params.sequence_requirements", "声明事件时间区间与最小上电间隔要求"),
    "R-010": ("params.interlocks", "声明 PG→EN 互锁引脚对与有效电平"),
    "R-011": ("params.rc_models", "声明 RC 复位回路、阶跃/阈值区间与释放时间要求"),
    "R-012": ("params.protection + datasheet_facts.json", "声明接口/TVS 保护条目与脉冲条件，并补充 TVS 手册事实"),
    "R-013": ("params.fuses + datasheet_facts.json", "声明保险丝路径与电路条件，并补充保险丝手册事实"),
    "R-014": ("params.power_budget + datasheet_facts.json", "声明逐轨负载预算（complete=true）并补充稳压器输出电流手册事实"),
    "R-015": ("params.geometry.decap_max_mm + params.roles(decoupling)", "声明去耦距离阈值并将去耦电容映射到目标引脚"),
    "R-016": ("params.roles(thermal_pad) + geometry", "声明散热焊盘角色、最少过孔数并确保焊盘/过孔几何可解析"),
    "R-017": ("params.geometry.keepouts + geometry", "声明禁布区区域/源器件与禁止对象类别"),
    "R-019": ("params.routing.diff_pairs", "声明差分对（p/n、max_skew_mm、max_vias、layers、线宽范围、coupled 等）"),
    "R-020": ("params.routing.high_speed.nets", "声明高速网及其约束（max_length_mm / max_vias / layers / 线宽范围）"),
    "R-021": ("params.routing.reference_nets + max_plane_gap_mm", "声明参考网络与允许缺口（可为每个网/差分对单独覆盖）"),
    "R-022": ("params.routing.high_speed.nets[].max_stub_mm / topology", "声明桩线长度上限或 point_to_point 拓扑要求（也可写在 diff_pairs 条目上）"),
    "R-023": ("params.routing.length_groups", "声明等长组（nets 至少 2 个）与其允许长度差 max_delta_mm"),
    "R-024": ("params.routing.*.meander", "声明绕线质量要求 meander{min_self_gap_mm, coupling_range_mm+max_coupled_length_mm, min_other_gap_mm}"),
    "R-025": ("params.routing.*.corner / amplitude", "声明拐角上限 corner.max_turn_deg 或绕线幅度范围 amplitude{min_mm,max_mm,max_delta_mm}"),
}


def _now_iso() -> str:
    return datetime.now(_LOCAL_TZ).replace(microsecond=0).isoformat()


def _datasheet_meta(datasheet):
    if not isinstance(datasheet, dict):
        return None
    return {
        "path": datasheet.get("path"),
        "sha256": datasheet.get("sha256"),
        "schema_version": datasheet.get("schema_version"),
        "facts": len(datasheet.get("facts") or []),
    }


def _stable_tokens(hit):
    """Extract path-independent structural identity tokens from evidence."""
    tokens = set()
    for ref in hit.get("evidence") or []:
        locator = str(ref.get("locator") or "")
        for match in re.findall(r"位号\s+([^\s/]+)", locator):
            tokens.add("D:" + match)
        for match in re.findall(r"焊盘\s+([^\s/，,）)]+)", locator):
            tokens.add("P:" + match)
        for match in re.findall(r"网络\s+([^\s/，,；;）)]+)", locator):
            tokens.add("N:" + match)
        for match in re.findall(r"DS-[A-Za-z0-9-]+", locator):
            tokens.add("F:" + match)
        if any(ch in locator for ch in ("[", "/", "params")):
            normalized = re.sub(r"\[\d+\]", "[]", locator)
            normalized = re.sub(r"\s+", " ", normalized).strip()
            tokens.add("L:" + normalized[:140])
    if not tokens:
        locators = sorted(
            re.sub(r"\[\d+\]", "[]", str(ref.get("locator") or ""))
            for ref in hit.get("evidence") or []
        )
        tokens = {"L:" + x[:140] for x in locators}
    return sorted(tokens)


def _reason_slug(about, missing):
    text = str(missing or "")
    if "不满足保证条件" in text or "典型值" in text:
        return "non_guaranteed_fact"
    if "冲突" in text:
        return "conflict"
    if "缺少" in text and ("手册事实" in text or "事实" in text):
        return "missing_fact"
    if "未声明" in text or "缺少" in text:
        return "missing_input"
    if "不一致" in text or "不在" in text or "找不到" in text:
        return "reference_mismatch"
    if "未验证" in text or "无法离线" in text or "层跨度" in text:
        return "unverified_condition"
    return "unknown"


def _extract_field(text):
    text = str(text or "")
    for match in re.findall(r"`([^`]+)`", text):
        return match[:80]
    for pattern in (r"[a-z_]+\.[a-z_]+(?:\.[a-z_]+)?", r"params\.[a-z_]+(?:\[\d+\])?"):
        found = re.search(pattern, text)
        if found:
            return found.group(0)[:80]
    return ""


def _extract_target(text, about):
    text = str(text or "")
    match = re.search(r"\b([A-Z]{1,4}\d+)\.([A-Za-z0-9_#]+)", text)
    if match:
        return f"{match.group(1)}.{match.group(2)}"
    match = re.search(r"\b([A-Z]{1,4}\d+)\b", text)
    if match:
        return match.group(1)
    return str(about)


_REQUIREMENT_STATUS_LABELS = {
    "satisfied": "已核对·满足",
    "violated": "已核对·违规",
    "unverified": "缺证据",
    "drift": "观察漂移",
}


def _format_requirement_bounds(item) -> str:
    lo, hi = item.get("min_ohm"), item.get("max_ohm")
    if lo is not None and hi is not None:
        return f"（{lo}–{hi} Ω）"
    if hi is not None:
        return f"（≤ {hi} Ω）"
    if lo is not None:
        return f"（≥ {lo} Ω）"
    return ""


def _requirements_run_state(runs):
    """Per-run R-004 outcomes/origins/comparison bound to that run's result."""
    for run in runs or []:
        if isinstance(run, dict) and run.get("rule") == "R-004":
            state = run.get("evaluations")
            return state if isinstance(state, dict) else {}
    return {}


def _finalize_requirement_outcomes(facts, drc, link_map, evidence_id, run_state=None):
    """Derive final per-requirement state after evidence validity (netlist gate).

    The raw rule computation stays in ``raw_calculation``; a netlist mismatch
    makes R-004 evidence invalid for every pull-up entry, so all required
    entries become ``unverified`` (never satisfied/violated) while findings
    are downgraded by the netlist gate.  Findings/unknowns/evidence are linked
    by stable requirement/observation ids, not list positions; the internal
    link key always includes the origin so a required ID colliding with an
    observed ID can never inherit the other category's findings.
    """
    if run_state is None:
        outcomes = pullup_requirement_outcomes(facts)
    else:
        outcomes = list(run_state.get("pullups") or [])
    netlist_errors = int(((drc or {}).get("summary") or {}).get("netlist_errors") or 0)
    gate = bool(drc is not None and netlist_errors > 0)
    items = []
    for raw in outcomes:
        raw_status = raw.get("status")
        raw_detail = raw.get("detail") or ""
        origin = raw.get("origin", "required")
        link_id = (
            raw.get("requirement_id")
            if origin == "required"
            else raw.get("observation_id")
        )
        links = link_map.get((origin, link_id)) or {} if link_id is not None else {}
        status = raw_status
        detail = raw_detail
        evidence_valid = not gate
        reason = raw_status
        if gate:
            if raw_status == "drift":
                status = "unverified"
            else:
                status = "unverified"
            reason = "netlist_error_gate"
            detail = (
                "证据不足（DRC 报 Netlist Error：原理图与 PCB 网表可能未同步，"
                "无法定位受影响对象，原计算保留供排查）："
                f"原状态 {raw_status} — {raw_detail}"
            )
        elif raw_status == "unverified":
            reason = "conflict" if raw.get("versions") else "evidence_gap"
        elif raw_status == "drift":
            reason = "observed_drift"
        evidence_ids = []
        for ref in raw.get("evidence_refs") or []:
            eid = evidence_id(ref)
            if eid not in evidence_ids:
                evidence_ids.append(eid)
        for eid in links.get("evidence_ids") or []:
            if eid not in evidence_ids:
                evidence_ids.append(eid)
        item = {
            "section": "pullups",
            "index": raw.get("index"),
            "origin": origin,
            "origin_basis": raw.get("origin_basis"),
            "requirement_id": raw.get("requirement_id"),
            "observation_id": raw.get("observation_id"),
            "net": raw.get("net"),
            "rail": raw.get("rail"),
            "scope": raw.get("scope"),
            "status": status,
            "reason": reason,
            "evidence_valid": evidence_valid,
            "detail": detail,
            "raw_calculation": {"status": raw_status, "detail": raw_detail},
            "min_ohm": raw.get("min_ohm"),
            "max_ohm": raw.get("max_ohm"),
            "quote": raw.get("quote"),
            "source": raw.get("source"),
            "_from": raw.get("_from"),
            "paths": list(raw.get("paths") or []),
            "equivalent_ohm": raw.get("equivalent_ohm"),
            "drift_kind": raw.get("drift_kind"),
            "finding_ids": list(links.get("finding_ids") or []),
            "evidence_ids": evidence_ids,
            "unknown_ids": list(links.get("unknown_ids") or []),
        }
        if raw.get("versions"):
            item["versions"] = raw["versions"]
        items.append(item)
    return items


def _requirements_summary(facts, drc, link_map, evidence_id, run_state=None) -> dict:
    """Separate independent required declarations from observed board state."""
    final_items = _finalize_requirement_outcomes(
        facts, drc, link_map, evidence_id, run_state=run_state
    )
    required = [o for o in final_items if o.get("origin") == "required"]
    observed = [o for o in final_items if o.get("origin") == "observed"]
    satisfied = sum(1 for o in required if o.get("status") == "satisfied")
    violated = sum(1 for o in required if o.get("status") == "violated")
    unverified = sum(1 for o in required if o.get("status") == "unverified")
    assessed = satisfied + violated
    drift = [o for o in observed if o.get("status") == "drift"]
    observed_unverified = sum(1 for o in observed if o.get("status") == "unverified")
    pullups = {
        "required_total": len(required),
        "required_assessed": assessed,
        "required_satisfied": satisfied,
        "required_violated": violated,
        "required_unverified": unverified,
        "observed_declarations": len(observed),
        "observed_drift_count": len(drift),
        "observed_unverified": observed_unverified,
        "items": required,
        "observed_items": observed,
        "observed_drift": [
            {
                "observation_id": o.get("observation_id"),
                "net": o.get("net"),
                "rail": o.get("rail"),
                "drift_kind": o.get("drift_kind") or "missing_branch",
                "observed_recorded": o.get("_from"),
                "equivalent_ohm": o.get("equivalent_ohm"),
                "detail": o.get("detail"),
            }
            for o in drift
        ],
        "observed_drift_kinds": {
            kind: sum(
                1 for o in drift
                if (o.get("drift_kind") or "missing_branch") == kind
            )
            for kind in ("missing_branch", "value_changed", "path_changed")
        },
    }
    required_total = pullups["required_total"]
    observed_total = pullups["observed_declarations"]
    scope_note = "分母仅统计已声明的上拉独立要求（R-004）；其他规则类别另列，不代表整板全部设计要求。"
    if required_total == 0:
        if observed_total:
            note = (
                f"未声明独立要求（required=0）：本轮只把 {observed_total} 条工程观测上拉作为现状/拓扑一致性核对"
                "（observed，不计入已核对要求分母）；不能据此回答「本来应该有的上拉是否齐全」，"
                "删件/换版后仍需用独立规格重新声明。"
            )
        else:
            note = (
                "未声明独立要求，也未识别到工程观测上拉：R-004 未配置；"
                "不能据此回答「本来应该有的上拉是否齐全」。"
            )
    else:
        note = (
            f"独立声明要求 {required_total} 条：已核对 {assessed} 条"
            f"（满足 {satisfied}、违规 {violated}），"
            f"缺证据 {unverified} 条（不计入已核对分子）；"
            f"工程观测声明 {observed_total} 条（仅现状，不计入分母）。"
        )
    note = f"{note} {scope_note}"
    if run_state is not None and run_state.get("out_of_scope"):
        note = (
            "本次为局部范围确认（目标规则不含 R-004）：未核对上拉独立要求，以下计数为 0，"
            "不代表已通过或整板无问题。"
        )
    if run_state is not None:
        origin_info = run_state.get("origins") or {}
        comparison = run_state.get("comparison")
    else:
        origin_info = (facts.get("_evaluations") or {}).get("origins") or {}
        comparison = facts.get("_compare_observed")
    origin_notes = {
        key: origin_info.get(key)
        for key in (
            "generated", "skill_version", "migrated_observed",
            "legacy_handwritten_required", "manual_extension_required",
            "explicit", "deduplicated", "conflicts",
        )
    }
    params_meta = facts.get("_params_meta") if isinstance(facts.get("_params_meta"), dict) else {}
    binding = params_meta.get("requirements_binding")
    return {
        "scope": {
            "rules": ["R-004"],
            "sections": ["pullups"],
            "note": scope_note,
        },
        "required_declared": required_total,
        "required_assessed": assessed,
        "required_satisfied": satisfied,
        "required_violated": violated,
        "required_unverified": unverified,
        "observed_declarations": observed_total,
        "observed_drift_count": len(drift),
        "observed_drift": pullups["observed_drift"],
        "coverage": {
            "assessed": assessed,
            "declared": required_total,
            "ratio": round(assessed / required_total, 4) if required_total else None,
        },
        "sections": {"pullups": pullups},
        "origin_notes": origin_notes,
        "comparison": comparison,
        "binding": binding,
        "note": note,
    }


def build_report(
    facts, runs, hits, loose_unknowns, input_path, command, generated_at=None, drc=None,
    board_function=None,
) -> dict:
    ordered = sorted(
        hits,
        key=lambda h: (SEVERITY_ORDER.get(h["severity"], 9), h["rule"], h["claim"]),
    )

    evidence_index = {}
    evidence_list = []

    def evidence_id(ref):
        key = (ref["source"], ref["locator"], ref["excerpt"])
        if key not in evidence_index:
            eid = f"E-{len(evidence_list) + 1:03d}"
            evidence_index[key] = eid
            evidence_list.append({"id": eid, **ref})
        return evidence_index[key]

    unknown_index = {}
    unknown_list = []
    link_map = {}

    def _link_key(entry):
        if entry.get("_requirement_id"):
            return ("required", str(entry["_requirement_id"]))
        if entry.get("_observation_id"):
            return ("observed", str(entry["_observation_id"]))
        return None

    def _link_for(entry):
        key = _link_key(entry)
        if key is None:
            return None
        return link_map.setdefault(
            key, {"finding_ids": [], "evidence_ids": [], "unknown_ids": []}
        )

    def unknown_id(entry, about):
        key = (about, entry["missing"], entry["how_to_get"])
        if key not in unknown_index:
            uid = f"U-{len(unknown_list) + 1:03d}"
            unknown_index[key] = uid
            missing = entry["missing"]
            unknown_list.append(
                {
                    "id": uid,
                    "about": about,
                    "target": _extract_target(missing, about),
                    "field": _extract_field(missing) or entry.get("field") or "unknown",
                    "reason_code": f"{str(about).lower()}.{_reason_slug(about, missing)}",
                    "missing": missing,
                    "how_to_get": entry["how_to_get"],
                }
            )
        uid = unknown_index[key]
        rec = _link_for(entry)
        if rec is not None and uid not in rec["unknown_ids"]:
            rec["unknown_ids"].append(uid)
        return uid

    for entry in loose_unknowns:
        unknown_id(entry, entry.get("about", "project"))
    if drc is None:
        unknown_id(
            {
                "missing": "lceda-pro DRC/ERC 结果未提供，本报告不复核 DRC 状态",
                "how_to_get": "在 lceda-pro 中运行 DRC/ERC，或用 review --drc 在临时副本上执行",
            },
            "project",
        )
    else:
        pre_summary = drc.get("summary") or {}
        if pre_summary.get("complete", True) is False:
            issues = pre_summary.get("issues") or []
            unknown_id(
                {
                    "missing": "DRC/ERC 取证不完整" + ("：" + "；".join(issues) if issues else ""),
                    "how_to_get": "检查 lceda-pro 无头会话与工程文件后重跑 review --drc",
                },
                "project",
            )

    findings = []
    for number, hit in enumerate(ordered, 1):
        tokens = _stable_tokens(hit)
        target_key = "|".join(tokens)[:240]
        canonical = json.dumps(
            {"rule": hit["rule"], "tokens": tokens},
            ensure_ascii=False,
            sort_keys=True,
        )
        fingerprint = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
        base_reason = RULE_REASON_CODES.get(hit["rule"], hit["rule"].lower())
        if hit["severity"] == "INFO":
            consequence = "observation"
        elif hit["channel"] == "deterministic":
            # deterministic threshold/consistency result stays a definite
            # conflict regardless of P0/P1/P2 priority (e.g. 100k > 10k).
            consequence = "spec_conflict"
        else:
            consequence = "risk_to_verify"
        known_result = (
            "观察/线索，不单独构成违规"
            if consequence == "observation"
            else "违反声明约束或工程一致性要求（可复算）"
            if consequence == "spec_conflict"
            else "待验证：现有证据不足以判定是否违反要求"
        )
        finding = {
                "id": f"F-{number:03d}",
                "fingerprint": fingerprint,
                "target_key": target_key,
                "reason_code": (
                    f"{base_reason}.{'violation' if hit['channel'] == 'deterministic' else 'inferred'}"
                ),
                "rule": hit["rule"],
                "class": hit["cls"],
                "severity": hit["severity"],
                "channel": hit["channel"],
                "assessment": {
                    "judged_object": RULE_JUDGED_OBJECTS.get(hit["rule"], hit["cls"]),
                    "known_result": known_result,
                    "system_impact": hit["impact"],
                    "priority": hit["severity"],
                    "evidence_strength": hit["channel"],
                    "consequence": consequence,
                    "next_step": "verify_and_fix" if consequence in ("spec_conflict", "risk_to_verify") else "observe",
                },
                "claim": hit["claim"],
                "evidence": [evidence_id(ref) for ref in hit["evidence"]],
                "unknowns": [unknown_id(entry, hit["rule"]) for entry in hit.get("unknowns", [])],
                "impact": hit["impact"],
                "verify": hit["verify"],
                "suggestion": {
                    "action": RULE_ACTIONS.get(hit["rule"], "manual_review"),
                    "requires_confirmation": True,
                    "note": "只读建议，仅指向核对/修改方向；beyond-drc 不会自动修改工程。",
                },
        }
        findings.append(finding)
        hit_link = _link_key(hit)
        if hit_link is not None:
            rec = link_map.setdefault(
                hit_link, {"finding_ids": [], "evidence_ids": [], "unknown_ids": []}
            )
            if finding["id"] not in rec["finding_ids"]:
                rec["finding_ids"].append(finding["id"])
            for eid in finding["evidence"]:
                if eid not in rec["evidence_ids"]:
                    rec["evidence_ids"].append(eid)
            for uid in finding["unknowns"]:
                if uid not in rec["unknown_ids"]:
                    rec["unknown_ids"].append(uid)

    counts = {"P0": 0, "P1": 0, "P2": 0, "INFO": 0}
    for finding in findings:
        counts[finding["severity"]] += 1
    counts["findings"] = len(findings)
    counts["unknowns"] = len(unknown_list)

    rule_runs = []
    for run in runs:
        configured = run.get("configured")
        if configured is None:
            configured = run.get("status") != "not_configured"
        rule_findings = sum(1 for f in findings if f["rule"] == run["rule"])
        rule_unknowns = sum(1 for u in unknown_list if u["about"] == run["rule"])
        status = run.get("status")
        if status is None:
            if not configured:
                status = "not_configured"
            elif rule_findings and rule_unknowns:
                status = "evaluated_with_unknowns"
            elif rule_findings:
                status = "evaluated"
            elif rule_unknowns:
                status = "abstained"
            else:
                status = "evaluated"
        rule_runs.append(
            {
                "rule": run["rule"],
                "class": run["class"],
                "title": run["title"],
                "findings": rule_findings,
                "unknowns": rule_unknowns,
                "configured": bool(configured),
                "status": status,
            }
        )
    configured_rules = [r for r in rule_runs if r["configured"]]
    missing_inputs = [
        {
            "rule": r["rule"],
            "target": "project",
            "field": RULE_NEEDS[r["rule"]][0],
            "reason_code": f"{r['rule'].lower()}.not_configured",
            "need": RULE_NEEDS[r["rule"]][0],
            "how_to_get": RULE_NEEDS[r["rule"]][1],
        }
        for r in rule_runs
        if r["status"] == "not_configured" and r["rule"] in RULE_NEEDS
    ]
    next_questions = []
    seen_questions = set()
    for item in missing_inputs:
        key = ("missing_input", item["rule"], item["need"])
        if key in seen_questions:
            continue
        seen_questions.add(key)
        next_questions.append({
            "id": f"Q-{len(next_questions) + 1:03d}",
            "rule": item["rule"],
            "target": item["target"],
            "field": item["field"],
            "reason_code": item["reason_code"],
            "question": f"请提供 {item['need']}：{item['how_to_get']}",
            "how_to_get": item["how_to_get"],
        })
    for item in unknown_list:
        key = ("unknown", item["about"], item["target"], item["field"], item["missing"])
        if key in seen_questions:
            continue
        seen_questions.add(key)
        next_questions.append({
            "id": f"Q-{len(next_questions) + 1:03d}",
            "rule": item["about"],
            "target": item["target"],
            "field": item["field"],
            "reason_code": item["reason_code"],
            "question": f"{item['missing']}（获取方式：{item['how_to_get']}）",
            "how_to_get": item["how_to_get"],
        })

    drc_info = None
    if drc is not None:
        drc_summary = drc.get("summary") or {}
        drc_info = {
            "all_green": bool(drc_summary.get("all_green")),
            "complete": bool(drc_summary.get("complete", True)),
            "pcb_passed": drc_summary.get("pcb_passed"),
            "pcb_violations": drc_summary.get("pcb_violations", 0),
            "sch_errors": drc_summary.get("sch_errors", 0),
            "sch_warnings": drc_summary.get("sch_warnings", 0),
            "netlist_errors": drc_summary.get("netlist_errors", 0),
            "issues": list(drc_summary.get("issues") or []),
            "lceda_pro_version": drc.get("version"),
        }
    drc_blocking = bool(drc_info and not drc_info["all_green"])
    bf_section = None
    if isinstance(board_function, dict) and board_function.get("confirmation"):
        conf = board_function["confirmation"]
        # Give hypothesis evidence its own namespace (BF-E-xxx) so it can never
        # be confused with review evidence (REV-E-xxx) when quoting a single ID.
        bf_id_map = {
            item.get("id"): f"BF-{item.get('id')}"
            for item in board_function.get("evidence") or []
            if isinstance(item, dict) and item.get("id")
        }

        def _map_refs(refs):
            return [bf_id_map.get(ref, ref) for ref in (refs or [])]

        def _map_items(items, evidence_key="evidence"):
            mapped = []
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                entry = dict(item)
                if evidence_key in entry:
                    entry[evidence_key] = _map_refs(entry.get(evidence_key))
                if "suggested_checks" in entry:
                    entry["suggested_checks"] = list(entry.get("suggested_checks") or [])
                mapped.append(entry)
            return mapped

        bf_section = {
            "present": True,
            "confirmed": bool(board_function.get("confirmed")),
            "agreed": conf.get("status") == "confirmed",
            "status": conf.get("status"),
            "digest": conf.get("digest"),
            "headline": (board_function.get("summary") or {}).get("headline"),
            "blocks": _map_items(board_function.get("blocks") or []),
            "questions": _map_items(board_function.get("questions") or []),
            "answers": _map_items(conf.get("answers") or []),
            "mismatches": _map_items(conf.get("mismatches") or []),
            "unknowns": board_function.get("unknowns") or [],
            "evidence": [
                {**item, "id": bf_id_map.get(item.get("id"), item.get("id"))}
                for item in board_function.get("evidence") or []
                if isinstance(item, dict)
            ],
            "corrections_applied": board_function.get("corrections_applied") or [],
            "correction_history": board_function.get("correction_history") or [],
            "hypothesis_revision": hypothesis_revision(board_function),
            "unresolved_blocks": conf.get("unresolved_blocks") or [],
            "unresolved_questions": conf.get("unresolved_questions") or [],
            "prior_confirmation": board_function.get("prior_confirmation"),
            "after_corrections": bool(board_function.get("corrections_applied")),
            "main_function": board_function.get("main_function"),
            "confirmation_scope": board_function.get("confirmation_scope"),
            "carried_over_questions": [
                c.get("question") for c in (board_function.get("carried_over_answers") or [])
                if isinstance(c, dict)
            ],
        }
    bf_mismatch = bool(bf_section and bf_section["status"] == "revised")
    actionable = counts["P0"] + counts["P1"] + counts["P2"] > 0 or drc_blocking or bf_mismatch
    verdict = "review_required" if actionable else "no_finding_within_scope"

    return {
        "schema_version": "1.1",
        "meta": {
            "skill": "beyond-drc",
            "skill_version": __version__,
            "generated_at": generated_at or _now_iso(),
            "command": command,
            "input": {
                "path": str(input_path),
                "hashes": facts["project"].get("files", {}),
                "params": facts.get("_params_meta"),
                "datasheet": _datasheet_meta(facts.get("_datasheet")),
                "board_function": facts.get("_board_function_meta"),
            },
            "external": {
                "lceda_pro": (drc.get("version") if drc else None),
                "drc_log": None,
                "drc": drc,
            },
        },
        "summary": {
            "verdict": verdict,
            "counts": counts,
            "drc": drc_info,
            "board_function": (
                {
                    "confirmed": bf_section["confirmed"],
                    "agreed": bf_section["agreed"],
                    "status": bf_section["status"],
                    "digest": bf_section["digest"],
                    "blocks": len(bf_section["blocks"]),
                    "mismatches": len(bf_section["mismatches"]),
                    "unresolved_blocks": len(bf_section["unresolved_blocks"]),
                    "corrections_applied": len(bf_section["corrections_applied"]),
                    "partial": bool(
                        (bf_section.get("confirmation_scope") or {}).get("partial")
                    ),
                    "scope_rules": list(
                        (bf_section.get("confirmation_scope") or {}).get("rules") or []
                    ),
                }
                if bf_section
                else None
            ),
            "triage": {
                "spec_conflicts": sum(
                    1 for f in findings if (f.get("assessment") or {}).get("consequence") == "spec_conflict"
                ),
                "risks_to_verify": sum(
                    1 for f in findings if (f.get("assessment") or {}).get("consequence") == "risk_to_verify"
                ),
                "observations": sum(
                    1 for f in findings if (f.get("assessment") or {}).get("consequence") == "observation"
                ),
                "evidence_strength": {
                    "deterministic": sum(1 for f in findings if f["channel"] == "deterministic"),
                    "inferred": sum(1 for f in findings if f["channel"] == "inferred"),
                },
                "pending_unknowns": len(unknown_list),
                "next_actions": sorted(
                    {
                        (f.get("suggestion") or {}).get("action")
                        for f in findings
                        if (f.get("suggestion") or {}).get("action")
                    }
                ),
            },
            "coverage": {
                "rules_total": len(RULES),
                "rules_configured": len(configured_rules),
                "rules_executed": len(configured_rules),
                "rules_evaluated": sum(1 for r in rule_runs if r["status"] in ("evaluated", "evaluated_with_unknowns")),
                "rules_abstained": sum(1 for r in rule_runs if r["status"] == "abstained"),
                "rules_not_configured": sum(1 for r in rule_runs if r["status"] == "not_configured"),
                "rules_out_of_scope": sum(1 for r in rule_runs if r["status"] == "out_of_scope"),
                "rules_with_findings": sum(1 for r in rule_runs if r["findings"]),
                "rules_with_unknowns": sum(1 for r in rule_runs if r["unknowns"]),
                "components": (facts.get("project", {}).get("stats") or {}).get("components", 0),
                "nets": (facts.get("project", {}).get("stats") or {}).get("nets", 0),
            },
            "requirements": _requirements_summary(
                facts, drc, link_map, evidence_id, run_state=_requirements_run_state(runs)
            ),
        },
        "board_function": bf_section,
        "rule_runs": rule_runs,
        "missing_inputs": missing_inputs,
        "next_questions": next_questions,
        "findings": findings,
        "unknowns": unknown_list,
        "evidence": evidence_list,
    }


def _short_hash(value: str) -> str:
    return value[:12]


def render_markdown(report: dict, facts: dict) -> str:
    meta = report["meta"]
    summary = report["summary"]
    counts = summary["counts"]
    coverage = summary["coverage"]
    project = facts["project"]
    lines = []

    lines.append(f"# beyond-drc 复核报告：{project.get('name', '(未命名工程)')}")
    lines.append("")
    lines.append(
        f"- 结论：`{summary['verdict']}` — {VERDICT_TEXT[summary['verdict']]}"
        f"（P0 {counts['P0']} / P1 {counts['P1']} / P2 {counts['P2']} / INFO {counts['INFO']}，"
        f"发现 {counts['findings']} 项，未知项 {counts['unknowns']} 项）"
    )
    triage = summary.get("triage") or {}
    if triage:
        lines.append(
            f"- 分栏：明确规格冲突 {triage.get('spec_conflicts', 0)} 项；待验证风险 "
            f"{triage.get('risks_to_verify', 0)} 项；观察/偏好 {triage.get('observations', 0)} 项；"
            f"证据强度 deterministic {triage.get('evidence_strength', {}).get('deterministic', 0)} / "
            f"inferred {triage.get('evidence_strength', {}).get('inferred', 0)}；"
            f"未知项 {triage.get('pending_unknowns', 0)} 项"
        )
    lines.append(
        f"- 输入：`{meta['input']['path']}`（元件 {coverage['components']} 个，网络 {coverage['nets']} 个）"
    )
    lines.append(
        f"- 生成：{meta['generated_at']}；beyond-drc {meta['skill_version']}；命令：`{meta['command']}`"
    )
    for name, digest in meta["input"]["hashes"].items():
        lines.append(f"- 输入哈希：`{name}` sha256 `{_short_hash(digest)}…`")
    req_summary = summary.get("requirements") or {}
    if req_summary:
        lines.append("")
        lines.append("## 设计要求核对（observed / required）")
        lines.append("")
        lines.append(f"- {req_summary.get('note')}")
        lines.append(
            f"- 已核对独立要求 {req_summary.get('required_assessed', 0)}/"
            f"{req_summary.get('required_declared', 0)}；工程观测声明 "
            f"{req_summary.get('observed_declarations', 0)} 条（不计入分母）；"
            f"观察漂移 {req_summary.get('observed_drift_count', 0)} 条"
        )
        comparison = req_summary.get("comparison")
        if comparison:
            projection = comparison.get("projection") or {}
            ignored = projection.get("ignored_sections") or []
            lines.append(
                "- 比较模式："
                + str(comparison.get("mode_label") or "上拉支路缺失/阻值/路径对比（仅 observed）")
                + "；上次工程 `"
                + str(comparison.get("previous_project_digest"))
                + "` → 当前 `"
                + str(comparison.get("current_project_digest"))
                + "`；实际执行的参数段仅 `pullups`（observed）"
                + (
                    "；被忽略、不参与规则执行的参数段：" + "、".join(str(x) for x in ignored)
                    if ignored
                    else "；无其他被忽略参数段"
                )
            )
        binding = req_summary.get("binding")
        if binding:
            lines.append("- 规格绑定校验：" + str(binding.get("summary") or ""))
        origin_notes = req_summary.get("origin_notes") or {}
        migrated = origin_notes.get("migrated_observed") or 0
        manual_ext = origin_notes.get("manual_extension_required") or 0
        legacy_req = origin_notes.get("legacy_handwritten_required") or 0
        deduped = origin_notes.get("deduplicated") or 0
        conflicts = origin_notes.get("conflicts") or []
        if migrated or manual_ext or legacy_req or deduped or conflicts:
            bits = []
            if migrated:
                bits.append(f"旧版自动派生迁移为 observed {migrated} 条")
            if manual_ext:
                bits.append(f"生成物中手写补充为 required {manual_ext} 条")
            if legacy_req:
                bits.append(f"手写参数缺省按 required {legacy_req} 条")
            if deduped:
                bits.append(f"同 ID 重复/冲突合并 {deduped} 条")
            if conflicts:
                bits.append("冲突要求 ID：" + "、".join(str(x) for x in conflicts))
            lines.append("- 来源规范化：" + "；".join(bits))
        pull_section = (req_summary.get("sections") or {}).get("pullups") or {}
        for item in pull_section.get("items") or []:
            bounds = _format_requirement_bounds(item)
            scope = "支路+阻值" if item.get("scope") == "branch_and_range" else "仅支路存在性"
            status = _REQUIREMENT_STATUS_LABELS.get(item.get("status"), str(item.get("status")))
            detail = f"：{item.get('detail')}" if item.get("detail") else ""
            quote = f"；原句「{item.get('quote')}」" if item.get("quote") else ""
            source = f"（{item.get('source')}）" if item.get("source") else ""
            ident = f"；ID {item.get('requirement_id')}" if item.get("requirement_id") else ""
            links = []
            if item.get("finding_ids"):
                links.append("发现 " + "、".join(item["finding_ids"]))
            if item.get("evidence_ids"):
                links.append("证据 " + "、".join(item["evidence_ids"]))
            if item.get("unknown_ids"):
                links.append("未知 " + "、".join(item["unknown_ids"]))
            link_text = ("；关联 " + "；".join(links)) if links else ""
            lines.append(
                f"- pullups[{item.get('index')}] [{status} · {scope}] "
                f"{item.get('net')} → {item.get('rail')}{bounds}{detail}{quote}{source}"
                f"{ident}{link_text}"
            )
        for item in pull_section.get("observed_items") or []:
            drift_kind = item.get("drift_kind")
            if item.get("status") == "drift":
                if drift_kind == "value_changed":
                    label = "工程观察差异 · 阻值变化 · 不计入分母"
                elif drift_kind == "path_changed":
                    label = "工程观察差异 · 路径变化 · 不计入分母"
                else:
                    label = "工程观察漂移 · 上次看见本次未见 · 不计入分母"
            elif item.get("status") == "unverified":
                label = "工程观察 · 证据不足 · 不计入分母"
            else:
                label = "工程观察 · 不计入分母"
            origin_bits = []
            if item.get("_from"):
                origin_bits.append(str(item.get("_from")))
            if item.get("observation_id"):
                origin_bits.append(str(item.get("observation_id")))
            detail = f"：{item.get('detail')}" if item.get("detail") else ""
            lines.append(
                f"- pullups[{item.get('index')}] [{label}] "
                f"{item.get('net')} → {item.get('rail')}{detail}"
                + (f"（{'；'.join(origin_bits)}）" if origin_bits else "")
            )
    lines.append("")

    bf_sec = report.get("board_function")
    if bf_sec:
        bf_scope = bf_sec.get("confirmation_scope")
        bf_partial = bool(isinstance(bf_scope, dict) and bf_scope.get("partial"))
        if bf_sec.get("status") == "confirmed":
            if bf_partial:
                scope_rule_text = "、".join(bf_scope.get("rules") or [])
                lines.append(
                    f"## 功能假设（局部范围已确认：{scope_rule_text}；不代表整板）"
                )
            else:
                lines.append("## 功能假设（已达成一致）")
        else:
            lines.append("## 功能假设（已答复，尚未达成一致）")
        lines.append("")
        lines.append(f"- 一句话：{bf_sec.get('headline')}")
        mismatches = bf_sec.get("mismatches") or []
        status_note = (
            "用户认可（局部范围）"
            if bf_sec.get("status") == "confirmed" and bf_partial
            else "用户认可"
            if bf_sec.get("status") == "confirmed"
            else f"有 {len(mismatches)} 处与用户答复不一致，先核对"
        )
        if bf_sec.get("corrections_applied"):
            status_note += f"；已应用结构化更正 {len(bf_sec['corrections_applied'])} 条"
        lines.append(
            f"- 确认状态：`{bf_sec.get('status')}` — {status_note}；确认摘要 `{bf_sec.get('digest')}`"
        )
        lines.append(
            f"- 块数：{len(bf_sec.get('blocks') or [])}；已答问题 {len(bf_sec.get('answers') or [])}"
            f"/{len(bf_sec.get('questions') or [])}；推断块 "
            f"{sum(1 for b in bf_sec.get('blocks') or [] if b.get('channel') == 'inferred')} 个"
        )
        if bf_partial:
            lines.append(
                f"- 局部确认范围：{bf_scope.get('label') or '、'.join(bf_scope.get('rules') or [])}；"
                f"已确认块 {len(bf_scope.get('in_scope_blocks') or [])} 个，"
                f"未确认（out_of_scope）块 {len(bf_scope.get('out_of_scope_blocks') or [])} 个"
            )
            lines.append(
                "- 范围约束：未确认块不得当成已确认；本次结论只覆盖目标规则，"
                "不得表述为整板功能已确认或整板合格。"
            )
            for target in bf_scope.get("target_facts") or []:
                conns = "、".join(
                    f"{c.get('designator')}({c.get('value') or '值未知'}, →{c.get('other_net')} [{c.get('to')}])"
                    for c in target.get("resistor_connections") or []
                ) or "无"
                lines.append(
                    f"- 目标网络 {target.get('net')}（请求 {target.get('requested')}，"
                    f"解析方式 {target.get('resolved_via')}）：引脚 {'、'.join(target.get('pins') or []) or '无'}；"
                    f"电阻连接 {conns}；候选电源轨 {'、'.join(target.get('rail_candidates') or []) or '未识别'}"
                )
        mf_sec = bf_sec.get("main_function") or {}
        if mf_sec.get("source") == "user_correction":
            lines.append(
                f"- 整板主功能（用户更正 {mf_sec.get('correction_id')}）：{mf_sec.get('label')}；"
                f"关联器件 {'、'.join(mf_sec.get('devices') or []) or '未指定'}；"
                f"原推断「{mf_sec.get('inferred_label')}」"
            )
        if bf_sec.get("carried_over_questions"):
            lines.append(
                "- 沿用上次确认（未变块，无需重答）："
                + "、".join(bf_sec["carried_over_questions"])
            )
        if bf_sec.get("unresolved_blocks"):
            lines.append(
                "- 尚未解决的块："
                + "、".join(bf_sec["unresolved_blocks"])
                + "（依赖这些块的意图与参数结论暂停，仅保留工程级连通性检查）"
            )
        for item in bf_sec.get("corrections_applied") or []:
            lines.append(
                f"- 结构化更正 {item.get('id')}（{item.get('question')}/{item.get('block')} · {item.get('kind')} · "
                f"来源 {item.get('source')}）：对象 `{json.dumps(item.get('target'), ensure_ascii=False)}` → "
                f"`{item.get('value')}`；原话「{item.get('quote')}」；已改写 `{item.get('field')}`"
            )
        if mismatches:
            lines.append("")
            lines.append("**功能假设与用户答复不一致，先按下列事项核对，再采信规则结论：**")
            for index, item in enumerate(mismatches, 1):
                correction = f"；更正：{item.get('correction')}" if item.get("correction") else ""
                lines.append(
                    f"- M-{index:02d}（{item.get('question')} / {item.get('block')}）：我读作「{item.get('claimed')}」，"
                    f"你的答复 `{item.get('answer')}`{correction}"
                )
                for check in item.get("suggested_checks") or []:
                    lines.append(f"  - {check}")
        lines.append("")
        lines.append("| 块 | 模块 | 断言 | 通道 | 证据 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        bf_evidence = {e["id"]: e for e in bf_sec.get("evidence") or []}
        for block in bf_sec.get("blocks") or []:
            evidence_text = "；".join(
                f"{eid}：{bf_evidence[eid]['locator']}" if eid in bf_evidence else eid
                for eid in block.get("evidence") or []
            )
            statement = str(block.get("statement") or "").replace("|", "/")
            lines.append(
                f"| {block.get('id')} | {block.get('title')} | {statement} | "
                f"{block.get('channel')} | {evidence_text} |"
            )
        lines.append("")
        answers = bf_sec.get("answers") or []
        if answers:
            lines.append(
                "确认答复："
                + "；".join(f"{a.get('question')}={a.get('answer')}" for a in answers)
            )
            lines.append("")

    lines.append("## 覆盖与未知项")
    lines.append("")
    lines.append("| 规则 | 失效类 | 检查内容 | 状态 | 发现 | 未知 |")
    lines.append("| :--- | :--- | :--- | :--- | ---: | ---: |")
    status_text = {
        "not_configured": "未配置",
        "evaluated": "已检查",
        "evaluated_with_unknowns": "已检查(含未知)",
        "abstained": "弃判",
        "out_of_scope": "范围外(未确认)",
    }
    for run in report["rule_runs"]:
        lines.append(
            f"| {run['rule']} | {run['class']} | {run['title']} | "
            f"{status_text.get(run.get('status'), run.get('status') or '-')} | {run['findings']} | {run['unknowns']} |"
        )
    lines.append("")
    lines.append(
        f"规则状态：共 {coverage['rules_total']} 条，已配置 {coverage['rules_configured']} 条"
        f"（其中已检查 {coverage['rules_evaluated']} 条、弃判 {coverage['rules_abstained']} 条），"
        f"未配置 {coverage['rules_not_configured']} 条"
        + (
            f"、范围外(未确认) {coverage.get('rules_out_of_scope', 0)} 条"
            if coverage.get("rules_out_of_scope")
            else ""
        )
        + "；"
        f"{coverage['rules_with_findings']} 条有发现，{coverage['rules_with_unknowns']} 条含未知项；"
        f"未知项 {counts['unknowns']} 项（见文末清单）。"
    )
    lines.append("")
    if report.get("missing_inputs"):
        lines.append("未配置规则的输入需求：")
        for item in report["missing_inputs"]:
            lines.append(f"- {item['rule']}：需要 `{item['need']}` — {item['how_to_get']}")
        lines.append("")
    drc_detail = (meta.get("external") or {}).get("drc")
    if drc_detail:
        drc_summary = drc_detail.get("summary") or {}
        lines.append("## DRC 状态")
        lines.append("")
        lines.append(
            f"来源：lceda-pro {drc_detail.get('version') or '?'}（无头会话，工程临时副本）；"
            f"all_green={str(bool(drc_summary.get('all_green'))).lower()}；"
            f"complete={str(bool(drc_summary.get('complete', True))).lower()}"
        )
        if drc_summary.get("complete", True) is False:
            issues = drc_summary.get("issues") or []
            lines.append(f"- 取证完整性：不完整（{'；'.join(issues) if issues else '原因未记录'}）")
        for item in drc_detail.get("pcb", []):
            res = item.get("result") or {}
            state = res.get("state") or ("error" if item.get("error") else "?")
            text = f"- PCB {item.get('name')}：state={state}，违规 {res.get('totalCount', 0)}"
            if item.get("error"):
                text += f"，错误：{item.get('error')}"
            lines.append(text)
        for item in drc_detail.get("sch", []):
            if item.get("error"):
                lines.append(f"- 原理图 {item.get('schematic')}/{item.get('page')}：错误 {item.get('error')}")
                continue
            counts_sch = item.get("counts") or {}
            errors = counts_sch.get("error", 0) + counts_sch.get("fatalError", 0)
            rules = ", ".join(
                f"{entry.get('type')} {entry.get('rule')}" for entry in (item.get("entries") or [])
            )
            suffix = f"（{rules}）" if rules else ""
            lines.append(
                f"- 原理图 {item.get('schematic')}/{item.get('page')}：error {errors}，warn {counts_sch.get('warn', 0)}{suffix}"
            )
        lines.append("")

    lines.append("## 发现")
    lines.append("")
    if not report["findings"]:
        lines.append("在本版本规则与已读取数据范围内未发现需要报告的事项。")
        lines.append("")
    evidence_map = {e["id"]: e for e in report["evidence"]}
    for finding in report["findings"]:
        lines.append(
            f"### {finding['id']} · {finding['severity']} · {finding['rule']} · "
            f"{finding['class']} · {finding['channel']}"
        )
        lines.append("")
        lines.append(finding["claim"])
        lines.append("")
        for eid in finding["evidence"]:
            ref = evidence_map[eid]
            lines.append(f"- 证据 `{eid}`：{ref['source']} — {ref['locator']}")
        lines.append(f"- 影响：{finding['impact']}")
        lines.append(f"- 验证：{finding['verify']}")
        if finding["unknowns"]:
            lines.append(f"- 关联未知：{', '.join(finding['unknowns'])}")
        lines.append("")

    lines.append("## 未知项")
    lines.append("")
    lines.append("| 编号 | 关联 | 缺失信息 | 获取方式 |")
    lines.append("| :--- | :--- | :--- | :--- |")
    for unknown in report["unknowns"]:
        lines.append(
            f"| {unknown['id']} | {unknown['about']} | {unknown['missing']} | {unknown['how_to_get']} |"
        )
    lines.append("")
    params_meta_md = (meta.get("input") or {}).get("params") or {}
    prov = params_meta_md.get("provenance")
    if prov:
        lines.append("## 意图参数来源")
        lines.append("")
        lines.append(
            f"- 生成记录：`{prov.get('by') or '无'}`；完整性："
            + ("与生成摘要一致" if prov.get("verified") else f"存在手工改动/无法校验（{prov.get('summary')}）")
        )
        if prov.get("sections"):
            lines.append("| 参数段 | 来源 | 生成摘要校验 |")
            lines.append("| :--- | :--- | :--- |")
            for section in prov["sections"]:
                ok = "一致" if section.get("verified") else "外部补充/已改动"
                lines.append(f"| {section.get('section')} | {section.get('source')} | {ok} |")
            lines.append("")
        lines.append(
            f"- 变更摘要：{prov.get('summary')}。生成文件来自「工程观察/用户确认」，"
            "手工新增或改动的条目属于「外部补充」，不代表用户确认过的功能假设。"
        )
        lines.append("")

    if report.get("next_questions"):
        lines.append("## 下一步问题（next_questions）")
        lines.append("")
        for question in report["next_questions"]:
            lines.append(
                f"- {question['id']} · {question['rule']} · {question['target']} · "
                f"`{question['reason_code']}`：{question['question']}"
            )
        lines.append("")

    lines.append("## 验证清单")
    lines.append("")
    if not report["findings"] and not report["unknowns"]:
        lines.append("无待验证项。")
    elif not report["findings"]:
        lines.append("无 finding 待处理项；以下为未知项核实路径。")
    for finding in report["findings"]:
        lines.append(f"- {finding['id']}（{finding['rule']}）：{finding['verify']}")
    for unknown in report["unknowns"]:
        lines.append(f"- {unknown['id']}（{unknown['about']}）：{unknown['how_to_get']}")
    lines.append("")

    lines.append("## 证据索引")
    lines.append("")
    lines.append("| 编号 | 来源 | 定位 | 摘录 |")
    lines.append("| :--- | :--- | :--- | :--- |")
    for ref in report["evidence"]:
        lines.append(
            f"| {ref['id']} | {ref['source']} | {ref['locator']} | `{ref['excerpt']}` |"
        )
    lines.append("")

    lines.append("## 覆盖范围与限制")
    lines.append("")
    lines.append(
        "- 数据来源：`.eprj3` 索引与 `pcb/*.epcb2` 记录流（网表、器件属性、符号引脚表）；未读取原理图页图形。"
    )
    if drc_detail:
        lines.append(
            "- 已通过 lceda-pro 无头会话在工程临时副本上执行 PCB DRC 与原理图 ERC；"
            "未执行仿真或实测，相关结论以器件手册与上电测量为准。"
        )
    else:
        lines.append(
            "- 未执行 DRC/ERC、仿真或实测；相关结论以器件手册与上电测量为准。"
        )
    ds_meta = (meta.get("input") or {}).get("datasheet")
    params_meta = (meta.get("input") or {}).get("params")
    if ds_meta:
        lines.append(
            f"- 已纳入 datasheet_facts.json（{ds_meta.get('facts')} 条事实，sha256 `{_short_hash(str(ds_meta.get('sha256') or ''))}…`）；"
            "手册事实仅在其条件与保证性质满足时支撑结论，缺失/冲突/典型值已记入未知项或降级。"
        )
    else:
        lines.append("- 未提供 datasheet_facts.json：依赖手册事实的规则未配置或已记入未知项，不得视为通过。")
    if params_meta:
        lines.append(
            f"- 已纳入设计意图参数文件 `{params_meta.get('path')}`（sha256 `{_short_hash(str(params_meta.get('sha256') or ''))}…`）；"
            "未声明的设计意图不在本次判定范围内。"
        )
    else:
        lines.append("- 未提供 --params：设计意图相关规则均为未配置，不构成对其通过性的判断。")
    lines.append("")
    return "\n".join(lines)


def write_report(report: dict, facts: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "report.json"
    md_path = out / "report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    md_path.write_text(render_markdown(report, facts), encoding="utf-8", newline="\n")
    return [json_path, md_path]
