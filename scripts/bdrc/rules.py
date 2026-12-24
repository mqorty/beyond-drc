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

import math
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from fractions import Fraction

from .eprj3 import natural_key
from .origins import normalize_declared_origins
from .interval import EPS, compare_upper, normalize
from .routing import (
    reference_plane_configured,
    rule_diff_pair_routing,
    rule_high_speed_routing,
    rule_reference_plane,
)
from .topology import (
    length_groups_configured,
    rule_length_group,
    rule_routing_topology,
    topology_configured,
)
from .meander import meander_configured, rule_meander_quality
from .corner import corner_amplitude_configured, rule_corner_amplitude


@dataclass(frozen=True)
class RuleSpec:
    id: str
    cls: str
    title: str
    func: str


RULES = (
    RuleSpec("R-001", "FC-P05", "供电网络上没有跨接至地的电容", "rule_supply_decoupling"),
    RuleSpec("R-002", "FC-P03", "控制类命名候选引脚孤立（空网络或单引脚网络）", "rule_floating_control_pin"),
    RuleSpec("R-003", "FC-I07", "连接器位号与 IC 位号同网且无其他位号", "rule_connector_direct_to_ic"),
    RuleSpec("R-004", "FC-I04", "声明的上拉网络缺少电阻支路或等效阻值越界", "rule_pullup_network"),
    RuleSpec("R-005", "FC-I01", "引脚电压区间超过手册绝对最大额定", "rule_abs_max_voltage"),
    RuleSpec("R-006", "FC-I01", "引脚相对供电轨偏移超过手册允许值", "rule_relative_supply_limit"),
    RuleSpec("R-007", "FC-P02", "断电钳位注入电流区间超过引脚允许值", "rule_backfeed_injection"),
    RuleSpec("R-008", "FC-P02", "已上电轨到断电轨存在模型化反灌路径", "rule_backfeed_path"),
    RuleSpec("R-009", "FC-P07", "声明上电顺序不满足最小间隔", "rule_power_sequence"),
    RuleSpec("R-010", "FC-P07", "声明的 PG→EN 硬件互锁缺失或连接不符", "rule_enable_interlock"),
    RuleSpec("R-011", "FC-P07", "RC 复位释放时间估算超出声明范围", "rule_rc_reset_release"),
    RuleSpec("R-012", "FC-P04", "TVS 参数与正常电压/允许瞬态不匹配", "rule_tvs_protection"),
    RuleSpec("R-013", "FC-P04", "保险丝串联路径/额定电压/分断能力不满足声明", "rule_fuse_protection"),
    RuleSpec("R-014", "FC-P01", "电源轨负载预算超出降额后输出能力", "rule_power_budget"),
    RuleSpec("R-015", "FC-G01", "去耦电容焊盘到目标引脚距离超出声明阈值", "rule_decap_distance"),
    RuleSpec("R-016", "FC-G02", "散热焊盘区域内同网络过孔数少于声明要求", "rule_thermal_vias"),
    RuleSpec("R-017", "FC-G03", "禁布区内存在被禁止的走线/过孔/覆铜/器件", "rule_keepout_clearance"),
    RuleSpec("R-018", "FC-I08", "同一网络焊盘在铜层上未连通（开路/断开铜岛）", "rule_copper_open"),
    RuleSpec("R-019", "FC-G04", "差分对走线不同层/长度差/过孔/线宽/耦合比例不满足声明", "rule_diff_pair_routing"),
    RuleSpec("R-020", "FC-G05", "高速网走线长度/过孔/层/线宽不满足声明", "rule_high_speed_routing"),
    RuleSpec("R-021", "FC-G06", "高速/差分走线下方参考平面存在超过声明的缺口", "rule_reference_plane"),
    RuleSpec("R-022", "FC-G07", "高速/差分网存在超过声明的桩线/分支或违反点到点拓扑", "rule_routing_topology"),
    RuleSpec("R-023", "FC-G08", "等长组内走线长度差超过声明 max_delta_mm", "rule_length_group"),
    RuleSpec("R-024", "FC-G09", "等长绕线自耦合间距/耦合长度或与其它网络间距不满足声明", "rule_meander_quality"),
    RuleSpec("R-025", "FC-G10", "高速网拐角转折角/绕线幅度几何质量不满足声明", "rule_corner_amplitude"),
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
    "R-005": [],
    "R-006": [],
    "R-007": [],
    "R-008": [],
    "R-009": [],
    "R-010": [],
    "R-011": [],
    "R-012": [],
    "R-013": [],
    "R-014": [],
    "R-015": [],
    "R-016": [],
    "R-017": [],
    "R-018": [],
    "R-019": [
        {
            "about": "R-019",
            "missing": (
                "走线长度为铜中心线长度（不含过孔垂直段与焊盘内长度）；"
                "未计算介质传播延迟与实际差分阻抗（.eprj3 不含叠层/介质参数）"
            ),
            "how_to_get": "按叠层与介质参数（如 SI 工具）复核实测延迟与差分阻抗；本工具只判定声明阈值与几何量",
            "residual": True,
        }
    ],
    "R-020": [
        {
            "about": "R-020",
            "missing": (
                "长度按走线中心线计（不含过孔垂直段）；"
                "未计算实际特征阻抗、载流与端接（.eprj3 不含叠层/介质参数）"
            ),
            "how_to_get": "按叠层与介质参数复核阻抗；载流与端接按器件手册核对",
            "residual": True,
        }
    ],
    "R-025": [
        {
            "about": "R-025",
            "missing": (
                "拐角按相邻走线段方向夹角计算（合并共线连续段后；端点按 0.001mm 量化、角度容差 0.05°、T 节点切分；圆弧以 0.01mm 弦高采样折线逐段计入，"
                "未单独识别圆弧半径/倒角尺寸）；幅度按合并共线连续段后的同网 U 形相连支腿中心线距计算（仅走线，"
                "不含过孔/焊盘/覆铜；未做三维场求解）"
            ),
            "how_to_get": "结合 SI 工具与叠层参数复核拐角/幅度对阻抗与延时的影响；圆弧半径单独核对",
            "residual": True,
        }
    ],
    "R-024": [
        {
            "about": "R-024",
            "missing": (
                "绕线质量仅按走线中心线线段几何计算（同层夹角 ≤5° 的平行段、边缘间距与投影重叠长度；"
                "与其它网络取同层线段最小边缘间距），未建模拐角/圆弧、过孔/焊盘、覆铜与三维耦合；"
                "自耦合累计长度为成对重叠长度之和"
            ),
            "how_to_get": "结合 SI 工具与叠层参数复核；45°/圆弧拐角、过孔残桩与覆铜参考另行核对",
            "residual": True,
        }
    ],
    "R-022": [
        {
            "about": "R-022",
            "missing": (
                "拓扑仅由走线中心线/端点、过孔与焊盘中心构建（端点容差 0.02mm），"
                "未建模焊盘内走线、器件内部连接与鼠线；桩线长度为铜中心线长度"
            ),
            "how_to_get": "结合原理图与实际走线复核分支/桩线；关键高速网建议点到点布线",
            "residual": True,
        }
    ],
    "R-023": [
        {
            "about": "R-023",
            "missing": (
                "等长仅按走线中心线总长比较（不含过孔垂直段），未折算叠层介质传播延迟与过孔延时；"
                "未核对组内拓扑（串联端接/分支）"
            ),
            "how_to_get": "按叠层与介质参数复核实际传播延迟差；必要时用 SI 工具核对组内匹配",
            "residual": True,
        }
    ],
    "R-021": [
        {
            "about": "R-021",
            "missing": (
                "参考平面仅按相邻层参考网络铜（覆铜填充/描边/走线/过孔/焊盘）沿走线中心线采样判定"
                "（步长 0.05mm），未建模叠层介质、阻抗与缝合孔效应"
            ),
            "how_to_get": "结合叠层与 SI 复核；对关键高速网补缝合孔/完整参考平面",
            "residual": True,
        }
    ],
}


def validate_params(params) -> None:
    """Validate the --params schema. Raises ValueError with a precise path."""
    from .schema import validate_params as _validate

    _validate(params)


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


_RES_MULT_FRACTION = {
    "": Fraction(1, 1),
    "R": Fraction(1, 1),
    "r": Fraction(1, 1),
    "K": Fraction(1000, 1),
    "k": Fraction(1000, 1),
    "M": Fraction(1000000, 1),
}


def parse_resistance_exact(value):
    """Parse a resistor Value string into an exact rational number of ohms.

    Decimal text is converted directly to ``Fraction`` (never via binary
    float), so ``4.02k`` and ``4k02`` are exactly 4020 Ω and compare equal to
    the decimal boundary ``4020``.  Returns None when not a resistance.
    """
    if value is None:
        return None
    text = str(value).strip().replace(" ", "").replace("Ω", "").replace("Ω", "")
    if not text:
        return None
    match = _RES_RKM.match(text)
    if match:
        integer, unit, frac = match.group(1), match.group(2), match.group(3)
        dec = Fraction(int(f"{integer}{frac}"), 10 ** len(frac))
        return dec * _RES_MULT_FRACTION[unit]
    match = _RES_PLAIN.match(text)
    if not match:
        return None
    number = Fraction(match.group(1))
    return number * _RES_MULT_FRACTION[match.group(2)]


def parse_resistance(value):
    """Parse resistor Value strings such as '10kΩ', '4.7k', '4k7', '0Ω'.

    Returns ohms as float, or None when the string is not a resistance.
    Callers that compare against a spec boundary should use
    :func:`parse_resistance_exact` to avoid binary rounding at the boundary.
    """
    exact = parse_resistance_exact(value)
    return None if exact is None else float(exact)


_CAP_RE = re.compile(r"^(\d+(?:\.\d+)?)([pnum])F?$", re.IGNORECASE)
_CAP_FARAD_RE = re.compile(r"^(\d+(?:\.\d+)?)F$", re.IGNORECASE)
_CAP_MULT = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3}


def parse_capacitance(value):
    """Parse capacitor Value strings with an explicit SI prefix or F suffix.

    Accepts '100nF', '100n', '4.7uF', '10µF', '100pF', '1F', '2F'.
    Bare numeric strings such as '104' are rejected (could be an EIA code or
    farads) so callers emit an unknown instead of silently using 104 F.
    """
    if value is None:
        return None
    text = str(value).strip().replace(" ", "").replace("μ", "u").replace("µ", "u")
    if not text:
        return None
    match = _CAP_FARAD_RE.match(text)
    if match:
        return float(match.group(1))
    match = _CAP_RE.match(text)
    if not match:
        return None
    return float(match.group(1)) * _CAP_MULT[match.group(2).lower()]


def _format_ohms(value: float) -> str:
    if value >= 1e6:
        return f"{value / 1e6:g}MΩ"
    if value >= 1e3:
        return f"{value / 1e3:g}kΩ"
    return f"{value:g}Ω"


def _source(facts) -> str:
    files = facts["project"].get("pcb_files") or ["pcb"]
    return files[0]


def _explicit_dnp(comp) -> bool:
    raw = str((comp or {}).get("value") or "").strip().upper()
    return raw in ("DNP", "NC", "NF") or "不贴" in raw


