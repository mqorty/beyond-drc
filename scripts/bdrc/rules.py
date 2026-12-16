"""Deterministic review rules (v0.2).

A rule reads only the facts produced by ``bdrc.eprj3`` and returns hits.
Each hit carries its own evidence references and the unknowns it implies.
Rules never read project files directly and never infer datasheet values.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RuleSpec:
    id: str
    cls: str
    title: str
    func: str


RULES = (
    RuleSpec("R-001", "FC-P05", "供电网络缺少对地电容", "rule_supply_decoupling"),
    RuleSpec("R-002", "FC-P03", "控制/延时类引脚未连接网络", "rule_floating_control_pin"),
    RuleSpec("R-003", "FC-I07", "外部连接器与器件引脚同网络直连", "rule_connector_direct_to_ic"),
)

RULE_UNKNOWNS = {
    "R-001": [
        {
            "about": "R-001",
            "missing": "各供电轨的器件手册去耦容值/数量要求（当前仅核对电容存在性）",
            "how_to_get": "查阅器件手册推荐去耦网络与容值，核对对应 C 位号取值",
        }
    ],
    "R-002": [],
    "R-003": [],
}


def _tokens(name) -> list:
    if not name:
        return []
    return [part for part in re.split(r"[^A-Za-z0-9]+", str(name).upper()) if part]


def is_supply_pin(name) -> bool:
    for token in _tokens(name):
        if token.endswith(("VDD", "VCC")):
            return True
        if token in ("VIN", "VBAT", "V+") or token.startswith("VREF"):
            return True
    return False


def is_ground_net(name) -> bool:
    upper = str(name or "").upper()
    if not upper:
        return False
    if upper in ("0V", "VSS", "GND"):
        return True
    return any(token.endswith("GND") or token == "VSS" for token in _tokens(upper))


def is_capacitor(designator) -> bool:
    return bool(re.match(r"^C\d", str(designator or "").upper()))


_IC_RE = re.compile(r"^(?:U|IC)\d+$")
_CONNECTOR_RE = re.compile(r"^(?:J|CN|CON)\d+$")


def _source(facts) -> str:
    files = facts["project"].get("pcb_files") or ["pcb"]
    return files[0]


def _component_index(facts) -> dict:
    return {c["designator"]: c for c in facts["components"]}


def _pin_label(entry) -> str:
    return f"{entry['designator']}.{entry.get('pin') or '?'}({entry['pad']})"


def _pin_evidence(facts, entry, net=None) -> dict:
    net_text = net if net is not None else entry.get("net")
    return {
        "source": _source(facts),
        "locator": (
            f"位号 {entry['designator']} / 焊盘 {entry['pad']} / "
            f"引脚 {entry.get('pin') or '?'} / 网络 {net_text or '(未连接)'}"
        ),
        "excerpt": (
            f"PAD_NET designator={entry['designator']} pad={entry['pad']} "
            f"pin={entry.get('pin') or '?'} net={net_text or ''}"
        ),
    }


def rule_supply_decoupling(facts) -> list:
    index = _component_index(facts)
    by_net = {}
    for comp in facts["components"]:
        for pin in comp["pins"]:
            net = pin.get("net")
            if not net or is_ground_net(net) or not is_supply_pin(pin.get("pin")):
                continue
            by_net.setdefault(net, []).append({**pin, "designator": comp["designator"]})

    hits = []
    for net in sorted(by_net):
        pins = sorted(by_net[net], key=lambda p: _pin_label(p))
        has_cap = False
        for comp in facts["components"]:
            if not is_capacitor(comp["designator"]):
                continue
            pin_nets = {p.get("net") for p in comp["pins"] if p.get("net")}
            if net in pin_nets and any(is_ground_net(n) for n in pin_nets):
                has_cap = True
                break
        if has_cap:
            continue
        listed = ", ".join(_pin_label(p) for p in pins)
        hits.append(
            {
                "rule": "R-001",
                "cls": "FC-P05",
                "severity": "P1",
                "channel": "deterministic",
                "claim": f"供电网络 {net} 未发现任一电容连接在该网络与地之间（涉及引脚：{listed}）",
                "impact": (
                    "该供电轨缺少本地储能与高频回流路径，负载瞬变与外部噪声会直接作用在器件供电引脚上。"
                ),
                "verify": "对照器件手册去耦要求核对该轨的容值与数量；上电后测量该轨纹波与负载瞬变响应。",
                "evidence": [_pin_evidence(facts, p) for p in pins],
                "unknowns": [
                    {
                        "missing": f"手册对 {net} 供电轨的去耦容值/数量要求",
                        "how_to_get": "查阅相关器件手册的应用信息与推荐去耦网络",
                    }
                ],
            }
        )
    return hits


_CONTROL_TOKENS = {
    "EN", "ENABLE", "ON", "OFF", "RESET", "NRST", "RST", "MR",
    "BOOT", "BOOT0", "CT", "DELAY", "SS", "SHDN", "WDI",
    "POK", "PGOOD", "PG", "FAULT", "CE", "CS",
}


def rule_floating_control_pin(facts) -> list:
    hits = []
    for comp in facts["components"]:
        for pin in comp["pins"]:
            if pin.get("net"):
                continue
            if not set(_tokens(pin.get("pin"))) & _CONTROL_TOKENS:
                continue
            device = comp.get("device") or "未知器件"
            hits.append(
                {
                    "rule": "R-002",
                    "cls": "FC-P03",
                    "severity": "P2",
                    "channel": "inferred",
                    "claim": (
                        f"待验证：控制/延时类引脚 {comp['designator']}.{pin.get('pin')}"
                        f"（焊盘 {pin['pad']}）未连接任何网络，其悬空是否为器件允许的默认配置"
                    ),
                    "impact": (
                        "若器件要求该引脚经电容/电阻配置或固定电平，悬空会使延时、软启动或使能状态不确定。"
                    ),
                    "verify": (
                        f"查阅 {comp['designator']}（{device}）手册中 {pin.get('pin')} 引脚说明："
                        "确认悬空对应的默认行为；若手册要求外接元件，补接后复检。"
                    ),
                    "evidence": [_pin_evidence(facts, {**pin, "designator": comp["designator"]}, net="")],
                    "unknowns": [
                        {
                            "missing": (
                                f"{comp['designator']}（{device}）手册中 {pin.get('pin')} 引脚悬空时的行为定义"
                            ),
                            "how_to_get": "器件手册引脚功能表与应用信息",
                        }
                    ],
                }
            )
    return hits


def rule_connector_direct_to_ic(facts) -> list:
    hits = []
    for net in sorted(facts["nets"]):
        pins = facts["nets"][net]
        if is_ground_net(net):
            continue
        if any(is_supply_pin(p.get("pin")) for p in pins):
            continue
        connectors = [p for p in pins if _CONNECTOR_RE.match(str(p["designator"]).upper())]
        ics = [p for p in pins if _IC_RE.match(str(p["designator"]).upper())]
        if not connectors or not ics:
            continue
        for conn in connectors:
            for ic in ics:
                hits.append(
                    {
                    "rule": "R-003",
                    "cls": "FC-I07",
                        "severity": "P2",
                        "channel": "deterministic",
                        "claim": (
                            f"外部连接器 {conn['designator']} 焊盘 {conn['pad']} 与 "
                            f"{ic['designator']}.{ic.get('pin')}（焊盘 {ic['pad']}）经网络 {net} 直连，"
                            "路径上没有串联器件"
                        ),
                        "impact": (
                            "外部线缆或人体引入的瞬态与静电会沿该网络直接到达器件引脚；"
                            "无串联阻尼时信号边沿与振铃也直接作用于引脚。"
                        ),
                        "verify": (
                            "确认该接口是否需要串联电阻或 ESD 保护；结合线缆长度与外露程度，"
                            "核对器件手册的引脚绝对最大额定值。"
                        ),
                        "evidence": [_pin_evidence(facts, conn, net=net), _pin_evidence(facts, ic, net=net)],
                        "unknowns": [
                            {
                                "missing": "接口外露程度、线缆长度与器件引脚绝对最大额定值",
                                "how_to_get": "接口规格说明 + 器件手册 Absolute Maximum Ratings",
                            }
                        ],
                    }
                )
    return hits


def run_rules(facts) -> tuple:
    """Return (rule_runs, hits, loose_unknowns)."""
    functions = {spec.id: globals()[spec.func] for spec in RULES}
    runs = []
    hits = []
    loose = []
    for spec in RULES:
        rule_hits = functions[spec.id](facts)
        hits.extend(rule_hits)
        runs.append(
            {
                "rule": spec.id,
                "class": spec.cls,
                "title": spec.title,
                "findings": len(rule_hits),
            }
        )
        loose.extend(RULE_UNKNOWNS.get(spec.id, []))
    return runs, hits, loose
