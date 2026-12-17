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
    RuleSpec("R-002", "FC-P03", "控制类命名候选引脚孤立（空网络或单引脚网络）", "rule_floating_control_pin"),
    RuleSpec("R-003", "FC-I07", "连接器位号与 IC 位号同网且无其他位号", "rule_connector_direct_to_ic"),
    RuleSpec("R-004", "FC-I04", "声明的上拉网络缺少电阻支路或等效阻值越界", "rule_pullup_network"),
    RuleSpec("R-005", "FC-I01", "引脚电压区间超过手册绝对最大额定", "rule_abs_max_voltage"),
    RuleSpec("R-006", "FC-I01", "引脚相对供电轨偏移超过手册允许值", "rule_relative_supply_limit"),
    RuleSpec("R-009", "FC-P07", "声明上电顺序不满足最小间隔", "rule_power_sequence"),
    RuleSpec("R-014", "FC-P01", "电源轨负载预算超出降额后输出能力", "rule_power_budget"),
    RuleSpec("R-015", "FC-G01", "去耦电容焊盘到目标引脚距离超出声明阈值", "rule_decap_distance"),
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
    "R-009": [],
    "R-014": [],
    "R-015": [],
}


def validate_params(params) -> None:
    """Validate the --params schema. Raises ValueError with a precise path."""
    if params is None:
        return
    if not isinstance(params, dict):
        raise ValueError("params 顶层必须是 JSON 对象")
    if "pullups" not in params or params.get("pullups") is None:
        return
    pullups = params["pullups"]
    if not isinstance(pullups, list):
        raise ValueError("pullups 必须是数组")
    for index, spec in enumerate(pullups):
        where = f"pullups[{index}]"
        if not isinstance(spec, dict):
            raise ValueError(f"{where} 必须是对象")
        for key in ("net", "rail"):
            value = spec.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{where}.{key} 必须是非空字符串")
        bounds = {}
        for key in ("min_ohm", "max_ohm"):
            value = spec.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{where}.{key} 必须是数值")
            number = float(value)
            if not math.isfinite(number) or number <= 0:
                raise ValueError(f"{where}.{key} 必须是正的有限数值")
            bounds[key] = number
        if "min_ohm" in bounds and "max_ohm" in bounds and bounds["min_ohm"] > bounds["max_ohm"]:
            raise ValueError(f"{where}: min_ohm 不能大于 max_ohm")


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
    hits = []
    net_members = facts.get("nets") or {}
    for comp in facts["components"]:
        for pin in comp["pins"]:
            if pin.get("net_known", True) is False:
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
    return number, None