def _value_conflict_designators(facts, field="value"):
    keys = set()
    for item in ((facts.get("project") or {}).get("value_conflicts") or []):
        if isinstance(item, dict) and item.get("field") == field and item.get("designator"):
            keys.add(str(item["designator"]))
    return keys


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
            if not is_capacitor(comp["designator"]) or _explicit_dnp(comp):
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
                    "按当前解析结果该供电轨未见跨接至地的电容，可能缺少所需去耦；"
                    "负载瞬变与噪声影响需结合器件手册与布局核对。"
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
    """Control/timing-named pins whose pad has no net or only a single-pin net.

    The keyword match is name-based; pin direction is not determined from the
    symbol table, so findings are hypotheses ("待验证"). Pins whose padNet
    field is missing from the record are skipped (unknown data).
    """
    hits, unknowns = [], []
    net_members = facts.get("nets") or {}
    for comp in facts["components"]:
        for pin in comp["pins"]:
            if pin.get("net_known", True) is False:
                if set(_tokens(pin.get("pin"))) & _CONTROL_TOKENS:
                    unknowns.append({
                        "missing": (
                            f"{comp['designator']}.{pin.get('pin')}（焊盘 {pin['pad']}）缺少 PAD_NET 网络字段，"
                            "无法判断控制引脚是否悬空"
                        ),
                        "how_to_get": "核对 PCB 该焊盘的 PAD_NET 记录并重新保存工程",
                    })
                continue
            net = pin.get("net")
            if net:
                members = net_members.get(net)
                if not isinstance(members, list) or len(members) > 1:
                    continue
                state = f"所在网络 {net} 仅含该引脚"
            else:
                state = "所在焊盘未连接任何网络"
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
                        f"待验证：控制类名称候选引脚 {comp['designator']}.{pin.get('pin')}"
                        f"（焊盘 {pin['pad']}）{state}（引脚方向未判定），是否允许悬空需查手册"
                    ),
                    "impact": (
                        "若器件要求该引脚经电容/电阻配置或固定电平，悬空会使延时、软启动或使能状态不确定。"
                    ),
                    "verify": (
                        f"查阅 {comp['designator']}（{device}）手册中 {pin.get('pin')} 引脚说明："
                        "确认悬空对应的默认行为；若手册要求外接元件，补接后复检。"
                    ),
                    "evidence": [_pin_evidence(facts, {**pin, "designator": comp["designator"]}, net=net)],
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
                    f"连接器 {designator} 的 {len(pads)} 个引脚与 IC 位号引脚同处一个网络，"
                    f"且网络成员仅含连接器/IC 位号（未判定器件类型）：{'; '.join(items)}"
                ),
                "impact": (
                    "按位号前缀归类，所列位号可能是功能 IC 或保护器件；"
                    "若为功能 IC 直连，外露接口的瞬态与边沿会直接作用于其引脚（需核对绝对最大额定）。"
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


def _resistor_evidence(facts, comp, nets):
    refs = []
    value = comp.get("value")
    source_kind = comp.get("value_source") or "unknown"
    for pin in comp["pins"]:
        if pin.get("net") not in nets:
            continue
        refs.append(
            {
                "source": _source(facts),
                "locator": (
                    f"位号 {comp['designator']} / Value {value!r}（来源 {source_kind}） / "
                    f"焊盘 {pin['pad']} / 引脚 {pin.get('pin') or '?'} / 网络 {pin.get('net')}"
                ),
                "excerpt": (
                    f"PAD_NET designator={comp['designator']} pad={pin['pad']} "
                    f"value={value} value_source={source_kind} net={pin.get('net')}"
                ),
            }
        )
    return refs


def _params_evidence(params, index, net, rail, lo, hi):
    meta = (params or {}).get("_meta") or {}
    source = meta.get("path") or "params"
    excerpt = f"pullups[{index}] net={net} rail={rail}"
    if lo is not None:
        excerpt += f" min_ohm={lo}"
    if hi is not None:
        excerpt += f" max_ohm={hi}"
    digest = meta.get("sha256")
    if digest:
        excerpt += f" params_sha256={digest[:12]}…"
    return {
        "source": source,
        "locator": f"pullups[{index}]（net={net}, rail={rail}）",
        "excerpt": excerpt,
    }


def _parse_bound(value):
    if value is None:
        return None, None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, f"参数 {value!r} 不是数值"
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        return None, f"参数 {value!r} 不是正的有限数值"
    return Fraction(str(value)), None


def _resistor_value_state(comp):
    """Classify a resistor Value without collapsing distinct evidence gaps."""
    designator = comp.get("designator")
    raw = str(comp.get("value") or "").strip()
    upper = raw.upper()
    if (
        _explicit_dnp(comp)
        or upper in {"DNP", "NC", "NF", "DNS", "DNI", "NOT FITTED", "NOT-FITTED"}
        or any(token in raw for token in ("不贴", "未贴", "不装"))
    ):
        return "unpopulated", None, f"{designator} 标记 DNP/未贴装（装配状态未确认）"
    if upper in {"", "?", "???", "TBD", "TBC", "待定", "未知", "N/A", "NA", "XX", "XXK"}:
        return "unknown_value", None, f"{designator} 阻值未填写/标注为 {raw or '空白'}"
    ohms = parse_resistance_exact(comp.get("value"))
    if ohms is None:
        return "unparsable", None, f"{designator} 阻值 {raw!r} 无法解析"
    if ohms <= 0:
        return "zero", None, f"{designator} 阻值为 {raw!r}（0Ω/非正，属于直连而非标称上拉电阻）"
    return "ok", ohms, None


PULLUP_MAX_PATHS = 4096
PULLUP_MAX_STEPS = 200000
PULLUP_MAX_EDGES = 512


def _parse_observed_sources(from_text):
    """Parse ``_from`` produced by intent (e.g. ``R2 10kΩ、R3 10kΩ``)."""
    records = []
    if not isinstance(from_text, str):
        return records
    for token in re.split(r"[、,;，；]", from_text):
        token = token.strip()
        if not token:
            continue
        match = re.match(r"^([A-Za-z]+\d+)\s*(.*)$", token)
        if not match:
            continue
        designator = match.group(1)
        raw_value = match.group(2).strip()
        ohms = parse_resistance_exact(raw_value) if raw_value else None
        records.append({"designator": designator, "ohms": ohms, "text": token})
    return records


def _observed_drift_change(recorded_text, trusted):
    """Return (drift_kind, detail) when current branches differ from the
    observed source record; observed differences never declare a requirement."""
    records = _parse_observed_sources(recorded_text)
    if not records:
        return None
    current_terms = {}
    for branch in trusted:
        for designator, ohms in (branch.get("terms") or {}).items():
            current_terms[designator] = ohms
    recorded_names = {item["designator"] for item in records}
    current_names = set(current_terms)
    if recorded_names != current_names:
        recorded_text = "、".join(item["text"] for item in records)
        current_text = "、".join(branch["display"] for branch in trusted)
        return (
            "path_changed",
            f"工程观察差异（路径变化）：记录支路 {recorded_text}，当前支路 {current_text}"
            "（仅现状差异，不推导必须改回）",
        )
    changes = []
    for item in records:
        designator = item["designator"]
        recorded = item.get("ohms")
        current = current_terms.get(designator)
        if recorded is None or current is None:
            continue
        if recorded != current:
            changes.append(
                f"{designator} 记录 {_format_ohms(float(recorded))}，"
                f"当前 {_format_ohms(float(current))}"
            )
    if changes:
        return (
            "value_changed",
            "工程观察差异（阻值变化）：" + "；".join(changes)
            + "（仅现状差异，不推导必须改回）",
        )
    return None


def rule_pullup_network(facts, params=None):
    """Declared pull-up nets: resistor branch topology and equivalent range.

    Only ``origin=required`` entries can produce spec-conflict findings;
    ``origin=observed`` entries record current-board state (missing / value /
    path differences are observation drift, never a required omission).
    Branches are direct two-terminal resistors or series chains whose internal
    nets are private to exactly the two adjacent resistors.  All simple paths
    are enumerated iteratively with an explicit budget: when the budget is
    exhausted the entry becomes ``unverified`` with the reason and the paths
    found so far (the incomplete walk can never prove a branch is missing or
    that the equivalent resistance satisfies the range).  Only value conflicts
    and state problems on relevant paths lower trust; unrelated components in
    other resistor networks are left to the global project-level note.
    Exact rational arithmetic is used throughout.
    """
    specs = (params or {}).get("pullups") or []
    hits = []
    unknowns = []
    outcomes = []
    net_members = facts.get("nets") or {}
    required_targets = {
        (e.get("net"), e.get("rail"))
        for e in specs
        if isinstance(e, dict) and e.get("origin", "required") == "required"
    }
    for index, spec in enumerate(specs):
        origin = spec.get("origin", "required") if isinstance(spec, dict) else "required"
        if origin not in ("required", "observed"):
            origin = "required"
        spec_index = spec.get("_origin_index", index) if isinstance(spec, dict) else index
        outcome = {
            "section": "pullups",
            "index": spec_index,
            "net": spec.get("net") if isinstance(spec, dict) else None,
            "rail": spec.get("rail") if isinstance(spec, dict) else None,
            "origin": origin,
            "origin_basis": spec.get("_origin_basis") if isinstance(spec, dict) else None,
            "requirement_id": spec.get("_requirement_id") if isinstance(spec, dict) else None,
            "observation_id": spec.get("_observation_id") if isinstance(spec, dict) else None,
            "scope": (
                "branch_and_range"
                if isinstance(spec, dict)
                and (spec.get("min_ohm") is not None or spec.get("max_ohm") is not None)
                else "branch_only"
            ),
            "status": "satisfied",
            "detail": "",
            "drift_kind": None,
            "min_ohm": spec.get("min_ohm") if isinstance(spec, dict) else None,
            "max_ohm": spec.get("max_ohm") if isinstance(spec, dict) else None,
            "quote": spec.get("quote") if isinstance(spec, dict) else None,
            "source": spec.get("source") if isinstance(spec, dict) else None,
            "_from": spec.get("_from") if isinstance(spec, dict) else None,
            "paths": [],
            "evidence_refs": [],
            "link_key": {},
        }
        outcomes.append(outcome)
        link_key = {}
        if origin == "required" and outcome.get("requirement_id"):
            link_key["_requirement_id"] = outcome["requirement_id"]
        elif origin == "observed" and outcome.get("observation_id"):
            link_key["_observation_id"] = outcome["observation_id"]
        outcome["link_key"] = link_key

        def mark_unverified(message, _outcome=outcome):
            if _outcome["status"] not in ("violated", "drift"):
                _outcome["status"] = "unverified"
                _outcome["detail"] = message

        def mark_violated(message, _outcome=outcome):
            _outcome["status"] = "violated"
            _outcome["detail"] = message

        def add_unknown(message, how, _outcome=outcome):
            entry = {"missing": message, "how_to_get": how}
            entry.update(link_key)
            unknowns.append(entry)

        if not isinstance(spec, dict):
            message = f"pullups[{index}] 格式错误：{spec!r}"
            add_unknown(message, "每个条目应为 {\"net\": ..., \"rail\": ...}")
            mark_unverified(message)
            continue
        param_ref = _params_evidence(
            params, spec_index, spec.get("net") or "?",
            spec.get("rail") or "?", spec.get("min_ohm"), spec.get("max_ohm"),
        )
        outcome["evidence_refs"].append(param_ref)

        if spec.get("_requirement_conflict"):
            versions = spec.get("_requirement_versions") or []
            description = "；".join(
                f"{v.get('net')}→{v.get('rail')} "
                f"{v.get('min_ohm') if v.get('min_ohm') is not None else '—'}–"
                f"{v.get('max_ohm') if v.get('max_ohm') is not None else '—'}Ω"
                f" 原句「{v.get('quote')}」"
                for v in versions[:4]
            )
            message = (
                f"要求 ID {outcome.get('requirement_id')} 存在 {len(versions)} 个冲突版本："
                f"{description}；需用户裁定保留哪一版，本轮不判定满足/违规"
            )
            outcome["versions"] = versions
            add_unknown(message, "合并 requirements.json 中同一 id 的条目（或改用不同 id）后重新运行 intent --requirements")
            mark_unverified(message)
            continue

        net = spec.get("net")
        rail = spec.get("rail")
        if not net or not rail:
            message = f"pullups[{index}] 缺少 net 或 rail：{spec!r}"
            add_unknown(message, "补齐 net 与 rail 字段后重跑")
            mark_unverified(message)
            continue
        if net not in net_members:
            message = f"声明的上拉网络 {net} 不在网表中"
            if origin == "observed":
                drift = (
                    f"工程观察漂移：上次观察的上拉网络 {net} 本次不在网表中"
                    "（仅现状差异，不推导必须补件）"
                )
                outcome["status"] = "drift"
                outcome["drift_kind"] = "missing_branch"
                outcome["detail"] = drift
                if (net, rail) not in required_targets:
                    add_unknown(drift, "如该上拉是设计必须，请用 --requirements 声明独立要求；否则确认网络是否改名/删除")
            else:
                add_unknown(message, "核对网络名拼写，或确认该网络在 PCB 中是否已连接")
                mark_unverified(message)
            continue
        if rail not in net_members:
            message = f"声明的上拉电源轨 {rail} 不在网表中"
            if origin == "observed":
                drift = (
                    f"工程观察漂移：上次观察的上拉电源轨 {rail} 本次不在网表中"
                    "（仅现状差异，不推导必须补件）"
                )
                outcome["status"] = "drift"
                outcome["drift_kind"] = "missing_branch"
                outcome["detail"] = drift
                if (net, rail) not in required_targets:
                    add_unknown(drift, "如该上拉是设计必须，请用 --requirements 声明独立要求；否则确认网络是否改名/删除")
            else:
                add_unknown(message, f"核对 rail 拼写，或确认 {rail} 是否为本工程实际网络名")
                mark_unverified(message)
            continue
        if net == rail:
            message = f"上拉条目声明 net 与 rail 同名（{net!r}），无法核对到目标轨的独立支路"
            add_unknown(message, "rail 应为目标电源轨网络名，且不能与信号网络同名")
            mark_unverified(message)
            continue

        lo_raw = spec.get("min_ohm")
        hi_raw = spec.get("max_ohm")
        lo, lo_err = _parse_bound(lo_raw)
        hi, hi_err = _parse_bound(hi_raw)
        bounds_ok = True
        for err in (lo_err, hi_err):
            if err:
                bounds_ok = False
                message = f"上拉网络 {net} 的声明范围无效：{err}"
                add_unknown(message, "min_ohm / max_ohm 需为正的有限数值，且 min_ohm ≤ max_ohm")
                mark_unverified(message)
        if lo is not None and hi is not None and lo > hi:
            bounds_ok = False
            message = f"上拉网络 {net} 的声明范围无效：min_ohm={lo_raw} > max_ohm={hi_raw}"
            add_unknown(message, "修正 min_ohm / max_ohm 顺序后重跑")
            mark_unverified(message)

        # ---- relevant component graph (all resistor edges, trusted or not) ----
        trusted = []
        untrusted = []
        untrusted_seen = set()
        evidence_refs = outcome["evidence_refs"]

        def add_untrusted(message, comps=()):
            if message in untrusted_seen:
                return
            untrusted_seen.add(message)
            untrusted.append(message)
            for comp in comps:
                nets = {p.get("net") for p in comp.get("pins") or [] if p.get("net")}
                for ref in _resistor_evidence(facts, comp, nets):
                    if ref not in evidence_refs:
                        evidence_refs.append(ref)

        conflict_designators = _value_conflict_designators(facts, "value")
        two_terminal = []
        for comp in facts["components"]:
            if not is_resistor(comp["designator"]):
                continue
            pins = comp.get("pins") or []
            nets = sorted({p.get("net") for p in pins if p.get("net")}, key=natural_key)
            if len(pins) != 2 or len(nets) != 2:
                if net in nets and rail in nets:
                    kind = "多端器件" if len(pins) > 2 or len(nets) > 2 else "端子不完整器件"
                    add_untrusted(
                        f"{comp['designator']} 为{kind}（{len(pins)} 引脚/{len(nets)} 网络）且跨接 "
                        f"{net}/{rail}，未提供内部端子配对，不能确认导通",
                        [comp],
                    )
                continue
            two_terminal.append((comp, nets[0], nets[1]))

        adjacency = defaultdict(list)
        for comp, a, b in two_terminal:
            adjacency[a].append((b, comp))
            adjacency[b].append((a, comp))

        # ---- iterative complete path enumeration with explicit budget --------
        paths = []
        steps = 0
        truncated = False
        truncation_reason = ""
        stack = [(net, [], {net})]
        while stack:
            if truncated:
                break
            steps += 1
            if steps > PULLUP_MAX_STEPS:
                truncated = True
                truncation_reason = f"搜索步数超过上限（{PULLUP_MAX_STEPS}）"
                break
            node, path, visited = stack.pop()
            if node == rail:
                if path:
                    if len(paths) >= PULLUP_MAX_PATHS:
                        truncated = True
                        truncation_reason = f"路径数超过上限（{PULLUP_MAX_PATHS}）"
                        break
                    paths.append(list(path))
                continue
            for nxt, comp in adjacency.get(node, []):
                if nxt in visited:
                    continue
                if len(path) + 1 > PULLUP_MAX_EDGES:
                    truncated = True
                    truncation_reason = f"路径长度超过上限（{PULLUP_MAX_EDGES}）"
                    break
                stack.append((nxt, path + [(comp, node, nxt)], visited | {nxt}))

        for path in paths:
            designs = [comp["designator"] for comp, _, _ in path]
            internals = [to_node for _, _, to_node in path[:-1]]
            private = True
            branch_detail = ""
            for pos, mid in enumerate(internals):
                members = net_members.get(mid) or []
                adjacent = {designs[pos], designs[pos + 1]}
                member_designators = [m.get("designator") for m in members]
                if len(members) != 2 or set(member_designators) != adjacent:
                    private = False
                    shown = ", ".join(
                        f"{m.get('designator')}.{m.get('pad')}" for m in members[:6]
                    )
                    branch_detail = (
                        f"中间节点 {mid} 有分支/其它器件（成员：{shown or '无'}；"
                        f"无法确认仅由 {designs[pos]} 与 {designs[pos + 1]} 串联）"
                    )
                    break
            display = "+".join(designs)
            if not private:
                add_untrusted(
                    f"电阻串 {display}：{branch_detail}",
                    [comp for comp, _, _ in path],
                )
                continue
            path_ohms = Fraction(0, 1)
            terms = {}
            failures = []
            for comp, _, _ in path:
                designator = comp["designator"]
                if designator in conflict_designators:
                    failures.append(f"{designator} 在多页原理图中阻值/属性冲突，无法确定实际贴装值")
                    continue
                state, ohms, message = _resistor_value_state(comp)
                if state != "ok":
                    failures.append(f"{designator}：{message}")
                    continue
                path_ohms += ohms
                terms[designator] = ohms
            if failures:
                add_untrusted(
                    f"支路 {display} 无法计算：{'；'.join(failures[:3])}",
                    [comp for comp, _, _ in path],
                )
                continue
            if len(path) == 1:
                trusted.append(
                    {
                        "kind": "direct",
                        "components": designs,
                        "terms": terms,
                        "ohms": path_ohms,
                        "display": f"{designs[0]}={path[0][0].get('value')}",
                    }
                )
            else:
                trusted.append(
                    {
                        "kind": "series",
                        "components": designs,
                        "internal_nets": internals,
                        "terms": terms,
                        "ohms": path_ohms,
                        "display": f"{display}={_format_ohms(float(path_ohms))}（串联）",
                    }
                )
            for comp, _, _ in path:
                comp_nets = {p.get("net") for p in comp.get("pins") or [] if p.get("net")}
                for ref in _resistor_evidence(facts, comp, comp_nets):
                    if ref not in evidence_refs:
                        evidence_refs.append(ref)

        outcome["paths"] = [p["display"] for p in trusted]
        if truncated:
            detail = f"支路搜索未完成：{truncation_reason}"
            if trusted:
                detail += "；已找到可信路径：" + "、".join(p["display"] for p in trusted)
            if untrusted:
                detail += "；另见无法判定项：" + "；".join(untrusted[:2])
            detail += "（预算用尽时不能证明支路缺失，也不能用部分等效值判定满足/违规）"
            add_unknown(
                f"上拉网络 {net} 至 {rail}：{detail}",
                "简化上拉网络分块或人工核对全部并联/串联支路后复核",
            )
            mark_unverified(detail)
            continue
        if untrusted:
            detail = "无法确定支路状态：" + "；".join(untrusted[:4])
            if len(untrusted) > 4:
                detail += f" 等共 {len(untrusted)} 项"
            if trusted:
                detail += "；已识别可信路径：" + "、".join(p["display"] for p in trusted)
                detail += "（未计入等效值，避免遗漏不可信并联支路）"
            add_unknown(
                f"上拉网络 {net} 至 {rail}：{detail}",
                "确认多端器件内部连接/端子配对、DNP/TBD/0Ω 装配状态或清除分支后重核",
            )
            mark_unverified(detail)
            continue

        if not trusted:
            if origin == "observed":
                drift = (
                    f"工程观察漂移：上次在工程中见到 {net}→{rail} 的上拉支路，本次未找到对应电阻支路"
                    "（仅现状差异，不推导必须补件）"
                )
                outcome["status"] = "drift"
                outcome["drift_kind"] = "missing_branch"
                outcome["detail"] = drift
                if (net, rail) not in required_targets:
                    add_unknown(
                        drift,
                        "若该上拉是设计必须，请用 --requirements 声明独立要求；否则确认支路是否被有意删除",
                    )
                continue
            members = sorted(
                net_members[net],
                key=lambda p: (natural_key(p["designator"]), natural_key(p["pad"])),
            )
            listed = ", ".join(_pin_label(m) for m in members)
            claim = (
                f"已声明的上拉网络 {net} 未找到连接至 {rail} 的电阻支路"
                f"（按声明的设计意图；网络成员：{listed}）"
            )
            hit = {
                "rule": "R-004",
                "cls": "FC-I04",
                "severity": "P1",
                "channel": "deterministic",
                "claim": claim,
                "impact": "按声明的外部上拉要求，该网络缺少至目标轨的电阻支路；是否必需取决于设计意图与器件内部上拉。",
                "verify": f"确认 {net} 是否需要外部上拉至 {rail}；若需要，补接上拉电阻并复检。",
                "evidence": [
                    _pin_evidence(facts, {**m, "designator": m["designator"]}, net=net)
                    for m in members
                ]
                + [param_ref],
                "unknowns": [],
            }
            hit.update(link_key)
            hits.append(hit)
            mark_violated(claim)
            continue

        if len(trusted) == 1:
            equivalent = trusted[0]["ohms"]
        else:
            inverse = sum((Fraction(1, 1) / p["ohms"] for p in trusted), Fraction(0, 1))
            equivalent = Fraction(1, 1) / inverse if inverse else None
        if equivalent is None:
            message = f"上拉网络 {net} 的支路等效阻值无法计算"
            add_unknown(message, "核对支路阻值后重跑")
            mark_unverified(message)
            continue
        outcome["equivalent_ohm"] = float(equivalent)
        outcome["equivalent_display"] = _format_ohms(float(equivalent))
        paths_text = "、".join(p["display"] for p in trusted)

        if origin == "observed":
            drift_change = _observed_drift_change(outcome.get("_from"), trusted)
            if drift_change:
                drift_kind, drift_detail = drift_change
                outcome["status"] = "drift"
                outcome["drift_kind"] = drift_kind
                outcome["detail"] = drift_detail
                continue

        if not bounds_ok:
            continue
        if lo is not None or hi is not None:
            low_bad = lo is not None and equivalent < lo
            high_bad = hi is not None and equivalent > hi
            if low_bad or high_bad:
                window = (
                    f"[{_format_ohms(float(lo)) if lo is not None else '—'}, "
                    f"{_format_ohms(float(hi)) if hi is not None else '—'}]"
                )
                claim = (
                    f"上拉网络 {net} 至 {rail} 的等效阻值 {_format_ohms(float(equivalent))} "
                    f"超出声明范围 {window}（支路：{paths_text}）"
                )
                evidence = list(evidence_refs)
                hit = {
                    "rule": "R-004",
                    "cls": "FC-I04",
                    "severity": "P2",
                    "channel": "deterministic",
                    "claim": claim,
                    "impact": "按声明的范围，等效上拉偏弱会拖慢上升沿并降低抗扰，偏强会增大灌电流。",
                    "verify": "根据总线速率与器件灌电流能力核算合适阻值，调整后复检。",
                    "evidence": evidence,
                    "unknowns": [],
                }
                hit.update(link_key)
                hits.append(hit)
                mark_violated(claim)
            else:
                outcome["detail"] = (
                    f"支路存在（{paths_text}），等效阻值 {_format_ohms(float(equivalent))} "
                    f"在声明范围内"
                )
        else:
            outcome["detail"] = (
                f"仅核对支路存在（{paths_text}）；未声明阻值范围，不能判断取值是否合适"
            )

    facts.setdefault("_evaluations", {})["pullups"] = outcomes
    return hits, unknowns


def pullup_requirement_outcomes(facts):
    """Per-entry R-004 outcomes (see rule_pullup_network)."""
    return list((facts.get("_evaluations") or {}).get("pullups") or [])


# ---------------------------------------------------------------------------
# Engineering constraint rules (v0.7 P0):需要 --params 设计意图与/或 --datasheet
# 手册事实；缺数据时输出未知项，不做无参数猜测。
# ---------------------------------------------------------------------------


def _range_pair(value):
    return normalize(value)


def _number_range(value):
    """Scalar or interval -> (lo, hi) floats, or None."""
    return normalize(value)


def _ds_limit(fact, allow_unit=("V",), field="max"):
    """Return the conservative limit value of a datasheet fact, or None.

    A dict value must carry the semantic bound explicitly:
    - field="max": upper limit (abs max, clamping voltage, rated voltage ...)
    - field="min": lower rating bound
    For a symmetric ``{min: -5, max: 5}`` limit, callers handling magnitudes
    use ``_ds_magnitude`` instead.
    """
    value = fact.get("value")
    if isinstance(value, dict):
        value = value.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    if fact.get("unit") not in allow_unit:
        return None
    return number


def _ds_number(fact, allow_unit=("V",)):
    """Backward-compatible alias: upper (max) limit of a datasheet fact."""
    return _ds_limit(fact, allow_unit, field="max")


def _fact_kind(fact):
    return str((fact or {}).get("kind") or "unspecified").strip().lower()


def _fact_is_typical(fact):
    return _fact_kind(fact) in ("typical", "typ", "estimate")


def _fact_blockers(fact, allowed_conditions=()):
    """Reasons a fact cannot support a deterministic P0 (or P1 guarantee claim)."""
    if not isinstance(fact, dict):
        return ["事实缺失"]
    reasons = []
    kind = _fact_kind(fact)
    if kind == "typical":
        reasons.append("kind=typical 典型值")
    elif kind != "guaranteed":
        reasons.append(f"kind={kind} 非保证限值")
    condition = fact.get("condition")
    if isinstance(condition, dict):
        allowed = set(allowed_conditions)
        for key in sorted(condition):
            if key not in allowed:
                reasons.append(f"condition.{key} 无法离线核验")
    return reasons


def _apply_fact_quality(hit, facts_used, allowed_conditions=()):
    """Downgrade claims that rest on non-guaranteed / unverified facts.

    Only ``kind=guaranteed`` facts without unverified environmental conditions
    can support P0. Typical facts downgrade to P2 inferred; recommended /
    assumed / unspecified facts, or facts carrying unverified condition keys,
    downgrade P0 to P1 inferred (or keep P1/P2 inferred). The claim prefix
    states exactly which fact(s) prevented the stronger conclusion.
    """
    blockers = []
    typical_only = True
    for fact in facts_used:
        if not fact:
            continue
        reasons = _fact_blockers(fact, allowed_conditions)
        if not reasons:
            continue
        fid = fact.get("id") or "?"
        blockers.append(f"{fid}: {'/'.join(reasons)}")
        if not all(r.startswith("kind=typical") for r in reasons):
            typical_only = False
    if not blockers:
        return hit
    hit["channel"] = "inferred"
    if typical_only:
        hit["severity"] = "P2"
        note = f"待验证（依据典型值事实 {'; '.join(blockers)}）"
    else:
        if hit.get("severity") == "P0":
            hit["severity"] = "P1"
        note = f"待验证（依据非保证限值或未核验条件事实 {'; '.join(blockers)}）"
    claim = hit["claim"]
    if claim.startswith("待验证："):
        claim = claim[len("待验证："):]
    elif claim.startswith("待验证"):
        # strip up to the first colon if already annotated
        head, sep, tail = claim.partition("：")
        claim = tail if sep else claim
    hit["claim"] = note + "：" + claim
    return hit


def _is_passive_designator(designator):
    return bool(re.match(r"^(?:R|C|L|FB|TP|JP|F|D|Q|J|CN|CON|SW|Y|X|LED)\d", str(designator or "").upper()))


def _net_voltage_ranges(params):
    """Merged net voltage ranges; conflicting rails/signals entries are dropped."""
    ranges = {}
    conflicts = set()
    for key, field in (("signals", "high_v"), ("rails", "voltage_v")):
        section = (params or {}).get(key)
        if not isinstance(section, dict):
            continue
        for net, spec in section.items():
            if isinstance(spec, dict):
                pair = _range_pair(spec.get(field))
                if not pair:
                    continue
                if net in ranges and ranges[net] != pair:
                    conflicts.add(net)
                ranges[net] = pair
    for net in conflicts:
        ranges.pop(net, None)
    return ranges, sorted(conflicts)


def _param_evidence(params, locator, excerpt):
    meta = (params or {}).get("_meta") or {}
    return {
        "source": meta.get("path") or "params",
        "locator": locator,
        "excerpt": excerpt + (f" params_sha256={meta['sha256'][:12]}…" if meta.get("sha256") else ""),
    }


def _ds_evidence(fact, prop):
    source = fact.get("source") or {}
    return {
        "source": f"datasheet:{source.get('file', '?')}",
        "locator": f"{fact.get('id')} mpn={fact.get('mpn')} pin={fact.get('pin') or '-'} property={prop} page={source.get('page')}",
        "excerpt": f"{source.get('quote', '')} (revision={source.get('revision')}, sha256={str(source.get('sha256', ''))[:12]}…)",
    }


def _lookup_ds(facts, comp, pin, prop):
    from .datasheet import lookup

    mpn = comp.get("manufacturer_part")
    mpns = {mpn} if mpn else ({comp.get("device")} if comp.get("device") else set())
    return lookup(facts.get("_datasheet"), mpns, pin, prop)


def rule_abs_max_voltage(facts, params=None):
    """R-005: net voltage interval vs datasheet pin.abs_max_voltage."""
    ranges, range_conflicts = _net_voltage_ranges(params)
    hits, unknowns = [], []
    for net in range_conflicts:
        unknowns.append({
            "missing": f"网络 {net} 同时出现在 rails 与 signals 且电压区间不一致，无法确定应采用哪一声明",
            "how_to_get": "删除/统一 rails 与 signals 中重复的网络声明",
        })
    if not ranges:
        return hits, unknowns
    nets = facts.get("nets") or {}
    if nets:
        for net in sorted(ranges):
            if net not in nets:
                unknowns.append({
                    "missing": f"声明电压的网络 {net} 不在工程网表中，引脚绝对耐压未检查",
                    "how_to_get": f"核对 signals/rails 中的网络名 {net} 是否与工程网表一致",
                })
    for comp in facts["components"]:
        for pin in comp["pins"]:
            net = pin.get("net")
            if not net or net not in ranges:
                continue
            lo, hi = ranges[net]
            status, fact = _lookup_ds(facts, comp, pin["pad"], "pin.abs_max_voltage")
            if status == "missing":
                if _is_passive_designator(comp["designator"]):
                    continue  # do not flood unknowns for passives without an explicit fact
                unknowns.append({
                    "missing": f"{comp['designator']} 引脚 {pin.get('pin') or pin['pad']} 缺少 pin.abs_max_voltage 手册事实",
                    "how_to_get": "在 datasheet_facts.json 中补充该引脚的绝对最大电压及来源页码/原文",
                })
                continue
            if status == "conflict":
                unknowns.append({
                    "missing": f"{comp['designator']} 引脚 {pin.get('pin') or pin['pad']} 的 pin.abs_max_voltage 存在冲突事实",
                    "how_to_get": "确认适用型号/版本与条件后保留单条事实",
                })
                continue
            limit = _ds_limit(fact, ("V",), "max")
            if limit is None:
                unknowns.append({
                    "missing": f"手册事实 {fact.get('id')} 的 pin.abs_max_voltage 值/单位不可用",
                    "how_to_get": "确认单位为 V 且上限为数值（或 {max: ...}）",
                })
                continue
            ev = [_pin_evidence(facts, {**pin, "designator": comp["designator"]}, net=net),
                  _ds_evidence(fact, "pin.abs_max_voltage"),
                  _param_evidence(params, f"signals/rails[{net}].high_v", f"{net} 电压区间 [{lo}, {hi}] V")]
            if lo > limit + EPS:
                hit = {
                    "rule": "R-005", "cls": "FC-I01", "severity": "P0", "channel": "deterministic",
                    "claim": f"网络 {net} 电压区间下限 {lo}V 超过 {comp['designator']}.{pin.get('pin') or pin['pad']} 手册绝对最大 {limit}V（事实 {fact['id']}）",
                    "impact": "按声明电压区间与手册绝对最大额定，引脚处于越界区间。",
                    "verify": "核对声明电压与手册绝对最大额定（含条件）；必要时增加限幅/分压/换耐压器件。",
                    "evidence": ev, "unknowns": [],
                }
                hits.append(_apply_fact_quality(hit, [fact]))
            elif hi > limit + EPS:
                hits.append({
                    "rule": "R-005", "cls": "FC-I01", "severity": "P2", "channel": "inferred",
                    "claim": f"待验证：网络 {net} 电压区间上限 {hi}V 超过 {comp['designator']}.{pin.get('pin') or pin['pad']} 手册绝对最大 {limit}V，区间跨越限值",
                    "impact": "区间内部分工作点可能越界，是否发生取决于实际供电/负载条件。",
                    "verify": "确认最坏工作点电压是否达到上限；核对手册绝对最大额定条件。",
                    "evidence": ev, "unknowns": [],
                })
    return hits, unknowns


def rule_relative_supply_limit(facts, params=None):
    """R-006: signal voltage minus local supply against pin.max_offset_from_supply.

    The local supply is bound per signal pad when ``roles.<des>.supply_by_pad``
    provides a mapping, else per component via ``supply_pin`` / ``supply_net``,
    else only a single rail net on the component is used. Unbound multi-rail
    components, disconnected declared supplies and pin/net contradictions are
    abstained per rule semantics.
    """
    signals = {}
    rails = {}
    if isinstance((params or {}).get("signals"), dict):
        for k, v in params["signals"].items():
            if isinstance(v, dict):
                pair = _range_pair(v.get("high_v"))
                if pair:
                    signals[k] = pair
    if isinstance((params or {}).get("rails"), dict):
        for k, v in params["rails"].items():
            if isinstance(v, dict):
                pair = _range_pair(v.get("voltage_v"))
                if pair:
                    rails[k] = pair
    hits, unknowns = [], []
    if not signals or not rails:
        return hits, unknowns
    nets = facts.get("nets") or {}
    if nets:
        for net in sorted(signals):
            if net not in nets and net not in rails:
                unknowns.append({
                    "missing": f"声明信号网络 {net} 不在工程网表中，相对供电偏移未检查",
                    "how_to_get": f"核对 signals 中的网络名 {net} 是否与工程网表一致",
                })
    roles = (params or {}).get("roles") or {}
    for comp in facts["components"]:
        des = comp["designator"]
        role = roles.get(des) if isinstance(roles, dict) else None
        if not isinstance(role, dict):
            role = {}
        declared_supply = role.get("supply_net")
        declared_pin = role.get("supply_pin")
        by_pad = role.get("supply_by_pad") if isinstance(role.get("supply_by_pad"), dict) else {}
        global_supply = None
        binding_error = False
        if declared_pin is not None:
            matches = [
                p for p in comp["pins"]
                if str(p.get("pad")) == str(declared_pin)
                or str(p.get("pin") or "").upper() == str(declared_pin).upper()
            ]
            if len(matches) != 1:
                unknowns.append({
                    "missing": f"roles.{des}.supply_pin={declared_pin!r} 在 {des} 上匹配到 {len(matches)} 个引脚（需唯一）",
                    "how_to_get": "改用唯一焊盘号声明 roles.supply_pin",
                })
                binding_error = True
            else:
                pin_net = matches[0].get("net")
                if declared_supply is not None and declared_supply != pin_net:
                    unknowns.append({
                        "missing": f"roles.{des}.supply_pin={declared_pin!r} 实际网络 {pin_net!r} 与 supply_net={declared_supply!r} 矛盾",
                        "how_to_get": "核对 roles 中 supply_pin/supply_net 声明",
                    })
                    binding_error = True
                elif pin_net not in rails:
                    unknowns.append({
                        "missing": f"roles.{des}.supply_pin={declared_pin!r} 所在网络 {pin_net!r} 未在 params.rails 中声明电压",
                        "how_to_get": f"在 rails 中补充 {pin_net or '该引脚网络'} 的电压区间",
                    })
                    binding_error = True
                else:
                    global_supply = pin_net
        elif declared_supply is not None:
            if declared_supply not in rails:
                unknowns.append({
                    "missing": f"roles.{des}.supply_net={declared_supply!r} 未在 params.rails 中声明电压",
                    "how_to_get": "核对 roles.supply_net 与 rails 的电源轨名",
                })
                binding_error = True
            elif not any(p.get("net") == declared_supply for p in comp["pins"]):
                unknowns.append({
                    "missing": f"roles.{des}.supply_net={declared_supply!r} 但 {des} 没有任何引脚连接到该轨",
                    "how_to_get": "核对位号或供电轨声明",
                })
                binding_error = True
            else:
                global_supply = declared_supply
        if binding_error and not by_pad:
            continue
        candidate = sorted({p.get("net") for p in comp["pins"] if p.get("net") in rails})
        if not candidate and not by_pad and global_supply is None:
            signal_pins = [p for p in comp["pins"] if p.get("net") in signals]
            if signal_pins and not _is_passive_designator(des):
                unknowns.append({
                    "missing": (
                        f"{des} 的信号引脚 {[p.get('pin') or p.get('pad') for p in signal_pins]} 所在器件"
                        "未连接任何 params.rails 中声明的供电轨，无法确定相对供电偏移"
                    ),
                    "how_to_get": f"在 rails 中声明 {des} 实际供电网络，或在 roles.{des} 中用 supply_pin/supply_net/supply_by_pad 绑定",
                })
            continue
        for pin in comp["pins"]:
            net = pin.get("net")
            if not net or net not in signals:
                continue
            supply_net = None
            pad_key = str(pin.get("pad"))
            if pad_key in by_pad:
                supply_net = by_pad[pad_key]
                if supply_net not in rails:
                    unknowns.append({
                        "missing": f"roles.{des}.supply_by_pad[{pad_key}]={supply_net!r} 未在 params.rails 中声明电压",
                        "how_to_get": "核对 supply_by_pad 与 rails 的轨名",
                    })
                    continue
                if supply_net not in candidate:
                    unknowns.append({
                        "missing": (
                            f"roles.{des}.supply_by_pad[{pad_key}]={supply_net!r} 虽在 rails 中声明，"
                            f"但 {des} 没有任何引脚连接到该轨（实际连接声明轨：{candidate or '无'}）"
                        ),
                        "how_to_get": "核对 supply_by_pad 指向的参考供电轨与器件实际引脚连接",
                    })
                    continue
            elif global_supply is not None:
                supply_net = global_supply
            elif binding_error:
                continue
            elif len(candidate) == 1:
                supply_net = candidate[0]
            elif len(candidate) > 1:
                unknowns.append({
                    "missing": (
                        f"{des} 焊盘 {pad_key} 同时连接多个已声明电源轨 {candidate}，未绑定该信号所属供电域"
                        "（roles 未声明 supply_by_pad/supply_pin/supply_net）"
                    ),
                    "how_to_get": f"在 params.roles.{des}.supply_by_pad 中按焊盘绑定参考轨，或声明 supply_pin/supply_net",
                })
                continue
            else:
                continue
            if net == supply_net:
                continue
            rail_lo, rail_hi = rails[supply_net]
            sig_lo, sig_hi = signals[net]
            status, fact = _lookup_ds(facts, comp, pin["pad"], "pin.max_offset_from_supply")
            if status == "missing":
                if _is_passive_designator(des):
                    continue
                unknowns.append({
                    "missing": f"{des} 引脚 {pin.get('pin') or pin['pad']} 缺少 pin.max_offset_from_supply 手册事实",
                    "how_to_get": "在 datasheet_facts.json 中补充该引脚相对供电的允许偏移与来源",
                })
                continue
            if status == "conflict":
                unknowns.append({
                    "missing": f"{des} 引脚 {pin.get('pin') or pin['pad']} 的 pin.max_offset_from_supply 存在冲突事实",
                    "how_to_get": "确认适用条件后保留单条事实",
                })
                continue
            offset = _ds_limit(fact, ("V",), "max")
            if offset is None:
                unknowns.append({"missing": f"手册事实 {fact.get('id')} 偏移值/单位不可用", "how_to_get": "确认单位为 V 且上限为数值"})
                continue
            offset_min = sig_lo - rail_hi
            offset_max = sig_hi - rail_lo
            ev = [_pin_evidence(facts, {**pin, "designator": des}, net=net),
                  _ds_evidence(fact, "pin.max_offset_from_supply"),
                  _param_evidence(params, f"signals[{net}].high_v rails[{supply_net}].voltage_v",
                                  f"{net}={[sig_lo, sig_hi]}V，{supply_net}={[rail_lo, rail_hi]}V，偏移区间 [{offset_min:.3f},{offset_max:.3f}]V，允许偏移 {offset}V")]
            if offset_min > offset + EPS:
                hit = {
                    "rule": "R-006", "cls": "FC-I01", "severity": "P0", "channel": "deterministic",
                    "claim": (
                        f"信号 {net} 区间 [{sig_lo},{sig_hi}]V 相对供电 {supply_net} 区间 [{rail_lo},{rail_hi}]V 的偏移下限 "
                        f"{offset_min:.3f}V 超过 {des}.{pin.get('pin') or pin['pad']} 手册允许 {offset}V（事实 {fact['id']}）"
                    ),
                    "impact": "按声明电压区间的最坏组合，引脚相对本地供电的偏移仍超出手册允许值。",
                    "verify": "核对手册该引脚相对 VDD 的允许范围与电源时序；必要时加钳位或电平转换。",
                    "evidence": ev, "unknowns": [],
                }
                hits.append(_apply_fact_quality(hit, [fact], ("direction",)))
            elif offset_max > offset + EPS:
                hits.append({
                    "rule": "R-006", "cls": "FC-I01", "severity": "P2", "channel": "inferred",
                    "claim": (
                        f"待验证：信号 {net} 区间 [{sig_lo},{sig_hi}]V 相对供电 {supply_net} 区间 [{rail_lo},{rail_hi}]V 的偏移上限 "
                        f"{offset_max:.3f}V 超过 {des}.{pin.get('pin') or pin['pad']} 手册允许 {offset}V，区间跨越限值（事实 {fact['id']}）"
                    ),
                    "impact": "区间内部分工作点可能越界，是否发生取决于实际电压组合与时序。",
                    "verify": "核对最坏电压组合、上电时序与手册允许偏移条件。",
                    "evidence": ev, "unknowns": [],
                })
    return hits, unknowns


def _event_timing(timing, name):
    """Resolve an event timing interval from common key forms.

    Returns (pair, conflict). If multiple alias keys exist with different
    values the result is (None, True) so the rule abstains.
    """
    if not isinstance(timing, dict) or not isinstance(name, str):
        return None, False
    candidates = []
    for key in (name, f"{name}.valid_ms", f"{name}_valid_ms", f"{name}_ms"):
        if key in timing:
            raw = timing.get(key)
            if isinstance(raw, dict):
                spec = raw
                for sub in ("valid_ms", "time_ms", "delay_ms"):
                    if sub in spec:
                        pair = normalize(spec.get(sub))
                        if pair:
                            candidates.append(pair)
                lo = spec.get("min_ms", spec.get("min"))
                hi = spec.get("max_ms", spec.get("max"))
                if lo is not None and hi is not None:
                    pair = normalize([lo, hi])
                    if pair:
                        candidates.append(pair)
            else:
                pair = _range_pair(raw)
                if pair:
                    candidates.append(pair)
    if not candidates:
        return None, False
    if len(set(candidates)) > 1:
        return None, True
    return candidates[0], False


def rule_power_sequence(facts, params=None):
    """R-009: declared rail/event timing intervals vs sequence_requirements."""
    timing = (params or {}).get("timing")
    reqs = (params or {}).get("sequence_requirements")
    hits, unknowns = [], []
    if reqs is None or reqs == []:
        return hits, unknowns
    if not isinstance(reqs, list):
        return hits, [{
            "missing": "params.sequence_requirements 必须是数组",
            "how_to_get": "改为 [{first, second, min_delay_ms}] 数组",
        }]
    if not isinstance(timing, dict) or not timing:
        return hits, [{
            "missing": "声明了 sequence_requirements 但缺少 params.timing 事件时间区间，无法计算上电顺序间隔",
            "how_to_get": "在 params.timing 中为 first/second 事件提供 [min_ms, max_ms]（如 3V3.valid_ms）",
        }]
    for index, req in enumerate(reqs):
        if not isinstance(req, dict):
            unknowns.append({"missing": f"sequence_requirements[{index}] 格式错误", "how_to_get": "应含 first/second/min_delay_ms"})
            continue
        first, second, delay = req.get("first"), req.get("second"), req.get("min_delay_ms")
        if not first or not second or isinstance(delay, bool) or not isinstance(delay, (int, float)) or not math.isfinite(float(delay)):
            unknowns.append({"missing": f"sequence_requirements[{index}] 缺少 first/second/min_delay_ms", "how_to_get": "补齐字段后重跑"})
            continue
        if str(first).strip() == str(second).strip():
            unknowns.append({
                "missing": f"sequence_requirements[{index}] 的 first 与 second 为同一事件 {first!r}，无法计算有符号顺序间隔",
                "how_to_get": "分别声明先后两个不同事件名",
            })
            continue
        r1, c1 = _event_timing(timing, first)
        r2, c2 = _event_timing(timing, second)
        if c1 or c2:
            bad = [name for name, flag in ((first, c1), (second, c2)) if flag]
            unknowns.append({
                "missing": f"时序事件 {'/'.join(bad)} 的多个别名键给出了不同的时间区间，无法确定采用哪一个",
                "how_to_get": "删除重复别名，只保留一个事件时间声明",
            })
            continue
        if not r1 or not r2:
            missing_names = [name for name, pair in ((first, r1), (second, r2)) if not pair]
            unknowns.append({
                "missing": f"时序事件 {'/'.join(missing_names)} 缺少可解析的时间区间（params.timing 中未找到对应键）",
                "how_to_get": "在 params.timing 中提供事件名或 <事件>.valid_ms 的 [min_ms, max_ms] 区间",
            })
            continue
        gap_min = r2[0] - r1[1]
        gap_max = r2[1] - r1[0]
        ev = [_param_evidence(params, f"sequence_requirements[{index}] timings[{first}],[{second}]",
                              f"{first}=[{r1[0]},{r1[1]}]ms, {second}=[{r2[0]},{r2[1]}]ms, 间隔区间 [{gap_min:.3f},{gap_max:.3f}]ms, 要求 >= {delay}ms")]
        if gap_max < float(delay) - EPS:
            hits.append({
                "rule": "R-009", "cls": "FC-P07", "severity": "P1", "channel": "deterministic",
                "claim": f"声明时序 {first}→{second} 间隔区间 [{gap_min:.3f}, {gap_max:.3f}]ms 不满足最小间隔 {delay}ms",
                "impact": "按声明时间区间，上电/掉电顺序不满足要求，可能导致器件进入非预期状态。",
                "verify": "核对 EN/PG/RC 延时与电源建立时间；调整时序或电阻电容后复测。",
                "evidence": ev, "unknowns": [],
            })
        elif gap_min < float(delay) - EPS:
            hits.append({
                "rule": "R-009", "cls": "FC-P07", "severity": "P2", "channel": "inferred",
                "claim": f"待验证：声明时序 {first}→{second} 间隔下限 {gap_min:.3f}ms 小于要求 {delay}ms（上限 {gap_max:.3f}ms）",
                "impact": "最坏情况下可能不满足最小间隔，需结合器件容差确认。",
                "verify": "按容差计算最坏间隔并实测上电波形。",
                "evidence": ev, "unknowns": [],
            })
    return hits, unknowns


def _ds_magnitude_range_ma(fact):
    """Return (lo, hi) current magnitude in mA from a datasheet fact, or None."""
    if fact.get("unit") not in ("A", "mA"):
        return None
    value = fact.get("value")
    if isinstance(value, dict):
        values = [
            float(v)
            for k, v in value.items()
            if k in ("min", "max") and isinstance(v, (int, float)) and not isinstance(v, bool)
        ]
        if not values:
            return None
        lo, hi = min(values), max(values)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        lo = hi = float(value)
    else:
        return None
    if not (math.isfinite(lo) and math.isfinite(hi)) or lo < 0:
        return None
    scale = 1000.0 if fact.get("unit") == "A" else 1.0
    return lo * scale, hi * scale


def _power_domain_nets(facts, rail):
    """Nets DC-connected to ``rail`` through one or more series passives.

    Only explicitly DC-conducting two-terminal passives are traversed:
    inductors/ferrite beads and resistors with value <= 1 ohm (including 0 ohm).
    Capacitors, active devices and unknown-value resistors do not bridge a
    DC supply domain.
    """
    seen = {rail}
    changed = True
    while changed:
        changed = False
        for comp in facts.get("components", []):
            des = str(comp.get("designator") or "").upper()
            if not (re.match(r"^(?:L|FB)\d", des) or re.match(r"^R\d", des)):
                continue
            if _explicit_dnp(comp):
                continue
            if des.startswith("R"):
                ohms = parse_resistance(comp.get("value"))
                if ohms is None or ohms > 1.0:
                    continue
            nets = [p.get("net") for p in comp.get("pins", []) if p.get("net")]
            unique = sorted(set(nets))
            if len(unique) != 2:
                continue
            a, b = unique
            if a in seen and b not in seen:
                seen.add(b)
                changed = True
            elif b in seen and a not in seen:
                seen.add(a)
                changed = True
    return seen


def rule_power_budget(facts, params=None):
    """R-014: declared simultaneous load budget vs regulator.output_current_max.

    Loads are summed per declared rail only when every listed load actually has
    a pin on that rail. Both the minimum and maximum totals are tracked:
    a P0 requires the minimum total to exceed the rating upper bound and the
    rating fact to be guaranteed. A budget whose upper bound alone exceeds the
    rating is reported as an inferred selection/budget-gap finding, and a
    recommended-range rating can never produce P0.
    """
    budgets = (params or {}).get("power_budget")
    hits, unknowns = [], []
    if budgets is None:
        return hits, unknowns
    if not isinstance(budgets, dict):
        return hits, [{
            "missing": "params.power_budget 必须是 {轨名: 预算对象} 对象",
            "how_to_get": "按示例改为对象并为每条电源轨声明 source/loads_ma/complete",
        }]
    by_designator = {c["designator"]: c for c in facts["components"]}
    for rail in sorted(budgets):
        spec = budgets.get(rail)
        where = f"power_budget.{rail}"
        if not isinstance(spec, dict):
            unknowns.append({"missing": f"power_budget.{rail} 格式错误", "how_to_get": "应为对象，含 source/loads_ma/reserve_ratio/complete"})
            continue
        source = spec.get("source")
        loads = spec.get("loads_ma")
        reserve = spec.get("reserve_ratio", 0)
        complete = spec.get("complete")
        if not isinstance(source, str) or not source or not isinstance(loads, dict) or not loads:
            unknowns.append({"missing": f"电源轨 {rail} 缺少 source 或 loads_ma", "how_to_get": "在 params.power_budget 中补齐源器件与逐负载电流区间"})
            continue
        if complete is not True:
            unknowns.append({
                "missing": f"电源轨 {rail} 未显式声明负载预算完整（complete 缺失或不为 true），无法按最坏负载判定",
                "how_to_get": "补齐全部负载电流并显式设置 complete=true",
            })
            continue
        if isinstance(reserve, bool) or not isinstance(reserve, (int, float)) or not math.isfinite(float(reserve)) or not (0 <= float(reserve) < 1):
            unknowns.append({"missing": f"电源轨 {rail} reserve_ratio 无效", "how_to_get": "0 <= reserve_ratio < 1"})
            continue
        total_min = 0.0
        total_max = 0.0
        bad = False
        domain_nets = _power_domain_nets(facts, rail)
        for load, value in sorted(loads.items()):
            pair = _number_range(value)
            if pair is None or pair[0] < 0:
                unknowns.append({"missing": f"电源轨 {rail} 负载 {load} 电流格式无效或为负", "how_to_get": "负载电流用非负数值(mA)或 [min,max] 区间"})
                bad = True
                break
            comp = by_designator.get(load)
            if comp is None:
                unknowns.append({"missing": f"电源轨 {rail} 负载 {load} 不在元件表中", "how_to_get": "核对 loads_ma 的位号"})
                bad = True
                break
            load_nets = {p.get("net") for p in comp.get("pins", []) if p.get("net")}
            if not (load_nets & domain_nets):
                unknowns.append({
                    "missing": (
                        f"电源轨 {rail} 的负载 {load} 没有任何引脚连接到网络 {rail}"
                        f"或其直流通路被动器件下游（实际引脚网络：{sorted(load_nets) or '无'}），"
                        "未确认其确实由该轨供电，预算合计未计算"
                    ),
                    "how_to_get": f"核对 loads_ma 中的位号或确认 {load} 的供电引脚经直流通路连接到 {rail}",
                })
                bad = True
                break
            total_min += pair[0]
            total_max += pair[1]
        if bad:
            continue
        comp = by_designator.get(source)
        if comp is None:
            unknowns.append({"missing": f"电源轨 {rail} 的源器件 {source} 不在元件表中", "how_to_get": "核对 power_budget.source 位号"})
            continue
        source_pin = spec.get("source_pin")
        if source_pin is not None:
            matches = [
                p for p in comp.get("pins", [])
                if str(p.get("pad")) == str(source_pin)
                or str(p.get("pin") or "").upper() == str(source_pin).upper()
            ]
            if len(matches) != 1 or matches[0].get("net") != rail:
                unknowns.append({
                    "missing": (
                        f"power_budget.{rail}.source_pin={source_pin!r} 在 {source} 上匹配到 {len(matches)} 个引脚，"
                        f"或不属于网络 {rail}（实际网络 {[m.get('net') for m in matches]}）"
                    ),
                    "how_to_get": "用唯一输出引脚号声明 source_pin，并核对网络名",
                })
                continue
        else:
            pins_on_rail = [p for p in comp.get("pins", []) if p.get("net") == rail]
            output_like = [
                p for p in pins_on_rail
                if re.search(r"(OUT|VOUT|SW|LX|REG)", str(p.get("pin") or "").upper())
            ]
            if not output_like:
                unknowns.append({
                    "missing": (
                        f"电源轨 {rail} 的源器件 {source} 未发现输出类引脚名连接到 {rail}"
                        f"（连接该轨的引脚：{[p.get('pin') for p in pins_on_rail] or '无'}），无法排除 VIN/EN/FB 等非输出脚"
                    ),
                    "how_to_get": f"在 power_budget.{rail} 中用 source_pin 显式指定输出引脚",
                })
                continue
        status, fact = _lookup_ds(facts, comp, None, "regulator.output_current_max")
        if status == "missing":
            unknowns.append({"missing": f"{source} 缺少 regulator.output_current_max 手册事实", "how_to_get": "在 datasheet_facts.json 中补充额定/推荐输出电流与条件"})
            continue
        if status == "conflict":
            unknowns.append({"missing": f"{source} 的 regulator.output_current_max 存在冲突事实", "how_to_get": "确认温度/输入电压条件后保留单条事实"})
            continue
        rating_range = _ds_magnitude_range_ma(fact)
        if rating_range is None:
            unknowns.append({"missing": f"手册事实 {fact.get('id')} 输出电流值/单位不可用", "how_to_get": "单位应为 A 或 mA，值为非负数值或递增区间"})
            continue
        rating_lo, rating_hi = rating_range
        if rating_hi <= 0:
            unknowns.append({"missing": f"手册事实 {fact.get('id')} 额定输出电流不为正", "how_to_get": "核对 datasheet_facts.json 中的数值"})
            continue
        allowed_lo = rating_lo * (1.0 - float(reserve))
        allowed_hi = rating_hi * (1.0 - float(reserve))
        fact_allowed = ("table", "parameter")
        ev = [
            _param_evidence(
                params, f"power_budget[{rail}]",
                f"rail={rail} source={source} loads={loads} 合计区间={[total_min, total_max]}mA reserve={reserve} complete=true",
            ),
            _ds_evidence(fact, "regulator.output_current_max"),
        ]
        if total_min > rating_hi + EPS:
            hit = {
                "rule": "R-014", "cls": "FC-P01", "severity": "P0", "channel": "deterministic",
                "claim": (
                    f"按声明负载同时工作且取各负载下限，最小合计 {total_min:g}mA 已超过 {source} 手册额定输出上限 "
                    f"{rating_hi:g}mA（预算区间 [{total_min:g},{total_max:g}]mA，事实 {fact['id']}）"
                ),
                "impact": "即使所有负载同时只取声明的最小电流，合计仍超过源器件额定输出上限。",
                "verify": "核对负载电流、降额与温度条件；减小负载或更换更高输出能力的源器件。",
                "evidence": ev, "unknowns": [],
            }
            hits.append(_apply_fact_quality(hit, [fact], fact_allowed))
        elif total_max > rating_hi + EPS:
            hit = {
                "rule": "R-014", "cls": "FC-P01", "severity": "P1", "channel": "inferred",
                "claim": (
                    f"待验证：电源轨 {rail} 负载预算上界 {total_max:g}mA 超过 {source} 手册输出能力上限 {rating_hi:g}mA，"
                    f"但最小合计 {total_min:g}mA 未确定超过（预算区间 [{total_min:g},{total_max:g}]mA，事实 {fact['id']}）；"
                    "属于预算上界/选型保证缺口，不等同于确定超载"
                ),
                "impact": "若各负载同时达到较大值时，合计可能超过源器件输出能力；是否发生取决于同时工作条件与负载分布。",
                "verify": "核对各负载同时工作概率与最坏电流；若上界可达，需减小负载或更换更高输出能力的源器件。",
                "evidence": ev, "unknowns": [],
            }
            hits.append(_apply_fact_quality(hit, [fact], fact_allowed))
        elif total_min > allowed_hi + EPS:
            hit = {
                "rule": "R-014", "cls": "FC-P01", "severity": "P1", "channel": "deterministic",
                "claim": (
                    f"电源轨 {rail} 最小负载合计 {total_min:g}mA 超过降额后允许值 {allowed_hi:g}mA"
                    f"（额定上限 {rating_hi:g}mA × (1-{reserve})，事实 {fact['id']}）"
                ),
                "impact": "按最小负载合计仍未保留声明的余量比例。",
                "verify": "核对同时工作负载与 reserve_ratio；调整预算或源器件。",
                "evidence": ev, "unknowns": [],
            }
            hits.append(_apply_fact_quality(hit, [fact], fact_allowed))
        elif total_max > allowed_hi + EPS:
            hit = {
                "rule": "R-014", "cls": "FC-P01", "severity": "P1", "channel": "inferred",
                "claim": (
                    f"待验证：电源轨 {rail} 负载预算上界 {total_max:g}mA 超过降额后允许值 {allowed_hi:g}mA"
                    f"（最小合计 {total_min:g}mA，额定上限 {rating_hi:g}mA × (1-{reserve})，事实 {fact['id']}）"
                ),
                "impact": "最坏负载组合下可能未保留声明的余量比例；是否发生取决于同时工作条件。",
                "verify": "核对同时工作负载与 reserve_ratio；调整预算或源器件。",
                "evidence": ev, "unknowns": [],
            }
            hits.append(_apply_fact_quality(hit, [fact], fact_allowed))
        elif total_max > rating_lo + EPS:
            hit = {
                "rule": "R-014", "cls": "FC-P01", "severity": "P2", "channel": "inferred",
                "claim": (
                    f"待验证：电源轨 {rail} 负载预算区间 [{total_min:g},{total_max:g}]mA 与 {source} 手册输出能力区间 "
                    f"[{rating_lo:g},{rating_hi:g}]mA 存在交叉（事实 {fact['id']}）"
                ),
                "impact": "若实际器件输出能力接近区间下限，该轨负载可能超出额定。",
                "verify": "核对器件具体型号/温度/输入电压条件下的保证输出电流。",
                "evidence": ev, "unknowns": [],
            }
            hits.append(_apply_fact_quality(hit, [fact], fact_allowed))
        elif total_max > allowed_lo + EPS:
            hit = {
                "rule": "R-014", "cls": "FC-P01", "severity": "P2", "channel": "inferred",
                "claim": (
                    f"待验证：电源轨 {rail} 负载预算上界 {total_max:g}mA 位于降额后允许区间 "
                    f"[{allowed_lo:g},{allowed_hi:g}]mA 内（事实 {fact['id']}）"
                ),
                "impact": "取决于器件实际输出能力，可能未保留声明的余量比例。",
                "verify": "核对器件保证输出电流与负载预算。",
                "evidence": ev, "unknowns": [],
            }
            hits.append(_apply_fact_quality(hit, [fact], fact_allowed))
    return hits, unknowns


def rule_decap_distance(facts, params=None):
    """R-015: decoupling capacitor pad centre to target pin pad distance (mm)."""
    geo_params = (params or {}).get("geometry") or {}
    roles = (params or {}).get("roles") or {}
    threshold = geo_params.get("decap_max_mm") if isinstance(geo_params, dict) else None
    hits, unknowns = [], []
    if threshold is None or not isinstance(roles, dict):
        return hits, unknowns
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(float(threshold)) or threshold <= 0:
        unknowns.append({"missing": f"geometry.decap_max_mm 无效：{threshold!r}", "how_to_get": "提供正的毫米阈值"})
        return hits, unknowns
    geometry = facts.get("geometry") or {}
    pads = geometry.get("pads") or {}
    by_designator = {c["designator"]: c for c in facts["components"]}
    for designator in sorted(roles):
        role = roles.get(designator)
        if not isinstance(role, dict) or role.get("role") != "decoupling":
            continue
        cap_comp = by_designator.get(designator)
        if cap_comp is None:
            unknowns.append({"missing": f"roles.{designator}: 位号不在元件表中", "how_to_get": "核对去耦电容位号"})
            continue
        if not is_capacitor(designator):
            unknowns.append({"missing": f"roles.{designator}: 角色为 decoupling 但位号不是电容（C*）", "how_to_get": "核对去耦电容位号"})
            continue
        target = role.get("target")
        if not isinstance(target, str) or "." not in target:
            unknowns.append({"missing": f"roles.{designator}.target 格式应为 位号.引脚", "how_to_get": "例如 U2.8 或 U2.VDD"})
            continue
        t_ref, t_pin_ref = target.split(".", 1)
        t_comp = by_designator.get(t_ref)
        if t_comp is None:
            unknowns.append({"missing": f"去耦目标器件 {t_ref} 不在元件表中", "how_to_get": "核对 roles.target"})
            continue
        by_pad = [p for p in t_comp["pins"] if str(p.get("pad")) == t_pin_ref]
        by_name = [p for p in t_comp["pins"] if str(p.get("pin") or "").upper() == t_pin_ref.upper()]
        matches = by_pad or by_name
        if not matches:
            unknowns.append({"missing": f"去耦目标 {target} 在 {t_ref} 上找不到对应引脚", "how_to_get": "核对 roles.target 的引脚号/名"})
            continue
        if len(matches) > 1:
            unknowns.append({
                "missing": f"去耦目标 {target} 匹配到 {len(matches)} 个同名引脚，无法唯一确定目标焊盘",
                "how_to_get": "改用唯一焊盘号（如 U2.8）",
            })
            continue
        t_pin = matches[0]
        net = t_pin.get("net")
        cap_pads = pads.get(designator) or {}
        target_pad = pads.get(t_ref, {}).get(str(t_pin["pad"]))
        if t_pin is None or not target_pad or not cap_pads:
            unknowns.append({"missing": f"去耦 {designator} 或目标 {target} 缺少几何焊盘坐标", "how_to_get": "确认封装焊盘记录可解析且器件位于 PCB 上"})
            continue
        duplicate_keys = _duplicate_pad_keys(facts)
        if (str(t_ref), str(t_pin["pad"])) in duplicate_keys:
            unknowns.append({
                "missing": f"目标焊盘 {t_ref}.{t_pin['pad']} 存在多个同号物理焊盘，坐标映射不唯一，无法计算去耦距离",
                "how_to_get": "核对封装焊盘号重复问题或改用唯一焊盘",
            })
            continue
        cap_nets = {p.get("net") for p in cap_comp.get("pins", []) if p.get("net")}
        if not any(n != net and is_ground_net(n) for n in cap_nets):
            unknowns.append({
                "missing": f"去耦电容 {designator} 另一端未确认接地（引脚网络：{sorted(cap_nets)}）",
                "how_to_get": "确认该电容是跨接于目标网络与地之间的去耦电容",
            })
            continue
        candidates = [(pad_num, p) for pad_num, p in sorted(cap_pads.items()) if p.get("net") == net]
        ambiguous = [pad_num for pad_num, _ in candidates if (str(designator), str(pad_num)) in duplicate_keys]
        if ambiguous:
            unknowns.append({
                "missing": f"去耦电容 {designator} 的同网络焊盘 {ambiguous} 存在重复焊盘号映射，无法唯一确定最近焊盘",
                "how_to_get": "核对封装焊盘号重复问题",
            })
            continue
        if not candidates:
            unknowns.append({"missing": f"去耦电容 {designator} 没有与 {target} 同网络 {net} 的焊盘", "how_to_get": "核对目标引脚网络或电容位号"})
            continue
        best_num, best = min(
            candidates,
            key=lambda item: ((item[1]["x_mm"] - target_pad["x_mm"]) ** 2 + (item[1]["y_mm"] - target_pad["y_mm"]) ** 2),
        )
        dist = math.hypot(best["x_mm"] - target_pad["x_mm"], best["y_mm"] - target_pad["y_mm"])
        ev = [
            _param_evidence(params, f"geometry.decap_max_mm roles.{designator}",
                            f"{designator}->{target} 阈值 {threshold}mm，离线计算焊盘中心距 {dist:.3f}mm"),
            {"source": _source(facts), "locator": f"位号 {designator} 焊盘 {best_num} 坐标 ({best['x_mm']},{best['y_mm']})mm net={net}",
             "excerpt": f"pad centre {designator}.{best_num}=({best['x_mm']},{best['y_mm']})mm net={net}"},
            {"source": _source(facts), "locator": f"位号 {t_ref} 焊盘 {t_pin['pad']} 坐标 ({target_pad['x_mm']},{target_pad['y_mm']})mm",
             "excerpt": f"pad centre {t_ref}.{t_pin['pad']}=({target_pad['x_mm']},{target_pad['y_mm']})mm net={net}"},
        ]
        if dist > float(threshold) + EPS:
            hits.append({
                "rule": "R-015", "cls": "FC-G01", "severity": "P1", "channel": "deterministic",
                "claim": f"去耦电容 {designator} 到 {target} 的焊盘中心距 {dist:.3f}mm 超过声明阈值 {threshold}mm（焊盘中心距近似，未含焊盘轮廓/走线长度）",
                "impact": "按声明阈值与焊盘中心距，去耦路径偏长；实际回路电感还取决于走线与过孔。",
                "verify": "核对布局与回流路径；缩短电容到引脚的距离或调整阈值声明。",
                "evidence": ev, "unknowns": [],
            })
    return hits, unknowns


def _duplicate_pad_keys(facts):
    keys = set()
    for item in ((facts.get("geometry") or {}).get("duplicate_pads") or []):
        if isinstance(item, dict) and item.get("designator") is not None and item.get("pad") is not None:
            keys.add((str(item["designator"]), str(item["pad"])))
    return keys


def _component_by_designator(facts):
    return {c["designator"]: c for c in facts.get("components", [])}


def _find_pin(comp, pin_ref):
    """Resolve a pad number or pin name only when the match is unique.

    Duplicate pin names are common on multi-unit symbols and some connector
    symbols; returning the first match silently could check the wrong pad.
    """
    ref = str(pin_ref).strip()
    pad_matches = [pin for pin in comp.get("pins", []) if str(pin.get("pad")) == ref]
    if len(pad_matches) == 1:
        return pad_matches[0]
    if len(pad_matches) > 1:
        return None
    name_matches = [
        pin for pin in comp.get("pins", [])
        if str(pin.get("pin") or "").upper() == ref.upper()
    ]
    if len(name_matches) == 1:
        return name_matches[0]
    return None


def _resolve_pin_ref(facts, ref):
    """Resolve 'U1.5' / 'U1.VDD' to (component, pin, error)."""
    if not isinstance(ref, str) or "." not in ref:
        return None, None, f"引脚引用 {ref!r} 应为 '位号.引脚'"
    designator, pin_ref = ref.split(".", 1)
    comp = _component_by_designator(facts).get(designator)
    if comp is None:
        return None, None, f"位号 {designator} 不在元件表中"
    pin = _find_pin(comp, pin_ref)
    if pin is None:
        return None, None, f"位号 {designator} 没有引脚 {pin_ref}"
    return comp, pin, None


def _component_evidence(facts, comp, extra=""):
    suffix = f" / {extra}" if extra else ""
    return {
        "source": _source(facts),
        "locator": (
            f"位号 {comp['designator']} / Device {comp.get('device') or '?'} / "
            f"Value {comp.get('value')!r}（来源 {comp.get('value_source') or 'unknown'}）{suffix}"
        ),
        "excerpt": (
            f"designator={comp['designator']} value={comp.get('value')} "
            f"value_source={comp.get('value_source') or 'unknown'}"
        ),
    }


def _ds_current_ma(fact):
    """Positive injection-current limit in mA.

    For an asymmetric range such as {min: -20, max: 2}, the positive
    injection limit is 2 mA (not 20 mA). For a symmetric range {min:-5,max:5}
    the magnitude is 5 mA. Scalar values use their absolute magnitude.
    """
    if fact.get("unit") not in ("A", "mA"):
        return None
    value = fact.get("value")
    if isinstance(value, dict):
        high = value.get("max")
        low = value.get("min")
        if isinstance(high, (int, float)) and not isinstance(high, bool):
            magnitude = abs(float(high))
        elif isinstance(low, (int, float)) and not isinstance(low, bool):
            magnitude = abs(float(low))
        else:
            return None
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        magnitude = abs(float(value))
    else:
        return None
    if not math.isfinite(magnitude):
        return None
    return magnitude * (1000.0 if fact.get("unit") == "A" else 1.0)


def rule_backfeed_injection(facts, params=None):
    """R-007: powered-off clamp injection current interval vs pin limit.

    Only evaluated for explicitly declared injection_checks; requires a
    datasheet clamp model (never inferred from pin names) and an explicitly
    declared powered-off rail voltage interval (no implicit 0 V).
    """
    checks = (params or {}).get("injection_checks")
    hits, unknowns = [], []
    if checks is None:
        return hits, unknowns
    if not isinstance(checks, list):
        return hits, [{
            "missing": "params.injection_checks 必须是数组",
            "how_to_get": "改为检查条目数组，每条含 victim/off_voltage_v/total_resistance_ohm",
        }]
    for index, spec in enumerate(checks):
        where = f"injection_checks[{index}]"
        if not isinstance(spec, dict):
            unknowns.append({
                "missing": f"{where} 必须是对象",
                "how_to_get": "按 {victim, off_voltage_v, total_resistance_ohm, driver_voltage_v} 填写",
            })
            continue
        net = spec.get("net")
        victim_ref = spec.get("victim")
        comp, pin, error = _resolve_pin_ref(facts, victim_ref)
        if error:
            unknowns.append({
                "missing": f"{where}.victim 无效：{error}",
                "how_to_get": "提供 '位号.引脚'（焊盘号或引脚名）",
            })
            continue

        pin_net = pin.get("net")
        if not pin_net:
            unknowns.append({
                "missing": f"{where}: {victim_ref} 所在焊盘未连接任何网络，无法核对注入路径",
                "how_to_get": "核对 victim 引脚与 PAD_NET 记录",
            })
            continue
        if net is not None and pin_net != net:
            unknowns.append({
                "missing": f"{where}.net={net!r} 与 {victim_ref} 的实际网络 {pin_net} 不一致，无法核对注入路径",
                "how_to_get": "核对 victim 引脚或 net 声明，确保与网表一致",
            })
            continue

        tol_status, tol_fact = _lookup_ds(facts, comp, pin.get("pad"), "pin.power_off_tolerant")
        if tol_status == "ok" and tol_fact.get("value") is True:
            tol_blockers = _fact_blockers(tol_fact)
            if tol_blockers:
                unknowns.append({
                    "missing": (
                        f"{where}: {victim_ref} 的 pin.power_off_tolerant 事实 {tol_fact.get('id')} 不满足保证条件"
                        f"（{'；'.join(tol_blockers)}），不能作为豁免注入检查的依据"
                    ),
                    "how_to_get": "补充手册保证值（guaranteed 且无条件限制）或按钳位模型继续核对",
                })
                continue
            continue
        if tol_status == "conflict":
            unknowns.append({
                "missing": f"{where}: {victim_ref} 的 pin.power_off_tolerant 存在冲突事实",
                "how_to_get": "确认适用型号/条件后保留单条事实",
            })
            continue
        clamp_status, clamp_fact = _lookup_ds(facts, comp, pin.get("pad"), "pin.clamp_model")
        if clamp_status == "missing":
            unknowns.append({
                "missing": f"{where}: 缺少 {victim_ref} 的 pin.clamp_model / pin.power_off_tolerant 手册事实",
                "how_to_get": "在 datasheet_facts.json 补充钳位模型（type/vf_v）或掉电耐受事实",
            })
            continue
        if clamp_status == "conflict":
            unknowns.append({
                "missing": f"{where}: {victim_ref} 的 pin.clamp_model 存在冲突事实",
                "how_to_get": "确认条件后保留单条事实",
            })
            continue
        model = clamp_fact.get("value")
        if isinstance(model, str):
            model = {"type": model}
        if not isinstance(model, dict) or not str(model.get("type") or "").strip():
            unknowns.append({
                "missing": f"{where}: 手册事实 {clamp_fact.get('id')} 的 clamp_model 格式无效",
                "how_to_get": "使用 {type: diode_to_vdd, vf_v: 0.7}",
            })
            continue
        model_type = str(model.get("type")).strip().lower()
        if model_type in ("none", "no_clamp", "open"):
            blockers = _fact_blockers(clamp_fact, ("model_note", "direction"))
            if blockers:
                unknowns.append({
                    "missing": (
                        f"{where}: {victim_ref} 的 clamp_model={model_type} 事实 {clamp_fact.get('id')} 不满足保证条件"
                        f"（{'；'.join(blockers)}），不能作为无钳位保证"
                    ),
                    "how_to_get": "补充手册保证的钳位/无钳位说明",
                })
                continue
            continue
        if model_type not in ("diode_to_vdd", "diode_to_vdd_and_gnd"):
            unknowns.append({
                "missing": f"{where}: 不支持的钳位模型 {model_type!r}",
                "how_to_get": "支持 diode_to_vdd / diode_to_vdd_and_gnd / none",
            })
            continue
        vf = _number_range(model.get("vf_v"))
        if vf is None:
            unknowns.append({
                "missing": f"{where}: 手册事实 {clamp_fact.get('id')} 缺少 vf_v",
                "how_to_get": "补充钳位二极管正向压降 vf_v（V）",
            })
            continue

        limit_status, limit_fact = _lookup_ds(facts, comp, pin.get("pad"), "pin.injection_current_max")
        if limit_status == "missing":
            unknowns.append({
                "missing": f"{where}: 缺少 {victim_ref} 的 pin.injection_current_max 手册事实",
                "how_to_get": "在 datasheet_facts.json 补充允许注入电流与条件",
            })
            continue
        if limit_status == "conflict":
            unknowns.append({
                "missing": f"{where}: {victim_ref} 的 pin.injection_current_max 存在冲突事实",
                "how_to_get": "确认条件后保留单条事实",
            })
            continue
        limit_ma = _ds_current_ma(limit_fact)
        if limit_ma is None:
            unknowns.append({
                "missing": f"{where}: 手册事实 {limit_fact.get('id')} 的注入电流值/单位不可用",
                "how_to_get": "单位为 A 或 mA，值为数值或 {min,max}",
            })
            continue

        off = _range_pair(spec.get("off_voltage_v"))
        if off is None:
            unknowns.append({
                "missing": f"{where}: 未声明断电轨电压区间 off_voltage_v（不得默认视为理想 0V）",
                "how_to_get": "提供 [min,max] 伏特值（含负载/二极管残余电压）",
            })
            continue
        driver_raw = spec.get("driver_voltage_v")
        signal_net = net if net is not None else pin_net
        if driver_raw is None and signal_net:
            signals = (params or {}).get("signals")
            signal = signals.get(signal_net) if isinstance(signals, dict) else None
            if isinstance(signal, dict):
                driver_raw = signal.get("high_v")
        vd = _number_range(driver_raw)
        if vd is None:
            unknowns.append({
                "missing": f"{where}: 缺少驱动电压区间 driver_voltage_v（或 signals[{net}].high_v）",
                "how_to_get": "提供 [min,max] 伏特值",
            })
            continue
        resistance = _number_range(spec.get("total_resistance_ohm"))
        if resistance is None or resistance[0] <= 0:
            unknowns.append({
                "missing": f"{where}: total_resistance_ohm 缺失或非正",
                "how_to_get": "提供路径总串联电阻数值或 [min,max] 欧姆值",
            })
            continue
        r_min, r_max = resistance
        i_min = max(0.0, (vd[0] - off[1] - vf[1]) / r_max) * 1000.0
        i_max = max(0.0, (vd[1] - off[0] - vf[0]) / r_min) * 1000.0
        ev = [
            _pin_evidence(facts, {**pin, "designator": comp["designator"]}, net=pin_net),
            _ds_evidence(clamp_fact, "pin.clamp_model"),
            _ds_evidence(limit_fact, "pin.injection_current_max"),
            _param_evidence(
                params,
                f"injection_checks[{index}]",
                (
                    f"victim={victim_ref} Vdriver={vd}V Voff={off}V Vf={vf}V Rtotal={resistance}Ω "
                    f"→ Iinj=[{i_min:.2f},{i_max:.2f}]mA limit={limit_ma:.2f}mA"
                ),
            ),
        ]
        formula = "Iinj = max(0, (Vdriver - Voff - Vf) / Rtotal)"
        clamp_allowed = ("model_note", "direction")
        clamp_blockers = _fact_blockers(clamp_fact, clamp_allowed)
        if i_min > limit_ma + EPS:
            if clamp_blockers:
                hit = {
                    "rule": "R-007", "cls": "FC-P02", "severity": "P1", "channel": "inferred",
                    "claim": (
                        f"待验证：按钳位模型假设 vf={vf[1]}V（非保证值），在最小驱动电压 {vd[0]}V、"
                        f"最高断电轨电压 {off[1]}V、最大串联电阻 {r_max}Ω 下估算注入电流 {i_min:.2f}mA，"
                        f"可能超过允许值 {limit_ma:.2f}mA（事实 {limit_fact.get('id')}）"
                    ),
                    "impact": "若钳位模型成立，断电状态下注入电流可能超出引脚限值；模型假设本身未经手册保证。",
                    "verify": "核对手册钳位/二极管导通特性与注入电流限制；必要时加串联限流、断电隔离或换用掉电耐受引脚。",
                    "evidence": ev + [{"source": "formula", "locator": f"{where}", "excerpt": formula}],
                    "unknowns": [],
                }
            else:
                hit = {
                    "rule": "R-007", "cls": "FC-P02", "severity": "P0", "channel": "deterministic",
                    "claim": (
                        f"按最小驱动电压 {vd[0]}V、最高断电轨电压 {off[1]}V、最大钳位压降 {vf[1]}V 与最大串联电阻 {r_max}Ω，"
                        f"{victim_ref} 的钳位注入电流下限 {i_min:.2f}mA 超过允许值 {limit_ma:.2f}mA（事实 {limit_fact.get('id')}）"
                    ),
                    "impact": "断电状态下信号经钳位二极管向断电轨注入电流，可能抬升轨电压或超出引脚注入限值。",
                    "verify": "核对手册注入电流限制与钳位条件；必要时加串联限流、断电隔离或换用掉电耐受引脚。",
                    "evidence": ev + [{"source": "formula", "locator": f"{where}", "excerpt": formula}],
                    "unknowns": [],
                }
            hits.append(_apply_fact_quality(hit, [clamp_fact, limit_fact], clamp_allowed))
        elif i_max > limit_ma + EPS:
            hit = {
                "rule": "R-007", "cls": "FC-P02", "severity": "P1", "channel": "inferred",
                "claim": (
                    f"待验证：{victim_ref} 在声明区间下的钳位注入电流上限 {i_max:.2f}mA 可能超过允许值 {limit_ma:.2f}mA"
                    f"（区间 [{i_min:.2f},{i_max:.2f}]mA，事实 {limit_fact.get('id')}）"
                ),
                "impact": "最坏工作点下注入电流可能超出引脚限值；实际电流还取决于断电轨负载与去耦。",
                "verify": "按最坏驱动电压与最小串联电阻复核，并核对断电轨负载；必要时增加限流或隔离。",
                "evidence": ev + [{"source": "formula", "locator": f"{where}", "excerpt": formula}],
                "unknowns": [],
            }
            hits.append(_apply_fact_quality(hit, [clamp_fact, limit_fact], clamp_allowed))
    return hits, unknowns


def rule_backfeed_path(facts, params=None):
    """R-008: directed backfeed path from powered rail to powered-off rail.

    Edges come only from explicitly declared diode/MOS body-diode models in
    params.roles; internal switches and gate states are not modeled.
    """
    states = (params or {}).get("states")
    roles = (params or {}).get("roles") or {}
    hits, unknowns = [], []
    modeled = []
    index = _component_by_designator(facts)
    if isinstance(roles, dict):
        for designator in sorted(roles):
            role = roles[designator]
            if not isinstance(role, dict):
                continue
            rtype = str(role.get("role") or "").lower()
            if rtype not in ("diode", "mos"):
                continue
            comp = index.get(designator)
            if comp is None:
                unknowns.append({
                    "missing": f"roles.{designator}: 位号不在元件表中",
                    "how_to_get": "核对角色映射位号",
                })
                continue
            if rtype == "diode":
                anode_ref, cathode_ref = role.get("anode"), role.get("cathode")
                if anode_ref is None or cathode_ref is None:
                    unknowns.append({
                        "missing": f"roles.{designator}: diode 需要 anode/cathode 引脚",
                        "how_to_get": '例如 {"role":"diode","anode":"1","cathode":"2"}',
                    })
                    continue
                anode = _find_pin(comp, anode_ref)
                cathode = _find_pin(comp, cathode_ref)
                if anode is None or cathode is None:
                    unknowns.append({
                        "missing": f"roles.{designator}: 找不到阳极/阴极引脚 {anode_ref}/{cathode_ref}",
                        "how_to_get": "核对引脚号或引脚名",
                    })
                    continue
                if not anode.get("net") or not cathode.get("net"):
                    unknowns.append({
                        "missing": f"roles.{designator}: 阳极/阴极未连接到网络，无法建立方向模型",
                        "how_to_get": "核对 PAD_NET 记录",
                    })
                    continue
                modeled.append({
                    "designator": designator,
                    "from": anode["net"],
                    "to": cathode["net"],
                    "label": f"{designator}(diode {anode['net']}→{cathode['net']})",
                    "pins": [anode, cathode],
                })
            else:
                channel = str(role.get("channel") or "").lower()
                source_ref, drain_ref = role.get("source"), role.get("drain")
                if channel not in ("nmos", "pmos") or source_ref is None or drain_ref is None:
                    unknowns.append({
                        "missing": f"roles.{designator}: mos 需要 channel(nmos/pmos) 与 source/drain 引脚",
                        "how_to_get": '例如 {"role":"mos","channel":"nmos","source":"2","drain":"3"}',
                    })
                    continue
                source = _find_pin(comp, source_ref)
                drain = _find_pin(comp, drain_ref)
                if source is None or drain is None:
                    unknowns.append({
                        "missing": f"roles.{designator}: 找不到 source/drain 引脚 {source_ref}/{drain_ref}",
                        "how_to_get": "核对引脚号或引脚名",
                    })
                    continue
                if not source.get("net") or not drain.get("net"):
                    unknowns.append({
                        "missing": f"roles.{designator}: source/drain 未连接到网络，无法建立体二极管模型",
                        "how_to_get": "核对 PAD_NET 记录",
                    })
                    continue
                if channel == "nmos":
                    frm, to = source["net"], drain["net"]
                else:
                    frm, to = drain["net"], source["net"]
                modeled.append({
                    "designator": designator,
                    "from": frm,
                    "to": to,
                    "label": f"{designator}({channel} 体二极管 {frm}→{to})",
                    "pins": [source, drain],
                })

    if not isinstance(states, dict) or not states:
        if modeled:
            unknowns.append({
                "missing": "params.states 未声明上电/断电状态，无法判断反灌方向",
                "how_to_get": '声明 states，如 {"startup":{"3V3":"on","1V8":"off"}}',
            })
        return hits, unknowns
    if not modeled:
        unknowns.append({
            "missing": "未在 params.roles 中声明可建模的 diode/mos 方向，无法构建反灌路径",
            "how_to_get": "为二极管/功率 MOS 声明引脚方向与通道类型",
        })
        return hits, unknowns

    nets = facts.get("nets") or {}
    for state_name in sorted(states):
        rails = states[state_name]
        if not isinstance(rails, dict):
            unknowns.append({
                "missing": f"states.{state_name} 必须是 {{轨名: on/off}} 对象",
                "how_to_get": "逐轨声明 on/off",
            })
            continue
        invalid_levels = sorted(name for name, value in rails.items() if str(value).lower() not in ("on", "off"))
        if invalid_levels:
            unknowns.append({
                "missing": f"states.{state_name} 中轨 {', '.join(invalid_levels)} 的状态不是 on/off，无法判断反灌方向",
                "how_to_get": "将状态改为 'on' 或 'off'",
            })
        on = sorted(name for name, value in rails.items() if str(value).lower() == "on")
        off = sorted(name for name, value in rails.items() if str(value).lower() == "off")
        if nets:
            modeled_nets = {e["from"] for e in modeled} | {e["to"] for e in modeled}
            for name in sorted(rails):
                if name not in nets and name not in modeled_nets:
                    unknowns.append({
                        "missing": f"states.{state_name} 中的轨 {name} 不在工程网表或 roles 反灌模型中，状态引用可能拼写错误",
                        "how_to_get": "核对 states 中的网络名是否与工程网表一致",
                    })
        if not on or not off:
            continue
        adjacency = defaultdict(list)
        for edge in modeled:
            adjacency[edge["from"]].append(edge)
        for origin in on:
            prev = {origin: None}
            queue = deque([origin])
            reachable_off = []
            order = []
            while queue:
                node = queue.popleft()
                order.append(node)
                for edge in adjacency.get(node, []):
                    nxt = edge["to"]
                    if nxt in prev:
                        continue
                    prev[nxt] = edge
                    queue.append(nxt)
            reachable_off = sorted(n for n in order if n in off and n != origin)
            for found in reachable_off:
                path = []
                node = found
                while prev[node] is not None:
                    edge = prev[node]
                    path.append(edge)
                    node = edge["from"]
                path.reverse()
                chain = " → ".join([path[0]["from"]] + [edge["to"] for edge in path])
                labels = "；".join(edge["label"] for edge in path)
                evidence = [_param_evidence(
                    params,
                    f"states.{state_name}",
                    f"state={state_name} on={on} off={off} path={chain} edges={[e['designator'] for e in path]}",
                )]
                for edge in path:
                    for pin in edge["pins"]:
                        evidence.append(
                            _pin_evidence(facts, {**pin, "designator": edge["designator"]}, net=pin.get("net"))
                        )
                hits.append({
                    "rule": "R-008", "cls": "FC-P02", "severity": "P1", "channel": "inferred",
                    "claim": (
                        f"待验证：状态 {state_name} 下，已上电轨 {origin} 到断电轨 {found} 存在经 {labels} 的模型化方向可达路径"
                        f"（{chain}；仅按声明的二极管/体二极管方向连通，未建模压降、偏置、栅极/内部开关与负载电流）"
                    ),
                    "impact": "按声明的二极管/体二极管方向，该路径方向可达；方向可达不等于实际导通（还取决于偏置、压降和负载），需按实际工况核对反灌电流。",
                    "verify": "核对手册体二极管方向、栅极驱动与断电轨负载；必要时使用背靠背 MOS、阻断二极管或断电隔离器件。",
                    "evidence": evidence,
                    "unknowns": [],
                })
    return hits, unknowns


def rule_enable_interlock(facts, params=None):
    """R-010: declared PG -> EN hardware interlock vs netlist topology."""
    specs = (params or {}).get("interlocks")
    hits, unknowns = [], []
    if specs is None:
        return hits, unknowns
    if not isinstance(specs, list):
        return hits, [{
            "missing": "params.interlocks 必须是数组",
            "how_to_get": "改为互锁检查数组，每条含 pg/en 引脚引用",
        }]
    nets = facts.get("nets") or {}
    rails = (params or {}).get("rails") or {}
    index = _component_by_designator(facts)
    for position, spec in enumerate(specs):
        where = f"interlocks[{position}]"
        if not isinstance(spec, dict):
            unknowns.append({
                "missing": f"{where} 必须是对象",
                "how_to_get": '按 {"pg":"U1.PG","en":"U2.EN"} 填写',
            })
            continue
        pg_ref, en_ref = spec.get("pg"), spec.get("en")
        pg_comp, pg_pin, pg_error = _resolve_pin_ref(facts, pg_ref)
        if pg_error:
            unknowns.append({
                "missing": f"{where}.pg 无效：{pg_error}",
                "how_to_get": "提供 '位号.引脚'",
            })
            continue
        en_comp, en_pin, en_error = _resolve_pin_ref(facts, en_ref)
        if en_error:
            unknowns.append({
                "missing": f"{where}.en 无效：{en_error}",
                "how_to_get": "提供 '位号.引脚'",
            })
            continue
        en_net = en_pin.get("net") or ""
        pg_net = pg_pin.get("net") or ""
        if not en_net:
            unknowns.append({
                "missing": f"{where}: 使能脚 {en_ref} 所在焊盘未连接任何网络，无法核对互锁",
                "how_to_get": "核对原理图/PCB 中 EN 的连接",
            })
            continue
        if not pg_net:
            unknowns.append({
                "missing": f"{where}: 状态脚 {pg_ref} 所在焊盘未连接任何网络，无法核对互锁",
                "how_to_get": "核对原理图/PCB 中 PG 的连接",
            })
            continue
        members = nets.get(en_net) or []
        ev = [
            _pin_evidence(facts, {**pg_pin, "designator": pg_comp["designator"]}, net=pg_net),
            _pin_evidence(facts, {**en_pin, "designator": en_comp["designator"]}, net=en_net),
            _param_evidence(params, f"interlocks[{position}]", f"pg={pg_ref}(net={pg_net}) en={en_ref}(net={en_net})"),
        ]

        other_members = [
            m for m in members
            if not (m.get("designator") == en_comp["designator"] and str(m.get("pad")) == str(en_pin.get("pad")))
        ]
        fixed_source = None
        if en_net in rails:
            fixed_source = "params.rails 声明的电源轨"
        elif is_ground_net(en_net):
            fixed_source = "地网络"
        elif other_members and all(is_resistor(m.get("designator")) for m in other_members):
            resistor_ids = sorted({m.get("designator") for m in other_members})
            if len(resistor_ids) == 1 and len(other_members) == 1:
                resistor = index.get(resistor_ids[0])
                if resistor is not None:
                    other_nets = [
                        p.get("net") for p in resistor.get("pins", [])
                        if p.get("net") and p.get("net") != en_net
                    ]
                    raw_value = str(resistor.get("value") or "").strip().upper()
                    dnp = raw_value in ("DNP", "NC", "NF") or "不贴" in raw_value
                    if not dnp and any(n in rails or is_ground_net(n) for n in other_nets):
                        fixed_source = f"经上拉/下拉电阻 {resistor_ids[0]} 接固定电平（{', '.join(other_nets)}）"
        if fixed_source:
            for member in other_members[:4]:
                ev.append(_pin_evidence(facts, member, net=en_net))
            hits.append({
                "rule": "R-010", "cls": "FC-P07", "severity": "P1", "channel": "deterministic",
                "claim": f"使能脚 {en_ref} 连接固定电平（{fixed_source}，网络 {en_net}），不受 {pg_ref} 控制，声明的 PG→EN 硬件互锁缺失",
                "impact": "使能端被固定在声明电平上，不受 PG 信号控制，声明的上电顺序/状态互锁未生效（是否使后级提前开启取决于该固定电平与 EN 有效极性）。",
                "verify": "核对互锁设计意图；若需硬件互锁，将由 PG 控制的网络接到 EN 并去掉固定上/下拉。",
                "evidence": ev,
                "unknowns": [],
            })
            continue

        pg_level = str(spec.get("pg_active_level") or "").lower()
        en_level = str(spec.get("en_active_level") or "").lower()
        if pg_net == en_net:
            if pg_level in ("high", "low") and en_level in ("high", "low") and pg_level != en_level:
                hits.append({
                    "rule": "R-010", "cls": "FC-P07", "severity": "P1", "channel": "deterministic",
                    "claim": f"{pg_ref} 与 {en_ref} 直连（网络 {pg_net}），但声明有效电平相反（pg={pg_level}, en={en_level}），网表中未见反相器",
                    "impact": "状态有效电平与使能有效电平相反时，硬件互锁会得到相反的控制结果。",
                    "verify": "核对手册 PG 极性与 EN 有效电平；需要时加入反相或调整互锁逻辑。",
                    "evidence": ev,
                    "unknowns": [],
                })
            continue

        bridging = []
        bridge_bad = []
        for comp in facts.get("components", []):
            if not is_resistor(comp["designator"]):
                continue
            pin_nets = {p.get("net") for p in comp.get("pins", []) if p.get("net")}
            if pg_net in pin_nets and en_net in pin_nets:
                raw_value = str(comp.get("value") or "").strip().upper()
                if raw_value in ("DNP", "NC", "NF") or "不贴" in raw_value:
                    continue  # unpopulated resistor does not provide an interlock path
                ohms = parse_resistance(comp.get("value"))
                if raw_value and ohms is None:
                    unknowns.append({
                        "missing": f"{where}: PG 与 EN 之间的桥接电阻 {comp['designator']} 阻值无法解析（Value={comp.get('value')!r}），无法确认其是否导通",
                        "how_to_get": "核对电阻阻值或改为明确的开路/0Ω",
                    })
                    continue
                if comp["designator"] in _value_conflict_designators(facts, "value"):
                    bridge_bad.append(comp["designator"])
                    continue
                bridging.append(comp["designator"])
        if bridge_bad:
            unknowns.append({
                "missing": f"{where}: PG 与 EN 之间的桥接电阻 {', '.join(sorted(bridge_bad))} 多页阻值冲突，无法确认是否导通",
                "how_to_get": "统一多页原理图的电阻 Value 后重跑",
            })
            continue
        if bridging:
            if pg_level in ("high", "low") and en_level in ("high", "low"):
                if pg_level != en_level:
                    hits.append({
                        "rule": "R-010", "cls": "FC-P07", "severity": "P1", "channel": "deterministic",
                        "claim": (
                            f"{pg_ref} 与 {en_ref} 经桥接电阻 {', '.join(sorted(bridging))} 直接相连（{pg_net} ↔ {en_net}），"
                            f"但声明有效电平相反（pg={pg_level}, en={en_level}），网表中未见反相"
                        ),
                        "impact": "有效电平相反的两个引脚经电阻直连，PG 有效时会使 EN 处于相反电平，硬件互锁逻辑错误。",
                        "verify": "核对 PG 输出极性与 EN 有效电平；需要时加入反相器/开漏反相或改用合适极性的器件。",
                        "evidence": ev + [_component_evidence(facts, index[b], f"桥接 {pg_net} ↔ {en_net}") for b in sorted(bridging)[:3] if b in index],
                        "unknowns": [],
                    })
                continue
            unknowns.append({
                "missing": (
                    f"{where}: {pg_ref} 与 {en_ref} 经电阻 {', '.join(sorted(bridging))} 桥接（{pg_net} ↔ {en_net}），"
                    "但未同时声明 pg_active_level/en_active_level，无法核对桥接极性"
                ),
                "how_to_get": "在 interlocks 条目声明 pg_active_level 与 en_active_level（high/low）",
            })
            continue

        foreign_ic = sorted({
            m.get("designator") for m in other_members
            if m.get("designator") and re.match(r"^(?:U|IC)\d+", str(m.get("designator")).upper())
        })
        if foreign_ic:
            unknowns.append({
                "missing": f"{where}: EN 网络 {en_net} 含未建模器件 {', '.join(foreign_ic)}，PG→EN 路径可能经逻辑门或其他器件",
                "how_to_get": "核对该器件逻辑功能与连接，或在 params 中补充互锁链模型",
            })
            continue
        hits.append({
            "rule": "R-010", "cls": "FC-P07", "severity": "P1", "channel": "inferred",
            "claim": (
                f"待验证：声明的 PG→EN 硬件互锁在网表中未见连接（{pg_ref} 网络 {pg_net} 与 {en_ref} 网络 {en_net} "
                "无共同网络或桥接电阻），可能由固件或其他未建模路径实现"
            ),
            "impact": "若设计确实要求硬件互锁，当前连接方式可能在固件未就绪或异常时失去保护。",
            "verify": "核对原理图与固件初始化：确认 PG→EN 由硬件连接还是软件控制；必要时补齐硬件互锁。",
            "evidence": ev,
            "unknowns": [],
        })
    return hits, unknowns


def rule_rc_reset_release(facts, params=None):
    """R-011: ideal first-order RC reset release time envelope.

    Formula: t = -RC * ln(1 - Vth / Vstep) (zero initial voltage). Always
    reported as an estimate (channel inferred), never as a measured waveform.
    """
    models = (params or {}).get("rc_models")
    hits, unknowns = [], []
    if models is None:
        return hits, unknowns
    if not isinstance(models, list):
        return hits, [{
            "missing": "params.rc_models 必须是数组",
            "how_to_get": "改为 RC 模型数组，每条含 target/resistor/capacitor/vstep_v/vth_v",
        }]
    nets = facts.get("nets") or {}
    index = _component_by_designator(facts)
    for position, spec in enumerate(models):
        where = f"rc_models[{position}]"
        if not isinstance(spec, dict):
            unknowns.append({
                "missing": f"{where} 必须是对象",
                "how_to_get": "按 {target, resistor, capacitor, vstep_v, vth_v} 填写",
            })
            continue
        name = spec.get("name") or where
        target_ref = spec.get("target")
        t_comp, t_pin, t_error = _resolve_pin_ref(facts, target_ref)
        if t_error:
            unknowns.append({
                "missing": f"{where}.target 无效：{t_error}",
                "how_to_get": "提供 '位号.引脚'（如 U1.NRST）",
            })
            continue
        r_des, c_des = spec.get("resistor"), spec.get("capacitor")
        r_comp = index.get(r_des) if isinstance(r_des, str) else None
        c_comp = index.get(c_des) if isinstance(c_des, str) else None
        if r_comp is None or c_comp is None:
            unknowns.append({
                "missing": f"{where}: resistor/capacitor 位号不在元件表中（{r_des!r}/{c_des!r}）",
                "how_to_get": "核对 RC 回路的电阻/电容位号",
            })
            continue
        conflicts = _value_conflict_designators(facts, "value")
        conflicted = [d for d in (r_des, c_des) if d in conflicts]
        if conflicted:
            unknowns.append({
                "missing": f"{where}: RC 元件 {', '.join(sorted(set(conflicted)))} 在多页原理图中阻容值冲突，无法计算释放时间",
                "how_to_get": "在 lceda-pro 中统一多页原理图 Value 后重新保存工程",
            })
            continue
        net = t_pin.get("net")
        if not net:
            unknowns.append({
                "missing": f"{where}: 目标引脚 {target_ref} 所在网络为空，无法核对 RC 网络",
                "how_to_get": "核对目标引脚连接",
            })
            continue
        members = nets.get(net) or []
        allowed = {t_comp["designator"], r_comp["designator"], c_comp["designator"]}
        extra = sorted({m.get("designator") for m in members if m.get("designator") not in allowed})
        if extra:
            unknowns.append({
                "missing": f"{where}: RC 网络 {net} 存在未建模器件/负载：{', '.join(extra)}",
                "how_to_get": "确认这些负载对复位延时的影响，或拆分网络后重新声明",
            })
            continue
        r_pins = [p for p in r_comp.get("pins", []) if p.get("net") == net]
        c_pins = [p for p in c_comp.get("pins", []) if p.get("net") == net]
        if not r_pins or not c_pins:
            unknowns.append({
                "missing": f"{where}: 电阻 {r_des} 或电容 {c_des} 未连接到网络 {net}",
                "how_to_get": "核对 RC 元件引脚连接",
            })
            continue
        r_other = [p.get("net") for p in r_comp.get("pins", []) if p.get("net") and p.get("net") != net]
        c_other = [p.get("net") for p in c_comp.get("pins", []) if p.get("net") and p.get("net") != net]
        if not any(is_ground_net(n) for n in c_other):
            unknowns.append({
                "missing": f"{where}: 电容 {c_des} 另一端未连接到地网络（实际：{c_other}）",
                "how_to_get": "确认电容另一端接地的拓扑",
            })
            continue
        if not r_other or all(is_ground_net(n) for n in r_other):
            unknowns.append({
                "missing": f"{where}: 电阻 {r_des} 另一端未连接到阶跃源网络（实际：{r_other}）",
                "how_to_get": "确认电阻接上拉/阶跃源而非地",
            })
            continue
        declared_sources = set()
        if isinstance((params or {}).get("rails"), dict):
            declared_sources |= set(params["rails"].keys())
        if isinstance((params or {}).get("signals"), dict):
            declared_sources |= set(params["signals"].keys())
        if declared_sources and not any(n in declared_sources for n in r_other):
            unknowns.append({
                "missing": f"{where}: 电阻 {r_des} 另一端网络 {r_other} 未在 params.rails/signals 中声明，无法确认其为阶跃源",
                "how_to_get": "在 rails/signals 中声明该阶跃源网络电压，或核对电阻连接",
            })
            continue
        vstep = _number_range(spec.get("vstep_v"))
        vth = _number_range(spec.get("vth_v"))
        if vstep is None or vth is None:
            unknowns.append({
                "missing": f"{where}: 缺少阶跃电压区间 vstep_v 或阈值区间 vth_v",
                "how_to_get": "提供 [min,max] 伏特值",
            })
            continue
        if vstep[0] <= 0 or vth[0] < 0 or vth[1] >= vstep[0]:
            unknowns.append({
                "missing": f"{where}: 阈值/阶跃区间无效（需 0 ≤ vth_min ≤ vth_max < vstep_min）：vth={vth}, vstep={vstep}",
                "how_to_get": "核对阶跃源电压与阈值定义",
            })
            continue
        declared_rail_voltage = None
        if isinstance((params or {}).get("rails"), dict):
            for source_net in r_other:
                rail_spec = params["rails"].get(source_net)
                if isinstance(rail_spec, dict):
                    declared_rail_voltage = _range_pair(rail_spec.get("voltage_v"))
                    if declared_rail_voltage:
                        break
        if declared_rail_voltage is not None and any(abs(a - b) > 1e-6 for a, b in zip(vstep, declared_rail_voltage)):
            unknowns.append({
                "missing": (
                    f"{where}: 声明的阶跃电压区间 {vstep}V 与阶跃源网络 {r_other} 的 rails 电压区间 "
                    f"{declared_rail_voltage}V 不一致，无法确定应使用哪一个"
                ),
                "how_to_get": "统一 rc_models.vstep_v 与对应 rails 电压声明",
            })
            continue
        r_ohms = parse_resistance(r_comp.get("value"))
        c_farads = parse_capacitance(c_comp.get("value"))
        if r_ohms is None or c_farads is None or r_ohms <= 0 or c_farads <= 0:
            unknowns.append({
                "missing": f"{where}: R/C 数值无法解析（{r_des}={r_comp.get('value')!r}, {c_des}={c_comp.get('value')!r}）",
                "how_to_get": "核对元件 Value 或改写为可解析形式（如 10kΩ / 100nF）",
            })
            continue
        tolerances = []
        missing_tolerances = []
        for key in ("r_tolerance", "c_tolerance"):
            if spec.get(key) is None:
                tolerances.append(0.0)
                missing_tolerances.append(key)
                continue
            value = spec[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not (0 <= float(value) < 1):
                tolerances.append(None)
            else:
                tolerances.append(float(value))
        if tolerances[0] is None or tolerances[1] is None:
            unknowns.append({
                "missing": f"{where}: r_tolerance / c_tolerance 无效（应为 0≤tol<1 的小数）",
                "how_to_get": "提供电阻/电容相对容差，例如 0.01 / 0.10",
            })
            continue
        if missing_tolerances:
            unknowns.append({
                "missing": (
                    f"{where}: 未声明 {'/'.join(missing_tolerances)}，释放时间仅按 0 容差标称值估算，"
                    "未覆盖实际容差分布"
                ),
                "how_to_get": "在 rc_models 条目声明 r_tolerance 与 c_tolerance（如 0.01 / 0.10）",
            })
        r_lo = r_ohms * (1.0 - tolerances[0])
        r_hi = r_ohms * (1.0 + tolerances[0])
        c_lo = c_farads * (1.0 - tolerances[1])
        c_hi = c_farads * (1.0 + tolerances[1])
        rc_lo, rc_hi = r_lo * c_lo, r_hi * c_hi

        def release_ms(rc, threshold, step):
            return -rc * math.log(1.0 - threshold / step) * 1000.0

        t_min = release_ms(rc_lo, vth[0], vstep[1])
        t_max = release_ms(rc_hi, vth[1], vstep[0])
        min_req = spec.get("min_release_ms")
        max_req = spec.get("max_release_ms")
        bounds_ok = True
        for key, value in (("min_release_ms", min_req), ("max_release_ms", max_req)):
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) < 0:
                bounds_ok = False
                unknowns.append({
                    "missing": f"{where}: {key} 无效（应为非负毫秒数值）：{value!r}",
                    "how_to_get": "提供非负毫秒数值",
                })
        ev = [
            _param_evidence(
                params,
                f"rc_models[{position}]",
                (
                    f"{name}: R={r_des}={r_comp.get('value')} C={c_des}={c_comp.get('value')} "
                    f"RC=[{rc_lo * 1e6:.3f},{rc_hi * 1e6:.3f}]µs Vstep={vstep}V Vth={vth}V "
                    f"t_release=[{t_min:.3f},{t_max:.3f}]ms"
                ),
            ),
            _component_evidence(facts, r_comp, f"网络 {net}"),
            _component_evidence(facts, c_comp, f"网络 {net}"),
            _pin_evidence(facts, {**t_pin, "designator": t_comp["designator"]}, net=net),
        ]
        if not bounds_ok:
            continue
        if min_req is None and max_req is None:
            unknowns.append({
                "missing": f"{where}: 未声明 min_release_ms / max_release_ms，仅得到估算释放时间 [{t_min:.3f}, {t_max:.3f}]ms",
                "how_to_get": "在 rc_models 中声明允许的释放时间要求后重新核对",
            })
            continue
        tol_note = (
            f"容差 R±{tolerances[0]:g}/C±{tolerances[1]:g}"
            if any(tolerances) else "未声明容差，按 0 容差计"
        )
        base = (
            f"理想阶跃一阶 RC 估算（非实测波形；R={r_des}:{r_comp.get('value')}，C={c_des}:{c_comp.get('value')}，"
            f"t=-RC·ln(1-Vth/Vstep)，{tol_note}）：释放时间区间 [{t_min:.3f}, {t_max:.3f}]ms"
        )
        if min_req is not None:
            if t_max < float(min_req):
                hits.append({
                    "rule": "R-011", "cls": "FC-P07", "severity": "P1", "channel": "inferred",
                    "claim": f"待验证：{base} 上限低于要求的最短保持 {min_req}ms",
                    "impact": "复位释放可能早于后级器件要求的最短保持时间，导致上电不可靠。",
                    "verify": "复核 RC 取值、容差与器件阈值；必要时增大 RC 并实测复位释放波形。",
                    "evidence": ev,
                    "unknowns": [],
                })
            elif t_min < float(min_req) <= t_max:
                hits.append({
                    "rule": "R-011", "cls": "FC-P07", "severity": "P2", "channel": "inferred",
                    "claim": f"待验证：{base} 下限低于最短保持 {min_req}ms（区间跨越要求）",
                    "impact": "最坏容差下复位释放可能早于要求。",
                    "verify": "按最坏容差复核 RC，或实测复位释放波形。",
                    "evidence": ev,
                    "unknowns": [],
                })
        if max_req is not None:
            if t_min > float(max_req):
                hits.append({
                    "rule": "R-011", "cls": "FC-P07", "severity": "P1", "channel": "inferred",
                    "claim": f"待验证：{base} 下限超过允许的最长释放时间 {max_req}ms",
                    "impact": "复位释放可能过慢，器件启动时间超出设计上限。",
                    "verify": "复核 RC 取值与阈值；必要时减小 RC 或调整检测阈值。",
                    "evidence": ev,
                    "unknowns": [],
                })
            elif t_min <= float(max_req) < t_max:
                hits.append({
                    "rule": "R-011", "cls": "FC-P07", "severity": "P2", "channel": "inferred",
                    "claim": f"待验证：{base} 上限超过允许的最长释放时间 {max_req}ms（区间跨越要求）",
                    "impact": "最坏容差下复位释放可能过慢。",
                    "verify": "按最坏容差复核 RC，或实测复位释放波形。",
                    "evidence": ev,
                    "unknowns": [],
                })
    return hits, unknowns


def rule_tvs_protection(facts, params=None):
    """R-012: TVS parameter match (VRWM vs normal voltage, Vc vs allowed transient).

    Only checks selection constraints on the same net; entry-to-victim trace
    order is not verified offline and is reported as an unknown.
    """
    from .datasheet import lookup_all

    specs = (params or {}).get("protection")
    hits, unknowns = [], []
    if specs is None:
        return hits, unknowns
    if not isinstance(specs, list):
        return hits, [{
            "missing": "params.protection 必须是数组",
            "how_to_get": "改为保护检查数组，每条含 net/entry/victim/device/pulse/peak_a",
        }]
    index = _component_by_designator(facts)
    for position, spec in enumerate(specs):
        where = f"protection[{position}]"
        if not isinstance(spec, dict):
            unknowns.append({
                "missing": f"{where} 必须是对象",
                "how_to_get": '按 {"net":"VBUS","entry":"J1.1","victim":"U2.VBUS","device":"D1","pulse":"8/20us","peak_a":5} 填写',
            })
            continue
        net = spec.get("net")
        if not isinstance(net, str) or not net:
            unknowns.append({
                "missing": f"{where}.net 必须是非空网络名",
                "how_to_get": "提供被保护网络的网络名",
            })
            continue
        entry_comp, entry_pin, entry_error = _resolve_pin_ref(facts, spec.get("entry"))
        if entry_error:
            unknowns.append({
                "missing": f"{where}.entry 无效：{entry_error}",
                "how_to_get": "提供 '位号.引脚'",
            })
            continue
        victim_ref = spec.get("victim")
        victim_comp, victim_pin, victim_error = _resolve_pin_ref(facts, victim_ref)
        if victim_error:
            unknowns.append({
                "missing": f"{where}.victim 无效：{victim_error}",
                "how_to_get": "提供 '位号.引脚'",
            })
            continue
        device_des = spec.get("device")
        device = index.get(device_des) if isinstance(device_des, str) else None
        if device is None:
            unknowns.append({
                "missing": f"{where}.device 位号 {device_des!r} 不在元件表中",
                "how_to_get": "提供 TVS/ESD 器件位号",
            })
            continue
        spec_hit_start = len(hits)
        device_nets = {p.get("net") for p in device.get("pins", []) if p.get("net")}
        if net not in device_nets:
            hits.append({
                "rule": "R-012", "cls": "FC-P04", "severity": "P1", "channel": "deterministic",
                "claim": f"声明的保护器件 {device['designator']} 未连接到被保护网络 {net}（已连接网络：{', '.join(sorted(device_nets)) or '无'}）",
                "impact": "保护器件不在声明的被保护网络上，无法对该网络提供钳位。",
                "verify": "核对保护器件位号与连接；若保护其他网络请修正保护声明。",
                "evidence": [
                    _component_evidence(facts, device, f"被保护网络 {net}"),
                    _param_evidence(params, f"protection[{position}]", f"net={net} entry={spec.get('entry')} victim={victim_ref} device={device_des}"),
                ],
                "unknowns": [],
            })
            continue
        if entry_pin.get("net") != net or victim_pin.get("net") != net:
            unknowns.append({
                "missing": (
                    f"{where}: entry/victim 不在声明网络 {net}（entry={entry_pin.get('net')}, "
                    f"victim={victim_pin.get('net')}），跨网络保护路径需电路模型"
                ),
                "how_to_get": "确认 entry/victim 是否在同一被保护网络，或补充串联器件模型",
            })
            continue
        other_device_nets = sorted({p.get("net") for p in device.get("pins", []) if p.get("net") and p.get("net") != net})
        if not any(is_ground_net(n) for n in other_device_nets):
            unknowns.append({
                "missing": (
                    f"{where}: 保护器件 {device['designator']} 除 {net} 外连接 {other_device_nets or '无其他网络'}，"
                    "未确认回流端接地；依赖实际端压的 TVS 选型判定已停止（接其他电源轨不等同于接地；阵列通道未建模）"
                ),
                "how_to_get": "核对 TVS 回流端接地连接与器件极性/通道定义后重跑",
            })
            continue
        ev_common = [
            _pin_evidence(facts, {**entry_pin, "designator": entry_comp["designator"]}, net=net),
            _pin_evidence(facts, {**victim_pin, "designator": victim_comp["designator"]}, net=net),
            _component_evidence(facts, device, f"保护器件位于网络 {net}"),
        ]

        normal = None
        rail = ((params or {}).get("rails") or {}).get(net)
        if isinstance(rail, dict):
            normal = _range_pair(rail.get("voltage_v"))
        if normal is None:
            signal = ((params or {}).get("signals") or {}).get(net)
            if isinstance(signal, dict):
                normal = _range_pair(signal.get("high_v"))
        vrwm_status, vrwm_fact = _lookup_ds(facts, device, None, "tvs.vrwm")
        if vrwm_status == "missing":
            unknowns.append({
                "missing": f"{where}: 保护器件 {device['designator']} 缺少 tvs.vrwm 手册事实",
                "how_to_get": "在 datasheet_facts.json 补充反向工作电压 VRWM 与来源",
            })
        elif vrwm_status == "conflict":
            unknowns.append({
                "missing": f"{where}: 保护器件 {device['designator']} 的 tvs.vrwm 存在冲突事实",
                "how_to_get": "确认型号/版本后保留单条事实",
            })
        else:
            vrwm = _ds_number(vrwm_fact, ("V",))
            if vrwm is None:
                unknowns.append({
                    "missing": f"{where}: 手册事实 {vrwm_fact.get('id')} 的 VRWM 值/单位不可用",
                    "how_to_get": "单位为 V，值为数值",
                })
            elif normal is None:
                unknowns.append({
                    "missing": f"{where}: 缺少网络 {net} 的正常电压区间（rails/signals），无法核对 VRWM",
                    "how_to_get": f"在 params.rails 或 params.signals 中声明 {net} 的电压区间",
                })
            elif normal[0] > vrwm + EPS:
                hit = {
                    "rule": "R-012", "cls": "FC-P04", "severity": "P1", "channel": "deterministic",
                    "claim": (
                        f"保护器件 {device['designator']} 的反向工作电压 VRWM {vrwm:g}V 低于网络 {net} 正常电压区间下限 "
                        f"{normal[0]:g}V（区间 {normal[0]:g}–{normal[1]:g}V，手册事实 {vrwm_fact.get('id')}）"
                    ),
                    "impact": "正常电压高于 TVS 截止电压，保护器件在正常工作时可能导通或漏电增大。",
                    "verify": "按网络最低正常电压选择 VRWM 更高的 TVS，或确认该电压是否真实存在。",
                    "evidence": ev_common + [
                        _ds_evidence(vrwm_fact, "tvs.vrwm"),
                        _param_evidence(params, f"rails/signals[{net}]", f"{net} 正常电压区间 {normal}V"),
                    ],
                    "unknowns": [],
                }
                hits.append(_apply_fact_quality(hit, [vrwm_fact]))
            elif normal[1] > vrwm + EPS:
                hits.append({
                    "rule": "R-012", "cls": "FC-P04", "severity": "P2", "channel": "inferred",
                    "claim": (
                        f"待验证：保护器件 {device['designator']} 的 VRWM {vrwm:g}V 位于网络 {net} 正常电压区间 "
                        f"[{normal[0]:g},{normal[1]:g}]V 内，区间上限高于 VRWM（手册事实 {vrwm_fact.get('id')}）"
                    ),
                    "impact": "最高正常电压可能超过 TVS 截止电压；是否发生取决于实际工作点。",
                    "verify": "按网络最高正常电压核对 VRWM 余量，必要时更换更高 VRWM 的 TVS。",
                    "evidence": ev_common + [
                        _ds_evidence(vrwm_fact, "tvs.vrwm"),
                        _param_evidence(params, f"rails/signals[{net}]", f"{net} 正常电压区间 {normal}V"),
                    ],
                    "unknowns": [],
                })

        pulse = spec.get("pulse")
        peak = spec.get("peak_a")
        mpns = {v for v in (device.get("manufacturer_part"), device.get("device")) if v}
        vc_facts = lookup_all(facts.get("_datasheet"), mpns, None, "tvs.clamping_voltage")
        if not isinstance(pulse, str) or not pulse.strip():
            unknowns.append({
                "missing": f"{where}: 缺少脉冲条件 pulse（如 8/20us），无法选择 Vc 手册条件",
                "how_to_get": "在 protection 条目中声明 pulse",
            })
        elif isinstance(peak, bool) or not isinstance(peak, (int, float)) or float(peak) <= 0:
            unknowns.append({
                "missing": f"{where}: peak_a 缺失或非正，无法选择 Vc 手册条件",
                "how_to_get": "声明预期峰值电流 peak_a（A）",
            })
        elif not vc_facts:
            unknowns.append({
                "missing": f"{where}: 保护器件 {device['designator']} 缺少 tvs.clamping_voltage 手册事实",
                "how_to_get": "在 datasheet_facts.json 补充钳位电压及脉冲/电流条件与来源",
            })
        else:
            def _norm_pulse(value):
                text = str(value or "").lower().replace("μ", "u").replace("µ", "u")
                return "".join(text.split())

            normalized_pulse = _norm_pulse(pulse)
            matched_pulse = []
            for fact in vc_facts:
                condition = fact.get("condition") or {}
                if not isinstance(condition, dict):
                    continue
                if _norm_pulse(condition.get("pulse")) == normalized_pulse:
                    matched_pulse.append(fact)
            if not matched_pulse:
                unknowns.append({
                    "missing": f"{where}: 手册 Vc 事实的脉冲条件与声明 {pulse} 不匹配",
                    "how_to_get": "核对脉冲波形（如 8/20us）并补充对应条件的手册事实",
                })
            else:
                exact = []
                higher = []
                lower = []
                for fact in matched_pulse:
                    condition = fact.get("condition") or {}
                    current = condition.get("current_a")
                    vc = _ds_limit(fact, ("V",), "max")
                    if not (
                        isinstance(current, (int, float))
                        and not isinstance(current, bool)
                        and vc is not None
                    ):
                        continue
                    entry = (float(current), fact, vc)
                    delta = float(current) - float(peak)
                    if abs(delta) <= 1e-9:
                        exact.append(entry)
                    elif delta > 0:
                        higher.append(entry)
                    else:
                        lower.append(entry)
                if not exact:
                    available = ", ".join(
                        str((fact.get("condition") or {}).get("current_a")) for fact in matched_pulse
                    )
                    if higher:
                        hi_cur, hi_fact, hi_vc = min(higher, key=lambda item: item[0])
                        unknowns.append({
                            "missing": (
                                f"{where}: 手册 Vc 仅有更高电流 {hi_cur:g}A 的条件点（Vc={hi_vc:g}V，事实 {hi_fact.get('id')}），"
                                f"未覆盖声明峰值 {peak}A 的同条件点；更高电流的 Vc 上界不能证明峰值下越界"
                            ),
                            "how_to_get": f"补充脉冲 {pulse} / {peak}A 同条件点的 Vc 事实，或按曲线保守评估",
                        })
                    else:
                        unknowns.append({
                            "missing": f"{where}: 手册 Vc 仅覆盖电流 {available}A，未覆盖声明峰值 {peak}A",
                            "how_to_get": "补充声明峰值同条件（或更高电流）的 Vc 曲线点，或核对 peak_a 声明",
                        })
                else:
                    guaranteed = [entry for entry in exact if not _fact_is_typical(entry[1])]
                    pool = guaranteed or exact
                    vc_values = {round(vc, 9) for _, _, vc in pool}
                    if len(vc_values) > 1:
                        unknowns.append({
                            "missing": f"{where}: 脉冲 {pulse} / {peak}A 存在多个不同 Vc 事实（{[f.get('id') for _, f, _ in pool]}）",
                            "how_to_get": "确认适用条件/版本后保留单条同条件事实",
                        })
                        vc_fact = vc = current = None
                    else:
                        current, vc_fact, vc = pool[0]
                    if vc is not None:
                        allowed_raw = spec.get("allow_transient_v")
                        allowed_range = None
                        allowed_source = None
                        allowed_fact = None
                        if allowed_raw is not None:
                            allowed_range = _number_range(allowed_raw)
                            if allowed_range is None:
                                unknowns.append({
                                    "missing": f"{where}: allow_transient_v 无效：{allowed_raw!r}",
                                    "how_to_get": "提供正的伏特数值或 [min,max]",
                                })
                            else:
                                allowed_source = "declared"
                        if allowed_range is None and allowed_raw is None:
                            vstatus, vfact = _lookup_ds(facts, victim_comp, victim_pin.get("pad"), "pin.abs_max_voltage")
                            if vstatus == "ok":
                                limit_v = _ds_limit(vfact, ("V",), "max")
                                if limit_v is not None:
                                    allowed_range = (limit_v, limit_v)
                                    allowed_source = "abs_max"
                                    allowed_fact = vfact
                            elif vstatus == "conflict":
                                unknowns.append({
                                    "missing": f"{where}: {victim_ref} 的 pin.abs_max_voltage 存在冲突事实",
                                    "how_to_get": "确认条件后保留单条事实",
                                })
                            elif vstatus == "missing":
                                unknowns.append({
                                    "missing": f"{where}: 缺少 allow_transient_v 或 {victim_ref} 的 pin.abs_max_voltage",
                                    "how_to_get": "在 protection 条目声明 allow_transient_v，或补充 victim 引脚 abs max 手册事实",
                                })
                        if allowed_range is not None:
                            allowed_lo, allowed_hi = allowed_range
                            ev = ev_common + [
                                _ds_evidence(vc_fact, "tvs.clamping_voltage"),
                                _param_evidence(
                                    params,
                                    f"protection[{position}]",
                                    (
                                        f"net={net} entry={spec.get('entry')} victim={victim_ref} pulse={pulse} "
                                        f"peak_a={peak}A Vc={vc:g}V@{current:g}A allowed=[{allowed_lo:g},{allowed_hi:g}]V ({allowed_source})"
                                    ),
                                ),
                            ]
                            if allowed_fact is not None:
                                ev.append(_ds_evidence(allowed_fact, "pin.abs_max_voltage"))
                            if vc > allowed_hi + EPS:
                                if allowed_source == "declared":
                                    hit = {
                                        "rule": "R-012", "cls": "FC-P04", "severity": "P1", "channel": "deterministic",
                                        "claim": (
                                            f"在声明脉冲 {pulse} / {peak}A 下，保护器件 {device['designator']} 的手册最大钳位电压 Vc {vc:g}V "
                                            f"超过受保护端 {victim_ref} 声明的允许瞬态 {allowed_hi:g}V（事实 {vc_fact.get('id')}）："
                                            "按保证值选型不满足要求（实际残压可能低于最大保证值，但无法保证不超过允许瞬态）"
                                        ),
                                        "impact": "按手册最大保证值，该 TVS 不能保证把残压限制在受保护端允许瞬态以内；是否实际过压取决于器件典型值与浪涌波形。",
                                        "verify": "核对浪涌等级与被保护端允许瞬态；必要时更换更低 Vc 的 TVS、增加二级保护或减小峰值电流。",
                                        "evidence": ev,
                                        "unknowns": [],
                                    }
                                    hits.append(_apply_fact_quality(hit, [vc_fact], ("pulse", "current_a")))
                                else:
                                    hit = {
                                        "rule": "R-012", "cls": "FC-P04", "severity": "P1", "channel": "inferred",
                                        "claim": (
                                            f"待验证：在声明脉冲 {pulse} / {peak}A 下，保护器件 {device['designator']} 的钳位电压 Vc {vc:g}V "
                                            f"超过 {victim_ref} 引脚绝对最大额定 {allowed_hi:g}V（以 abs max 近似允许瞬态；手册事实 {vc_fact.get('id')}）"
                                        ),
                                        "impact": "钳位残压高于引脚绝对最大额定，可能造成过压应力；实际瞬态允许值需查手册。",
                                        "verify": "核对受保护端允许瞬态与手册 abs max 条件；必要时声明 allow_transient_v 或更换 TVS。",
                                        "evidence": ev,
                                        "unknowns": [],
                                    }
                                    hits.append(_apply_fact_quality(hit, [vc_fact], ("pulse", "current_a")))
                            elif vc > allowed_lo + EPS:
                                hits.append({
                                    "rule": "R-012", "cls": "FC-P04", "severity": "P2", "channel": "inferred",
                                    "claim": (
                                        f"待验证：在声明脉冲 {pulse} / {peak}A 下，Vc {vc:g}V 位于允许瞬态区间 "
                                        f"[{allowed_lo:g},{allowed_hi:g}]V 内，可能超过下限（手册事实 {vc_fact.get('id')}）"
                                    ),
                                    "impact": "取决于实际允许瞬态取值的下限，钳位残压可能超限。",
                                    "verify": "确认受保护端允许瞬态的具体保证值。",
                                    "evidence": ev,
                                    "unknowns": [],
                                })
        geometry_present = bool((facts.get("geometry") or {}).get("pads"))
        if not geometry_present:
            unknowns.append({
                "missing": (
                    f"{where}: TVS {device['designator']} 位于接口 {spec.get('entry')} 入口的走线顺序未验证"
                    "（缺少铜几何；同网不代表位于入口）"
                ),
                "how_to_get": "结合 PCB 走线连通图/布局核对 入口→TVS→victim 的顺序",
                "residual": True,
            })
        else:
            from .copper import get_copper_graph
            graph = get_copper_graph(facts)
            reasons = graph.net_unknown_reasons(net)
            entry_node = graph.pad_node(entry_comp["designator"], entry_pin.get("pad"))
            victim_node = graph.pad_node(victim_comp["designator"], victim_pin.get("pad"))
            tvs_nodes = [
                graph.pad_node(device["designator"], p.get("pad"))
                for p in device.get("pins", [])
                if p.get("net") == net
                and graph.pad_node(device["designator"], p.get("pad")) is not None
            ]
            if reasons:
                unknowns.append({
                    "missing": (
                        f"{where}: 网络 {net} 铜连通数据不完整（{'；'.join(reasons)}），"
                        "入口→TVS→victim 走线顺序未验证"
                    ),
                    "how_to_get": "补齐覆铜/过孔层跨度/焊盘几何后重跑",
                    "residual": True,
                })
            elif entry_node is None or victim_node is None or not tvs_nodes:
                unknowns.append({
                    "missing": f"{where}: 缺少入口 {spec.get('entry')} / 被保护端 {victim_ref} / TVS 焊盘几何，走线顺序未验证",
                    "how_to_get": "确认这些元件位于 PCB 且焊盘几何可解析",
                })
            elif not all(graph.connected(entry_node, n) for n in [victim_node] + tvs_nodes):
                hits.append({
                    "rule": "R-012", "cls": "FC-P04", "severity": "P1", "channel": "inferred",
                    "claim": (
                        f"待验证：接口入口 {spec.get('entry')}、保护器件 {device['designator']} 与被保护端 {victim_ref} "
                        f"在网络 {net} 的铜层疑似未全部连通（近似铜图推断）"
                    ),
                    "impact": "按网表声明它们同属一个网络，但近似铜层连通图显示存在未连通的焊盘/铜岛，保护与信号路径可能实际开路，需结合 DRC 复核。",
                    "verify": "核对该网络的走线/过孔/覆铜是否完整连通（或查看 `review --drc` 的未布线/开路项）。",
                    "evidence": ev_common,
                    "unknowns": [],
                })
            else:
                distances = graph.shortest_distances(net, entry_node) or {}
                d_victim = distances.get(victim_node)
                d_tvs = min((distances.get(n) for n in tvs_nodes if distances.get(n) is not None), default=None)
                target_pads = {entry_node, victim_node} | set(tvs_nodes)
                extra_pads = graph.net_summary(net)["pad_count"] > len(target_pads)
                if d_victim is None or d_tvs is None or graph.net_has_pour(net) or extra_pads:
                    reason = "含覆铜/其他分支焊盘（T 分支）" if (graph.net_has_pour(net) or extra_pads) else "路径不可计算"
                    unknowns.append({
                        "missing": (
                            f"{where}: 网络 {net} {reason}，入口→TVS→victim 的物理先后顺序"
                            "无法仅由连通图确定（走线顺序未验证）"
                        ),
                        "how_to_get": "结合 PCB 布局核对 入口→TVS→victim 的物理顺序",
                    })
                elif d_tvs <= d_victim - 0.5:
                    note = (
                        f"铜层连通已验证；最短路估算 入口→TVS {d_tvs:.2f}mm、入口→victim {d_victim:.2f}mm（近似，非走线长度精算）"
                    )
                    for hit in hits[spec_hit_start:]:
                        hit["evidence"].append({
                            "source": _source(facts),
                            "locator": f"铜连通：{spec.get('entry')} → {device['designator']} → {victim_ref}（net={net}）",
                            "excerpt": note,
                        })
                elif d_tvs <= d_victim + 0.5:
                    unknowns.append({
                        "missing": (
                            f"{where}: TVS {device['designator']} 与被保护端 {victim_ref} 到入口 {spec.get('entry')} 的铜层最短路距离接近"
                            f"（{d_tvs:.2f}mm vs {d_victim:.2f}mm），走线先后顺序未验证"
                        ),
                        "how_to_get": "结合 PCB 布局确认 TVS 是否位于接口入口侧",
                        "residual": True,
                    })
                else:
                    hits.append({
                        "rule": "R-012", "cls": "FC-P04", "severity": "P1", "channel": "inferred",
                        "claim": (
                            f"待验证：保护器件 {device['designator']} 到接口入口 {spec.get('entry')} 的铜层最短路（近似 {d_tvs:.2f}mm）"
                            f"大于被保护端 {victim_ref}（{d_victim:.2f}mm），可能未位于入口侧"
                        ),
                        "impact": "若 TVS 位于被保护端之后，接口浪涌会先经过被保护端引脚再到达保护点。",
                        "verify": "结合 PCB 布局核对 入口→TVS→victim 的物理顺序；必要时将 TVS 移近接口入口。",
                        "evidence": ev_common + [{
                            "source": _source(facts),
                            "locator": f"铜连通最短路估算：{spec.get('entry')} → {device['designator']} {d_tvs:.2f}mm；→ {victim_ref} {d_victim:.2f}mm",
                            "excerpt": "基于铜连通图代表点最短路（近似，非走线长度精算）",
                        }],
                        "unknowns": [],
                    })
    return hits, unknowns


def _point_in_pad_region(pad, x, y, eps=1e-6):
    """Point-in-pad test using the pad's own rotation and nominal dimensions."""
    angle = float(pad.get("rotation_deg") or 0.0)
    rad = math.radians(angle)
    dx = float(x) - float(pad.get("x_mm", 0.0))
    dy = float(y) - float(pad.get("y_mm", 0.0))
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    lx = dx * cos_a + dy * sin_a
    ly = -dx * sin_a + dy * cos_a
    w = float(pad.get("nominal_width_mm") or pad.get("width_mm") or 0.0)
    h = float(pad.get("nominal_height_mm") or pad.get("height_mm") or 0.0)
    if w <= 0 or h <= 0:
        return False
    shape = str(pad.get("shape") or "RECT").upper()
    if shape in ("RECT", "RECTANGLE", "SQUARE"):
        return abs(lx) <= w / 2.0 + eps and abs(ly) <= h / 2.0 + eps
    if shape in ("ELLIPSE", "OVAL", "CIRCLE", "ROUND"):
        return (lx / (w / 2.0)) ** 2 + (ly / (h / 2.0)) ** 2 <= 1.0 + eps
    return abs(lx) <= w / 2.0 + eps and abs(ly) <= h / 2.0 + eps


def rule_thermal_vias(facts, params=None):
    """R-016: count same-net vias inside a declared thermal pad region."""
    roles = (params or {}).get("roles") or {}
    geo_params = (params or {}).get("geometry") or {}
    global_min = geo_params.get("thermal_via_min")
    specs = []
    if isinstance(roles, dict):
        for designator in sorted(roles):
            role = roles[designator]
            if isinstance(role, dict) and str(role.get("role") or "").lower() == "thermal_pad":
                specs.append((designator, role))
    hits, unknowns = [], []
    if not specs:
        return hits, unknowns
    geometry = facts.get("geometry") or {}
    pads = geometry.get("pads") or {}
    vias = geometry.get("vias") or []
    eps = 1e-6
    for designator, role in specs:
        where = f"roles.{designator}"
        pad_num = role.get("pad")
        if pad_num is None:
            unknowns.append({
                "missing": f"{where}: 缺少散热焊盘号 pad",
                "how_to_get": '例如 {"role":"thermal_pad","pad":"9","min_vias":4,"min_hole_mm":0.3}',
            })
            continue
        pad = (pads.get(designator) or {}).get(str(pad_num))
        if not pad:
            unknowns.append({
                "missing": f"{where}: 找不到 {designator}.{pad_num} 的焊盘几何坐标",
                "how_to_get": "确认封装焊盘记录可解析且器件位于 PCB 上",
            })
            continue
        if (str(designator), str(pad_num)) in _duplicate_pad_keys(facts):
            unknowns.append({
                "missing": f"{where}: 散热焊盘 {designator}.{pad_num} 存在多个同号物理焊盘，区域映射不唯一，无法计数过孔",
                "how_to_get": "核对封装焊盘号重复问题",
            })
            continue
        min_vias = role.get("min_vias", global_min)
        if isinstance(min_vias, bool) or not isinstance(min_vias, int) or min_vias < 0:
            unknowns.append({
                "missing": f"{where}: 未声明有效的 min_vias / geometry.thermal_via_min（必须是非负整数）：{min_vias!r}",
                "how_to_get": "在角色或 geometry.thermal_via_min 中声明整数的最少过孔数",
            })
            continue
        min_hole = role.get("min_hole_mm", 0) or 0
        if isinstance(min_hole, bool) or not isinstance(min_hole, (int, float)) or float(min_hole) < 0:
            unknowns.append({
                "missing": f"{where}: min_hole_mm 无效：{min_hole!r}",
                "how_to_get": "提供非负毫米孔径阈值",
            })
            continue
        actual_net = pad.get("net")
        declared_net = role.get("net")
        if declared_net is not None and actual_net and declared_net != actual_net:
            unknowns.append({
                "missing": (
                    f"{where}: 声明的散热焊盘网络 {declared_net!r} 与焊盘实际网络 {actual_net!r} 不一致，无法唯一确定计数网络"
                ),
                "how_to_get": "修正 roles 中的 net 声明或核对 PAD_NET 记录",
            })
            continue
        net = actual_net
        if not net:
            unknowns.append({
                "missing": f"{where}: 散热焊盘 {designator}.{pad_num} 没有可识别的网络（PAD_NET 缺失）",
                "how_to_get": "核对 PAD_NET 记录",
            })
            continue
        half_w = float(pad.get("width_mm") or 0) / 2.0
        half_h = float(pad.get("height_mm") or 0) / 2.0
        if half_w <= 0 or half_h <= 0:
            unknowns.append({
                "missing": f"{where}: 散热焊盘 {designator}.{pad_num} 缺少宽/高尺寸",
                "how_to_get": "确认封装 PAD 记录含 width/height",
            })
            continue
        shape = str(pad.get("shape") or "RECT").upper()
        if shape not in ("RECT", "RECTANGLE", "SQUARE", "ELLIPSE", "OVAL", "CIRCLE", "ROUND"):
            unknowns.append({
                "missing": f"{where}: 散热焊盘 {designator}.{pad_num} 形状 {shape!r} 未建模，无法精确判断过孔是否位于焊盘内",
                "how_to_get": "确认封装焊盘形状（矩形/椭圆/圆）或人工核对该区域过孔",
            })
            continue
        in_region = [
            v for v in vias
            if _point_in_pad_region(pad, v.get("x_mm", 0), v.get("y_mm", 0), eps)
        ]
        incomplete = [v for v in in_region if not v.get("net") or not v.get("hole_mm")]
        if incomplete:
            unknowns.append({
                "missing": f"{where}: 焊盘区域内有 {len(incomplete)} 个过孔缺少网络/孔径属性，无法完整计数",
                "how_to_get": "确认过孔记录属性完整或人工核对该区域过孔",
            })
            continue
        same_net = [
            v for v in in_region
            if v.get("net") == net and float(v.get("hole_mm") or 0) >= float(min_hole) - eps
        ]
        evidence = [
            _param_evidence(
                params,
                f"{where}",
                (
                    f"{designator}.{pad_num} 旋转后真实{shape}轮廓（标称 {pad.get('nominal_width_mm', pad['width_mm'])}×{pad.get('nominal_height_mm', pad['height_mm'])}mm）要求 ≥{min_vias:g} 个同网络 {net} "
                    f"且孔径 ≥{min_hole:g}mm 的过孔，离线解析计数 {len(same_net)} 个"
                ),
            ),
            {
                "source": _source(facts),
                "locator": f"焊盘 {designator}.{pad_num} 中心 ({pad['x_mm']},{pad['y_mm']})mm net={net}",
                "excerpt": (
                    f"pad {designator}.{pad_num} centre=({pad['x_mm']},{pad['y_mm']})mm "
                    f"size=({pad['width_mm']},{pad['height_mm']})mm net={net}"
                ),
            },
        ]
        for via in same_net[:12]:
            evidence.append({
                "source": _source(facts),
                "locator": f"过孔 ({via['x_mm']},{via['y_mm']})mm net={via.get('net')} hole={via.get('hole_mm')}mm",
                "excerpt": (
                    f"VIA net={via.get('net')} hole={via.get('hole_mm')}mm "
                    f"diameter={via.get('diameter_mm')}mm type={via.get('via_type')}"
                ),
            })
        if len(same_net) < float(min_vias):
            hits.append({
                "rule": "R-016", "cls": "FC-G02", "severity": "P1", "channel": "deterministic",
                "claim": (
                    f"散热焊盘 {designator}.{pad_num} 区域内同网络 {net} 且孔径≥{min_hole:g}mm 的过孔数为 {len(same_net)}，"
                    f"少于声明要求 {min_vias:g}（按焊盘自身旋转与标称轮廓计数；未验证层跨度与铜连通）"
                ),
                "impact": "按声明阈值与焊盘区域计数，散热/接地过孔数量不足，可能增大热阻与接地阻抗。",
                "verify": "核对散热/接地过孔布置与层跨度；增加过孔并重建覆铜后复检。",
                "evidence": evidence,
                "unknowns": [],
            })
        unknowns.append({
            "missing": (
                f"{where}: 过孔层跨度无法从离线记录确认（VIA 记录仅含 viaType，不含起始/结束层），"
                "未验证是否贯通至所需层，也未验证过孔与散热焊盘在铜层是否直接相连"
            ),
            "how_to_get": "人工核对过孔属性（盲/埋/通孔）及铜层连接，或提供层跨度声明",
            "residual": True,
        })
    return hits, unknowns


def _ds_rating_value(fact, allow_unit=("V",)):
    """Conservative lower bound of a scalar/range datasheet rating."""
    interval = _ds_rating_interval(fact, allow_unit)
    return interval[0] if interval else None


def _ds_rating_interval(fact, allow_unit=("V",)):
    """Return (lower, upper) rating in the fact unit, or None when invalid."""
    if fact.get("unit") not in allow_unit:
        return None
    value = fact.get("value")
    if isinstance(value, dict):
        values = []
        for k in ("min", "max"):
            v = value.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                values.append(float(v))
        if not values:
            return None
        return min(values), max(values)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number, number


def rule_fuse_protection(facts, params=None):
    """R-013: fuse series path, rated voltage, breaking capacity, optional trip time."""
    from .datasheet import lookup_all

    specs = (params or {}).get("fuses")
    hits, unknowns = [], []
    if specs is None:
        return hits, unknowns
    if not isinstance(specs, list):
        return hits, [{
            "missing": "params.fuses 必须是数组",
            "how_to_get": "改为保险丝检查数组，每条含 device/input/output 与电路条件",
        }]
    index = _component_by_designator(facts)
    for position, spec in enumerate(specs):
        where = f"fuses[{position}]"
        if not isinstance(spec, dict):
            unknowns.append({
                "missing": f"{where} 必须是对象",
                "how_to_get": '按 {"device":"F1","input":"J1.VBUS","output":"U2.VBUS"} 填写',
            })
            continue
        spec_hit_start = len(hits)
        device_des = spec.get("device")
        device = index.get(device_des) if isinstance(device_des, str) else None
        if device is None:
            unknowns.append({
                "missing": f"{where}.device 位号 {device_des!r} 不在元件表中",
                "how_to_get": "提供保险丝位号",
            })
            continue
        in_comp, in_pin, in_error = _resolve_pin_ref(facts, spec.get("input"))
        if in_error:
            unknowns.append({
                "missing": f"{where}.input 无效：{in_error}",
                "how_to_get": "提供 '位号.引脚'（电源入口侧）",
            })
            continue
        out_comp, out_pin, out_error = _resolve_pin_ref(facts, spec.get("output"))
        if out_error:
            unknowns.append({
                "missing": f"{where}.output 无效：{out_error}",
                "how_to_get": "提供 '位号.引脚'（负载侧）",
            })
            continue
        in_net = in_pin.get("net") or ""
        out_net = out_pin.get("net") or ""
        if not in_net or not out_net:
            unknowns.append({
                "missing": f"{where}: input/output 引脚网络为空（{in_net or '空'} / {out_net or '空'}），无法核对串联路径",
                "how_to_get": "核对网表中声明引脚的连接",
            })
            continue
        ev_common = [
            _pin_evidence(facts, {**in_pin, "designator": in_comp["designator"]}, net=in_net),
            _pin_evidence(facts, {**out_pin, "designator": out_comp["designator"]}, net=out_net),
            _component_evidence(facts, device, f"串联路径声明 {in_net}→{out_net}"),
            _param_evidence(params, f"fuses[{position}]", f"device={device_des} input={spec.get('input')}({in_net}) output={spec.get('output')}({out_net})"),
        ]

        mpns_device = {v for v in (device.get("manufacturer_part"), device.get("device")) if v}
        ptc_facts = lookup_all(facts.get("_datasheet"), mpns_device, None, "ptc.max_fault_current") + \
            lookup_all(facts.get("_datasheet"), mpns_device, None, "ptc.rated_voltage")
        if ptc_facts:
            unknowns.append({
                "missing": (
                    f"{where}: {device['designator']} 的手册事实为 ptc.max_fault_current/ptc.rated_voltage"
                    "（自恢复 PPTC），不是一次性保险丝的 fuse.* 分断参数；R-013 熔断/灭弧模型不适用于 PPTC"
                ),
                "how_to_get": "确认器件为一次性保险丝还是 PPTC；PPTC 需按保持/动作电流、最大故障电流与适用电压单独核对",
            })
            continue
        if in_net == out_net:
            hits.append({
                "rule": "R-013", "cls": "FC-P04", "severity": "P1", "channel": "deterministic",
                "claim": f"声明保险丝 {device['designator']} 的输入与输出同属网络 {in_net}，保险丝未串联在电源通路中",
                "impact": "输入与输出同名网络时，保险丝不在串联必经路径上，短路时无法切断负载电流。",
                "verify": "核对保险丝两端网络：保险丝必须跨接在入口网络与负载网络之间。",
                "evidence": ev_common,
                "unknowns": [],
            })
            continue
        fuse_nets = {p.get("net") for p in device.get("pins", []) if p.get("net")}
        if in_net not in fuse_nets or out_net not in fuse_nets:
            hits.append({
                "rule": "R-013", "cls": "FC-P04", "severity": "P1", "channel": "deterministic",
                "claim": (
                    f"保险丝 {device['designator']} 未跨接在 {in_net} 与 {out_net} 之间"
                    f"（保险丝已连接网络：{', '.join(sorted(fuse_nets)) or '无'}）"
                ),
                "impact": "按声明路径，保险丝不在这两个网络之间，无法对负载侧提供串联过流保护。",
                "verify": "核对保险丝位号与引脚网络，或修正 fuses 声明中的 input/output。",
                "evidence": ev_common,
                "unknowns": [],
            })
            continue

        bypass = []
        bridge_unknowns = []
        for comp in facts.get("components", []):
            if comp["designator"] == device["designator"]:
                continue
            des = comp["designator"]
            nets = {p.get("net") for p in comp.get("pins", []) if p.get("net")}
            if not (in_net in nets and out_net in nets):
                continue
            upper = des.upper()
            if is_capacitor(des):
                continue  # capacitor blocks DC; it does not bypass the fuse for fault current
            if upper.startswith("R"):
                raw = str(comp.get("value") or "").strip().upper()
                if raw in ("DNP", "NC", "NF") or "不贴" in raw:
                    continue
                ohms = parse_resistance(comp.get("value"))
                if ohms is None:
                    bridge_unknowns.append(des)
                elif ohms <= 1.0:
                    bypass.append(des)  # 0Ω / ≤1Ω shunt bridges the fuse
                continue
            if re.match(r"^(?:L|FB)\d", upper):
                bypass.append(des)  # inductor / ferrite bead conducts DC around the fuse
                continue
            if re.match(r"^(?:D|Q)\d", upper):
                bridge_unknowns.append(des)  # direction/gate state not modeled
                continue
            bridge_unknowns.append(des)
        if bypass:
            hits.append({
                "rule": "R-013", "cls": "FC-P04", "severity": "P1", "channel": "deterministic",
                "claim": (
                    f"存在绕过保险丝 {device['designator']} 的并联路径（直流通路）：{', '.join(sorted(bypass))} "
                    f"同时连接 {in_net} 与 {out_net}（仅计入 ≤1Ω 电阻/电感/磁珠；电容与未建模方向的半导体未计入）"
                ),
                "impact": "并联直流路径可在保险丝熔断后继续供电或分流，使保险丝不能切断故障电流。",
                "verify": "核对并联器件功能；若为必要的保护/滤波支路，请确认其不会旁路保险丝。",
                "evidence": ev_common + [
                    _component_evidence(facts, index[b], f"跨接 {in_net} ↔ {out_net}")
                    for b in sorted(bypass)[:4] if b in index
                ],
                "unknowns": [],
            })
        if bridge_unknowns:
            unknowns.append({
                "missing": (
                    f"{where}: 同时连接 {in_net} 与 {out_net} 的器件 {', '.join(sorted(bridge_unknowns))} "
                    "无法归类为明确旁路（阻值未知或为有源器件），是否旁路保险丝未判定"
                ),
                "how_to_get": "核对这些器件的功能/阻值及是否构成直流旁路；必要时在原理图中确认",
            })

        circuit = _number_range(spec.get("circuit_voltage_v"))
        if circuit is None:
            for net in (in_net, out_net):
                rail = ((params or {}).get("rails") or {}).get(net)
                if isinstance(rail, dict):
                    circuit = _range_pair(rail.get("voltage_v"))
                    if circuit:
                        break
        if circuit is None:
            unknowns.append({
                "missing": f"{where}: 缺少电路电压区间 circuit_voltage_v（或 rails[{in_net}/{out_net}].voltage_v）",
                "how_to_get": "提供 [min,max] 伏特值或声明对应电源轨",
            })
        else:
            rv_status, rv_fact = _lookup_ds(facts, device, None, "fuse.rated_voltage")
            if rv_status == "missing":
                unknowns.append({
                    "missing": f"{where}: 保险丝 {device['designator']} 缺少 fuse.rated_voltage 手册事实",
                    "how_to_get": "在 datasheet_facts.json 补充额定电压与来源",
                })
            elif rv_status == "conflict":
                unknowns.append({
                    "missing": f"{where}: 保险丝 {device['designator']} 的 fuse.rated_voltage 存在冲突事实",
                    "how_to_get": "确认型号/版本后保留单条事实",
                })
            else:
                rating_interval = _ds_rating_interval(rv_fact, ("V",))
                if rating_interval is None:
                    unknowns.append({
                        "missing": f"{where}: 手册事实 {rv_fact.get('id')} 的额定电压值/单位不可用",
                        "how_to_get": "单位为 V，值为数值或递增区间",
                    })
                else:
                    rated_lo, rated_hi = rating_interval
                    rated_text = f"{rated_lo:g}V" if rated_lo == rated_hi else f"{rated_lo:g}–{rated_hi:g}V"
                    rv_allowed = ("parameter", "table", "pulse", "current_a")
                    if circuit[0] > rated_hi + EPS:
                        hit = {
                            "rule": "R-013", "cls": "FC-P04", "severity": "P0", "channel": "deterministic",
                            "claim": (
                                f"保险丝 {device['designator']} 额定电压 {rated_text} 低于声明电路电压区间下限 "
                                f"{circuit[0]:g}V（区间 {circuit[0]:g}–{circuit[1]:g}V，手册事实 {rv_fact.get('id')}）"
                            ),
                            "impact": "电路电压高于保险丝额定电压上限，熔断时可能无法安全灭弧或造成持续拉弧。",
                            "verify": "按最高电路电压选择额定电压足够的保险丝，核对手册分断条件。",
                            "evidence": ev_common + [
                                _ds_evidence(rv_fact, "fuse.rated_voltage"),
                                _param_evidence(params, f"fuses[{position}].circuit_voltage_v", f"电路电压区间 {circuit}V"),
                            ],
                            "unknowns": [],
                        }
                        hits.append(_apply_fact_quality(hit, [rv_fact], rv_allowed))
                    elif circuit[1] > rated_lo + EPS:
                        hits.append({
                            "rule": "R-013", "cls": "FC-P04", "severity": "P2", "channel": "inferred",
                            "claim": (
                                f"待验证：保险丝 {device['designator']} 额定电压 {rated_text} 与声明电路电压区间 "
                                f"[{circuit[0]:g},{circuit[1]:g}]V 存在交叉，区间上限高于额定下限（手册事实 {rv_fact.get('id')}）"
                            ),
                            "impact": "最高电路电压可能超过保险丝额定电压（取决于额定值具体档位与实际电源条件）。",
                            "verify": "按最高电路电压核对保险丝具体额定电压档位与降额。",
                            "evidence": ev_common + [
                                _ds_evidence(rv_fact, "fuse.rated_voltage"),
                                _param_evidence(params, f"fuses[{position}].circuit_voltage_v", f"电路电压区间 {circuit}V"),
                            ],
                            "unknowns": [],
                        })
                        hits[-1] = _apply_fact_quality(hits[-1], [rv_fact], rv_allowed)

        sc = _number_range(spec.get("short_circuit_current_a"))
        if sc is None:
            unknowns.append({
                "missing": f"{where}: 缺少预期短路电流 short_circuit_current_a",
                "how_to_get": "提供预期短路电流数值或 [min,max]（A）",
            })
        else:
            bc_status, bc_fact = _lookup_ds(facts, device, None, "fuse.breaking_capacity")
            if bc_status == "missing":
                mpns = {v for v in (device.get("manufacturer_part"), device.get("device")) if v}
                ptc_facts = lookup_all(facts.get("_datasheet"), mpns, None, "ptc.max_fault_current")
                if ptc_facts:
                    unknowns.append({
                        "missing": (
                            f"{where}: {device['designator']} 的手册事实为 ptc.max_fault_current（自恢复 PPTC 最大故障电流），"
                            "不是熔断器分断能力；R-013 的 fuse.breaking_capacity 判定不适用于该器件"
                        ),
                        "how_to_get": "确认器件为一次性保险丝还是 PPTC；PPTC 需按保持/动作电流与最大故障电流单独核对",
                    })
                else:
                    unknowns.append({
                        "missing": f"{where}: 保险丝 {device['designator']} 缺少 fuse.breaking_capacity 手册事实",
                        "how_to_get": "在 datasheet_facts.json 补充分断能力与来源",
                    })
            elif bc_status == "conflict":
                unknowns.append({
                    "missing": f"{where}: 保险丝 {device['designator']} 的 fuse.breaking_capacity 存在冲突事实",
                    "how_to_get": "确认条件后保留单条事实",
                })
            else:
                cap_interval = _ds_rating_interval(bc_fact, ("A", "mA"))
                if cap_interval is not None and bc_fact.get("unit") == "mA":
                    cap_interval = (cap_interval[0] / 1000.0, cap_interval[1] / 1000.0)
                if cap_interval is None or cap_interval[0] <= 0:
                    unknowns.append({
                        "missing": f"{where}: 手册事实 {bc_fact.get('id')} 的分断能力值/单位不可用",
                        "how_to_get": "单位为 A 或 mA，值为正数值或递增区间",
                    })
                elif sc[1] <= 0:
                    unknowns.append({
                        "missing": f"{where}: short_circuit_current_a 必须为正：{sc}",
                        "how_to_get": "提供正数或正区间（A）",
                    })
                else:
                    cap_lo, cap_hi = cap_interval
                    cap_text = f"{cap_lo:g}A" if cap_lo == cap_hi else f"{cap_lo:g}–{cap_hi:g}A"
                    bc_allowed = ("parameter", "table", "pulse", "current_a")
                    if sc[0] > cap_hi + EPS:
                        hit = {
                            "rule": "R-013", "cls": "FC-P04", "severity": "P0", "channel": "deterministic",
                            "claim": (
                                f"保险丝 {device['designator']} 预期短路电流下限 {sc[0]:g}A 超过手册分断能力 "
                                f"{cap_text}（手册事实 {bc_fact.get('id')}）"
                            ),
                            "impact": "短路电流超过保险丝分断能力上限，故障时可能无法安全切断或造成爆裂/持续拉弧。",
                            "verify": "核对该电源的预期短路电流与保险丝分断能力；选择分断能力更高的保险丝。",
                            "evidence": ev_common + [
                                _ds_evidence(bc_fact, "fuse.breaking_capacity"),
                                _param_evidence(params, f"fuses[{position}].short_circuit_current_a", f"预期短路电流区间 {sc}A"),
                            ],
                            "unknowns": [],
                        }
                        hits.append(_apply_fact_quality(hit, [bc_fact], bc_allowed))
                    elif sc[1] > cap_lo + EPS:
                        hits.append({
                            "rule": "R-013", "cls": "FC-P04", "severity": "P1", "channel": "inferred",
                            "claim": (
                                f"待验证：保险丝 {device['designator']} 预期短路电流区间 [{sc[0]:g},{sc[1]:g}]A "
                                f"与手册分断能力 {cap_text} 存在交叉（手册事实 {bc_fact.get('id')}）"
                            ),
                            "impact": "最坏短路条件下电流可能超过分断能力；是否发生取决于实际电源阻抗与器件分档。",
                            "verify": "按最坏电源阻抗复核预期短路电流，并核对保险丝分断能力。",
                            "evidence": ev_common + [
                                _ds_evidence(bc_fact, "fuse.breaking_capacity"),
                                _param_evidence(params, f"fuses[{position}].short_circuit_current_a", f"预期短路电流区间 {sc}A"),
                            ],
                            "unknowns": [],
                        })
                        hits[-1] = _apply_fact_quality(hits[-1], [bc_fact], bc_allowed)

        max_clear = spec.get("max_clear_ms")
        if max_clear is not None:
            if isinstance(max_clear, bool) or not isinstance(max_clear, (int, float)) or not math.isfinite(float(max_clear)) or float(max_clear) <= 0:
                unknowns.append({
                    "missing": f"{where}: max_clear_ms 无效：{max_clear!r}",
                    "how_to_get": "提供正的毫秒数值",
                })
            elif sc is None:
                unknowns.append({
                    "missing": f"{where}: 声明 max_clear_ms 但缺少 short_circuit_current_a，无法比较切断时间",
                    "how_to_get": "补充预期短路电流区间",
                })
            else:
                mpns = {v for v in (device.get("manufacturer_part"), device.get("device")) if v}
                trip_facts = lookup_all(facts.get("_datasheet"), mpns, None, "fuse.trip_time")
                eligible = []
                for fact in trip_facts:
                    condition = fact.get("condition") or {}
                    current = condition.get("current_a") if isinstance(condition, dict) else None
                    trip = _ds_number(fact, ("ms",))
                    if (
                        isinstance(current, (int, float))
                        and not isinstance(current, bool)
                        and trip is not None
                        and float(current) <= sc[0]
                    ):
                        eligible.append((float(current), fact, trip))
                if not eligible:
                    unknowns.append({
                        "missing": (
                            f"{where}: 缺少覆盖声明短路电流下限 {sc[0]:g}A 的 fuse.trip_time 曲线点"
                            "（曲线点电流需不高于声明短路电流下限才能作为保守上界）"
                        ),
                        "how_to_get": "在 datasheet_facts.json 补充 fuse.trip_time 及 condition{current_a}",
                    })
                else:
                    current, trip_fact, trip_ms = max(eligible, key=lambda item: item[2])
                    if trip_ms > float(max_clear) + EPS:
                        hit = {
                            "rule": "R-013", "cls": "FC-P04", "severity": "P1", "channel": "inferred",
                            "claim": (
                                f"待验证：按手册时间-电流曲线点 {current:g}A 对应预熔/切断时间 {trip_ms:g}ms"
                                f"（取不高于声明短路电流下限的曲线点作为保守上界；预熔时间不等于总切断时间），可能超过允许切断时间 {max_clear}ms"
                                f"（手册事实 {trip_fact.get('id')}）"
                            ),
                            "impact": "预期短路电流下保险丝切断时间可能超过允许值，上游器件需承受更长时间应力；曲线点低于实际电流，实际切断可能更快。",
                            "verify": "核对时间-电流曲线与实际短路电流；必要时选择更快熔断或更低额定电流的保险丝。",
                            "evidence": ev_common + [
                                _ds_evidence(trip_fact, "fuse.trip_time"),
                                _param_evidence(params, f"fuses[{position}].max_clear_ms", f"最大允许切断时间 {max_clear}ms，短路电流下限 {sc[0]:g}A"),
                            ],
                            "unknowns": [],
                        }
                        hits.append(_apply_fact_quality(hit, [trip_fact], ("pulse", "current_a")))

        geometry_present = bool((facts.get("geometry") or {}).get("pads"))
        if not geometry_present:
            unknowns.append({
                "missing": (
                    f"{where}: 保险丝 {device['designator']} 是否位于接口入口的物理走线顺序未验证"
                    "（缺少铜几何；当前仅核对网表串联拓扑与并联器件）"
                ),
                "how_to_get": "结合 PCB 布局/走线核对 入口→保险丝→负载 的物理顺序",
                "residual": True,
            })
        else:
            from .copper import get_copper_graph

            graph = get_copper_graph(facts)
            reasons = sorted(set(graph.net_unknown_reasons(in_net) + graph.net_unknown_reasons(out_net)))
            in_node = graph.pad_node(in_comp["designator"], in_pin.get("pad"))
            out_node = graph.pad_node(out_comp["designator"], out_pin.get("pad"))
            fuse_in_nodes = [
                graph.pad_node(device["designator"], p.get("pad"))
                for p in device.get("pins", [])
                if p.get("net") == in_net
                and graph.pad_node(device["designator"], p.get("pad")) is not None
            ]
            fuse_out_nodes = [
                graph.pad_node(device["designator"], p.get("pad"))
                for p in device.get("pins", [])
                if p.get("net") == out_net
                and graph.pad_node(device["designator"], p.get("pad")) is not None
            ]
            if reasons:
                unknowns.append({
                    "missing": (
                        f"{where}: 网络 {in_net}/{out_net} 铜连通数据不完整（{'；'.join(reasons)}），"
                        "入口→保险丝→负载 铜层顺序未验证"
                    ),
                    "how_to_get": "补齐覆铜/过孔层跨度/焊盘几何后重跑",
                })
            elif in_node is None or out_node is None or not fuse_in_nodes or not fuse_out_nodes:
                unknowns.append({
                    "missing": f"{where}: 缺少入口 {spec.get('input')} / 负载 {spec.get('output')} / 保险丝焊盘几何，入口→保险丝→负载 铜层顺序未验证",
                    "how_to_get": "确认这些元件位于 PCB 且焊盘几何可解析",
                })
            elif not (
                any(graph.connected(in_node, fn) for fn in fuse_in_nodes)
                and any(graph.connected(out_node, fn) for fn in fuse_out_nodes)
            ):
                hits.append({
                    "rule": "R-013", "cls": "FC-P04", "severity": "P1", "channel": "inferred",
                    "claim": (
                        f"待验证：声明的保险丝路径在铜层疑似未连通：{spec.get('input')}（网络 {in_net}）与 "
                        f"{device['designator']} 疑似未连通，或 {device['designator']} 与 {spec.get('output')}（网络 {out_net}）疑似未连通（近似铜图推断）"
                    ),
                    "impact": "网表声明保险丝串联在入口与负载之间，但近似铜层连通图显示路径断开，实际可能无法供电或保护失效，需结合 DRC 复核。",
                    "verify": "核对该电源路径的走线/过孔/覆铜连通性（或查看 `review --drc` 的未布线/开路项）。",
                    "evidence": ev_common,
                    "unknowns": [],
                })
            else:
                d_in = graph.shortest_distances(in_net, in_node) or {}
                d_out = graph.shortest_distances(out_net, out_node) or {}
                dist_in = min((d_in.get(n) for n in fuse_in_nodes if d_in.get(n) is not None), default=None)
                dist_out = min((d_out.get(n) for n in fuse_out_nodes if d_out.get(n) is not None), default=None)
                in_extra = graph.net_summary(in_net)["pad_count"] > (1 + len(fuse_in_nodes))
                out_extra = graph.net_summary(out_net)["pad_count"] > (1 + len(fuse_out_nodes))
                if (dist_in is None or dist_out is None or graph.net_has_pour(in_net) or graph.net_has_pour(out_net)
                        or in_extra or out_extra):
                    reason = "含覆铜/其他分支焊盘（T 分支）" if (
                        graph.net_has_pour(in_net) or graph.net_has_pour(out_net) or in_extra or out_extra
                    ) else "路径不可计算"
                    unknowns.append({
                        "missing": (
                            f"{where}: 网络 {in_net}/{out_net} {reason}，"
                            "入口→保险丝→负载的物理顺序无法仅由连通图确定（走线顺序未验证）"
                        ),
                        "how_to_get": "结合 PCB 布局/走线核对 入口→保险丝→负载 的物理顺序",
                        "residual": True,
                    })
                else:
                    for hit in hits[spec_hit_start:]:
                        hit["evidence"].append({
                            "source": _source(facts),
                            "locator": f"铜连通：{spec.get('input')} → {device['designator']} → {spec.get('output')}",
                            "excerpt": (
                                f"铜层连通已验证；最短路估算 入口→保险丝 {dist_in:.2f}mm、"
                                f"保险丝→负载 {dist_out:.2f}mm（近似，非走线长度精算）"
                            ),
                        })
    return hits, unknowns


def _point_in_rect(x, y, rect):
    return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]


