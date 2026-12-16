"""Deterministic review rules (v0.4).

A rule reads only the facts produced by ``bdrc.eprj3`` plus optional
design-intent parameters (``--params``) and returns ``(hits, unknowns)``.
Rules never read project files directly and never infer datasheet values.

Severity / channel model:
- deterministic: the rule computed the stated fact from project records.
- inferred: the stated claim is a hypothesis and starts with "待验证".
- INFO findings are observations that do not by themselves require action.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .eprj3 import natural_key


@dataclass(frozen=True)
class RuleSpec:
    id: str
    cls: str
    title: str
    func: str


RULES = (
    RuleSpec("R-001", "FC-P05", "供电网络上没有跨接至地的电容", "rule_supply_decoupling"),
    RuleSpec("R-002", "FC-P03", "控制/延时类引脚未连接网络", "rule_floating_control_pin"),
    RuleSpec("R-003", "FC-I07", "外部连接器引脚直连 IC（网络内无其他器件）", "rule_connector_direct_to_ic"),
    RuleSpec("R-004", "FC-I04", "声明的上拉网络缺少电阻支路或等效阻值越界", "rule_pullup_network"),
)

RULE_UNKNOWNS = {
    "R-001": [
        {
            "about": "R-001",
            "missing": "各供电轨的器件手册去耦容值/数量要求（当前仅核对跨接电容存在性）",
            "how_to_get": "查阅器件手册推荐去耦网络与容值，核对对应 C 位号取值",
        }
    ],
    "R-002": [],
    "R-003": [],
    "R-004": [],
}


def _tokens(name) -> list:
    if not name:
        return []
    return [part for part in re.split(r"[^A-Za-z0-9]+", str(name).upper()) if part]


def is_supply_pin(name) -> bool:
    """Supply-style pin names. VREF* is deliberately excluded: reference pins
    are not interchangeable with supply pins across devices."""
    if str(name or "").strip().upper() == "V+":
        return True
    for token in _tokens(name):
        if token.endswith(("VDD", "VCC")) or token.startswith(("VDD", "VCC")):
            return True
        if token in ("VIN", "VBAT", "VBUS"):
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


def is_resistor(designator) -> bool:
    return bool(re.match(r"^R\d", str(designator or "").upper()))


_IC_RE = re.compile(r"^(?:U|IC)\d+$")
_CONNECTOR_RE = re.compile(r"^(?:J|CN|CON)\d+$")

_RES_RKM = re.compile(r"^(\d+)([RrKkM])(\d+)$")
_RES_PLAIN = re.compile(r"^(\d+(?:\.\d+)?)([RrKkM]?)$")
_RES_MULT = {"": 1.0, "R": 1.0, "r": 1.0, "K": 1e3, "k": 1e3, "M": 1e6}


def parse_resistance(value):
    """Parse resistor Value strings such as '10kΩ', '4.7k', '4k7', '0Ω'.

    Returns ohms as float, or None when the string is not a resistance.
    """
    if value is None:
        return None
    text = str(value).strip().replace(" ", "").replace("Ω", "").replace("Ω", "")
    if not text:
        return None
    match = _RES_RKM.match(text)
    if match:
        return float(f"{match.group(1)}.{match.group(3)}") * _RES_MULT[match.group(2)]
    match = _RES_PLAIN.match(text)
    if not match:
        return None
    return float(match.group(1)) * _RES_MULT[match.group(2)]


def _format_ohms(value: float) -> str:
    if value >= 1e6:
        return f"{value / 1e6:g}MΩ"
    if value >= 1e3:
        return f"{value / 1e3:g}kΩ"
    return f"{value:g}Ω"


def _source(facts) -> str:
    files = facts["project"].get("pcb_files") or ["pcb"]
    return files[0]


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


def rule_supply_decoupling(facts, params=None):
    """A supply net with no capacitor bridging that net and a ground net."""
    by_net = {}
    for comp in facts["components"]:
        for pin in comp["pins"]:
            net = pin.get("net")
            if not net or is_ground_net(net) or not is_supply_pin(pin.get("pin")):
                continue
            by_net.setdefault(net, []).append({**pin, "designator": comp["designator"]})

    hits = []
    for net in sorted(by_net):
        pins = sorted(by_net[net], key=_pin_label)
        bridged = False
        for comp in facts["components"]:
            if not is_capacitor(comp["designator"]):
                continue
            pin_nets = {p.get("net") for p in comp["pins"] if p.get("net")}
            if net in pin_nets and any(is_ground_net(n) for n in pin_nets):
                bridged = True
                break
        if bridged:
            continue
        listed = ", ".join(_pin_label(p) for p in pins)
        hits.append(
            {
                "rule": "R-001",
                "cls": "FC-P05",
                "severity": "P2",
                "channel": "deterministic",
                "claim": f"供电网络 {net} 上未见任一电容跨接至地（涉及引脚：{listed}）",
                "impact": (
                    "该供电轨缺少本地储能与高频回流路径，负载瞬变与外部噪声会直接作用在器件供电引脚上。"
                ),
                "verify": "对照器件手册去耦要求核对该轨的容值与数量；上电后测量该轨纹波与负载瞬变响应。",
                "evidence": [_pin_evidence(facts, p, net=net) for p in pins],
                "unknowns": [
                    {
                        "missing": f"手册对 {net} 供电轨的去耦容值/数量要求",
                        "how_to_get": "查阅相关器件手册的应用信息与推荐去耦网络",
                    }
                ],
            }
        )
    return hits, []


# Control/timing INPUT pins whose floating state changes behaviour.
# Status outputs (PG, PGOOD, POK, FAULT) are excluded: leaving them open is normal.
_CONTROL_TOKENS = {
    "EN", "ENABLE", "ON", "OFF", "RESET", "NRST", "RST", "MR",
    "BOOT", "BOOT0", "CT", "DELAY", "SS", "SHDN", "WDI", "CE", "CS",
}


def rule_floating_control_pin(facts, params=None):
    """Control/timing pins whose pad net is explicitly empty in the netlist."""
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
                        f"（焊盘 {pin['pad']}）所在焊盘未连接任何网络，是否允许悬空需查手册"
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
    return hits, []


def rule_connector_direct_to_ic(facts, params=None):
    """Connector pins and IC pins alone on a signal net, grouped per connector."""
    grouped = {}
    for net in sorted(facts["nets"]):
        pins = facts["nets"][net]
        if is_ground_net(net):
            continue
        if any(is_supply_pin(p.get("pin")) for p in pins):
            continue
        conns = [p for p in pins if _CONNECTOR_RE.match(str(p["designator"]).upper())]
        ics = [p for p in pins if _IC_RE.match(str(p["designator"]).upper())]
        if not conns or not ics:
            continue
        if len(conns) + len(ics) != len(pins):
            continue  # another part (resistor, capacitor, protection device, ...) is on this net
        for conn in conns:
            bucket = grouped.setdefault(
                conn["designator"], {"pairs": [], "seen": set(), "evidence": [], "ev_seen": set()}
            )
            for ic in ics:
                key = (net, conn["pad"], ic["designator"], ic["pad"])
                if key in bucket["seen"]:
                    continue
                bucket["seen"].add(key)
                bucket["pairs"].append((net, conn, ic))
                for entry in (conn, ic):
                    ref = _pin_evidence(facts, entry, net=net)
                    spot = (ref["source"], ref["locator"])
                    if spot not in bucket["ev_seen"]:
                        bucket["ev_seen"].add(spot)
                        bucket["evidence"].append(ref)

    hits = []
    for designator in sorted(grouped, key=natural_key):
        bucket = grouped[designator]
        pairs = bucket["pairs"]
        pads = sorted({conn["pad"] for _, conn, _ in pairs}, key=natural_key)
        items = [
            f"{conn['pad']}→{ic['designator']}.{ic.get('pin') or '?'}（{net}）"
            for net, conn, ic in pairs
        ]
        hits.append(
            {
                "rule": "R-003",
                "cls": "FC-I07",
                "severity": "INFO",
                "channel": "deterministic",
                "claim": (
                    f"连接器 {designator} 的 {len(pads)} 个引脚与器件引脚同处一个网络直连，"
                    f"且这些网络内没有其他器件：{'; '.join(items)}"
                ),
                "impact": (
                    "外露接口的瞬态与信号边沿沿该网络直接作用于所列器件引脚；"
                    "若所列器件本身是 ESD/保护器件，则属于保护路径。"
                ),
                "verify": (
                    "确认所列器件类型（保护器件或功能 IC）与接口外露程度：若为功能 IC 直连，"
                    "评估串联电阻或 ESD 方案，并核对其引脚绝对最大额定值。"
                ),
                "evidence": bucket["evidence"],
                "unknowns": [
                    {
                        "missing": "所列器件类型（是否 ESD/保护器件）、接口外露程度与引脚绝对最大额定值",
                        "how_to_get": "器件手册应用信息 + 接口规格说明",
                    }
                ],
            }
        )
    return hits, []


def rule_pullup_network(facts, params=None):
    """Declared pull-up nets: resistor branch to the rail must exist and the
    parallel equivalent must stay inside the declared ohm window."""
    specs = (params or {}).get("pullups") or []
    hits = []
    unknowns = []
    net_members = facts.get("nets") or {}

    for spec in specs:
        if not isinstance(spec, dict):
            unknowns.append(
                {
                    "missing": f"pullups 条目格式错误：{spec!r}",
                    "how_to_get": "每个条目应为 {\"net\": ..., \"rail\": ...}",
                }
            )
            continue
        net = spec.get("net")
        rail = spec.get("rail")
        if not net or not rail:
            unknowns.append(
                {
                    "missing": f"pullups 条目缺少 net 或 rail：{spec!r}",
                    "how_to_get": "补齐 net 与 rail 字段后重跑",
                }
            )
            continue
        if net not in net_members:
            unknowns.append(
                {
                    "missing": f"声明的上拉网络 {net} 不在网表中",
                    "how_to_get": "核对网络名拼写，或确认该网络在 PCB 中是否已连接",
                }
            )
            continue

        branches = []
        for comp in facts["components"]:
            if not is_resistor(comp["designator"]):
                continue
            pin_nets = {p.get("net") for p in comp["pins"] if p.get("net")}
            if net in pin_nets and rail in pin_nets:
                branches.append(comp)

        members = sorted(
            net_members[net], key=lambda p: (natural_key(p["designator"]), natural_key(p["pad"]))
        )
        if not branches:
            listed = ", ".join(_pin_label(m) for m in members)
            hits.append(
                {
                    "rule": "R-004",
                    "cls": "FC-I04",
                    "severity": "P1",
                    "channel": "deterministic",
                    "claim": f"已声明的上拉网络 {net} 未找到连接至 {rail} 的电阻支路（网络成员：{listed}）",
                    "impact": "开漏或需要确定高电平的信号缺少上拉时，空闲与释放状态下电平不确定。",
                    "verify": f"确认 {net} 是否需要上拉至 {rail}；若需要，补接上拉电阻并复检。",
                    "evidence": [_pin_evidence(facts, {**m, "designator": m["designator"]}, net=net) for m in members],
                    "unknowns": [],
                }
            )
            continue

        parsed = []
        bad = []
        for comp in branches:
            ohms = parse_resistance(comp.get("value"))
            if ohms is None:
                bad.append(comp)
            else:
                parsed.append((comp, ohms))
        if bad:
            detail = ", ".join(f"{b['designator']}={b.get('value')!r}" for b in bad)
            unknowns.append(
                {
                    "missing": f"上拉电阻阻值无法解析：{detail}",
                    "how_to_get": "核对工程中电阻 Value，或改写为可解析形式（如 4.7kΩ）",
                }
            )
        lo = spec.get("min_ohm")
        hi = spec.get("max_ohm")
        if len(parsed) == len(branches) and (lo is not None or hi is not None):
            if any(ohms <= 0 for _, ohms in parsed):
                unknowns.append(
                    {
                        "missing": f"上拉网络 {net} 的电阻阻值为 0Ω，无法计算等效阻值",
                        "how_to_get": "核对上拉电阻取值",
                    }
                )
            else:
                equiv = 1.0 / sum(1.0 / ohms for _, ohms in parsed)
                low_bad = lo is not None and equiv < float(lo)
                high_bad = hi is not None and equiv > float(hi)
                if low_bad or high_bad:
                    window = f"[{_format_ohms(float(lo)) if lo is not None else '—'}, " \
                             f"{_format_ohms(float(hi)) if hi is not None else '—'}]"
                    detail = ", ".join(f"{c['designator']}={c.get('value')}" for c, _ in parsed)
                    evidence = []
                    seen = set()
                    for comp, _ in parsed:
                        for pin in comp["pins"]:
                            pnet = pin.get("net")
                            if pnet not in (net, rail):
                                continue
                            ref = _pin_evidence(facts, {**pin, "designator": comp["designator"]}, net=pnet)
                            key = (ref["source"], ref["locator"])
                            if key not in seen:
                                seen.add(key)
                                evidence.append(ref)
                    hits.append(
                        {
                            "rule": "R-004",
                            "cls": "FC-I04",
                            "severity": "P2",
                            "channel": "deterministic",
                            "claim": (
                                f"上拉网络 {net} 至 {rail} 的等效阻值 {_format_ohms(equiv)} "
                                f"超出声明范围 {window}（支路：{detail}）"
                            ),
                            "impact": "等效上拉过弱会拖慢上升沿并降低抗扰，过强会增大灌电流。",
                            "verify": "根据总线速率与器件灌电流能力核算合适阻值，调整后复检。",
                            "evidence": evidence,
                            "unknowns": [],
                        }
                    )
    return hits, unknowns


def run_rules(facts, params=None):
    """Return (rule_runs, hits, loose_unknowns)."""
    functions = {spec.id: globals()[spec.func] for spec in RULES}
    runs = []
    hits = []
    loose = []
    params = params or {}
    for spec in RULES:
        rule_hits, rule_unknowns = functions[spec.id](facts, params)
        hits.extend(rule_hits)
        runs.append(
            {
                "rule": spec.id,
                "class": spec.cls,
                "title": spec.title,
                "findings": len(rule_hits),
            }
        )
        loose.extend(rule_unknowns)
        loose.extend(RULE_UNKNOWNS.get(spec.id, []))
    if not params.get("pullups"):
        loose.append(
            {
                "about": "R-004",
                "missing": "未提供设计意图参数 pullups，上拉规则无输入",
                "how_to_get": "通过 --params 文件声明需要上拉的网络与目标电源轨",
            }
        )
    return runs, hits, loose