def rule_pullup_network(facts, params=None):
    """Declared pull-up nets: resistor branch to the rail must exist and the
    parallel equivalent must stay inside the declared ohm window."""
    specs = (params or {}).get("pullups") or []
    hits = []
    unknowns = []
    net_members = facts.get("nets") or {}

    for index, spec in enumerate(specs):
        if not isinstance(spec, dict):
            unknowns.append(
                {
                    "missing": f"pullups[{index}] 格式错误：{spec!r}",
                    "how_to_get": "每个条目应为 {\"net\": ..., \"rail\": ...}",
                }
            )
            continue
        net = spec.get("net")
        rail = spec.get("rail")
        if not net or not rail:
            unknowns.append(
                {
                    "missing": f"pullups[{index}] 缺少 net 或 rail：{spec!r}",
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
        if rail not in net_members:
            unknowns.append(
                {
                    "missing": f"声明的上拉电源轨 {rail} 不在网表中",
                    "how_to_get": f"核对 rail 拼写，或确认 {rail} 是否为本工程实际网络名",
                }
            )
            continue

        lo_raw = spec.get("min_ohm")
        hi_raw = spec.get("max_ohm")
        lo, lo_err = _parse_bound(lo_raw)
        hi, hi_err = _parse_bound(hi_raw)
        bounds_ok = True
        for err in (lo_err, hi_err):
            if err:
                bounds_ok = False
                unknowns.append(
                    {
                        "missing": f"上拉网络 {net} 的声明范围无效：{err}",
                        "how_to_get": "min_ohm / max_ohm 需为正的有限数值，且 min_ohm ≤ max_ohm",
                    }
                )
        if lo is not None and hi is not None and lo > hi:
            bounds_ok = False
            unknowns.append(
                {
                    "missing": f"上拉网络 {net} 的声明范围无效：min_ohm={lo_raw} > max_ohm={hi_raw}",
                    "how_to_get": "修正 min_ohm / max_ohm 顺序后重跑",
                }
            )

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
        param_ref = _params_evidence(params, index, net, rail, lo_raw, hi_raw)
        if not branches:
            listed = ", ".join(_pin_label(m) for m in members)
            hits.append(
                {
                    "rule": "R-004",
                    "cls": "FC-I04",
                    "severity": "P1",
                    "channel": "deterministic",
                    "claim": (
                        f"已声明的上拉网络 {net} 未找到连接至 {rail} 的电阻支路"
                        f"（按声明的设计意图；网络成员：{listed}）"
                    ),
                    "impact": "按声明的外部上拉要求，该网络缺少至目标轨的电阻支路；是否必需取决于设计意图与器件内部上拉。",
                    "verify": f"确认 {net} 是否需要外部上拉至 {rail}；若需要，补接上拉电阻并复检。",
                    "evidence": [
                        _pin_evidence(facts, {**m, "designator": m["designator"]}, net=net)
                        for m in members
                    ]
                    + [param_ref],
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
            detail = ", ".join(
                f"{b['designator']}={b.get('value')!r}（来源 {b.get('value_source') or 'unknown'}）"
                for b in bad
            )
            unknowns.append(
                {
                    "missing": f"上拉电阻阻值无法解析：{detail}",
                    "how_to_get": "核对工程中电阻 Value，或改写为可解析形式（如 4.7kΩ）",
                }
            )
        if len(parsed) == len(branches) and bounds_ok:
            if any(ohms <= 0 for _, ohms in parsed):
                detail = ", ".join(f"{c['designator']}={c.get('value')}" for c, _ in parsed)
                unknowns.append(
                    {
                        "missing": f"上拉网络 {net} 的电阻阻值为 0Ω，无法计算等效阻值（{detail}）",
                        "how_to_get": "核对上拉电阻取值",
                    }
                )
            elif lo is not None or hi is not None:
                equiv = 1.0 / sum(1.0 / ohms for _, ohms in parsed)
                low_bad = lo is not None and equiv < lo
                high_bad = hi is not None and equiv > hi
                if low_bad or high_bad:
                    window = f"[{_format_ohms(lo) if lo is not None else '—'}, " \
                             f"{_format_ohms(hi) if hi is not None else '—'}]"
                    detail = ", ".join(
                        f"{c['designator']}={c.get('value')}（来源 {c.get('value_source') or 'unknown'}）"
                        for c, _ in parsed
                    )
                    evidence = []
                    seen = set()
                    for comp, _ in parsed:
                        for ref in _resistor_evidence(facts, comp, (net, rail)):
                            key = (ref["source"], ref["locator"])
                            if key not in seen:
                                seen.add(key)
                                evidence.append(ref)
                    evidence.append(param_ref)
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
                            "impact": "按声明的范围，等效上拉偏弱会拖慢上升沿并降低抗扰，偏强会增大灌电流。",
                            "verify": "根据总线速率与器件灌电流能力核算合适阻值，调整后复检。",
                            "evidence": evidence,
                            "unknowns": [],
                        }
                    )
    return hits, unknowns


# ---------------------------------------------------------------------------
# Engineering constraint rules (v0.7 P0):需要 --params 设计意图与/或 --datasheet
# 手册事实；缺数据时输出未知项，不做无参数猜测。
# ---------------------------------------------------------------------------


def _range_pair(value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
            lo, hi = sorted([float(value[0]), float(value[1])])
            return lo, hi
    if isinstance(value, dict):
        lo = value.get("min", value.get("min_v", value.get("min_ms")))
        hi = value.get("max", value.get("max_v", value.get("max_ms")))
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lo, hi)):
            return float(min(lo, hi)), float(max(lo, hi))
    return None


def _net_voltage_ranges(params):
    ranges = {}
    for net, spec in ((params or {}).get("signals") or {}).items():
        if isinstance(spec, dict):
            pair = _range_pair(spec.get("high_v"))
            if pair:
                ranges[net] = pair
    for net, spec in ((params or {}).get("rails") or {}).items():
        if isinstance(spec, dict):
            pair = _range_pair(spec.get("voltage_v"))
            if pair:
                ranges[net] = pair
    return ranges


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


def _ds_number(fact, allow_unit=("V",)):
    value = fact.get("value")
    if isinstance(value, dict):
        value = value.get("max", value.get("min"))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if fact.get("unit") not in allow_unit:
        return None
    return float(value)


def _lookup_ds(facts, comp, pin, prop):
    from .datasheet import lookup

    mpns = {v for v in (comp.get("manufacturer_part"), comp.get("device")) if v}
    return lookup(facts.get("_datasheet"), mpns, pin, prop)


def rule_abs_max_voltage(facts, params=None):
    """R-005: net voltage interval vs datasheet pin.abs_max_voltage."""
    ranges = _net_voltage_ranges(params)
    hits, unknowns = [], []
    if not ranges:
        return hits, unknowns
    for comp in facts["components"]:
        for pin in comp["pins"]:
            net = pin.get("net")
            if not net or net not in ranges:
                continue
            lo, hi = ranges[net]
            status, fact = _lookup_ds(facts, comp, pin["pad"], "pin.abs_max_voltage")
            if status == "missing":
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
            limit = _ds_number(fact, ("V",))
            if limit is None:
                unknowns.append({
                    "missing": f"手册事实 {fact.get('id')} 的 pin.abs_max_voltage 值/单位不可用",
                    "how_to_get": "确认单位为 V 且值为数值或 {min,max}",
                })
                continue
            ev = [_pin_evidence(facts, {**pin, "designator": comp["designator"]}, net=net),
                  _ds_evidence(fact, "pin.abs_max_voltage"),
                  _param_evidence(params, f"signals/rails[{net}].high_v", f"{net} 电压区间 [{lo}, {hi}] V")]
            if lo > limit:
                hits.append({
                    "rule": "R-005", "cls": "FC-I01", "severity": "P0", "channel": "deterministic",
                    "claim": f"网络 {net} 电压区间下限 {lo}V 超过 {comp['designator']}.{pin.get('pin') or pin['pad']} 手册绝对最大 {limit}V（事实 {fact['id']}）",
                    "impact": "按声明电压区间与手册绝对最大额定，引脚处于越界区间。",
                    "verify": "核对声明电压与手册绝对最大额定（含条件）；必要时增加限幅/分压/换耐压器件。",
                    "evidence": ev, "unknowns": [],
                })
            elif hi > limit:
                hits.append({
                    "rule": "R-005", "cls": "FC-I01", "severity": "P2", "channel": "inferred",
                    "claim": f"待验证：网络 {net} 电压区间上限 {hi}V 超过 {comp['designator']}.{pin.get('pin') or pin['pad']} 手册绝对最大 {limit}V，区间跨越限值",
                    "impact": "区间内部分工作点可能越界，是否发生取决于实际供电/负载条件。",
                    "verify": "确认最坏工作点电压是否达到上限；核对手册绝对最大额定条件。",
                    "evidence": ev, "unknowns": [],
                })
    return hits, unknowns


def rule_relative_supply_limit(facts, params=None):
    """R-006: signal max voltage minus local supply min against pin.max_offset_from_supply."""
    signals = {k: _range_pair(v.get("high_v")) for k, v in ((params or {}).get("signals") or {}).items() if isinstance(v, dict)}
    rails = {k: _range_pair(v.get("voltage_v")) for k, v in ((params or {}).get("rails") or {}).items() if isinstance(v, dict)}
    signals = {k: v for k, v in signals.items() if v}
    rails = {k: v for k, v in rails.items() if v}
    hits, unknowns = [], []
    if not signals or not rails:
        return hits, unknowns
    roles = (params or {}).get("roles") or {}
    for comp in facts["components"]:
        supply_nets = [p.get("net") for p in comp["pins"] if p.get("net") in rails]
        role_supply = (roles.get(comp["designator"]) or {}).get("supply_net") if isinstance(roles.get(comp["designator"]), dict) else None
        if role_supply in rails:
            supply_nets = [role_supply]
        if not supply_nets:
            continue
        supply_net = sorted(set(supply_nets), key=lambda n: rails[n][0])[0]
        rail_lo, rail_hi = rails[supply_net]
        for pin in comp["pins"]:
            net = pin.get("net")
            if not net or net not in signals or net == supply_net:
                continue
            sig_lo, sig_hi = signals[net]
            status, fact = _lookup_ds(facts, comp, pin["pad"], "pin.max_offset_from_supply")
            if status == "missing":
                unknowns.append({
                    "missing": f"{comp['designator']} 引脚 {pin.get('pin') or pin['pad']} 缺少 pin.max_offset_from_supply 手册事实",
                    "how_to_get": "在 datasheet_facts.json 中补充该引脚相对供电的允许偏移与来源",
                })
                continue
            if status == "conflict":
                unknowns.append({
                    "missing": f"{comp['designator']} 引脚 {pin.get('pin') or pin['pad']} 的 pin.max_offset_from_supply 存在冲突事实",
                    "how_to_get": "确认适用条件后保留单条事实",
                })
                continue
            offset = _ds_number(fact, ("V",))
            if offset is None:
                unknowns.append({"missing": f"手册事实 {fact.get('id')} 偏移值/单位不可用", "how_to_get": "确认单位为 V 且为数值"})
                continue
            worst = sig_hi - rail_lo
            ev = [_pin_evidence(facts, {**pin, "designator": comp["designator"]}, net=net),
                  _ds_evidence(fact, "pin.max_offset_from_supply"),
                  _param_evidence(params, f"signals[{net}].high_v rails[{supply_net}].voltage_v",
                                  f"{net} 最高 {sig_hi}V，{supply_net} 最低 {rail_lo}V，差值 {worst:.3f}V，允许偏移 {offset}V")]
            if worst > offset:
                hits.append({
                    "rule": "R-006", "cls": "FC-I01", "severity": "P0", "channel": "deterministic",
                    "claim": f"信号 {net} 最高 {sig_hi}V 相对供电 {supply_net} 最低 {rail_lo}V 偏移 {worst:.3f}V，超过 {comp['designator']}.{pin.get('pin') or pin['pad']} 手册允许 {offset}V（事实 {fact['id']}）",
                    "impact": "按声明电压区间，引脚相对本地供电的偏移超出手册允许值。",
                    "verify": "核对手册该引脚相对 VDD 的允许范围与电源时序；必要时加钳位或电平转换。",
                    "evidence": ev, "unknowns": [],
                })
    return hits, unknowns


def rule_power_sequence(facts, params=None):
    """R-009: declared rail/event timing intervals vs sequence_requirements."""
    timing = (params or {}).get("timing") or {}
    reqs = (params or {}).get("sequence_requirements") or []
    hits, unknowns = [], []
    if not isinstance(timing, dict) or not isinstance(reqs, list) or not reqs:
        return hits, unknowns
    for index, req in enumerate(reqs):
        if not isinstance(req, dict):
            unknowns.append({"missing": f"sequence_requirements[{index}] 格式错误", "how_to_get": "应含 first/second/min_delay_ms"})
            continue
        first, second, delay = req.get("first"), req.get("second"), req.get("min_delay_ms")
        if not first or not second or isinstance(delay, bool) or not isinstance(delay, (int, float)):
            unknowns.append({"missing": f"sequence_requirements[{index}] 缺少 first/second/min_delay_ms", "how_to_get": "补齐字段后重跑"})
            continue
        r1 = _range_pair(timing.get(first)) if first in timing else None
        r2 = _range_pair(timing.get(second)) if second in timing else None
        if not r1 or not r2:
            unknowns.append({"missing": f"时序事件 {first}/{second} 缺少时间区间", "how_to_get": "在 params.timing 中提供 [min_ms, max_ms]"})
            continue
        gap_min = r2[0] - r1[1]
        gap_max = r2[1] - r1[0]
        ev = [_param_evidence(params, f"sequence_requirements[{index}] timings[{first}],[{second}]",
                              f"{first}=[{r1[0]},{r1[1]}]ms, {second}=[{r2[0]},{r2[1]}]ms, 间隔区间 [{gap_min:.3f},{gap_max:.3f}]ms, 要求 >= {delay}ms")]
        if gap_max < float(delay):
            hits.append({
                "rule": "R-009", "cls": "FC-P07", "severity": "P1", "channel": "deterministic",
                "claim": f"声明时序 {first}→{second} 间隔区间 [{gap_min:.3f}, {gap_max:.3f}]ms 不满足最小间隔 {delay}ms",
                "impact": "按声明时间区间，上电/掉电顺序不满足要求，可能导致器件进入非预期状态。",
                "verify": "核对 EN/PG/RC 延时与电源建立时间；调整时序或电阻电容后复测。",
                "evidence": ev, "unknowns": [],
            })
        elif gap_min < float(delay):
            hits.append({
                "rule": "R-009", "cls": "FC-P07", "severity": "P2", "channel": "inferred",
                "claim": f"待验证：声明时序 {first}→{second} 间隔下限 {gap_min:.3f}ms 小于要求 {delay}ms（上限 {gap_max:.3f}ms）",
                "impact": "最坏情况下可能不满足最小间隔，需结合器件容差确认。",
                "verify": "按容差计算最坏间隔并实测上电波形。",
                "evidence": ev, "unknowns": [],
            })
    return hits, unknowns


def rule_power_budget(facts, params=None):
    """R-014: declared rail load budget vs datasheet regulator.output_current_max."""
    budgets = (params or {}).get("power_budget") or {}
    hits, unknowns = [], []
    if not isinstance(budgets, dict):
        return hits, unknowns
    by_designator = {c["designator"]: c for c in facts["components"]}
    for rail in sorted(budgets):
        spec = budgets.get(rail)
        if not isinstance(spec, dict):
            unknowns.append({"missing": f"power_budget.{rail} 格式错误", "how_to_get": "应为对象，含 source/loads_ma/reserve_ratio/complete"})
            continue
        source = spec.get("source")
        loads = spec.get("loads_ma")
        reserve = spec.get("reserve_ratio", 0)
        complete = spec.get("complete", True)
        if not source or not isinstance(loads, dict) or not loads:
            unknowns.append({"missing": f"电源轨 {rail} 缺少 source 或 loads_ma", "how_to_get": "在 params.power_budget 中补齐源器件与逐负载电流区间"})
            continue
        if complete is not True:
            unknowns.append({"missing": f"电源轨 {rail} 负载预算未声明完整（complete!=true）", "how_to_get": "补齐全部负载电流并设置 complete=true"})
            continue
        if isinstance(reserve, bool) or not isinstance(reserve, (int, float)) or not (0 <= float(reserve) < 1):
            unknowns.append({"missing": f"电源轨 {rail} reserve_ratio 无效", "how_to_get": "0 <= reserve_ratio < 1"})
            continue
        total_max = 0.0
        bad = False
        for load, value in sorted(loads.items()):
            if isinstance(value, (list, tuple)) and len(value) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
                peak = max(float(value[0]), float(value[1]))
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                peak = float(value)
            else:
                unknowns.append({"missing": f"电源轨 {rail} 负载 {load} 电流格式错误", "how_to_get": "负载电流用数值(mA)或 [min,max] 区间"})
                bad = True
                break
            total_max += peak
        if bad:
            continue
        comp = by_designator.get(source)
        if comp is None:
            unknowns.append({"missing": f"电源轨 {rail} 的源器件 {source} 不在元件表中", "how_to_get": "核对 power_budget.source 位号"})
            continue
        status, fact = _lookup_ds(facts, comp, None, "regulator.output_current_max")
        if status == "missing":
            unknowns.append({"missing": f"{source} 缺少 regulator.output_current_max 手册事实", "how_to_get": "在 datasheet_facts.json 中补充额定输出电流与条件"})
            continue
        if status == "conflict":
            unknowns.append({"missing": f"{source} 的 regulator.output_current_max 存在冲突事实", "how_to_get": "确认温度/输入电压条件后保留单条事实"})
            continue
        if fact.get("unit") not in ("A", "mA"):
            unknowns.append({"missing": f"手册事实 {fact.get('id')} 输出电流单位不可用", "how_to_get": "单位应为 A 或 mA"})
            continue
        rating = float(fact["value"])
        if fact.get("unit") == "A":
            rating *= 1000.0
        allowed = rating * (1.0 - float(reserve))
        ev = [
            _param_evidence(params, f"power_budget[{rail}]", f"rail={rail} source={source} loads={loads} 最大合计={total_max}mA reserve={reserve}"),
            _ds_evidence(fact, "regulator.output_current_max"),
        ]
        if total_max > rating:
            hits.append({
                "rule": "R-014", "cls": "FC-P01", "severity": "P0", "channel": "deterministic",
                "claim": f"电源轨 {rail} 负载最大合计 {total_max:g}mA 超过 {source} 手册额定输出 {rating:g}mA（事实 {fact['id']}）",
                "impact": "按声明负载预算，该轨最大同时负载超过源器件额定输出能力。",
                "verify": "核对负载电流、降额与温度条件；减小负载或更换更高输出能力的源器件。",
                "evidence": ev, "unknowns": [],
            })
        elif total_max > allowed:
            hits.append({
                "rule": "R-014", "cls": "FC-P01", "severity": "P1", "channel": "deterministic",
                "claim": f"电源轨 {rail} 负载最大合计 {total_max:g}mA 超过降额后允许值 {allowed:g}mA（额定 {rating:g}mA × (1-{reserve})，事实 {fact['id']}）",
                "impact": "未保留声明的余量比例，最坏负载下稳压器可能超出设计余量。",
                "verify": "核对同时工作负载与 reserve_ratio；调整预算或源器件。",
                "evidence": ev, "unknowns": [],
            })
    return hits, unknowns


def rule_decap_distance(facts, params=None):
    """R-015: decoupling capacitor pad centre to target pin pad distance (mm)."""
    geo_params = (params or {}).get("geometry") or {}
    roles = (params or {}).get("roles") or {}
    threshold = geo_params.get("decap_max_mm")
    hits, unknowns = [], []
    if threshold is None or not isinstance(roles, dict):
        return hits, unknowns
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or threshold <= 0:
        unknowns.append({"missing": f"geometry.decap_max_mm 无效：{threshold!r}", "how_to_get": "提供正的毫米阈值"})
        return hits, unknowns
    geometry = facts.get("geometry") or {}
    pads = geometry.get("pads") or {}
    by_designator = {c["designator"]: c for c in facts["components"]}
    for designator in sorted(roles):
        role = roles.get(designator)
        if not isinstance(role, dict) or role.get("role") != "decoupling":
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
        t_pin = next((p for p in t_comp["pins"] if str(p.get("pad")) == t_pin_ref or str(p.get("pin")) == t_pin_ref), None)
        cap_pads = pads.get(designator) or {}
        target_pad = pads.get(t_ref, {}).get(str(t_pin["pad"])) if t_pin else None
        if t_pin is None or not target_pad or not cap_pads:
            unknowns.append({"missing": f"去耦 {designator} 或目标 {target} 缺少几何焊盘坐标", "how_to_get": "确认封装焊盘记录可解析且器件位于 PCB 上"})
            continue
        net = t_pin.get("net")
        candidates = [p for p in cap_pads.values() if p.get("net") == net]
        if not candidates:
            unknowns.append({"missing": f"去耦电容 {designator} 没有与 {target} 同网络 {net} 的焊盘", "how_to_get": "核对目标引脚网络或电容位号"})
            continue
        best = min(candidates, key=lambda p: ((p["x_mm"] - target_pad["x_mm"]) ** 2 + (p["y_mm"] - target_pad["y_mm"]) ** 2))
        dist = math.hypot(best["x_mm"] - target_pad["x_mm"], best["y_mm"] - target_pad["y_mm"])
        ev = [
            _param_evidence(params, f"geometry.decap_max_mm roles.{designator}",
                            f"{designator}->{target} 阈值 {threshold}mm，实测焊盘中心距 {dist:.3f}mm"),
            {"source": _source(facts), "locator": f"位号 {designator} 焊盘 {best.get('net')} 坐标 ({best['x_mm']},{best['y_mm']})mm",
             "excerpt": f"pad centre {designator}=({best['x_mm']},{best['y_mm']})mm net={net}"},
            {"source": _source(facts), "locator": f"位号 {t_ref} 焊盘 {t_pin['pad']} 坐标 ({target_pad['x_mm']},{target_pad['y_mm']})mm",
             "excerpt": f"pad centre {t_ref}.{t_pin['pad']}=({target_pad['x_mm']},{target_pad['y_mm']})mm net={net}"},
        ]
        if dist > float(threshold):
            hits.append({
                "rule": "R-015", "cls": "FC-G01", "severity": "P1", "channel": "deterministic",
                "claim": f"去耦电容 {designator} 到 {target} 的焊盘中心距 {dist:.3f}mm 超过声明阈值 {threshold}mm（近似中心距，未含焊盘轮廓/走线长度）",
                "impact": "按声明阈值与焊盘中心距，去耦路径偏长；实际回路电感还取决于走线与过孔。",
                "verify": "核对布局与回流路径；缩短电容到引脚的距离或调整阈值声明。",
                "evidence": ev, "unknowns": [],
            })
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
        for entry in rule_unknowns:
            item = dict(entry)
            item.setdefault("about", spec.id)
            loose.append(item)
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