def _segment_intersects_rect(seg, rect):
    x1, y1, x2, y2 = seg
    if _point_in_rect(x1, y1, rect) or _point_in_rect(x2, y2, rect):
        return True
    corners = [(rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])]
    edges = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]

    def orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_segment(a, b, c):
        return (
            min(a[0], b[0]) - 1e-9 <= c[0] <= max(a[0], b[0]) + 1e-9
            and min(a[1], b[1]) - 1e-9 <= c[1] <= max(a[1], b[1]) + 1e-9
        )

    def intersects(a, b, c, d):
        o1, o2 = orient(a, b, c), orient(a, b, d)
        o3, o4 = orient(c, d, a), orient(c, d, b)
        if ((o1 > 1e-12 and o2 < -1e-12) or (o1 < -1e-12 and o2 > 1e-12)) and (
            (o3 > 1e-12 and o4 < -1e-12) or (o3 < -1e-12 and o4 > 1e-12)
        ):
            return True
        if abs(o1) <= 1e-9 and on_segment(a, b, c):
            return True
        if abs(o2) <= 1e-9 and on_segment(a, b, d):
            return True
        if abs(o3) <= 1e-9 and on_segment(c, d, a):
            return True
        if abs(o4) <= 1e-9 and on_segment(c, d, b):
            return True
        return False

    for a, b in edges:
        if intersects((x1, y1), (x2, y2), a, b):
            return True
    return False


def _point_in_polygon(x, y, polygon):
    inside = False
    count = len(polygon)
    j = count - 1
    for i in range(count):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi):
            inside = not inside
        j = i
    return inside


def _polygon_intersects_rect(polygon, rect):
    if not polygon:
        return False
    for x, y in polygon:
        if _point_in_rect(x, y, rect):
            return True
    corners = [(rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])]
    for cx, cy in corners:
        if _point_in_polygon(cx, cy, polygon):
            return True
    count = len(polygon)
    for i in range(count):
        nxt = (i + 1) % count
        seg = (polygon[i][0], polygon[i][1], polygon[nxt][0], polygon[nxt][1])
        if _segment_intersects_rect(seg, rect):
            return True
    return False


def _pad_rect_overlap(pad, rect):
    """Classify overlap of a pad with an axis-aligned rect.

    Returns "none" (separated), "exact" (definite overlap) or "approx" (bbox
    overlaps but the pad shape is not an exactly modelled rotated rectangle).
    """
    px = float(pad.get("x_mm", 0.0))
    py = float(pad.get("y_mm", 0.0))
    half_w = float(pad.get("width_mm") or 0.0) / 2.0
    half_h = float(pad.get("height_mm") or 0.0) / 2.0
    if not (
        px + half_w >= rect[0] - EPS and px - half_w <= rect[2] + EPS
        and py + half_h >= rect[1] - EPS and py - half_h <= rect[3] + EPS
    ):
        return "none"
    shape = str(pad.get("shape") or "RECT").upper()
    if shape not in ("RECT", "RECTANGLE", "SQUARE"):
        return "approx"
    w = float(pad.get("nominal_width_mm") or pad.get("width_mm") or 0.0)
    h = float(pad.get("nominal_height_mm") or pad.get("height_mm") or 0.0)
    if w <= 0 or h <= 0:
        return "approx"
    angle = float(pad.get("rotation_deg") or 0.0)
    rad = math.radians(angle)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    corners = [(rect[0], rect[1]), (rect[2], rect[1]), (rect[2], rect[3]), (rect[0], rect[3])]
    local_x = [((cx - px) * cos_a + (cy - py) * sin_a) for cx, cy in corners]
    local_y = [(-(cx - px) * sin_a + (cy - py) * cos_a) for cx, cy in corners]
    if (
        max(local_x) < -w / 2.0 - EPS or min(local_x) > w / 2.0 + EPS
        or max(local_y) < -h / 2.0 - EPS or min(local_y) > h / 2.0 + EPS
    ):
        return "none"
    return "exact"


_KEEPOUT_FORBID = ("tracks", "vias", "pours", "components")


def rule_keepout_clearance(facts, params=None):
    """R-017: declared keepout rectangles vs copper/vias/pours/components."""
    geo_params = (params or {}).get("geometry") or {}
    keepouts = geo_params.get("keepouts")
    hits, unknowns = [], []
    if keepouts is None:
        return hits, unknowns
    if not isinstance(keepouts, list):
        return hits, [{
            "missing": "params.geometry.keepouts 必须是数组",
            "how_to_get": "改为禁布区数组，每条含 component 或 bbox_mm",
        }]
    geometry = facts.get("geometry") or {}
    pads_by_designator = geometry.get("pads") or {}
    tracks = geometry.get("tracks") or []
    vias = geometry.get("vias") or []
    pours = geometry.get("pours") or []
    for position, spec in enumerate(keepouts):
        where = f"geometry.keepouts[{position}]"
        if not isinstance(spec, dict):
            unknowns.append({
                "missing": f"{where} 必须是对象",
                "how_to_get": "按 {name, component 或 bbox_mm, margin_mm, layers, forbid} 填写",
            })
            continue
        name = spec.get("name") or where
        source_comp = spec.get("component")
        rect = None
        if spec.get("bbox_mm") is not None:
            bbox = spec.get("bbox_mm")
            if (
                isinstance(bbox, (list, tuple))
                and len(bbox) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in bbox)
            ):
                xs = sorted([float(bbox[0]), float(bbox[2])])
                ys = sorted([float(bbox[1]), float(bbox[3])])
                if xs[1] > xs[0] and ys[1] > ys[0]:
                    rect = [xs[0], ys[0], xs[1], ys[1]]
            if rect is None:
                unknowns.append({
                    "missing": f"{where}: bbox_mm 无效：{bbox!r}",
                    "how_to_get": "提供 [x_min,y_min,x_max,y_max] 毫米坐标（板坐标）",
                })
                continue
        elif isinstance(source_comp, str) and source_comp:
            comp_pads = pads_by_designator.get(source_comp) or {}
            if not comp_pads:
                unknowns.append({
                    "missing": f"{where}: 缺少器件 {source_comp} 的焊盘几何，无法确定禁布区",
                    "how_to_get": "确认封装焊盘可解析，或直接提供 bbox_mm",
                })
                continue
            points = []
            for pad in comp_pads.values():
                px = float(pad.get("x_mm", 0))
                py = float(pad.get("y_mm", 0))
                half_w = float(pad.get("width_mm") or 0) / 2.0
                half_h = float(pad.get("height_mm") or 0) / 2.0
                points.append((px - half_w, py - half_h))
                points.append((px + half_w, py + half_h))
            rect = [
                min(p[0] for p in points), min(p[1] for p in points),
                max(p[0] for p in points), max(p[1] for p in points),
            ]
        else:
            unknowns.append({
                "missing": f"{where}: 需要 component 或 bbox_mm 定义禁布区",
                "how_to_get": "指定源器件位号或 [x_min,y_min,x_max,y_max] 毫米区域",
            })
            continue
        margin_raw = spec.get("margin_mm")
        margin = 0.0
        if margin_raw is not None:
            if isinstance(margin_raw, bool) or not isinstance(margin_raw, (int, float)) or float(margin_raw) < 0:
                unknowns.append({
                    "missing": f"{where}: margin_mm 无效：{margin_raw!r}",
                    "how_to_get": "提供非负毫米外扩值",
                })
                continue
            margin = float(margin_raw)
        rect = [rect[0] - margin, rect[1] - margin, rect[2] + margin, rect[3] + margin]
        layers = spec.get("layers")
        if layers is not None:
            if (
                not isinstance(layers, list)
                or not layers
                or not all(isinstance(v, int) and not isinstance(v, bool) for v in layers)
            ):
                unknowns.append({
                    "missing": f"{where}: layers 必须是非空整数层号数组（如 [1,2]）",
                    "how_to_get": "提供要检查的层号",
                })
                continue
            layer_set = set(layers)
        else:
            layer_set = None
        forbid_raw = spec.get("forbid")
        if forbid_raw is None:
            forbid = set(_KEEPOUT_FORBID)
        elif isinstance(forbid_raw, list) and forbid_raw and all(isinstance(v, str) for v in forbid_raw):
            bad = sorted(set(forbid_raw) - set(_KEEPOUT_FORBID))
            if bad:
                unknowns.append({
                    "missing": f"{where}: forbid 含未知类别 {bad}",
                    "how_to_get": f"仅支持 {list(_KEEPOUT_FORBID)}",
                })
                continue
            forbid = set(forbid_raw)
        else:
            unknowns.append({
                "missing": f"{where}: forbid 必须是类别数组",
                "how_to_get": f"从 {list(_KEEPOUT_FORBID)} 中选择",
            })
            continue
        exempt_components = set()
        if isinstance(source_comp, str) and source_comp:
            exempt_components.add(source_comp)
        for item in (spec.get("exempt_components") or []):
            if isinstance(item, str):
                exempt_components.add(item)
        exempt_nets = {n for n in (spec.get("exempt_nets") or []) if isinstance(n, str)}
        if forbid & {"tracks", "vias", "pours"} and not tracks and not vias and not pours:
            unknowns.append({
                "missing": f"{where}: 工程未解析到走线/过孔/覆铜几何（可能为未布线板或几何抽取为空），无法核对净空",
                "how_to_get": "确认 PCB 已布线并重新运行 facts 检查 geometry.json",
            })
            continue
        pours_complete = True
        if "pours" in forbid:
            unparsed = []
            for pour in pours:
                if "fills" in pour:
                    if pour.get("fills") is None:
                        unparsed.append(pour)
                elif not pour.get("polygons"):
                    unparsed.append(pour)
            if unparsed:
                pours_complete = False
                unknowns.append({
                    "missing": (
                        f"{where}: 有 {len(unparsed)} 条覆铜记录缺少可解析的填充/边界几何，"
                        "覆铜净空核对不完整（走线/过孔/器件仍已核对）"
                    ),
                    "how_to_get": "核对这些 POUR/POURED 记录的路径格式，或人工检查其与禁布区关系",
                })

        conflicts = []

        def layer_ok(layer):
            return layer_set is None or layer in layer_set

        from .copper import point_rect_distance, segment_rect_distance

        rect_cx = (rect[0] + rect[2]) / 2.0
        rect_cy = (rect[1] + rect[3]) / 2.0
        rect_hw = (rect[2] - rect[0]) / 2.0
        rect_hh = (rect[3] - rect[1]) / 2.0
        if "tracks" in forbid:
            for track in tracks:
                if not layer_ok(track.get("layer")):
                    continue
                if track.get("net") in exempt_nets:
                    continue
                half = float(track.get("width_mm") or 0) / 2.0
                dist = segment_rect_distance(
                    float(track["x1_mm"]), float(track["y1_mm"]),
                    float(track["x2_mm"]), float(track["y2_mm"]),
                    rect_cx, rect_cy, rect_hw, rect_hh,
                )
                if dist <= half + EPS:
                    conflicts.append({
                        "type": "track", "net": track.get("net"), "layer": track.get("layer"),
                        "x1": track["x1_mm"], "y1": track["y1_mm"],
                        "x2": track["x2_mm"], "y2": track["y2_mm"], "width": track.get("width_mm"),
                    })
        if "vias" in forbid:
            for via in vias:
                if via.get("net") in exempt_nets:
                    continue
                via_type = via.get("via_type")
                if layer_set is not None and via_type not in (None, "NORMAL"):
                    unknowns.append({
                        "missing": (
                            f"{where}: 过孔 ({via.get('x_mm')},{via.get('y_mm')})mm 类型 {via_type} 的层跨度未知，"
                            "无法判断其是否位于指定层"
                        ),
                        "how_to_get": "核对该过孔起始/结束层，或去掉 keepout.layers 限制检查全部层",
                    })
                    continue
                radius = float(via.get("diameter_mm") or via.get("hole_mm") or 0) / 2.0
                if point_rect_distance(float(via["x_mm"]), float(via["y_mm"]), rect_cx, rect_cy, rect_hw, rect_hh) <= radius + EPS:
                    conflicts.append({
                        "type": "via", "net": via.get("net"), "x": via["x_mm"], "y": via["y_mm"],
                        "diameter": via.get("diameter_mm"), "hole": via.get("hole_mm"),
                    })
        if "pours" in forbid:
            from .copper import region_intersects_rect

            for pour in pours:
                if not layer_ok(pour.get("layer")):
                    continue
                if pour.get("net") in exempt_nets:
                    continue
                if "fills" in pour:
                    if pour.get("fills") is None:
                        continue  # already reported as partial unknown; keep checking other pours/objects
                    for fill in pour.get("fills") or []:
                        if fill.get("fill"):
                            rings = fill.get("polygons") or []
                            if rings and region_intersects_rect(rings, rect):
                                conflicts.append({
                                    "type": "pour", "net": pour.get("net"),
                                    "layer": pour.get("layer"), "name": pour.get("name"),
                                })
                                break
                        else:
                            width = float(fill.get("width_mm") or 0)
                            hit_stroke = False
                            for polyline in fill.get("strokes") or []:
                                for i in range(len(polyline) - 1):
                                    dist = segment_rect_distance(
                                        polyline[i][0], polyline[i][1],
                                        polyline[i + 1][0], polyline[i + 1][1],
                                        rect_cx, rect_cy, rect_hw, rect_hh,
                                    )
                                    if dist <= width / 2.0 + EPS:
                                        hit_stroke = True
                                        break
                                if hit_stroke:
                                    break
                            if hit_stroke:
                                conflicts.append({
                                    "type": "pour_stroke", "net": pour.get("net"),
                                    "layer": pour.get("layer"), "name": pour.get("name"),
                                })
                                break
                else:
                    if any(_polygon_intersects_rect(poly, rect) for poly in (pour.get("polygons") or [])):
                        conflicts.append({
                            "type": "pour", "net": pour.get("net"),
                            "layer": pour.get("layer"), "name": pour.get("name"),
                        })
        if "components" in forbid:
            for designator in sorted(pads_by_designator):
                if designator in exempt_components:
                    continue
                hit_pads = []
                approx_pads = []
                for pad_num, pad in sorted((pads_by_designator[designator] or {}).items()):
                    if pad.get("net") in exempt_nets:
                        continue
                    if layer_set is not None:
                        pad_layers = set(pad.get("layers") or ([pad.get("layer")] if pad.get("layer") is not None else []))
                        if pad_layers and not (pad_layers & layer_set):
                            continue
                    overlap = _pad_rect_overlap(pad, rect)
                    entry = {
                        "pad": pad_num, "net": pad.get("net"), "x": pad.get("x_mm"),
                        "y": pad.get("y_mm"), "layer": pad.get("layer"),
                    }
                    if overlap == "exact":
                        hit_pads.append(entry)
                    elif overlap == "approx":
                        approx_pads.append(entry)
                if hit_pads:
                    conflicts.append({"type": "component", "designator": designator, "pads": hit_pads})
                elif approx_pads:
                    conflicts.append({"type": "component_bbox", "designator": designator, "pads": approx_pads})

        if not conflicts:
            continue
        parts = []
        for conflict in conflicts[:8]:
            if conflict["type"] == "track":
                parts.append(
                    f"走线 {conflict['net']} L{conflict['layer']} "
                    f"({conflict['x1']},{conflict['y1']})→({conflict['x2']},{conflict['y2']})"
                )
            elif conflict["type"] == "via":
                parts.append(f"过孔 {conflict['net']} ({conflict['x']},{conflict['y']})")
            elif conflict["type"] == "pour":
                parts.append(f"覆铜 {conflict['name'] or conflict['net']} L{conflict['layer']}")
            elif conflict["type"] == "pour_stroke":
                parts.append(f"覆铜描边/连接条 {conflict['name'] or conflict['net']} L{conflict['layer']}")
            elif conflict["type"] == "component_bbox":
                parts.append(f"器件 {conflict['designator']}（{len(conflict['pads'])} 个焊盘，仅包围盒重叠）")
            else:
                parts.append(f"器件 {conflict['designator']}（{len(conflict['pads'])} 个焊盘）")
        if len(conflicts) > 8:
            parts.append(f"…等共 {len(conflicts)} 项")
        evidence = [_param_evidence(
            params,
            f"{where}",
            (
                f"{name} 区域 bbox=[{rect[0]:g},{rect[1]:g},{rect[2]:g},{rect[3]:g}]mm margin={margin:g}mm "
                f"forbid={sorted(forbid)} layers={layers if layers else '全部'} 冲突 {len(conflicts)} 处"
            ),
        )]
        for conflict in conflicts[:10]:
            if conflict["type"] == "track":
                evidence.append({
                    "source": _source(facts),
                    "locator": (
                        f"走线 net={conflict['net']} layer={conflict['layer']} "
                        f"({conflict['x1']},{conflict['y1']})→({conflict['x2']},{conflict['y2']})mm width={conflict['width']}mm"
                    ),
                    "excerpt": f"LINE net={conflict['net']} layer={conflict['layer']} width={conflict['width']}mm",
                })
            elif conflict["type"] == "via":
                evidence.append({
                    "source": _source(facts),
                    "locator": (
                        f"过孔 net={conflict['net']} ({conflict['x']},{conflict['y']})mm "
                        f"diameter={conflict['diameter']}mm"
                    ),
                    "excerpt": f"VIA net={conflict['net']} diameter={conflict['diameter']}mm hole={conflict['hole']}mm",
                })
            elif conflict["type"] == "pour":
                evidence.append({
                    "source": _source(facts),
                    "locator": f"覆铜 {conflict['name']} net={conflict['net']} layer={conflict['layer']}",
                    "excerpt": f"POURED fill net={conflict['net']} layer={conflict['layer']} intersects keepout rect (even-odd holes)",
                })
            elif conflict["type"] == "pour_stroke":
                evidence.append({
                    "source": _source(facts),
                    "locator": f"覆铜描边/连接条 {conflict['name']} net={conflict['net']} layer={conflict['layer']}",
                    "excerpt": f"POURED stroke net={conflict['net']} layer={conflict['layer']} intersects keepout rect (width included)",
                })
            elif conflict["type"] == "component_bbox":
                pads_txt = "; ".join(
                    f"pad {p['pad']} net={p['net']} ({p['x']},{p['y']})mm" for p in conflict["pads"][:4]
                )
                evidence.append({
                    "source": _source(facts),
                    "locator": f"器件 {conflict['designator']} 焊盘包围盒与区域重叠（近似）：{pads_txt}",
                    "excerpt": f"component {conflict['designator']} pad axial bbox overlaps keepout; shape not exactly modelled",
                })
            else:
                pads_txt = "; ".join(
                    f"pad {p['pad']} net={p['net']} ({p['x']},{p['y']})mm" for p in conflict["pads"][:4]
                )
                evidence.append({
                    "source": _source(facts),
                    "locator": f"器件 {conflict['designator']} 旋转后矩形焊盘与区域相交：{pads_txt}",
                    "excerpt": f"component {conflict['designator']} rotated RECT pads intersect keepout (exact SAT)",
                })
        only_approx_components = all(c["type"] == "component_bbox" for c in conflicts)
        if only_approx_components:
            hits.append({
                "rule": "R-017", "cls": "FC-G03", "severity": "P2", "channel": "inferred",
                "claim": (
                    f"待验证：禁布区 {name}（bbox [{rect[0]:g},{rect[1]:g},{rect[2]:g},{rect[3]:g}]mm，外扩 {margin:g}mm）"
                    f"内器件焊盘仅按轴向包围盒重叠：{'；'.join(parts)}（非矩形焊盘真实轮廓未建模）"
                ),
                "impact": "若焊盘真实轮廓确实伸入禁布区，可能引入寄生耦合或布局限制；包围盒重叠不等于实际铜相交。",
                "verify": "在 PCB 中核对这些器件焊盘真实轮廓与禁布区边界；必要时调整布局。",
                "evidence": evidence,
                "unknowns": [],
            })
        else:
            hits.append({
                "rule": "R-017", "cls": "FC-G03", "severity": "P1", "channel": "deterministic",
                "claim": (
                    f"禁布区 {name}（bbox [{rect[0]:g},{rect[1]:g},{rect[2]:g},{rect[3]:g}]mm，外扩 {margin:g}mm）"
                    f"内发现 {len(conflicts)} 处禁止对象：{'；'.join(parts)}（走线/过孔按精确距离，旋转矩形焊盘按 SAT，"
                    "非矩形焊盘按包围盒）"
                ),
                "impact": "禁布区内存在走线/过孔/覆铜/其他器件，可能引入寄生耦合、参考面不连续或影响天线/晶振性能。",
                "verify": "核对该区域走线、过孔、覆铜与器件布局；清除禁止对象或按设计规范调整禁布区定义。",
                "evidence": evidence,
                "unknowns": [],
            })
    return hits, unknowns


def rule_copper_open(facts, params=None):
    """R-018: copper connectivity on each net vs pads declared by the netlist.

    Connectivity is derived from approximated pad rectangles, track
    centre-lines and sampled pour polygons, so a disconnected result is a
    P1 inferred finding (待验证) until the geometry engine is independently
    calibrated on a known test board.
    """
    geometry = facts.get("geometry") or {}
    if not geometry.get("pads"):
        return [], [{
            "missing": "工程未解析到焊盘几何坐标（geometry.pads 为空），同网络铜层连通性未检查",
            "how_to_get": "确认 PCB 已放置元件且封装焊盘可解析后重跑 facts/review",
        }]
    from .copper import get_copper_graph

    graph = get_copper_graph(facts)
    nets = facts.get("nets") or {}
    hits, unknowns = [], []
    for net in sorted(nets):
        expected = nets.get(net) or []
        if len(expected) < 2:
            continue
        summary = graph.net_summary(net, expected_pads=expected)
        if summary["unknown"]:
            unknowns.append({
                "missing": (
                    f"网络 {net} 的铜连通性未完全判定：{'；'.join(summary['unknown'])}"
                ),
                "how_to_get": "补齐缺失的焊盘/覆铜/过孔层跨度几何后重跑，或人工核对该网络连通性",
            })
            continue
        if summary["connected_groups"] <= 1 and not summary["open_pads"]:
            continue
        groups_text = " | ".join(
            f"组{i + 1}: {', '.join(group)}" for i, group in enumerate(summary["groups"])
        )
        evidence = []
        for group in summary["groups"]:
            for member in group:
                designator = member.split(".", 1)[0]
                pad_num = member.split(".", 1)[1].split(" ", 1)[0] if "." in member else "?"
                pad_geo = (geometry.get("pads") or {}).get(designator, {}).get(pad_num)
                if pad_geo:
                    evidence.append({
                        "source": _source(facts),
                        "locator": f"焊盘 {designator}.{pad_num} ({pad_geo.get('x_mm')},{pad_geo.get('y_mm')})mm net={net}",
                        "excerpt": f"pad {designator}.{pad_num} net={net} layers={pad_geo.get('layers') or pad_geo.get('layer')}",
                    })
        if summary.get("exact_simple"):
            hits.append({
                "rule": "R-018", "cls": "FC-I08", "severity": "P1", "channel": "deterministic",
                "claim": (
                    f"网络 {net} 在铜层未连通：连通图得到 {summary['connected_groups']} 个连通组（网表声明 {summary['pad_count']} 个焊盘）："
                    f"{groups_text}（仅轴对齐矩形焊盘与走线、无过孔/覆铜的简单路径；已通过 CAL-B 删线/恢复标定，仍为轴向包围盒近似）"
                ),
                "impact": "网表上属于同一网络的焊盘在 PCB 铜层未全部连通，可能存在未布线、断线或仅靠鼠线连接的开路。",
                "verify": "核对该网络的走线连通性，或查看 review --drc 的开路/未布线项；补线后复检。",
                "evidence": evidence[:32],
                "unknowns": [],
            })
        else:
            hits.append({
                "rule": "R-018", "cls": "FC-I08", "severity": "P1", "channel": "inferred",
                "claim": (
                    f"待验证：网络 {net} 在铜层疑似未连通：连通图得到 {summary['connected_groups']} 个连通组（网表声明 {summary['pad_count']} 个焊盘）："
                    f"{groups_text}（含过孔/覆铜或非轴对齐焊盘的近似几何推断，需结合 DRC 开路/未布线项复核）"
                ),
                "impact": "网表上属于同一网络的焊盘在 PCB 铜层可能未全部连通，可能存在未布线、断线或仅靠鼠线连接的开路。",
                "verify": "核对该网络的走线、过孔与覆铜连通性（含覆铜填充/热焊盘连接），或查看 review --drc 的开路/未布线项；补线或修复覆铜后复检。",
                "evidence": evidence[:32],
                "unknowns": [],
            })
    return hits, unknowns


def _has_role(params, kind):
    roles = (params or {}).get("roles")
    if not isinstance(roles, dict):
        return False
    return any(isinstance(r, dict) and str(r.get("role") or "").lower() == kind for r in roles.values())


def rule_configured(rule_id, params):
    """Whether the inputs a rule needs were provided (configuration check).

    Project-only rules (R-001/002/003/018) are always configured. The other
    rules are only eligible when their --params section (and optional
    datasheet facts) was supplied; otherwise they are reported as
    ``not_configured`` instead of silently counting as evaluated.
    """
    params = params or {}
    if rule_id in ("R-001", "R-002", "R-003", "R-018"):
        return True
    if rule_id == "R-004":
        return isinstance(params.get("pullups"), list) and bool(params.get("pullups"))
    if rule_id == "R-005":
        return bool(params.get("rails")) or bool(params.get("signals"))
    if rule_id == "R-006":
        return bool(params.get("rails")) and bool(params.get("signals"))
    if rule_id == "R-007":
        checks = params.get("injection_checks")
        return isinstance(checks, list) and bool(checks)
    if rule_id == "R-008":
        return _has_role(params, "diode") or _has_role(params, "mos")
    if rule_id == "R-009":
        return bool(params.get("sequence_requirements"))
    if rule_id == "R-010":
        return bool(params.get("interlocks"))
    if rule_id == "R-011":
        return bool(params.get("rc_models"))
    if rule_id == "R-012":
        return bool(params.get("protection"))
    if rule_id == "R-013":
        return bool(params.get("fuses"))
    if rule_id == "R-014":
        return isinstance(params.get("power_budget"), dict) and bool(params.get("power_budget"))
    if rule_id == "R-015":
        geo = params.get("geometry") if isinstance(params.get("geometry"), dict) else {}
        return geo.get("decap_max_mm") is not None and _has_role(params, "decoupling")
    if rule_id == "R-016":
        return _has_role(params, "thermal_pad")
    if rule_id == "R-017":
        geo = params.get("geometry") if isinstance(params.get("geometry"), dict) else {}
        return bool(geo.get("keepouts"))
    if rule_id in ("R-019", "R-020", "R-021"):
        routing = params.get("routing") if isinstance(params.get("routing"), dict) else {}
        if rule_id == "R-019":
            return isinstance(routing.get("diff_pairs"), list) and bool(routing.get("diff_pairs"))
        if rule_id == "R-020":
            hs = routing.get("high_speed") if isinstance(routing.get("high_speed"), dict) else {}
            return isinstance(hs.get("nets"), dict) and bool(hs.get("nets"))
        return reference_plane_configured(params)
    if rule_id == "R-022":
        return topology_configured(params)
    if rule_id == "R-023":
        return length_groups_configured(params)
    if rule_id == "R-024":
        return meander_configured(params)
    if rule_id == "R-025":
        return corner_amplitude_configured(params)
    return False


def run_rules(facts, params=None, only_rules=None):
    """Return (rule_runs, hits, loose_unknowns).

    ``only_rules`` restricts execution to an explicit set of rule ids (used by
    a scoped/single-item confirmation); every other rule is recorded as
    ``out_of_scope`` and contributes neither findings nor unknowns.

    Rules whose required inputs were not provided are not executed at all:
    they are marked ``not_configured`` and contribute neither findings nor
    unknowns (``report.missing_inputs`` tells the caller what is needed).
    Dynamic unknowns (emitted while checking a target) make a rule
    ``abstained`` when no finding was produced; fixed residual unknowns (for
    example R-001's scope note) mark an evaluated rule as
    ``evaluated_with_unknowns``.
    """
    functions = {spec.id: globals()[spec.func] for spec in RULES}
    runs = []
    hits = []
    loose = []
    # evaluation state belongs to this run only: a second run on the same
    # facts object must not inherit outcomes from an earlier parameter set.
    facts["_evaluations"] = {}
    params, origin_info = normalize_declared_origins(params if isinstance(params, dict) else {})
    facts["_evaluations"]["origins"] = origin_info
    project = facts.get("project") or {}
    missing_sheets = project.get("missing_sheets") or []
    if missing_sheets:
        loose.append({
            "about": "project",
            "missing": (
                f"工程索引声明 {len(missing_sheets)} 个原理图页文件缺失（{', '.join(str(x) for x in missing_sheets[:5])}），"
                "多页 Value/网络重命名与属性覆盖可能不完整"
            ),
            "how_to_get": "确认这些 .esch2 文件存在并重新打开工程保存，再重跑 review",
        })
    value_conflicts = project.get("value_conflicts") or []
    if value_conflicts:
        detail = ", ".join(
            f"{item.get('designator')}.{item.get('field')}" for item in value_conflicts[:8]
            if isinstance(item, dict)
        )
        loose.append({
            "about": "project",
            "missing": f"多页原理图存在 {len(value_conflicts)} 处属性冲突（{detail}），实际贴装值无法唯一确定",
            "how_to_get": "在 lceda-pro 中统一多页原理图的 Value/MPN 后重新保存工程",
        })
    allowed = set(only_rules) if only_rules is not None else None
    for spec in RULES:
        if allowed is not None and spec.id not in allowed:
            entry = {
                "rule": spec.id,
                "class": spec.cls,
                "title": spec.title,
                "findings": 0,
                "configured": False,
                "status": "out_of_scope",
            }
            if spec.id == "R-004":
                entry["evaluations"] = {
                    "pullups": [],
                    "origins": dict(origin_info),
                    "comparison": facts.get("_compare_observed"),
                    "out_of_scope": True,
                }
            runs.append(entry)
            continue
        configured = rule_configured(spec.id, params)
        if not configured:
            runs.append(
                {
                    "rule": spec.id,
                    "class": spec.cls,
                    "title": spec.title,
                    "findings": 0,
                    "configured": False,
                    "status": "not_configured",
                }
            )
            continue
        rule_hits, raw_unknowns = functions[spec.id](facts, params)
        dynamic_unknowns = [u for u in raw_unknowns if not (isinstance(u, dict) and u.get("residual"))]
        residual_unknowns = [
            {k: v for k, v in u.items() if k != "residual"}
            for u in raw_unknowns if isinstance(u, dict) and u.get("residual")
        ] + list(RULE_UNKNOWNS.get(spec.id, []))
        all_unknowns = list(dynamic_unknowns) + residual_unknowns
        hits.extend(rule_hits)
        if rule_hits and all_unknowns:
            status = "evaluated_with_unknowns"
        elif rule_hits:
            status = "evaluated"
        elif dynamic_unknowns:
            status = "abstained"
        elif residual_unknowns:
            status = "evaluated_with_unknowns"
        else:
            status = "evaluated"
        run_entry = {
            "rule": spec.id,
            "class": spec.cls,
            "title": spec.title,
            "findings": len(rule_hits),
            "configured": True,
            "status": status,
        }
        if spec.id == "R-004":
            # Bind per-entry outcomes and source-normalisation metadata to this
            # run's own result object, so a later run on the same facts object
            # cannot leak into a delayed report build for an earlier run.
            state = facts.get("_evaluations") or {}
            run_entry["evaluations"] = {
                "pullups": list(state.get("pullups") or []),
                "origins": dict(origin_info),
                "comparison": facts.get("_compare_observed"),
            }
        runs.append(run_entry)
        for entry in all_unknowns:
            item = dict(entry)
            item.setdefault("about", spec.id)
            loose.append(item)
    return runs, hits, loose
