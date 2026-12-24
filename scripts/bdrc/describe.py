"""Board-function hypothesis (describe) and its user-confirmation gate.

The skill's entry flow is: read the project, describe what the board appears to
do, ask the user whether that matches the intended function, record the answer,
and only then run the design review on top of that confirmed understanding.

Everything here is derived from the project files only (no --params, no
--datasheet). Every statement carries an evidence id and a channel:

- ``deterministic``: read directly from the project (which pins share a net,
  component values, rail-to-cap connections);
- ``inferred``: a functional interpretation from pin names, net names and
  topology (for example "J2 looks like a host SPI connector").  Inferred
  statements are exactly the ones turned into confirmation questions.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

from . import __version__
from .eprj3 import natural_key

KIND = "board_function_hypothesis"
SCHEMA_VERSION = "1.0"
ANSWER_CHOICES = ("yes", "no", "corrected")

_GROUND_NAMES = {"GND", "AGND", "DGND", "PGND", "SGND", "0V", "EARTH", "CHASSIS"}
_SUPPLY_TOKENS = (
    "VDD", "VCC", "VIN", "VOUT", "VBAT", "VBUS", "AVDD", "DVDD", "IOVDD",
    "VREF", "VSYS", "VDDIO", "VEE",
)
_CTRL_SUFFIX = ("_EN", "_ON", "_RST", "_PG", "_FAULT", "_INT", "_SHDN", "_CS")

_ROLE_PREFIXES = (
    ("SCREW", "mechanical"), ("MOUNT", "mechanical"), ("HOLE", "mechanical"),
    ("CON", "connector"), ("CN", "connector"), ("J", "connector"), ("H", "header"),
    ("FB", "ferrite_bead"), ("LED", "led"), ("XTAL", "crystal"), ("TP", "test_point"),
    ("SW", "switch"), ("IC", "ic"), ("U", "ic"), ("Q", "transistor"),
    ("D", "diode"), ("F", "fuse"), ("L", "inductor"), ("R", "resistor"),
    ("C", "capacitor"), ("Y", "crystal"), ("X", "crystal"), ("BZ", "buzzer"),
    ("K", "relay"), ("S", "switch"),
)

_POWER_LABELS = {
    "voltage_supervisor": "电压监控/复位器件",
    "switching_regulator": "开关稳压器",
    "power_switch_or_linear": "VIN→VOUT 功率通路器件（负载开关或线性稳压）",
}
_CORRECTION_DIRECTIONS = {
    "input": "输入",
    "output": "输出",
    "bidirectional": "双向",
    "unknown": "未定",
}
_DIRECTION_TOKEN = "电源（方向待确认）"


def _interface_power_label(power_pins):
    """Label for the connector power part, per rail once directions differ."""
    corrected = [p for p in power_pins if p.get("direction") in _CORRECTION_DIRECTIONS]
    if not corrected:
        return _DIRECTION_TOKEN
    directions = {p.get("direction") for p in power_pins}
    if len(corrected) == len(power_pins) and len(directions) == 1:
        return f"电源{_CORRECTION_DIRECTIONS[power_pins[0]['direction']]}（用户更正）"
    parts = []
    for pin in power_pins:
        direction = pin.get("direction")
        if direction in _CORRECTION_DIRECTIONS:
            parts.append(f"{pin['net']} {_CORRECTION_DIRECTIONS[direction]}")
        else:
            parts.append(f"{pin['net']} 方向待确认")
    return "电源（" + "、".join(parts) + "）"


def _power_pin_text(interface, pin):
    direction = pin.get("direction")
    source = str(pin.get("direction_source") or "")
    if direction in _CORRECTION_DIRECTIONS and source.startswith("user_correction:"):
        kid = source.split(":", 1)[1]
        return (
            f"{pin['net']} 接 {interface['designator']}.{pin['pad']}"
            f"（{_CORRECTION_DIRECTIONS[direction]}，用户更正 {kid}）"
        )
    return f"{pin['net']} 接 {interface['designator']}.{pin['pad']}（方向待确认）"

_SPI_TOKENS = {"CS", "SCLK", "SCK", "MOSI", "MISO", "SDI", "SDO", "SS", "NSS", "DIN", "DOUT"}
_PROTO_TOKENS = {
    "spi": {"CS", "SCLK", "SCK", "MOSI", "MISO", "SDI", "SDO"},
    "i2c": {"SDA", "SCL"},
    "uart": {"TX", "RX", "TXD", "RXD"},
    "usb": {"DP", "DM", "DPLUS", "DMINUS"},
    "swd": {"SWDIO", "SWCLK"},
}
_PROTO_LABELS = {
    "spi": "SPI", "i2c": "I2C", "uart": "UART", "usb": "USB",
    "swd": "SWD/JTAG", "electrode": "电极/模拟", "gpio": "GPIO",
    "reset": "复位", "power": "电源（方向待确认）",
}
_PROTECTION_HINTS = (
    "TVS", "SMAJ", "SMBJ", "SMCJ", "SMF", "PESD", "ESD", "TPD", "USBLC",
    "SRV05", "SP0503", "PTC", "MF-USMF", "FUSE",
)

# Block areas relevant to each rule for focused ("single-item") confirmation.
RULE_FOCUS_AREAS = {
    "R-001": ("power", "decoupling"),
    "R-002": ("control", "interface"),
    "R-003": ("interface",),
    "R-004": ("power", "passive", "control"),
    "R-005": ("power", "interface"),
    "R-006": ("power", "interface", "clock"),
    "R-007": ("power", "interface", "protection"),
    "R-008": ("power", "interface"),
    "R-009": ("power", "control", "clock"),
    "R-010": ("power", "control"),
    "R-011": ("power", "control"),
    "R-012": ("power", "interface", "protection"),
    "R-013": ("power", "interface", "protection"),
    "R-014": ("power", "interface"),
    "R-015": ("power", "decoupling"),
    "R-016": ("power",),
    "R-017": ("power", "interface", "protection", "passive"),
    "R-018": ("power", "interface"),
    "R-019": ("interface", "differential", "clock", "control"),
    "R-020": ("interface", "differential", "clock", "control"),
    "R-021": ("interface", "differential", "clock", "control"),
    "R-022": ("interface", "differential", "clock", "control"),
    "R-023": ("interface", "differential", "clock", "control"),
    "R-024": ("interface", "differential", "clock", "control"),
    "R-025": ("interface", "differential", "clock", "control"),
}

# Intent question kinds relevant to each rule (focused confirmation mode).
_ALL_INTENT_KINDS = ("rail_voltage", "signal_high_v", "rc_reset", "role_supply_domain")
RULE_INTENT_KINDS = {
    "R-001": (),
    "R-002": (),
    "R-003": (),
    "R-004": (),
    "R-005": ("rail_voltage",),
    "R-006": ("rail_voltage", "signal_high_v", "role_supply_domain"),
    "R-007": ("rail_voltage", "signal_high_v", "role_supply_domain"),
    "R-008": ("rail_voltage", "role_supply_domain"),
    "R-009": (),
    "R-010": ("rail_voltage", "signal_high_v", "role_supply_domain"),
    "R-011": ("rc_reset",),
    "R-012": ("rail_voltage",),
    "R-013": ("rail_voltage",),
    "R-014": ("rail_voltage",),
    "R-015": ("rail_voltage",),
    "R-016": ("rail_voltage",),
    "R-017": (),
    "R-018": (),
    "R-019": (),
    "R-020": (),
    "R-021": (),
    "R-022": (),
    "R-023": (),
    "R-024": (),
    "R-025": (),
}


def focus_intent_kinds(rules):
    """Intent question kinds relevant to scoped rule ids; None = all."""
    if not rules:
        return None
    allowed = set()
    for rule in rules:
        if rule in RULE_INTENT_KINDS:
            allowed.update(RULE_INTENT_KINDS[rule])
        else:
            allowed.update(_ALL_INTENT_KINDS)
    return allowed


def focus_rules_from_bf(bf):
    scope = (bf or {}).get("confirmation_scope")
    if isinstance(scope, dict) and scope.get("mode") == "rule_focus":
        rules = [r for r in (scope.get("rules") or []) if isinstance(r, str)]
        return rules or None
    return None


# ---------------------------------------------------------------------------
# small helpers


def _is_ground(net) -> bool:
    up = str(net or "").upper()
    return up in _GROUND_NAMES or up.startswith("GND_") or up.endswith("_GND")


def _designator_prefix(designator) -> str:
    match = re.match(r"([A-Za-z]+)", str(designator or ""))
    return (match.group(1) or "").upper()


def _role(designator) -> str:
    prefix = _designator_prefix(designator)
    best = None
    for key, role in _ROLE_PREFIXES:
        if prefix == key and (best is None or len(key) > len(best[0])):
            best = (key, role)
    return best[1] if best else "other"


def _norm_pin(name) -> str:
    text = str(name or "").upper()
    text = re.sub(r"[/\\].*$", "", text)
    # keep polarity signs: ``-IN`` / ``+IN`` / ``V-`` must stay distinct from ``IN``
    return re.sub(r"[^A-Z0-9+\-]", "", text)


def _is_supply_pin(name) -> bool:
    norm = _norm_pin(name)
    return bool(norm) and any(token in norm for token in _SUPPLY_TOKENS)


def _rail_like_name(net) -> bool:
    up = str(net or "").upper()
    if _is_ground(up) or "#" in up:
        return False
    if up.endswith(_CTRL_SUFFIX) or up in {"EN", "ON", "PG"}:
        return False
    if up in {"VIN", "VOUT", "VCC", "VDD", "VBUS", "VBAT", "VSYS", "V+"}:
        return True
    if re.match(r"^\+?\d+(?:\.\d+)?V\d*$", up):
        return True
    if re.match(r"^\d+V\d+$", up):
        return True
    return bool(re.match(r"^(?:(?:IO|A|D|P|S)?VDD|VCC|VREF|VBAT|VBUS|VSYS|VDDIO)[A-Z0-9_]*$", up))


def _voltage_hint(net):
    up = str(net or "").upper().replace("+", "")
    match = re.search(r"(?<![0-9])(\d{1,2})V(\d{1,2})(?![0-9])", up)
    if match:
        value = float(f"{int(match.group(1))}.{match.group(2)}")
        if 0 < value <= 60:
            return {"value_v": value, "from": "net_name", "channel": "inferred"}
    match = re.search(r"(?<![0-9])(\d+(?:\.\d+)?)V(?![A-Z0-9])", up)
    if match:
        value = float(match.group(1))
        if 0 < value <= 60:
            return {"value_v": value, "from": "net_name", "channel": "inferred"}
    return None


def _net_tokens(net):
    return {token for token in re.split(r"[^A-Z0-9]+", str(net or "").upper()) if token}


_RESET_PINS = {"RESET", "NRST", "RST"}
_SUPERVISOR_ONLY_PINS = {"SENSE", "CT", "MR", "MRST", "WDI"}
_POWER_IN_PINS = {"VIN", "VI", "IN"}
_POWER_OUT_PINS = {"VOUT", "VO", "OUT"}
_GPIO_PIN_RE = re.compile(r"^(?:P[A-K]\d+|GPIO\d+|IO\d+)$")
_FEEDBACK_PIN_RE = re.compile(r"^(?:(?:FB|VFB)\d*|(?:ADJ|VADJ)\d*)$")


_REFERENCE_PART_RE = re.compile(r"(?:^|[^A-Z])(?:REF\d|ADR\d|LM40|TL43|MAX60|ISL21|LT10\d)")
_REGULATOR_PART_RE = re.compile(
    r"(?:AMS1117|LM1117|1117|RT9013|TPS7A|TPS73|TPS38|XC6206|ME6211|HT73|LDO|APPROX|LDO\d)"
)


def _role_candidates_from_pins(names, pin_count, part_text=""):
    """Candidate roles for one IC with supporting and opposing evidence.

    A device may hold several candidate roles (selected or rejected); every
    candidate stores both support and oppose evidence.  Naming alone never
    proves a function: weak signatures such as NRST + VDD are rejected with
    an explicit reason, and MCU-like clues (many Px/PAx pins, debug, boot,
    clock) are stored as support for ``mcu`` and as opposing evidence against
    power-only roles.  Paired analog inputs (+IN/-IN) oppose a single-rail
    power path; a bare IN/OUT pair without a control pin or regulator part
    clue stays ambiguous instead of being selected.
    """
    names = set(names)
    part_text = str(part_text or "").upper()
    gpio_like = sorted(n for n in names if _GPIO_PIN_RE.match(n))
    debug = sorted(n for n in names if n in {"SWDIO", "SWCLK", "TCK", "TMS", "TDI", "TDO", "JTAG"})
    boot = sorted(n for n in names if n.startswith("BOOT"))
    clock = sorted(n for n in names if n in {"XTALI", "XTALO", "OSCIN", "OSCOUT", "XI", "XO"})
    reset = sorted(n for n in names if n in _RESET_PINS or n == "MR")
    mcu_like = len(gpio_like) >= 8 or (bool(debug) and bool(clock)) or (
        len(gpio_like) >= 4 and bool(clock) and bool(boot)
    )
    mcu_clues = []
    if gpio_like:
        mcu_clues.append(f"{len(gpio_like)} 个 GPIO/端口引脚")
    if debug:
        mcu_clues.append(f"调试引脚 {', '.join(debug)}")
    if boot:
        mcu_clues.append(f"启动配置引脚 {', '.join(boot)}")
    if clock:
        mcu_clues.append(f"时钟引脚 {', '.join(clock)}")
    if reset:
        mcu_clues.append(f"复位引脚 {', '.join(reset)}")
    candidates = []

    def add(kind, label, support, oppose, selected):
        candidates.append(
            {
                "kind": kind,
                "label": label,
                "support": sorted(dict.fromkeys(support)),
                "oppose": sorted(dict.fromkeys(oppose)),
                "supported": bool(support),
                "selected": bool(selected),
            }
        )

    if mcu_like:
        oppose = []
        if pin_count < 16:
            oppose.append(f"引脚数较少（{pin_count}）")
        add("mcu", "主控/MCU 候选", mcu_clues, oppose, True)

    power_oppose = []
    if mcu_like:
        power_oppose.append(
            "存在 MCU 类线索（" + "、".join(mcu_clues[:3]) + "），单一电源引脚特征不足以判定为纯电源器件"
        )

    # paired analog/differential inputs (``+IN`` / ``-IN``, ``IN+`` / ``IN-``)
    # are strong evidence against a single-rail power path such as an LDO.
    analog_pairs = sorted(
        n for n in names
        if n in {"+IN", "-IN", "IN+", "IN-", "VIN+", "VIN-", "INP", "INN", "+VS", "-VS"}
    )
    has_pos = any(n.endswith("+") or n.startswith("+") or n.endswith("P") for n in analog_pairs)
    has_neg = any(n.endswith("-") or n.startswith("-") or n.endswith("N") for n in analog_pairs)
    analog_differential = len(analog_pairs) >= 2 and has_pos and has_neg
    if analog_differential:
        add(
            "analog_amplifier",
            "运算放大器/比较器候选",
            [f"成对差分模拟输入 {', '.join(analog_pairs)}"],
            [],
            True,
        )
        power_oppose.append(
            f"存在成对模拟输入 {'/'.join(analog_pairs)}，更像运放/比较器而不是单路功率通路"
        )

    # ---- voltage supervisor ------------------------------------------------
    has_reset = bool(names & (_RESET_PINS | {"MR"}))
    sup_markers = sorted(names & _SUPERVISOR_ONLY_PINS)
    power_pins_named = sorted(names & {"VDD", "VCC", "VIN"})
    if has_reset:
        support = [f"复位类引脚 {', '.join(reset)}"]
        oppose = list(power_oppose)
        if sup_markers:
            support.append(f"监控专用引脚 {', '.join(sup_markers)}")
        else:
            oppose.append("缺少监控专用引脚（SENSE/CT/MR），仅有复位+电源引脚不足以证明复位输出/电压监控功能")
        if power_pins_named:
            support.append(f"电源引脚 {', '.join(power_pins_named)}")
        if pin_count <= 12 and sup_markers:
            support.append(f"引脚数 {pin_count}（小型监控/复位器件常见）")
        elif pin_count > 12:
            oppose.append(f"引脚数较多（{pin_count}）")
        selected = bool(sup_markers) and not mcu_like and pin_count <= 12
        add("voltage_supervisor", _POWER_LABELS["voltage_supervisor"], support, oppose, selected)

    # ---- switching regulator ----------------------------------------------
    sw_support, sw_oppose = [], list(power_oppose)
    sw_nodes = sorted(names & {"SW", "LX"})
    fb_pins = sorted(names & {"FB", "ADJ", "VFB", "BST", "BS"})
    if sw_nodes and fb_pins:
        sw_support.append(f"开关节点 {', '.join(sw_nodes)}")
        sw_support.append(f"反馈/自举引脚 {', '.join(fb_pins)}")
        if names & _POWER_IN_PINS or names & _POWER_OUT_PINS:
            sw_support.append(
                f"功率脚 {', '.join(sorted(names & (_POWER_IN_PINS | _POWER_OUT_PINS)))}"
            )
        add(
            "switching_regulator",
            _POWER_LABELS["switching_regulator"],
            sw_support,
            sw_oppose,
            not mcu_like,
        )

    # ---- power switch / linear regulator -----------------------------------
    ps_support, ps_oppose = [], list(power_oppose)
    in_pins = sorted(names & _POWER_IN_PINS)
    out_pins = sorted(names & _POWER_OUT_PINS)
    ref_part = bool(_REFERENCE_PART_RE.search(part_text))
    reg_part = bool(_REGULATOR_PART_RE.search(part_text))
    control_pins = sorted(names & {"ON", "EN", "ENABLE", "SHDN", "SHUTDOWN", "CE", "QOD"})
    if ref_part and out_pins:
        add(
            "voltage_reference",
            "电压基准候选",
            [f"型号线索 {part_text}" + (f"、输出引脚 {', '.join(out_pins)}" if out_pins else "")],
            [],
            True,
        )
        ps_oppose.append(
            f"型号线索 {part_text} 更像电压基准，单一 IN/OUT 不足以判定为稳压器/负载开关"
        )
    if (in_pins and out_pins) or (out_pins and (analog_differential or ref_part)):
        if in_pins:
            ps_support.append(f"输入引脚 {', '.join(in_pins)} 与输出引脚 {', '.join(out_pins)}")
        elif out_pins:
            ps_support.append(f"输出引脚 {', '.join(out_pins)}")
        extra = sorted(names & {"ON", "EN", "ENABLE", "SHDN", "CT", "QOD"})
        if extra:
            ps_support.append(f"控制/辅助引脚 {', '.join(extra)}")
        if reg_part and not ref_part:
            ps_support.append(f"型号线索 {part_text}")
        if not control_pins and not reg_part and not ref_part and not analog_differential:
            ps_oppose.append(
                "仅见 IN/OUT 且无使能/控制引脚与稳压器型号线索：无法区分线性稳压、负载开关与电压基准，按证据不足保留候选"
            )
        if pin_count > 12:
            ps_oppose.append(f"引脚数较多（{pin_count}），不像单路负载开关/线性稳压器")
        add(
            "power_switch_or_linear",
            _POWER_LABELS["power_switch_or_linear"],
            ps_support,
            ps_oppose,
            not mcu_like
            and not analog_differential
            and not ref_part
            and (bool(control_pins) or reg_part)
            and pin_count <= 12,
        )

    return candidates


def _classify_power(names):
    """Backward-compatible strongest power kind from the strict candidates."""
    for cand in _role_candidates_from_pins(names, len(names)):
        if cand["kind"] in _POWER_LABELS:
            return cand["kind"]
    return None


def _freq_hint(comp):
    for text in (comp.get("value"), comp.get("manufacturer_part")):
        if not text:
            continue
        match = re.search(r"(\d+(?:\.\d+)?)\s*([KM])\s*HZ", str(text), re.IGNORECASE)
        if match:
            return f"{float(match.group(1)):g}{match.group(2).upper()}Hz"
    return None


def project_digest(facts) -> str:
    project = facts.get("project") or {}
    payload = {"name": project.get("name"), "files": project.get("files") or {}}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# evidence registry


class _Evidence:
    def __init__(self):
        self._index = {}
        self.items = []

    def ref(self, source, locator, excerpt):
        key = (source, locator, excerpt)
        if key not in self._index:
            eid = f"E-{len(self.items) + 1:03d}"
            self._index[key] = eid
            self.items.append(
                {"id": eid, "source": source, "locator": locator, "excerpt": excerpt}
            )
        return self._index[key]


# ---------------------------------------------------------------------------
# describe


def describe_facts(facts, input_display="", corrections=None, focus_rules=None, target_nets=None) -> dict:
    ev = _Evidence()
    project = facts.get("project") or {}
    comps = {c["designator"]: c for c in (facts.get("components") or [])}
    pcb_source = (project.get("pcb_files") or ["project.json"])[0]
    role = {d: _role(d) for d in comps}
    ground_nets = {n for n in (facts.get("nets") or {}) if _is_ground(n)}
    corr_by_target = {}
    main_corr = None
    for corr in corrections or []:
        if corr.get("kind") == "board_main_function":
            main_corr = corr
            continue
        target = corr.get("target") or {}
        iface, net = target.get("interface"), target.get("net")
        if iface and net:
            corr_by_target[(iface, net)] = corr
    focus_list = None
    if focus_rules:
        from .rules import RULES
        valid_rules = {r.id for r in RULES}
        focus_list = sorted({str(r).strip() for r in focus_rules if str(r).strip()})
        unknown_rules = [r for r in focus_list if r not in valid_rules]
        if not focus_list or unknown_rules:
            raise ValueError(
                f"未知目标规则：{', '.join(unknown_rules) or '（空）'}；可选值：{', '.join(sorted(valid_rules))}"
            )

    net_nodes = {}
    for designator in sorted(comps, key=natural_key):
        for pin in comps[designator].get("pins") or []:
            net = pin.get("net") or ""
            if net:
                net_nodes.setdefault(net, []).append(
                    {
                        "designator": designator,
                        "pad": str(pin.get("pad") or ""),
                        "pin": str(pin.get("pin") or ""),
                        "net": net,
                    }
                )
                if _is_ground(net):
                    ground_nets.add(net)

    def _resolve_target_nets(requested):
        resolved = []
        seen = set()
        net_set = set(net_nodes)
        for raw in requested or []:
            token = str(raw or "").strip()
            if not token:
                continue
            net = None
            via = "net_name"
            if token in net_set:
                net = token
            elif "." in token:
                des, pin_ref = token.split(".", 1)
                comp = comps.get(des)
                if comp is not None:
                    for pin in comp.get("pins") or []:
                        if (
                            str(pin.get("pad")) == pin_ref
                            or _norm_pin(pin.get("pin")) == _norm_pin(pin_ref)
                        ) and pin.get("net"):
                            net = pin["net"]
                            via = f"pin:{token}"
                            break
            else:
                matches = []
                for des in sorted(comps, key=natural_key):
                    for pin in comps[des].get("pins") or []:
                        if _norm_pin(pin.get("pin")) == _norm_pin(token) and pin.get("net"):
                            if pin["net"] not in [m[0] for m in matches]:
                                matches.append((pin["net"], f"{des}.{pin.get('pin') or pin.get('pad')}"))
                if len(matches) == 1:
                    net, label = matches[0]
                    via = f"pin_name:{label}"
                elif len(matches) > 1:
                    raise ValueError(
                        f"目标引脚名 {token!r} 对应多个网络：{', '.join(m[0] for m in matches)}；请改用完整网络名或 位号.引脚"
                    )
            if net is None:
                raise ValueError(f"无法解析目标网络/引脚 {token!r}：不在当前工程网表或引脚名中")
            if net in seen:
                continue
            seen.add(net)
            resolved.append({"requested": raw, "net": net, "resolved_via": via})
        return resolved

    resolved_target_nets = _resolve_target_nets(target_nets)

    def net_ev(net):
        nodes = net_nodes.get(net) or []
        loc = "网络 %s: %s" % (
            net,
            ", ".join(f"{n['designator']}.{n['pin'] or n['pad']}" for n in nodes),
        )
        return ev.ref(pcb_source, loc, f"net {net} nodes={len(nodes)}")

    def comp_ev(designator):
        comp = comps[designator]
        loc = f"器件 {designator} value={comp.get('value')} mpn={comp.get('manufacturer_part')}"
        return ev.ref(
            pcb_source, loc, f"component {designator} {comp.get('value') or comp.get('manufacturer_part') or '(no value)'}"
        )

    def other_net(designator, net):
        others = [
            p.get("net")
            for p in comps[designator].get("pins") or []
            if p.get("net") and p.get("net") != net
        ]
        return others[0] if len(others) == 1 else None

    def two_nets(designator):
        collected = []
        for pin in comps[designator].get("pins") or []:
            net = pin.get("net")
            if net and net not in collected:
                collected.append(net)
        return collected

    def caps_to_ground(net):
        result = []
        for designator in sorted(comps, key=natural_key):
            if role[designator] != "capacitor":
                continue
            nets = two_nets(designator)
            if len(nets) == 2 and net in nets and any(_is_ground(n) for n in nets):
                result.append({"designator": designator, "value": comps[designator].get("value")})
        return result

    def ic_pins_on(net):
        return [
            n for n in net_nodes.get(net) or []
            if role[n["designator"]] == "ic" and n["pin"]
        ]

    # --- power devices -----------------------------------------------------
    power_devices = []
    power_designators = set()
    for designator in sorted(comps, key=natural_key):
        if role[designator] != "ic":
            continue
        pins = [p for p in comps[designator].get("pins") or [] if p.get("net")]
        all_pin_names = {
            _norm_pin(p.get("pin")) for p in comps[designator].get("pins") or [] if p.get("pin")
        }
        names = {_norm_pin(p.get("pin")) for p in pins if p.get("pin")}
        role_candidates = _role_candidates_from_pins(
            all_pin_names,
            len(comps[designator].get("pins") or []),
            " ".join(
                str(x) for x in (
                    comps[designator].get("manufacturer_part"),
                    comps[designator].get("value"),
                ) if x
            ),
        )
        power_kinds = [
            c["kind"] for c in role_candidates
            if c["kind"] in _POWER_LABELS and c.get("selected")
        ]
        kind = None
        for preferred in ("voltage_supervisor", "switching_regulator", "power_switch_or_linear"):
            if preferred in power_kinds:
                kind = preferred
                break
        if not kind:
            continue

        def net_of(*candidates):
            for pin in pins:
                if _norm_pin(pin.get("pin")) in candidates:
                    return pin.get("net")
            return None

        if kind == "voltage_supervisor":
            vin_pins = ("VIN", "VDD", "VCC", "VI")
        else:
            vin_pins = ("VIN", "VI", "IN", "VDD", "VCC")
        device = {
            "designator": designator,
            "mpn": comps[designator].get("manufacturer_part"),
            "kind": kind,
            "label": _POWER_LABELS[kind],
            "vin_net": net_of(*vin_pins),
            "vout_net": net_of("VOUT", "VO", "OUT") if kind != "voltage_supervisor" else None,
            "enable_net": net_of("ON", "EN", "ENABLE", "SHDN", "SHUTDOWN", "CE"),
            "reset_net": net_of("RESET", "NRST", "RST") if kind == "voltage_supervisor" else None,
            "sense_net": net_of("SENSE") if kind == "voltage_supervisor" else None,
            "delay_net": net_of("CT") if kind == "voltage_supervisor" else None,
            "role_candidates": role_candidates,
        }
        if kind == "switching_regulator":
            sw_net = net_of("SW", "LX", "PH")
            device["sw_net"] = sw_net
            if sw_net and not device.get("vout_net"):
                # follow switch node through an inductor to the output rail
                for other_d in sorted(comps, key=natural_key):
                    if role[other_d] != "inductor":
                        continue
                    inets = []
                    for pin in comps[other_d].get("pins") or []:
                        net = pin.get("net")
                        if net and net not in inets:
                            inets.append(net)
                    if len(inets) == 2 and sw_net in inets:
                        traced = inets[1] if inets[0] == sw_net else inets[0]
                        if not _is_ground(traced):
                            device["vout_net"] = traced
                            device["output_trace"] = {
                                "from": sw_net,
                                "inductor": other_d,
                                "to": traced,
                                "evidence": [comp_ev(other_d), net_ev(sw_net), net_ev(traced)],
                            }
                            break
        evidence = [comp_ev(designator)]
        for key in ("vin_net", "vout_net", "enable_net", "reset_net", "sense_net", "delay_net"):
            if device.get(key):
                evidence.append(net_ev(device[key]))
        device["evidence"] = list(dict.fromkeys(evidence))
        power_devices.append(device)
        power_designators.add(designator)

    all_role_candidates = {}
    for designator in sorted(comps, key=natural_key):
        if role[designator] != "ic":
            continue
        all_role_candidates[designator] = _role_candidates_from_pins(
            {
                _norm_pin(p.get("pin"))
                for p in comps[designator].get("pins") or []
                if p.get("pin")
            },
            len(comps[designator].get("pins") or []),
            " ".join(
                str(x) for x in (
                    comps[designator].get("manufacturer_part"),
                    comps[designator].get("value"),
                ) if x
            ),
        )

    # --- rail pre-scan (shared by passive classification) ------------------
    direct_src = {}
    for net, nodes in net_nodes.items():
        if net in ground_nets:
            continue
        non_cap = [n for n in nodes if role[n["designator"]] != "capacitor"]
        supply_attached = [n for n in non_cap if _is_supply_pin(n["pin"])]
        if not supply_attached and not (_rail_like_name(net) and caps_to_ground(net)):
            continue
        sources = []
        for device in power_devices:
            if device["kind"] != "voltage_supervisor" and device.get("vout_net") == net:
                sources.append(
                    {
                        "kind": "regulator_output",
                        "designator": device["designator"],
                        "pin": "VOUT",
                        "label": device["label"],
                    }
                )
        for node in non_cap:
            if role[node["designator"]] in ("connector", "header"):
                if node["designator"] not in [s.get("designator") for s in sources if s["kind"] == "connector_external"]:
                    sources.append(
                        {
                            "kind": "connector_external",
                            "designator": node["designator"],
                            "pin": node["pad"] or node["pin"],
                        }
                    )
        direct_src[net] = sources

    rail_nets = set(direct_src)

    def is_rail_net(net):
        return net in rail_nets or _rail_like_name(net)

    # --- passive bookkeeping ----------------------------------------------
    # Feedback networks (FB/VFB/ADJ pin) are voltage dividers, not signal
    # pull-ups/pull-downs: distinguish their use from ordinary rail resistors.
    fb_nets = set()
    fb_pin_owners = {}
    for designator in sorted(comps, key=natural_key):
        if role[designator] != "ic":
            continue
        for pin in comps[designator].get("pins") or []:
            norm = _norm_pin(pin.get("pin"))
            net = pin.get("net")
            if net and _FEEDBACK_PIN_RE.match(norm):
                fb_nets.add(net)
                fb_pin_owners.setdefault(net, []).append(f"{designator}.{pin.get('pin') or pin.get('pad')}")
    output_nets = {
        d.get("vout_net") for d in power_devices if d.get("vout_net")
    } | rail_nets
    pullups, pulldowns, series, series_adj, two_net_passives = [], [], [], {}, []
    feedback_dividers = []
    for designator in sorted(comps, key=natural_key):
        if role[designator] not in ("resistor", "ferrite_bead", "inductor"):
            continue
        nets = two_nets(designator)
        if len(nets) != 2:
            continue
        a, b = nets
        if not any(_is_ground(n) for n in (a, b)):
            two_net_passives.append((designator, a, b))
        value = comps[designator].get("value")
        a_ground, b_ground = _is_ground(a), _is_ground(b)
        if role[designator] == "resistor" and (a in fb_nets or b in fb_nets):
            fb_net = a if a in fb_nets else b
            other = b if fb_net == a else a
            if _is_ground(other) or is_rail_net(other) or other in output_nets:
                feedback_dividers.append(
                    {
                        "designator": designator,
                        "value": value,
                        "feedback_net": fb_net,
                        "other_net": other,
                        "side": "ground" if _is_ground(other) else "rail",
                        "purpose": "feedback_divider",
                        "feedback_pins": sorted(fb_pin_owners.get(fb_net) or []),
                    }
                )
                continue
        if a_ground or b_ground:
            other = b if a_ground else a
            if role[designator] == "resistor" and not _is_ground(other):
                pulldowns.append({"designator": designator, "value": value, "net": other})
            continue
        a_rail, b_rail = is_rail_net(a), is_rail_net(b)
        if role[designator] == "resistor" and a_rail != b_rail:
            rail, net = (a, b) if a_rail else (b, a)
            pullups.append({"designator": designator, "value": value, "net": net, "rail": rail})
        elif role[designator] == "resistor":
            series.append({"designator": designator, "value": value, "nets": [a, b]})
            series_adj.setdefault(a, []).append((designator, b))
            series_adj.setdefault(b, []).append((designator, a))

    # --- rails -------------------------------------------------------------

    # filter chains between rails through two-terminal passives
    chains = []
    chain_source = {}
    for start in sorted(rail_nets, key=natural_key):
        if not direct_src.get(start):
            continue
        queue = [(start, [], 0)]
        seen = {start}
        while queue:
            current, via, depth = queue.pop(0)
            if depth >= 3:
                continue
            for designator, a, b in two_net_passives:
                if a != current and b != current:
                    continue
                if designator in via:
                    continue
                nxt = b if a == current else a
                if nxt in seen:
                    continue
                seen.add(nxt)
                next_via = via + [designator]
                if nxt in rail_nets:
                    if nxt != start and nxt not in chain_source:
                        chain = {"from": start, "to": nxt, "via": next_via}
                        chains.append(chain)
                        chain_source[nxt] = {
                            "kind": "rail_filter_chain",
                            "from": start,
                            "via": next_via,
                        }
                    continue
                queue.append((nxt, next_via, depth + 1))

    chain_via_designators = {d for chain in chains for d in chain["via"]}
    chain_nets = set()
    for designator in chain_via_designators:
        chain_nets.update(two_nets(designator))
    pullups = [p for p in pullups if p["designator"] not in chain_via_designators and p["net"] not in chain_nets]
    series = [p for p in series if p["designator"] not in chain_via_designators]
    series_adj = {
        net: [item for item in edges if item[0] not in chain_via_designators]
        for net, edges in series_adj.items()
    }

    def via_label(chain_via):
        parts = []
        for designator in chain_via:
            comp = comps[designator]
            if role[designator] == "ferrite_bead":
                parts.append(f"{designator}(磁珠)")
            elif role[designator] == "resistor":
                parts.append(f"{designator}({comp.get('value') or '阻值未知'})")
            else:
                parts.append(f"{designator}({comp.get('value') or role[designator]})")
        return " → ".join(parts)

    rails = []
    internal_by_net = {}
    for net in sorted(rail_nets, key=natural_key):
        nodes = net_nodes.get(net) or []
        non_cap = [n for n in nodes if role[n["designator"]] != "capacitor"]
        sources = list(direct_src.get(net) or [])
        if not sources and net in chain_source:
            sources.append(chain_source[net])
        source_pins = {
            (s.get("designator"), s.get("pin")) for s in sources if s.get("kind") == "regulator_output"
        }
        ic_nodes = [n for n in non_cap if role[n["designator"]] == "ic"]
        net_norm = _norm_pin(net)
        internal_pin = None
        if not sources and len({n["designator"] for n in ic_nodes}) == 1 and ic_nodes:
            norm = _norm_pin(ic_nodes[0]["pin"])
            if (
                norm == net_norm
                or norm.startswith("VREF")
                or "REG" in net_norm
                or net_norm.startswith("VREF")
            ):
                internal_pin = (ic_nodes[0]["designator"], ic_nodes[0]["pad"])
        internal_by_net[net] = internal_pin
        if sources:
            rail_class = "external"
        elif internal_pin:
            rail_class = "internal"
        else:
            rail_class = "unknown"
        output_owners = {
            d["designator"] for d in power_devices if d.get("vout_net") == net
        }
        consumers = []
        for node in ic_nodes:
            if (node["designator"], node["pad"]) in source_pins:
                continue
            if internal_pin and (node["designator"], node["pad"]) == internal_pin:
                continue
            if node["designator"] in output_owners and _norm_pin(node["pin"]) in ("VOUT", "VO", "OUT"):
                continue
            if not _is_supply_pin(node["pin"]):
                continue
            consumers.append({"designator": node["designator"], "pin": node["pin"] or node["pad"]})
        rail_evidence = [net_ev(net)]
        for src in sources:
            if src.get("designator") in comps:
                rail_evidence.append(comp_ev(src["designator"]))
        rails.append(
            {
                "net": net,
                "class": rail_class,
                "voltage_hint": _voltage_hint(net),
                "source": sources,
                "consumers": consumers,
                "decoupling": caps_to_ground(net),
                "evidence": list(dict.fromkeys(rail_evidence)),
            }
        )

    base_rail_class = {r["net"]: r["class"] for r in rails}
    rail_notes = {}
    if corr_by_target:
        rail_by_net = {r["net"]: r for r in rails}
        for (iface, net), corr in sorted(corr_by_target.items()):
            value = corr.get("value")
            kid = corr.get("id") or "K-??"
            direction_label = _CORRECTION_DIRECTIONS.get(value, str(value))
            rail = rail_by_net.get(net)
            if rail is None:
                continue
            if value == "output":
                removed = [
                    s for s in rail.get("source") or []
                    if s.get("kind") == "connector_external" and s.get("designator") == iface
                ]
                rail["source"] = [
                    s for s in rail.get("source") or [] if s not in removed
                ]
                rail["class"] = "external" if rail["source"] else "unknown"
                if rail["class"] == "unknown":
                    rail_notes[net] = (
                        f"用户更正 {iface}.{net} 为「{direction_label}」（{kid}）后，轨 {net} 未识别到输入供电来源"
                        f"（原判定来源 {iface} 已被更正移除）；不能继续按外部供电轨提问电压/耐压",
                        "如该轨由板上其他器件供电，请在工程中核对连接或补充结构化更正；"
                        "否则确认供电方向与来源后重新 describe/correct",
                    )
                rail["source_connector_removed"] = iface
            elif value == "input":
                has_source = any(
                    s.get("kind") == "connector_external" and s.get("designator") == iface
                    for s in rail.get("source") or []
                )
                if not has_source:
                    edge = next(
                        (
                            n for n in net_nodes.get(net) or []
                            if n["designator"] == iface
                            and role[n["designator"]] in ("connector", "header")
                        ),
                        {},
                    )
                    rail.setdefault("source", []).append(
                        {
                            "kind": "connector_external",
                            "designator": iface,
                            "pin": edge.get("pad") or edge.get("pin"),
                            "label": f"电源{direction_label}（用户更正 {kid}）",
                        }
                    )
                rail["class"] = "external"
            # bidirectional / unknown: keep the undirected connection facts
        # recompute filter chains from the corrected rail sources
        external_now = {r["net"] for r in rails if r["class"] == "external"}
        kept_chains, removed_chains = [], []
        for chain in chains:
            (kept_chains if chain.get("from") in external_now else removed_chains).append(chain)
        chains[:] = kept_chains
        for chain in removed_chains:
            dest = rail_by_net.get(chain.get("to"))
            if dest is None:
                continue
            dest["source"] = [
                s for s in dest.get("source") or []
                if not (
                    s.get("kind") == "rail_filter_chain"
                    and s.get("from") == chain.get("from")
                )
            ]
            if dest["source"]:
                dest["class"] = "external"
            else:
                dest["class"] = "internal" if internal_by_net.get(dest["net"]) else "unknown"
            if dest["class"] == "unknown":
                rail_notes[dest["net"]] = (
                    f"上游轨 {chain.get('from')} 经更正不再是外部供电来源后，滤波/隔离链 "
                    f"{chain.get('from')} → {' → '.join(chain.get('via') or [])} → {dest['net']} 的来源不再成立，"
                    f"轨 {dest['net']} 改为「unknown」",
                    "核对上游供电来源或补充更正后再确认；该轨不参与外部轨电压问题",
                )

    # --- clocks ------------------------------------------------------------
    clocks = []
    clock_nets = set()
    for designator in sorted(comps, key=natural_key):
        if role[designator] != "crystal":
            continue
        pins = [p for p in comps[designator].get("pins") or [] if p.get("net")]
        osc_nets = []
        for pin in pins:
            if not _is_ground(pin.get("net")) and pin["net"] not in osc_nets:
                osc_nets.append(pin["net"])
        targets = []
        for net in osc_nets:
            for node in ic_pins_on(net):
                targets.append(f"{node['designator']}.{node['pin']}")
        load_caps = []
        for net in osc_nets:
            for cap in caps_to_ground(net):
                if net and cap["designator"] not in [c["designator"] for c in load_caps]:
                    load_caps.append(cap)
                    clock_nets.add(net)
        clock = {
            "designator": designator,
            "value": comps[designator].get("value"),
            "frequency_hint": _freq_hint(comps[designator]),
            "nets": osc_nets,
            "to": list(dict.fromkeys(targets)),
            "load_caps": load_caps,
            "evidence": [comp_ev(designator)] + [net_ev(n) for n in osc_nets],
        }
        clocks.append(clock)

    # --- net roles ---------------------------------------------------------
    def node_text(entry, net):
        designator = entry["designator"]
        kind = role[designator]
        if kind == "ic":
            return f"{designator}.{entry['pin'] or entry['pad']}"
        if kind in ("connector", "header"):
            return f"{designator} 引脚 {entry['pad']}"
        if kind in ("resistor", "capacitor", "inductor", "ferrite_bead"):
            other = other_net(designator, net)
            value = comps[designator].get("value") or ""
            if other and _is_ground(other):
                rel = "→GND"
            elif other:
                rel = f"→{other}"
            else:
                rel = ""
            return f"{designator} {value}{rel}".strip()
        return designator

    def net_role(net, pins_on_net):
        tokens = _net_tokens(net)
        norms = {_norm_pin(p) for p in pins_on_net if p}
        if norms & {"ON", "EN", "ENABLE", "SHDN", "SHUTDOWN", "RUN"}:
            return "enable"
        if norms & {"RESET", "NRST", "RST", "MR"} or tokens & {"RESET", "NRST", "RST"}:
            return "reset"
        if len(tokens & _SPI_TOKENS) >= 1 or len(norms & _SPI_TOKENS) >= 1:
            return "spi"
        if tokens & _PROTO_TOKENS["i2c"] or norms & _PROTO_TOKENS["i2c"]:
            return "i2c"
        if tokens & _PROTO_TOKENS["uart"] or norms & _PROTO_TOKENS["uart"]:
            return "uart"
        if tokens & _PROTO_TOKENS["swd"] or norms & _PROTO_TOKENS["swd"]:
            return "swd"
        if tokens & _PROTO_TOKENS["usb"] or norms & _PROTO_TOKENS["usb"]:
            return "usb"
        if any(t.startswith("GPIO") or t.startswith("INT") for t in tokens) or any(
            p.startswith("GPIO") or p.startswith("INT") for p in norms
        ):
            return "gpio"
        return "signal"

    control_nets = []
    for net in sorted(net_nodes, key=natural_key):
        if net in ground_nets or net in rail_nets:
            continue
        nodes = net_nodes[net]
        ic_nodes = [n for n in nodes if role[n["designator"]] == "ic"]
        if not ic_nodes and not any(role[n["designator"]] in ("connector", "header") for n in nodes):
            continue
        pins = [n["pin"] for n in ic_nodes if n["pin"]]
        kind = net_role(net, pins)
        if kind in ("enable", "reset"):
            control_nets.append(
                {
                    "net": net,
                    "role": kind,
                    "nodes": [node_text(n, net) for n in nodes],
                    "evidence": [net_ev(net)],
                }
            )

    # --- differential pairs ------------------------------------------------
    differential_pairs = []
    upper_nets = {str(n).upper(): n for n in net_nodes}
    for name in sorted(upper_nets, key=natural_key):
        for sep_p, sep_n in (("_P", "_N"), ("_DP", "_DM"), ("P", "N")):
            if name.endswith(sep_p):
                base = name[: -len(sep_p)]
                partner = base + sep_n
                if partner in upper_nets and base:
                    differential_pairs.append(
                        {
                            "base": base,
                            "pair": [upper_nets[name], upper_nets[partner]],
                            "evidence": [net_ev(upper_nets[name]), net_ev(upper_nets[partner])],
                        }
                    )
                break
    diff_pair_evidence = {}
    for pair in differential_pairs:
        for net in pair["pair"]:
            diff_pair_evidence.setdefault(net, []).extend(pair["evidence"])

    # --- interfaces --------------------------------------------------------
    interfaces = []
    for designator in sorted(comps, key=natural_key):
        if role[designator] not in ("connector", "header"):
            continue
        pins = comps[designator].get("pins") or []
        connected = [p for p in pins if p.get("net")]
        signals, power_pins, ground_pins = [], [], []
        for pin in connected:
            net = pin["net"]
            pad = str(pin.get("pad") or "")
            if _is_ground(net):
                ground_pins.append(pad)
            elif net in rail_nets:
                corr = corr_by_target.get((designator, net))
                power_pins.append(
                    {
                        "pad": pad,
                        "net": net,
                        "direction": corr["value"] if corr else "undetermined",
                        "direction_source": (
                            f"user_correction:{corr['id']}" if corr else "netlist_only"
                        ),
                    }
                )
            else:
                pins_here = [n["pin"] for n in net_nodes.get(net) or [] if role[n["designator"]] == "ic"]
                paths = []
                direct = [
                    f"{n['designator']}.{n['pin'] or n['pad']}" for n in ic_pins_on(net)
                ]
                if direct:
                    paths.append({"series": [], "to": direct})
                else:
                    queue = [(net, [], 0)]
                    seen = {net}
                    while queue and len(paths) < 3:
                        current, chain, depth = queue.pop(0)
                        if depth >= 2:
                            continue
                        for rdesignator, other in series_adj.get(current, []):
                            if other in seen or rdesignator in [c["designator"] for c in chain]:
                                continue
                            seen.add(other)
                            next_chain = chain + [
                                {"designator": rdesignator, "value": comps[rdesignator].get("value")}
                            ]
                            hits = [
                                f"{n['designator']}.{n['pin'] or n['pad']}"
                                for n in ic_pins_on(other)
                            ]
                            if hits:
                                paths.append({"series": next_chain, "to": hits})
                            elif depth + 1 < 2:
                                queue.append((other, next_chain, depth + 1))
                far_pins = [
                    target.split(".", 1)[1]
                    for path in paths
                    for target in (path.get("to") or [])
                    if isinstance(target, str) and "." in target
                ]
                signals.append(
                    {
                        "net": net,
                        "pad": pad,
                        "role": net_role(net, list(pins_here) + far_pins),
                        "paths": paths,
                    }
                )
        token_union = set()
        for signal in signals:
            token_union |= _net_tokens(signal["net"])
        role_kinds = {s["role"] for s in signals}
        kinds = []
        if token_union & {"CE", "WE", "RE"} or {"CE", "WE"} <= token_union or (
            {"WE", "RE"} <= token_union
        ):
            kinds.append("electrode")
        if "spi" in role_kinds or len(token_union & _SPI_TOKENS) >= 2:
            kinds.append("spi")
        if "i2c" in role_kinds or {"SDA", "SCL"} <= token_union:
            kinds.append("i2c")
        if "uart" in role_kinds or {"TX", "RX"} <= token_union:
            kinds.append("uart")
        if "usb" in role_kinds or {"DP", "DM"} <= token_union:
            kinds.append("usb")
        if "swd" in role_kinds:
            kinds.append("swd")
        if "reset" in role_kinds:
            kinds.append("reset")
        if "gpio" in role_kinds:
            kinds.append("gpio")
        if power_pins:
            kinds.append("power")
        protocol_candidates = []
        signal_nets_here = {s["net"] for s in signals}
        for pair in differential_pairs:
            if set(pair["pair"]) <= signal_nets_here and "USB" in str(pair.get("base") or "").upper():
                protocol_candidates.append(
                    {
                        "protocol": "usb",
                        "base": pair.get("base"),
                        "pair": list(pair["pair"]),
                        "polarity": "unverified",
                        "note": "按差分网络名与连接器引脚汇总为 USB 候选；协议与 D+/D− 极性仍需核对，不能仅凭命名断定",
                        "evidence": list(pair.get("evidence") or []),
                    }
                )
        pair_usb_candidate = bool(protocol_candidates) and "usb" not in role_kinds
        if pair_usb_candidate:
            kinds.append("usb")
        labels = []
        for kind in kinds:
            if kind == "power":
                labels.append(_interface_power_label(power_pins))
            elif kind == "usb" and pair_usb_candidate:
                labels.append("USB（候选，极性待核）")
            else:
                labels.append(_PROTO_LABELS.get(kind, kind))
        unconnected_pads = [
            str(p.get("pad")) for p in pins if not p.get("net")
        ]
        interface_corrections = []
        power_directions = []
        for pin in power_pins:
            corr = corr_by_target.get((designator, pin["net"]))
            if not corr:
                continue
            interface_corrections.append(
                {
                    "id": corr.get("id"),
                    "question": corr.get("question"),
                    "kind": corr.get("kind"),
                    "target": corr.get("target"),
                    "value": corr.get("value"),
                    "quote": corr.get("quote"),
                    "source": corr.get("source"),
                }
            )
            power_directions.append(
                {"pad": pin["pad"], "net": pin["net"], "direction": corr["value"]}
            )
        interface = {
            "designator": designator,
            "mpn": comps[designator].get("manufacturer_part"),
            "pin_count": len(pins),
            "connected_pins": len(connected),
            "unconnected_pins": len(pins) - len(connected),
            "unconnected_pads": unconnected_pads,
            "kinds": kinds,
            "label": (" + ".join(labels) + "接口") if labels else "连接器（用途未识别）",
            "base_label": (
                (" + ".join(_PROTO_LABELS.get(k, k) for k in kinds) + "接口")
                if kinds
                else "连接器（用途未识别）"
            ),
            "signals": signals,
            "power_pins": power_pins,
            "ground_pins": ground_pins,
            "evidence": [comp_ev(designator)] + [net_ev(s["net"]) for s in signals[:25]]
            + [net_ev(p["net"]) for p in power_pins],
        }
        if interface_corrections:
            interface["power_directions"] = power_directions
            interface["corrections"] = interface_corrections
        if protocol_candidates:
            interface["protocol_candidates"] = protocol_candidates
        interfaces.append(interface)

    # --- protection --------------------------------------------------------
    protection_candidates = []
    for designator in sorted(comps, key=natural_key):
        if role[designator] not in ("diode", "fuse"):
            continue
        text = " ".join(
            str(x or "") for x in (comps[designator].get("value"), comps[designator].get("manufacturer_part"))
        ).upper()
        if any(hint in text for hint in _PROTECTION_HINTS):
            protection_candidates.append(
                {
                    "designator": designator,
                    "role": role[designator],
                    "value": comps[designator].get("value"),
                    "mpn": comps[designator].get("manufacturer_part"),
                    "evidence": [comp_ev(designator)],
                }
            )

    # --- unknowns ----------------------------------------------------------
    unknowns = []

    def add_unknown(about, missing, how_to_get):
        unknowns.append({"about": about, "missing": missing, "how_to_get": how_to_get})

    for rail in rails:
        if rail["class"] != "unknown":
            continue
        if rail["net"] in rail_notes:
            missing, how_to_get = rail_notes[rail["net"]]
            add_unknown(f"rail:{rail['net']}", missing, how_to_get)
        else:
            add_unknown(
                f"rail:{rail['net']}",
                f"电源轨 {rail['net']} 未识别到供电来源（无连接器引脚、稳压/开关器件输出或滤波链来源）",
                "在工程中核对该轨连接或网络命名；若由未建模器件提供，请在 params/datasheet 中补充",
            )
    def main_rank(designator):
        candidates = all_role_candidates.get(designator) or []
        has_mcu = any(c["kind"] == "mcu" and c.get("selected") for c in candidates)
        has_power = any(c["kind"] in _POWER_LABELS and c.get("selected") for c in candidates)
        has_role = any(c.get("selected") for c in candidates)
        pins = len(comps[designator].get("pins") or [])
        score = pins + (4 if has_power else 0) + (2 if has_role else 0)
        return (
            0 if has_mcu else 1,
            -score,
            natural_key(designator),
        )

    core_ics = [d for d in sorted(comps, key=main_rank) if role[d] == "ic"]
    if core_ics:
        main = core_ics[0]
        if not comps[main].get("manufacturer_part") and not comps[main].get("value"):
            add_unknown(
                f"component:{main}",
                f"核心器件 {main} 缺少型号（MPN）与标称值，无法推断其功能",
                "在工程中填写 MPN/Value，或提供 datasheet_facts.json",
            )
    for designator in sorted(comps, key=natural_key):
        if role[designator] != "ic":
            continue
        clock_pins = [
            p for p in comps[designator].get("pins") or []
            if _norm_pin(p.get("pin")) in {"XTALI", "XTALO", "OSCIN", "OSCOUT", "XI", "XO"}
            and p.get("net")
        ]
        if clock_pins and not any(designator in c["to"] or any(t.startswith(designator + ".") for t in c["to"]) for c in clocks):
            add_unknown(
                f"clock:{designator}",
                f"器件 {designator} 的时钟引脚（{'/'.join(sorted({p.get('pin') for p in clock_pins}))}）在工程中未找到外部晶振/时钟源",
                "确认是否使用内部振荡器或有源时钟；若为外部时钟请核对该网络连接",
            )
    for designator, clock in [(c["designator"], c) for c in clocks]:
        if not clock["frequency_hint"]:
            add_unknown(
                f"component:{designator}",
                f"时钟器件 {designator} 缺频率标注（Value/MPN 未含 kHz/MHz）",
                "在工程中填写频率或提供型号",
            )
    for conflict in project.get("value_conflicts") or []:
        add_unknown(
            "project",
            f"多页原理图 Value 冲突：{json.dumps(conflict, ensure_ascii=False)}",
            "在工程中统一该器件 Value 后重新 describe",
        )
    for sheet in project.get("missing_sheets") or []:
        add_unknown(
            "project",
            f"原理图页缺失：{json.dumps(sheet, ensure_ascii=False)}",
            "补全工程文件后重新 describe",
        )

    # --- blocks ------------------------------------------------------------
    blocks = []
    questions = []

    def add_block(area, title, statement, channel, confidence, evidence, ask=False):
        block = {
            "id": f"B-{len(blocks) + 1:02d}",
            "area": area,
            "title": title,
            "statement": statement,
            "channel": channel,
            "confidence": confidence,
            "evidence": list(dict.fromkeys(evidence)),
        }
        blocks.append(block)
        if ask and channel == "inferred":
            questions.append(
                {
                    "id": f"C-{len(questions) + 1:02d}",
                    "block": block["id"],
                    "question": f"{title}：我读作「{statement}」——这与你的设计意图一致吗？",
                    "claim": statement,
                    "evidence": block["evidence"],
                }
            )

    main_label = "（未识别核心器件）"
    if core_ics:
        main = core_ics[0]
        main_candidates = all_role_candidates.get(main) or []
        main_role = next(
            (c["label"] for c in main_candidates if c.get("selected")),
            None,
        )
        role_suffix = f"，{main_role}" if main_role else ""
        main_label = (
            f"{comps[main].get('manufacturer_part') or comps[main].get('value') or '器件'}"
            f"（{main}{role_suffix}）"
        )
    inferred_main_label = main_label
    headline_prefix = f"{main_label}核心板"
    main_function = {
        "label": inferred_main_label,
        "inferred_label": inferred_main_label,
        "source": "inferred_from_project",
        "correction_id": None,
        "devices": [core_ics[0]] if core_ics else [],
        "quote": None,
        "note": None,
    }
    main_corr_evidence = None
    if main_corr:
        value = main_corr.get("value")
        if isinstance(value, str):
            value = {"main_function": value, "devices": []}
        if not isinstance(value, dict):
            value = {}
        corrected_label = str(value.get("main_function") or "").strip()
        if corrected_label:
            devices = [str(d) for d in (value.get("devices") or []) if str(d).strip()]
            kid = main_corr.get("id") or "K-??"
            quote = str(main_corr.get("quote") or "")
            main_corr_evidence = ev.ref(
                f"user_correction:{kid}",
                f"用户更正 {kid}（整板主功能）：{quote}",
                f"board_main_function={corrected_label}; devices={','.join(devices) or '-'}",
            )
            device_note = f"；关联器件 {'、'.join(devices)}" if devices else ""
            main_label = f"{corrected_label}（用户更正 {kid}{device_note}）"
            headline_prefix = main_label
            main_function = {
                "label": corrected_label,
                "inferred_label": inferred_main_label,
                "source": "user_correction",
                "correction_id": kid,
                "devices": devices,
                "quote": quote,
                "note": value.get("note"),
                "source_ref": main_corr.get("source"),
                "evidence": [main_corr_evidence],
            }
    external_rails = [r["net"] for r in rails if r["class"] == "external"]
    internal_rails = [r["net"] for r in rails if r["class"] == "internal"]
    unknown_rails = [r["net"] for r in rails if r["class"] == "unknown"]
    iface_short = []
    for interface in interfaces:
        short = [l for l in interface["label"].replace("接口", "").split(" + ")]
        iface_short.append(f"{interface['designator']} {'/'.join(short) if short else '未识别用途'}")
    clock_short = "、".join(
        f"{c['frequency_hint'] or '频率未知'}" for c in clocks
    )
    power_short = [
        f"{d['designator']}（{d['label']}）" for d in power_devices
    ]
    extra_rail_bits = []
    if internal_rails:
        extra_rail_bits.append(f"{len(internal_rails)} 个内部/基准轨")
    if unknown_rails:
        extra_rail_bits.append(f"{len(unknown_rails)} 个未识别来源轨")
    headline = (
        f"{headline_prefix}：接口 {len(interfaces)} 个"
        + (f"（{'；'.join(iface_short)}）" if iface_short else "")
        + f"，供电轨 {'/'.join(external_rails) or '未识别'}"
        + (f"（另 {'，'.join(extra_rail_bits)}）" if extra_rail_bits else "")
        + (f"，电源器件 {'、'.join(power_short)}" if power_short else "")
        + (f"，时钟 {len(clocks)} 个（{clock_short}）" if clocks else "，未识别到独立时钟器件")
    )
    headline_evidence = []
    if core_ics:
        headline_evidence.append(comp_ev(core_ics[0]))
    for interface in interfaces:
        headline_evidence.append(comp_ev(interface["designator"]))
    for rail in rails:
        if rail["class"] == "external":
            headline_evidence.append(net_ev(rail["net"]))
    if main_corr_evidence:
        headline_evidence.append(main_corr_evidence)
    add_block(
        "topology", "整板功能", headline, "inferred", "medium", headline_evidence, ask=True
    )
    if main_corr:
        blocks[-1]["main_function_correction"] = {
            "id": main_function.get("correction_id"),
            "label": main_function.get("label"),
            "devices": list(main_function.get("devices") or []),
            "quote": main_function.get("quote"),
            "source": main_function.get("source_ref"),
            "note": main_function.get("note"),
            "evidence": list(main_function.get("evidence") or []),
        }

    for interface in interfaces:
        parts = []
        for signal in interface["signals"]:
            path_text = ""
            if signal["paths"]:
                first = signal["paths"][0]
                via = " → ".join(
                    f"{c['designator']}({c['value'] or '值未知'})" for c in first["series"]
                )
                to = "、".join(first["to"])
                path_text = f"{signal['net']} 接 {to}" if not via else f"{signal['net']} 经 {via} 接 {to}"
            else:
                path_text = f"{signal['net']}（未在工程中连到 IC 引脚）"
            parts.append(path_text)
        pad_desc = f"共 {interface['pin_count']} 个焊盘，{interface['connected_pins']} 个有网络"
        if interface.get("unconnected_pads"):
            pad_desc += f"，未连焊盘 {', '.join(interface['unconnected_pads'])} 待查封装用途"
        ground_text = ""
        if interface["ground_pins"]:
            ground_text = (
                f"；GND 接 {interface['designator']}.{', '.join(interface['ground_pins'])}"
                f"（共 {len(interface['ground_pins'])} 个接地焊盘）"
            )
        power_text = ""
        if interface["power_pins"]:
            power_text = "；电源引脚 " + "、".join(
                _power_pin_text(interface, p) for p in interface["power_pins"]
            )
        statement = (
            f"{interface['designator']}（{pad_desc}；{interface['mpn'] or '型号未知'}）："
            + ("；".join(parts) if parts else "无信号引脚")
            + power_text
            + ground_text
            + f"。按网络/引脚命名读作：{interface['label']}"
        )
        add_block(
            "interface", f"接口 {interface['designator']}", statement, "inferred", "medium",
            interface["evidence"] + [comp_ev(interface["designator"])], ask=True
        )

    if power_devices or rails:
        power_parts = []
        for device in power_devices:
            if device["kind"] == "voltage_supervisor":
                extra = []
                if device.get("reset_net"):
                    extra.append(f"RESET 输出接 {device['reset_net']}")
                if device.get("sense_net"):
                    extra.append(f"检测 {device['sense_net']}")
                caps = caps_to_ground(device["delay_net"]) if device.get("delay_net") else []
                if caps:
                    extra.append(
                        "延时脚 CT 经 "
                        + "、".join(f"{c['designator']}({c['value'] or '值未知'})" for c in caps)
                        + " 到 GND"
                    )
                power_parts.append(
                    f"{device['designator']}（{device['mpn'] or '型号未知'}，{device['label']}）监控 {device.get('vin_net') or '?'}"
                    + ("，" + "，".join(extra) if extra else "")
                )
            else:
                enable = (
                    f"，使能端接 {device['enable_net']}" if device.get("enable_net") else ""
                )
                power_parts.append(
                    f"{device['designator']}（{device['mpn'] or '型号未知'}，{device['label']}）"
                    f"由 {device.get('vin_net') or '?'} 输出 {device.get('vout_net') or '?'}{enable}"
                )
        for chain in chains:
            power_parts.append(
                f"{chain['to']} 由 {chain['from']} 经 {via_label(chain['via'])} 得到"
            )
        for rail in rails:
            if rail["class"] == "internal":
                caps = rail["decoupling"]
                suffix = (
                    "，外接 "
                    + "、".join(f"{c['designator']}({c['value'] or '值未知'})" for c in caps)
                    if caps
                    else ""
                )
                power_parts.append(f"{rail['net']} 为内部生成/基准轨{suffix}")
        statement = "；".join(power_parts) + "。" if power_parts else "未识别到电源器件。"
        if unknown_rails:
            statement += (
                f"未识别供电来源轨：{'、'.join(unknown_rails)}（不作为外部供电轨）。"
            )
        power_evidence = []
        for device in power_devices:
            power_evidence.extend(device["evidence"])
        for chain in chains:
            for designator in chain["via"]:
                power_evidence.append(comp_ev(designator))
            power_evidence.append(net_ev(chain["from"]))
            power_evidence.append(net_ev(chain["to"]))
        for rail in rails:
            if rail["class"] == "internal":
                power_evidence.append(net_ev(rail["net"]))
        add_block(
            "power", "电源树", statement, "inferred", "medium", power_evidence, ask=True
        )

    for clock in clocks:
        statement = (
            f"{clock['designator']}（{clock['value'] or '频率未知'}）"
            f"接 {'、'.join(clock['to']) or '（未接 IC 引脚）'} 的振荡脚"
            + (
                "；负载电容 "
                + "、".join(f"{c['designator']}({c['value'] or '值未知'})" for c in clock["load_caps"])
                + " 对地"
                if clock["load_caps"]
                else ""
            )
            + "。"
        )
        add_block(
            "clock", f"时钟 {clock['designator']}", statement, "inferred", "medium",
            clock["evidence"], ask=True
        )

    for item in control_nets:
        role_label = "使能/开关控制" if item["role"] == "enable" else "复位"
        statement = f"{item['net']}（{role_label}）：" + "、".join(item["nodes"]) + "。"
        add_block(
            "control", f"控制网络 {item['net']}", statement, "inferred", "medium",
            item["evidence"], ask=True
        )

    if protection_candidates:
        names = "、".join(
            f"{c['designator']}（{c['value'] or c['mpn'] or '型号未知'}）" for c in protection_candidates
        )
        add_block(
            "protection", "保护器件", f"按位号/型号线索识别到疑似保护器件：{names}。",
            "inferred", "low",
            [e for c in protection_candidates for e in c["evidence"]], ask=True,
        )
    else:
        add_block(
            "protection", "保护器件",
            "在已读取的位号/型号中未识别到 TVS/保险丝/ESD 类保护器件（D*/F* 位号且型号含保护器件族关键词）。",
            "inferred", "low", [ev.ref(pcb_source, "器件位号与型号", "no protection-family D/F component found")],
            ask=True,
        )

    if rails:
        dec_parts = []
        for rail in rails:
            caps = rail["decoupling"]
            if caps:
                dec_parts.append(
                    f"{rail['net']}："
                    + "、".join(f"{c['designator']}({c['value'] or '值未知'})" for c in caps)
                )
            else:
                dec_parts.append(f"{rail['net']}：0 颗")
        dec_evidence = []
        for rail in rails:
            dec_evidence.append(net_ev(rail["net"]))
            for cap in rail["decoupling"]:
                dec_evidence.append(comp_ev(cap["designator"]))
        add_block(
            "decoupling", "去耦电容（轨↔GND）", "；".join(dec_parts) + "。",
            "deterministic", "high", dec_evidence, ask=False
        )

    passive_parts = []
    if pullups:
        passive_parts.append(
            "上拉："
            + "、".join(
                f"{p['designator']} {p['value'] or ''}（{p['net']}→{p['rail']}）" for p in pullups
            )
        )
    if pulldowns:
        passive_parts.append(
            "下拉："
            + "、".join(f"{p['designator']} {p['value'] or ''}（{p['net']}→GND）" for p in pulldowns)
        )
    if series:
        passive_parts.append(
            "串行电阻："
            + "、".join(f"{p['designator']} {p['value'] or ''}（{p['nets'][0]}–{p['nets'][1]}）" for p in series)
        )
    if feedback_dividers:
        passive_parts.append(
            "反馈分压候选（FB/ADJ 反馈脚，不计作普通上拉/下拉；设定电压未计算，缺基准/手册事实）："
            + "、".join(
                f"{p['designator']} {p['value'] or ''}"
                f"（{p['feedback_net']}↔{p['other_net']}，"
                + ("下臂到地" if p["side"] == "ground" else "上臂到输出/轨")
                + "）"
                for p in feedback_dividers
            )
        )
    if passive_parts:
        passive_evidence = []
        for item in pullups + pulldowns:
            passive_evidence.append(comp_ev(item["designator"]))
            passive_evidence.append(net_ev(item["net"]))
        for item in series:
            passive_evidence.append(comp_ev(item["designator"]))
        for item in feedback_dividers:
            passive_evidence.append(comp_ev(item["designator"]))
            passive_evidence.append(net_ev(item["feedback_net"]))
            passive_evidence.append(net_ev(item["other_net"]))
        add_block(
            "passive", "无源网络（上拉/下拉/串阻/反馈分压）", "；".join(passive_parts) + "。",
            "deterministic", "high", passive_evidence, ask=False
        )

    if differential_pairs:
        statement = "按网络名识别到差分对：" + "、".join(
            f"{p['pair'][0]}/{p['pair'][1]}" for p in differential_pairs
        ) + "（是否真是差分/等长要求需你确认）。"
        add_block(
            "differential", "差分对候选", statement, "inferred", "low",
            [e for p in differential_pairs for e in p["evidence"]], ask=True
        )

    confirmation_scope = None
    if focus_list:
        areas = sorted({a for r in focus_list for a in RULE_FOCUS_AREAS.get(r, ())})
        if not areas:
            areas = sorted({b.get("area") for b in blocks if b.get("area")})
        target_net_names = [item["net"] for item in resolved_target_nets]
        in_scope = []
        for block in blocks:
            if block.get("area") not in areas:
                continue
            if target_net_names:
                haystack = json.dumps(block, ensure_ascii=False)
                if block.get("area") in ("power", "passive") or any(
                    net in haystack for net in target_net_names
                ):
                    in_scope.append(block["id"])
            else:
                in_scope.append(block["id"])
        in_scope_set = set(in_scope)
        for block in blocks:
            block["confirmation_scope"] = (
                "in_scope" if block["id"] in in_scope_set else "out_of_scope"
            )
        original_questions = list(questions)
        kept_questions = [q for q in original_questions if q.get("block") in in_scope_set]
        skipped_questions = [
            q["id"] for q in original_questions if q.get("block") not in in_scope_set
        ]
        questions[:] = kept_questions
        target_facts = []
        for item in resolved_target_nets:
            net = item["net"]
            nodes = sorted(
                net_nodes.get(net) or [],
                key=lambda n: (natural_key(n["designator"]), natural_key(n["pad"])),
            )
            pin_labels = [f"{n['designator']}.{n['pin'] or n['pad']}" for n in nodes]
            resistor_connections = []
            target_evidence = [net_ev(net)]
            for des in sorted(comps, key=natural_key):
                if role[des] != "resistor":
                    continue
                rnets = two_nets(des)
                if len(rnets) != 2 or net not in rnets:
                    continue
                other = rnets[1] if rnets[0] == net else rnets[0]
                if _is_ground(other):
                    kind = "ground"
                elif is_rail_net(other):
                    kind = "rail"
                elif other in fb_nets:
                    kind = "feedback"
                else:
                    kind = "signal"
                resistor_connections.append(
                    {
                        "designator": des,
                        "value": comps[des].get("value"),
                        "other_net": other,
                        "to": kind,
                    }
                )
                target_evidence.append(comp_ev(des))
                target_evidence.append(net_ev(other))
            rail_candidates = sorted(
                {c["other_net"] for c in resistor_connections if c["to"] == "rail"},
                key=natural_key,
            )
            target_facts.append(
                {
                    "requested": item["requested"],
                    "net": net,
                    "resolved_via": item["resolved_via"],
                    "pins": pin_labels,
                    "resistor_connections": resistor_connections,
                    "rail_candidates": rail_candidates,
                    "evidence": list(dict.fromkeys(target_evidence)),
                }
            )
        target_text = (
            "，目标网络 " + "、".join(t["net"] for t in target_facts)
            if target_facts
            else ""
        )
        confirmation_scope = {
            "mode": "rule_focus",
            "rules": focus_list,
            "rule_areas": areas,
            "target_nets": [t["net"] for t in target_facts],
            "target_facts": target_facts,
            "in_scope_blocks": in_scope,
            "out_of_scope_blocks": [b["id"] for b in blocks if b["id"] not in in_scope_set],
            "required_questions": [q["id"] for q in kept_questions],
            "skipped_questions": skipped_questions,
            "partial": True,
            "whole_board_confirmed": False,
            "label": "本次仅核对 " + "、".join(focus_list) + target_text + "（局部确认，不代表整板已确认）",
            "note": (
                "本次只确认与目标规则相关的事实：标为 in_scope 的块已纳入确认问题，"
                "out_of_scope 块未确认；局部结果不得抬升为整板功能/整板合格结论。"
            ),
        }

    summary = {
        "headline": headline,
        "main_function": {
            "label": main_function.get("label"),
            "source": main_function.get("source"),
            "correction_id": main_function.get("correction_id"),
            "devices": list(main_function.get("devices") or []),
        },
        "blocks": len(blocks),
        "inferred_blocks": sum(1 for b in blocks if b["channel"] == "inferred"),
        "deterministic_blocks": sum(1 for b in blocks if b["channel"] == "deterministic"),
        "components": len(comps),
        "nets": len(net_nodes),
        "core_ics": [
            {
                "designator": d,
                "mpn": comps[d].get("manufacturer_part"),
                "value": comps[d].get("value"),
                "pins": len(comps[d].get("pins") or []),
                "role_candidates": [
                    {
                        "kind": c["kind"],
                        "label": c["label"],
                        "support": c["support"],
                        "oppose": c["oppose"],
                        "selected": c.get("selected"),
                    }
                    for c in (all_role_candidates.get(d) or [])
                ],
            }
            for d in core_ics[:5]
        ],
        "external_rails": external_rails,
        "internal_rails": internal_rails,
        "unknown_rails": unknown_rails,
    }

    result = {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "skill_version": __version__,
        "project": {
            "name": project.get("name"),
            "path": str(input_display or ""),
            "digest": project_digest(facts),
        },
        "confirmed": False,
        "confirmation": None,
        "summary": summary,
        "blocks": blocks,
        "questions": questions,
        "power": {"devices": power_devices, "rails": rails, "filter_chains": chains},
        "interfaces": interfaces,
        "clocks": clocks,
        "control_nets": control_nets,
        "passives": {
            "pullups": pullups,
            "pulldowns": pulldowns,
            "series": series,
            "feedback_dividers": feedback_dividers,
        },
        "device_roles": [
            {
                "designator": d,
                "mpn": comps[d].get("manufacturer_part"),
                "pins": len(comps[d].get("pins") or []),
                "candidates": all_role_candidates.get(d) or [],
            }
            for d in sorted(all_role_candidates, key=natural_key)
            if all_role_candidates.get(d)
        ],
        "protection": {"candidates": protection_candidates},
        "differential_pairs": differential_pairs,
        "main_function": main_function,
        "confirmation_scope": confirmation_scope,
        "unknowns": unknowns,
        "evidence": ev.items,
    }
    result["hypothesis_revision"] = hypothesis_revision(result)
    return result


# ---------------------------------------------------------------------------
# validation / confirmation


def _confirmation_digest(bf, answers=None) -> str:
    conf = bf.get("confirmation") or {}
    if answers is None:
        answers = conf.get("answers") or []
    payload = {
        "project": (bf.get("project") or {}).get("digest"),
        "headline": (bf.get("summary") or {}).get("headline"),
        "corrections_applied": [
            {
                "id": c.get("id"),
                "question": c.get("question"),
                "block": c.get("block"),
                "kind": c.get("kind"),
                "target": c.get("target"),
                "value": c.get("value"),
                "quote": c.get("quote"),
                "source": c.get("source"),
            }
            for c in (bf.get("corrections_applied") or [])
        ],
        "blocks": [
            {
                "id": b.get("id"),
                "title": b.get("title"),
                "statement": b.get("statement"),
                "channel": b.get("channel"),
            }
            for b in (bf.get("blocks") or [])
            if isinstance(b, dict)
        ],
        "questions": sorted(
            [
                {"id": q.get("id"), "block": q.get("block"), "claim": q.get("claim")}
                for q in (bf.get("questions") or [])
                if isinstance(q, dict)
            ],
            key=lambda x: str(x["id"]),
        ),
        **(
            {"confirmation_scope": bf.get("confirmation_scope")}
            if bf.get("confirmation_scope")
            else {}
        ),
        "answers": sorted(
            [
                {
                    "question": a.get("question"),
                    "answer": a.get("answer"),
                    "correction": a.get("correction"),
                }
                for a in answers
                if isinstance(a, dict)
            ],
            key=lambda x: str(x["question"]),
        ),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hypothesis_revision(bf) -> str:
    """Version binding for an answers file: project + active corrections + questions."""
    payload = {
        "project": (bf.get("project") or {}).get("digest"),
        "headline": (bf.get("summary") or {}).get("headline"),
        **(
            {"confirmation_scope": bf.get("confirmation_scope")}
            if bf.get("confirmation_scope")
            else {}
        ),
        "corrections": [
            {
                "id": c.get("id"),
                "target": c.get("target"),
                "value": c.get("value"),
            }
            for c in (bf.get("corrections_applied") or [])
        ],
        "questions": sorted(
            [
                {"id": q.get("id"), "block": q.get("block"), "claim": q.get("claim")}
                for q in (bf.get("questions") or [])
                if isinstance(q, dict)
            ],
            key=lambda x: str(x["id"]),
        ),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def validate_hypothesis(bf) -> None:
    if not isinstance(bf, dict):
        raise ValueError("board_function 顶层必须是 JSON 对象")
    if bf.get("kind") != KIND:
        raise ValueError("不是 beyond-drc 功能假设文件（kind 不符）")
    if bf.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"不支持的 board_function schema_version：{bf.get('schema_version')!r}")
    project = bf.get("project")
    if not isinstance(project, dict) or not isinstance(project.get("digest"), str):
        raise ValueError("board_function 缺少 project.digest")
    blocks = bf.get("blocks")
    questions = bf.get("questions")
    evidence = bf.get("evidence")
    if not isinstance(blocks, list) or not isinstance(questions, list) or not isinstance(evidence, list):
        raise ValueError("board_function 的 blocks/questions/evidence 必须是数组")
    if not isinstance(bf.get("summary"), dict) or not isinstance(bf["summary"].get("headline"), str):
        raise ValueError("board_function 缺少 summary.headline")
    qids = [q.get("id") for q in questions if isinstance(q, dict)]
    if len(qids) != len(questions) or any(not isinstance(qid, str) for qid in qids) or len(set(qids)) != len(qids):
        raise ValueError("questions 编号缺失或重复")
    scope = bf.get("confirmation_scope")
    scoped = isinstance(scope, dict) and scope.get("mode") == "rule_focus"
    if not questions and not scoped:
        raise ValueError("board_function 没有问题清单，无法确认")
    if scoped:
        if not isinstance(scope.get("rules"), list) or not scope.get("rules"):
            raise ValueError("confirmation_scope.rules 必须是非空数组")
        required = [q.get("id") for q in questions if isinstance(q, dict)]
        declared = scope.get("required_questions")
        if isinstance(declared, list) and sorted(declared) != sorted(required):
            raise ValueError("confirmation_scope.required_questions 与 problems 问题清单不一致")
    carried = bf.get("carried_over_answers")
    if carried is not None:
        if not isinstance(carried, list):
            raise ValueError("carried_over_answers 必须是数组")
        qids_all = set(qids)
        for item in carried:
            if not isinstance(item, dict) or item.get("question") not in qids_all:
                raise ValueError("carried_over_answers 含未知问题编号或格式非法")
            if item.get("answer") not in ("yes", "no", "corrected"):
                raise ValueError(f"{item.get('question')}: carried_over_answers.answer 非法")
    for question in questions:
        if not isinstance(question.get("claim"), str) or not question.get("claim"):
            raise ValueError(f"{question.get('id')}: 缺少 claim")
    if not isinstance(bf.get("confirmed"), bool):
        raise ValueError("board_function.confirmed 必须是布尔值")
    if bf["confirmed"]:
        conf = bf.get("confirmation")
        if not isinstance(conf, dict):
            raise ValueError("confirmed=true 但缺少 confirmation 记录")
        if conf.get("status") not in ("confirmed", "revised"):
            raise ValueError("confirmation.status 必须是 confirmed 或 revised")
        if conf.get("digest") != _confirmation_digest(bf):
            raise ValueError("confirmation.digest 与内容不匹配：功能假设在确认后被改动，请重新确认")
        answers = conf.get("answers")
        if not isinstance(answers, list):
            raise ValueError("confirmation.answers 必须是数组")
        answered = [a.get("question") for a in answers if isinstance(a, dict)]
        if sorted(answered) != sorted(qids):
            raise ValueError("confirmation.answers 与问题清单不一致")
        for item in answers:
            if item.get("answer") not in ANSWER_CHOICES:
                raise ValueError(f"{item.get('question')}: 答复非法")


def apply_answers(bf, answers) -> dict:
    validate_hypothesis(bf)
    if bf.get("confirmed"):
        raise ValueError("该功能假设已是确认状态；如需更改答复请重新运行 describe")
    if not isinstance(answers, dict):
        raise ValueError("answers 顶层必须是 JSON 对象")
    extra = set(answers) - {
        "schema_version", "project", "answers", "hypothesis_revision",
        "confirmation_scope", "carried_over", "_status", "_note",
    }
    if extra:
        raise ValueError(f"answers 文件含未知字段：{sorted(extra)}")
    if answers.get("_status") == "unconfirmed_template":
        raise ValueError("answers 仍是未填写的模板（_status=unconfirmed_template）")
    provided_scope = answers.get("confirmation_scope")
    if provided_scope is not None:
        bf_scope = bf.get("confirmation_scope") if isinstance(bf.get("confirmation_scope"), dict) else {}
        if not isinstance(provided_scope, dict):
            raise ValueError("answers.confirmation_scope 必须是对象")
        for key in ("mode", "rules", "target_nets"):
            if key in provided_scope and provided_scope.get(key) != bf_scope.get(key):
                raise ValueError(
                    f"answers.confirmation_scope.{key} 与当前功能假设的确认范围不一致："
                    "请重新生成 answers.template.json"
                )
    expected_revision = hypothesis_revision(bf)
    provided_revision = answers.get("hypothesis_revision")
    if bf.get("corrections_applied"):
        if provided_revision != expected_revision:
            reason = (
                "缺少 hypothesis_revision（未绑定功能假设版本）"
                if not provided_revision
                else "hypothesis_revision 与当前（更正后）功能假设不一致（旧版答卷）"
            )
            raise ValueError(
                f"答卷 {reason}：该功能假设已应用结构化更正，旧答卷不能确认新版问题；"
                f"请使用新的 answers.corrected.template.json 重新确认以下问题："
                f"{', '.join(q['id'] for q in bf['questions'])}"
            )
    elif provided_revision is not None and provided_revision != expected_revision:
        raise ValueError(
            "answers.hypothesis_revision 与当前功能假设不一致：请重新生成 answers.template.json 后再确认"
        )
    proj = answers.get("project")
    if isinstance(proj, dict) and proj.get("digest") and proj["digest"] != bf["project"]["digest"]:
        raise ValueError("answers 对应的工程与 board_function 不一致")
    raw = answers.get("answers")
    if not isinstance(raw, dict):
        raise ValueError("answers 文件必须含 answers 对象")
    q_by_id = {q["id"]: q for q in bf["questions"]}
    carried_map = {}
    for item in bf.get("carried_over_answers") or []:
        if isinstance(item, dict) and item.get("question") in q_by_id:
            carried_map[item["question"]] = item
    unknown = sorted(set(raw) - set(q_by_id))
    if unknown:
        raise ValueError(f"answers 含未知问题编号：{unknown}")
    normalized = []
    missing = []
    for question in bf["questions"]:
        item = raw.get(question["id"])
        if item is None:
            carried = carried_map.get(question["id"])
            if carried is not None:
                normalized.append(
                    {
                        "question": question["id"],
                        "block": question.get("block"),
                        "answer": carried["answer"],
                        "correction": carried.get("correction"),
                        "carried_over": True,
                    }
                )
                continue
            missing.append(question["id"])
            continue
        if isinstance(item, str):
            item = {"answer": item}
        if not isinstance(item, dict):
            raise ValueError(f"{question['id']}: 答复必须是字符串或对象")
        bad = set(item) - {"answer", "correction"}
        if bad:
            raise ValueError(f"{question['id']}: 未知字段 {sorted(bad)}")
        answer = str(item.get("answer") or "").strip().lower()
        correction = item.get("correction")
        if correction is not None and not isinstance(correction, str):
            raise ValueError(f"{question['id']}: correction 必须是文本")
        if answer not in ANSWER_CHOICES:
            raise ValueError(f"{question['id']}: answer 必须是 yes/no/corrected 之一")
        correction = (correction or "").strip() or None
        if answer == "corrected" and not correction:
            raise ValueError(f"{question['id']}: answer=corrected 时必须填写 correction")
        normalized.append(
            {
                "question": question["id"],
                "block": question.get("block"),
                "answer": answer,
                "correction": correction,
                "carried_over": False,
            }
        )
    if missing:
        raise ValueError("以下问题未回答：" + ", ".join(missing))

    confirmed = copy.deepcopy(bf)
    confirmation_answers = []
    mismatches = []
    for question, answer in zip(bf["questions"], normalized):
        answer_record = {
            "question": question["id"],
            "block": question.get("block"),
            "claim": question.get("claim"),
            "answer": answer["answer"],
            "correction": answer["correction"],
            "evidence": question.get("evidence") or [],
        }
        if answer.get("carried_over"):
            answer_record["carried_over"] = True
        confirmation_answers.append(answer_record)
        if answer["answer"] in ("no", "corrected"):
            checks = [
                "先核对本模块引用的工程数据（位号/型号/网络命名/引脚连接，见证据）；"
                "若工程本身有误，修正工程后重新 describe 并再次确认。"
            ]
            if answer["correction"]:
                checks.append(
                    f"按你的更正「{answer['correction']}」更新对板子的理解；"
                    "若功能假设因此变化，请修正工程或补充说明后重新 describe 确认。"
                )
            else:
                checks.append(
                    "若只是功能用途的判断不同（例如接口接什么、板子给谁用），"
                    "请补充正确描述；随后按更正后的理解重新 describe 并确认。"
                )
            mismatches.append(
                {
                    "question": question["id"],
                    "block": question.get("block"),
                    "claimed": question.get("claim"),
                    "answer": answer["answer"],
                    "correction": answer["correction"],
                    "status": "unresolved",
                    "evidence": question.get("evidence") or [],
                    "suggested_checks": checks,
                }
            )
    confirmation_answers.sort(key=lambda a: a["question"])
    confirmed["confirmed"] = True
    confirmed["confirmation"] = {
        "status": "revised" if mismatches else "confirmed",
        "answered": len(confirmation_answers),
        "answers": confirmation_answers,
        "mismatches": mismatches,
        "unresolved_blocks": sorted(
            {m["block"] for m in mismatches if m.get("block")}
        ),
        "unresolved_questions": sorted(m["question"] for m in mismatches),
        "after_corrections": bool(bf.get("corrections_applied")),
    }
    if bf.get("confirmation_scope"):
        confirmed["confirmation"]["scope"] = copy.deepcopy(bf["confirmation_scope"])
        confirmed["confirmation"]["partial"] = True
    confirmed["confirmation"]["digest"] = _confirmation_digest(confirmed)
    return confirmed


def verify_confirmed(bf, facts) -> None:
    validate_hypothesis(bf)
    if not bf.get("confirmed"):
        raise ValueError(
            "功能假设尚未经用户确认（confirmed=false）：请先把 board_function.md 的假设与问题清单"
            "出示给用户，收集答复并用 confirm 生成 confirmed 文件后再复核"
        )
    current = project_digest(facts)
    if (bf.get("project") or {}).get("digest") != current:
        raise ValueError(
            "功能假设基于的工程内容已变化（工程文件哈希不一致）：请重新运行 describe → 向用户确认 → confirm"
        )



# ---------------------------------------------------------------------------
# structured corrections (v0.21)


_CORRECTION_TOP_KEYS = {"schema_version", "project", "board_function", "corrections", "_note"}
_CORRECTION_ENTRY_KEYS = {"question", "block", "kind", "target", "value", "quote", "source"}
_CORRECTION_SOURCES = {"user", "datasheet", "measured", "other"}


def _correction_value_label(entry_or_value, kind=None):
    if isinstance(entry_or_value, dict) and ("value" in entry_or_value or "kind" in entry_or_value):
        value = entry_or_value.get("value")
        kind = entry_or_value.get("kind", kind)
    else:
        value = entry_or_value
    if kind == "board_main_function":
        if isinstance(value, dict):
            label = value.get("main_function") or ""
            devices = value.get("devices") or []
            suffix = f"（关联器件 {'、'.join(devices)}）" if devices else ""
            return f"整板主功能「{label}」{suffix}"
        return f"整板主功能「{value}」"
    if isinstance(value, str):
        return _CORRECTION_DIRECTIONS.get(value, value)
    return str(value)


def _normalize_main_function_value(value):
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("board_main_function 的 value 不能为空")
        return {"main_function": text, "devices": []}
    if not isinstance(value, dict):
        raise ValueError(
            "board_main_function 的 value 必须是字符串或对象 "
            "{main_function, devices?, note?}"
        )
    extra = set(value) - {"main_function", "label", "description", "devices", "note"}
    if extra:
        raise ValueError(f"board_main_function.value 含未知字段：{sorted(extra)}")
    text = value.get("main_function") or value.get("label") or value.get("description")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("board_main_function.value.main_function 必须是非空字符串")
    devices = value.get("devices")
    if devices is None:
        devices = []
    if not isinstance(devices, list):
        raise ValueError("board_main_function.value.devices 必须是数组")
    cleaned = []
    for item in devices:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("board_main_function.value.devices 每项必须是非空位号字符串")
        if item.strip() not in cleaned:
            cleaned.append(item.strip())
    note = value.get("note")
    if note is not None and not isinstance(note, str):
        raise ValueError("board_main_function.value.note 必须是字符串")
    result = {"main_function": text.strip(), "devices": cleaned}
    if note is not None and note.strip():
        result["note"] = note.strip()
    return result


def _known_designators(bf):
    known = set()
    for item in (bf.get("power") or {}).get("devices") or []:
        if item.get("designator"):
            known.add(str(item["designator"]))
    for item in bf.get("device_roles") or []:
        if item.get("designator"):
            known.add(str(item["designator"]))
    for item in bf.get("interfaces") or []:
        if item.get("designator"):
            known.add(str(item["designator"]))
    for item in bf.get("clocks") or []:
        if item.get("designator"):
            known.add(str(item["designator"]))
    passives = bf.get("passives") or {}
    for key in ("pullups", "pulldowns", "series", "feedback_dividers"):
        for item in passives.get(key) or []:
            if isinstance(item, dict) and item.get("designator"):
                known.add(str(item["designator"]))
    for item in (bf.get("protection") or {}).get("candidates") or []:
        if item.get("designator"):
            known.add(str(item["designator"]))
    return known


def _validate_correction_doc(bf, doc):
    if not isinstance(doc, dict):
        raise ValueError("corrections 顶层必须是 JSON 对象")
    extra = set(doc) - _CORRECTION_TOP_KEYS
    if extra:
        raise ValueError(f"corrections 文件含未知字段：{sorted(extra)}")
    if doc.get("schema_version") != "1.0":
        raise ValueError("corrections 的 schema_version 必须为 \"1.0\"")
    project = doc.get("project")
    if not isinstance(project, dict) or project.get("digest") != (bf.get("project") or {}).get("digest"):
        raise ValueError("corrections.project.digest 与当前功能假设的工程摘要不一致")
    link = doc.get("board_function")
    if not isinstance(link, dict) or link.get("confirmation_digest") != (bf.get("confirmation") or {}).get("digest"):
        raise ValueError(
            "corrections.board_function.confirmation_digest 与当前已答复确认记录不一致："
            "请针对这次 revised 记录提交更正"
        )
    entries = doc.get("corrections")
    if not isinstance(entries, list) or not entries:
        raise ValueError("corrections 必须是非空数组")
    mismatches = {
        m.get("question"): m for m in (bf.get("confirmation") or {}).get("mismatches") or []
    }
    interfaces = {i.get("designator"): i for i in bf.get("interfaces") or []}
    interface_block = {}
    for block in bf.get("blocks") or []:
        if block.get("area") == "interface" and str(block.get("title") or "").startswith("接口 "):
            interface_block[str(block["title"])[3:]] = block.get("id")
    top_block = None
    for block in bf.get("blocks") or []:
        if block.get("area") == "topology" and block.get("title") == "整板功能":
            top_block = block.get("id")
            break
    if top_block is None and bf.get("blocks"):
        top_block = bf["blocks"][0].get("id")
    known_designators = _known_designators(bf)
    questions = {q.get("id"): q for q in bf.get("questions") or []}
    normalized = []
    for index, entry in enumerate(entries):
        where = f"corrections[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} 必须是对象")
        extra = set(entry) - _CORRECTION_ENTRY_KEYS
        if extra:
            raise ValueError(f"{where} 含未知字段：{sorted(extra)}")
        qid = entry.get("question")
        if not isinstance(qid, str) or not qid:
            raise ValueError(f"{where}.question 缺失或不是字符串")
        if qid not in mismatches:
            raise ValueError(f"{where}.question={qid!r} 不是这次确认答复中的不一致项，无法关联更正对象")
        question = questions.get(qid) or {}
        if entry.get("block") is not None and entry.get("block") != question.get("block"):
            raise ValueError(
                f"{where}.block={entry.get('block')!r} 与该问题所属块 {question.get('block')!r} 不一致"
            )
        kind = entry.get("kind")
        if kind not in ("interface_power_direction", "board_main_function"):
            raise ValueError(
                f"{where}.kind={kind!r} 无法解析：当前仅支持 interface_power_direction 与 "
                "board_main_function。暂停的结论：依赖该块的意图生成、参数化 review 与更正后继续流程；"
                "仍可回答：工程事实（facts/工程级连通性检查）；恢复条件：改用受支持的结构化更正类型，"
                "或按你的更正修改工程后重新 describe → confirm"
            )
        quote = entry.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            raise ValueError(f"{where}.quote 必须保留用户原话（非空字符串）")
        source = entry.get("source", "user")
        if source not in _CORRECTION_SOURCES:
            raise ValueError(f"{where}.source 必须是 {sorted(_CORRECTION_SOURCES)} 之一")
        target = entry.get("target")
        if not isinstance(target, dict):
            raise ValueError(f"{where}.target 必须是对象")
        if kind == "board_main_function":
            bad_target = set(target) - {"field", "scope", "block"}
            if bad_target:
                raise ValueError(f"{where}.target 含未知字段：{sorted(bad_target)}")
            if not any(key in target for key in ("field", "scope", "block")):
                raise ValueError(
                    f"{where}.target 必须指明整板主功能对象（例如 {{\"field\": \"main_function\"}}）"
                )
            if target.get("field") not in (None, "main_function"):
                raise ValueError(f"{where}.target.field 必须为 'main_function'")
            if target.get("scope") not in (None, "board"):
                raise ValueError(f"{where}.target.scope 必须为 'board'")
            if target.get("block") not in (None, top_block):
                raise ValueError(f"{where}.target.block 必须指向整板功能块 {top_block!r}")
            if question.get("block") != top_block:
                raise ValueError(
                    f"{where}.question={qid!r} 所属块 {question.get('block')!r} 不是整板功能块 {top_block!r}；"
                    "整板主功能更正只能关联整板功能问题"
                )
            value = _normalize_main_function_value(entry.get("value"))
            if known_designators:
                unknown_devices = [d for d in value["devices"] if d not in known_designators]
                if unknown_devices:
                    raise ValueError(
                        f"{where}.value.devices 含不在功能假设器件清单中的位号：{unknown_devices}"
                    )
            normalized.append(
                {
                    "question": qid,
                    "block": top_block,
                    "kind": kind,
                    "target": {"field": "main_function"},
                    "value": value,
                    "quote": quote.strip(),
                    "source": source,
                }
            )
            continue
        # interface_power_direction (existing semantics)
        if set(target) - {"interface", "net"}:
            raise ValueError(f"{where}.target 含未知字段：{sorted(set(target) - {'interface', 'net'})}")
        interface_name = target.get("interface")
        net = target.get("net")
        if not isinstance(interface_name, str) or not isinstance(net, str) or not interface_name or not net:
            raise ValueError(f"{where}.target 必须含 interface 与 net")
        interface = interfaces.get(interface_name)
        if interface is None:
            raise ValueError(f"{where}.target.interface={interface_name!r} 不在功能假设的接口清单中")
        power_nets = [p.get("net") for p in interface.get("power_pins") or []]
        if net not in power_nets:
            raise ValueError(
                f"{where}.target.net={net!r} 不是接口 {interface_name} 的电源/地引脚网络（{power_nets}）"
            )
        block_id = interface_block.get(interface_name)
        if not block_id or question.get("block") != block_id:
            raise ValueError(
                f"{where}.question={qid!r} 所属块 {question.get('block')!r} 不是接口 {interface_name} 的确认块 {block_id!r}"
            )
        value = entry.get("value")
        if value not in _CORRECTION_DIRECTIONS:
            raise ValueError(
                f"{where}.value={value!r} 必须是 {sorted(_CORRECTION_DIRECTIONS)} 之一"
            )
        normalized.append(
            {
                "question": qid,
                "block": block_id,
                "kind": kind,
                "target": {"interface": interface_name, "net": net},
                "value": value,
                "quote": quote.strip(),
                "source": source,
            }
        )
    return normalized


def _corr_key(item):
    target = item.get("target") or {}
    if item.get("kind") == "board_main_function" or target.get("field") == "main_function":
        return ("board", "main_function")
    return (target.get("interface"), target.get("net"))


def _chain_key(chain):
    return (chain.get("from"), chain.get("to"), tuple(chain.get("via") or []))


def apply_corrections(bf, corrections_doc, facts) -> dict:
    """Apply structured corrections and recompute from original facts.

    The effective hypothesis is always rebuilt as ``describe_facts(facts,
    corrections=active)``: the original project facts are never mutated and no
    text search/replace is applied to previously generated sentences.  Each
    target ``(interface, net)`` keeps only its latest active value; the full
    history (with ``superseded_by``) is stored separately.  The returned
    board_function is unconfirmed and bound to a fresh ``hypothesis_revision``.
    """
    validate_hypothesis(bf)
    if project_digest(facts) != (bf.get("project") or {}).get("digest"):
        raise ValueError(
            "功能假设基于的工程内容已变化（工程文件哈希不一致）：请重新运行 describe → 向用户确认 → confirm 后再更正"
        )
    if not bf.get("confirmed") or not isinstance(bf.get("confirmation"), dict):
        raise ValueError("需要已答复的 board_function.confirmed.json（confirmed=true）")
    old_conf = bf["confirmation"]
    if old_conf.get("status") != "revised":
        raise ValueError(
            "只有仍有未解决不一致项（status=revised）的确认记录才需要提交结构化更正"
        )
    entries = _validate_correction_doc(bf, corrections_doc)
    # One batch must not carry conflicting values for the same (interface, net).
    seen_batch = {}
    deduped = []
    for entry in entries:
        key = _corr_key(entry)
        if key in seen_batch:
            if seen_batch[key] != entry["value"]:
                raise ValueError(
                    f"同一批次对 {key[0]}.{key[1]} 给出了冲突方向/值："
                    f"{seen_batch[key]!r} 与 {entry['value']!r}（同一对象每次只能生效一个值）"
                )
            continue
        seen_batch[key] = entry["value"]
        deduped.append(entry)
    entries = deduped

    history = copy.deepcopy(bf.get("correction_history") or [])
    if not history and bf.get("corrections_applied"):
        history = copy.deepcopy(bf["corrections_applied"])
    active_map = {}
    for item in history:
        if item.get("superseded_by"):
            item["active"] = False
            continue
        active_map[_corr_key(item)] = item
    for item in bf.get("active_corrections") or []:
        active_map[_corr_key(item)] = copy.deepcopy(item)

    next_index = len(history) + 1
    new_ids = set()
    for entry in entries:
        kid = f"K-{next_index:02d}"
        next_index += 1
        new_ids.add(kid)
        key = _corr_key(entry)
        record = {
            "id": kid,
            "question": entry["question"],
            "block": entry["block"],
            "kind": entry["kind"],
            "target": copy.deepcopy(entry["target"]),
            "value": copy.deepcopy(entry["value"]),
            "value_label": _correction_value_label(entry),
            "quote": entry["quote"],
            "source": entry["source"],
        }
        previous = active_map.get(key)
        if previous is not None:
            for item in history:
                if item.get("id") == previous.get("id"):
                    item["superseded_by"] = kid
                    item["active"] = False
            record["supersedes"] = previous.get("id")
        history.append(record)
        active_map[key] = record

    active_entries = sorted(active_map.values(), key=lambda c: str(c.get("id")))
    prior_scope = bf.get("confirmation_scope") if isinstance(bf.get("confirmation_scope"), dict) else None
    focus_rules = (
        list(prior_scope.get("rules") or [])
        if prior_scope and prior_scope.get("mode") == "rule_focus"
        else None
    )
    target_nets = (
        list(prior_scope.get("target_nets") or [])
        if prior_scope and prior_scope.get("mode") == "rule_focus"
        else None
    )
    previous_labels = {
        i.get("designator"): i.get("label") for i in bf.get("interfaces") or []
    }
    old_headline = (bf.get("summary") or {}).get("headline")
    base = describe_facts(
        facts,
        input_display=(bf.get("project") or {}).get("path") or "",
        corrections=active_entries,
        focus_rules=focus_rules,
        target_nets=target_nets,
    )
    label_after = {
        i.get("designator"): i.get("label") for i in base.get("interfaces") or []
    }
    base_labels = {
        i.get("designator"): i.get("base_label") or i.get("label")
        for i in base.get("interfaces") or []
    }
    effective = []
    for item in active_entries:
        record = copy.deepcopy(item)
        record.pop("superseded_by", None)
        record["id"] = item.get("id")
        record["value_label"] = _correction_value_label(record)
        key = _corr_key(record)
        record["applied"] = True
        record["active"] = True
        if record.get("kind") == "board_main_function":
            record["field"] = "summary.main_function"
            after_label = base.get("main_function") or {}
            if record["id"] in new_ids:
                before = (
                    (bf.get("main_function") or {}).get("label")
                    or old_headline
                )
            else:
                before = (
                    (record.get("result") or {}).get("label_before")
                    or (bf.get("main_function") or {}).get("label")
                    or old_headline
                )
            record["result"] = {
                "interface": None,
                "field": "main_function",
                "label_before": before,
                "label_after": after_label.get("label"),
                "devices": list(after_label.get("devices") or []),
                "quote": after_label.get("quote"),
            }
            effective.append(record)
            continue
        record["field"] = f"interfaces.{key[0]}.power_pins[{key[1]}].direction"
        if record["id"] in new_ids:
            before = previous_labels.get(key[0]) or base_labels.get(key[0])
        else:
            before = (record.get("result") or {}).get("label_before") or base_labels.get(key[0])
        record["result"] = {
            "interface": key[0],
            "label_before": before,
            "label_after": label_after.get(key[0]),
        }
        effective.append(record)
    active_ids = {item["id"] for item in effective}
    for item in history:
        item["active"] = item.get("id") in active_ids and not item.get("superseded_by")
        if item["active"]:
            item.pop("superseded_by", None)

    prior = bf.get("prior_confirmation")
    if prior is None:
        prior = {
            "digest": old_conf.get("digest"),
            "status": old_conf.get("status"),
            "mismatches": copy.deepcopy(old_conf.get("mismatches") or []),
        }
    out = base
    out["prior_confirmation"] = prior
    out["correction_history"] = history
    out["active_corrections"] = effective
    out["corrections_applied"] = effective
    out["confirmed"] = False
    out["confirmation"] = None
    old_questions_by_id = {q.get("id"): q for q in bf.get("questions") or []}
    # Carry prior confirmation answers for blocks whose claims did not change,
    # so only affected questions need re-confirmation; flat confirm still works.
    old_answers = {
        a.get("question"): a for a in old_conf.get("answers") or [] if isinstance(a, dict)
    }
    new_question_list = out.get("questions") or []
    carried_answers = []
    affected_questions = []
    for question in new_question_list:
        qid = question.get("id")
        old_q = old_questions_by_id.get(qid)
        old_answer = old_answers.get(qid)
        same_claim = (
            old_q is not None
            and old_q.get("block") == question.get("block")
            and old_q.get("claim") == question.get("claim")
        )
        if same_claim and old_answer is not None and old_answer.get("answer") in ANSWER_CHOICES:
            carried_answers.append(
                {
                    "question": qid,
                    "block": question.get("block"),
                    "answer": old_answer.get("answer"),
                    "correction": old_answer.get("correction"),
                    "claim": question.get("claim"),
                    "carried_from_digest": old_conf.get("digest"),
                    "reason": "问题与块未受更正影响，沿用上次确认",
                }
            )
        else:
            affected_questions.append(qid)
    if carried_answers:
        out["carried_over_answers"] = carried_answers
        out["affected_questions"] = affected_questions
    out["hypothesis_revision"] = hypothesis_revision(out)

    # ---- impact summary by comparing the previous and recomputed state ----
    old_blocks = {b.get("id"): b for b in bf.get("blocks") or []}
    new_blocks = {b.get("id"): b for b in out.get("blocks") or []}
    changed_blocks = [
        bid for bid in new_blocks
        if old_blocks.get(bid, {}).get("statement") != new_blocks[bid].get("statement")
    ]
    latest_kid = effective[-1]["id"] if effective else None
    old_questions = {q.get("id"): q for q in bf.get("questions") or []}
    changed_questions = []
    for question in out.get("questions") or []:
        old = old_questions.get(question.get("id"))
        if old is None or old.get("claim") != question.get("claim"):
            question["updated_by_correction"] = latest_kid
            changed_questions.append(question.get("id"))
    old_rails = {r.get("net"): r for r in (bf.get("power") or {}).get("rails") or []}
    new_rails = {r.get("net"): r for r in (out.get("power") or {}).get("rails") or []}
    rail_changes = []
    for net in sorted(set(old_rails) & set(new_rails), key=natural_key):
        if old_rails[net].get("class") != new_rails[net].get("class"):
            rail_changes.append(
                {
                    "net": net,
                    "from": old_rails[net].get("class"),
                    "to": new_rails[net].get("class"),
                    "correction": latest_kid,
                }
            )
    old_chains = (bf.get("power") or {}).get("filter_chains") or []
    new_chains = (out.get("power") or {}).get("filter_chains") or []
    old_chain_keys = {_chain_key(c) for c in old_chains}
    new_chain_keys = {_chain_key(c) for c in new_chains}
    removed_chains = [
        {"from": c.get("from"), "to": c.get("to"), "via": c.get("via"), "correction": latest_kid}
        for c in old_chains
        if _chain_key(c) not in new_chain_keys
    ]
    added_chains = [
        {"from": c.get("from"), "to": c.get("to"), "via": c.get("via"), "correction": latest_kid}
        for c in new_chains
        if _chain_key(c) not in old_chain_keys
    ]
    old_unknowns = {u.get("about") for u in bf.get("unknowns") or []}
    new_unknowns = {u.get("about") for u in out.get("unknowns") or []}
    old_external = list((bf.get("summary") or {}).get("external_rails") or [])
    new_external = list((out.get("summary") or {}).get("external_rails") or [])
    unknown_rails = list((out.get("summary") or {}).get("unknown_rails") or [])
    impacts = {
        "blocks": sorted(changed_blocks),
        "rails": rail_changes,
        "questions": sorted(changed_questions),
        "removed_chains": removed_chains,
        "added_chains": added_chains,
        "unknowns_added": sorted(new_unknowns - old_unknowns),
        "unknowns_removed": sorted(old_unknowns - new_unknowns),
        "external_rails": {"before": old_external, "after": new_external},
        "unknown_rails": unknown_rails,
        "main_function": {
            "before": (bf.get("main_function") or {}).get("label"),
            "after": (out.get("main_function") or {}).get("label"),
            "devices": list((out.get("main_function") or {}).get("devices") or []),
        },
        "carried_over_questions": [c["question"] for c in carried_answers],
        "affected_questions": list(affected_questions),
        "summary": {
            "external_rails": {"before": old_external, "after": new_external},
            "unknown_rails": unknown_rails,
            "headline_before": (bf.get("summary") or {}).get("headline"),
            "headline_after": (out.get("summary") or {}).get("headline"),
        },
    }
    return {"board_function": out, "applied": effective, "impact": impacts}


def write_corrected(bf: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = [
        out / "board_function.corrected.json",
        out / "board_function.corrected.md",
        out / "answers.corrected.template.json",
    ]
    paths[0].write_text(_dump_json(bf), encoding="utf-8", newline="\n")
    paths[1].write_text(render_hypothesis_markdown(bf), encoding="utf-8", newline="\n")
    paths[2].write_text(_dump_json(answers_template(bf)), encoding="utf-8", newline="\n")
    return paths


# ---------------------------------------------------------------------------
# markdown / writers


def render_hypothesis_markdown(bf: dict) -> str:
    lines = []
    project = bf.get("project") or {}
    summary = bf.get("summary") or {}
    conf = bf.get("confirmation") or {}
    lines.append(f"# beyond-drc 功能假设：{project.get('name') or '(未命名工程)'}")
    lines.append("")
    if bf.get("confirmed"):
        if conf.get("status") == "revised":
            lines.append(
                f"- 状态：**已确认但有 {len(conf.get('mismatches') or [])} 处与用户答复不一致（revised）**——先看「不一致项」"
            )
        else:
            scope_conf = bf.get("confirmation_scope") if isinstance(bf.get("confirmation_scope"), dict) else None
            if scope_conf and scope_conf.get("mode") == "rule_focus":
                lines.append(
                    f"- 状态：**局部范围已确认（confirmed，partial）**——{scope_conf.get('label')}；"
                    "未确认块仍为未确认，不代表整板功能已确认"
                )
            else:
                lines.append("- 状态：**已确认（confirmed）**——用户认可下列功能假设")
        lines.append(f"- 确认摘要：`{conf.get('digest')}`（共 {conf.get('answered')} 问）")
    else:
        lines.append("- 状态：**待用户确认（confirmed=false）**——请逐条向用户核对下方问题，不得当作已知事实")
    lines.append(f"- 一句话：{summary.get('headline')}")
    mf = bf.get("main_function") or {}
    if mf.get("source") == "user_correction":
        lines.append(
            f"- 整板主功能（用户更正 {mf.get('correction_id')}）：{mf.get('label')}；"
            f"关联器件 {'、'.join(mf.get('devices') or []) or '未指定'}；"
            f"原推断「{mf.get('inferred_label')}」；原话：「{mf.get('quote')}」"
            + (f"；说明：{mf.get('note')}" if mf.get("note") else "")
        )
    scope = bf.get("confirmation_scope")
    if isinstance(scope, dict) and scope.get("mode") == "rule_focus":
        lines.append(
            f"- 确认范围：**局部确认** — {scope.get('label') or scope.get('rules')}；"
            f"纳入块 {', '.join(scope.get('in_scope_blocks') or []) or '无'}；"
            f"未确认（out_of_scope）块 {', '.join(scope.get('out_of_scope_blocks') or []) or '无'}"
        )
        lines.append(
            "- 范围约束：本次确认只覆盖目标规则所需事实，未确认块不得当作已确认，"
            "局部结果不得抬升为整板功能/整板合格结论。"
        )
    lines.append(
        f"- 工程摘要：元件 {summary.get('components')} 个，网络 {summary.get('nets')} 个；"
        f"工程内容摘要 `{project.get('digest')}`（内容变化后需重新 describe 并确认）"
    )
    lines.append(f"- 生成：beyond-drc {bf.get('skill_version')}")
    lines.append("")
    lines.append(
        "口径：`deterministic` = 直接从工程网表/属性读出；`inferred` = 按引脚名/网络名/拓扑做的功能推断，"
        "需要用户确认。所有功能假设均来自工程文件本身，未使用 params/datasheet。"
    )
    lines.append("")

    lines.append("## 模块假设")
    lines.append("")
    for block in bf.get("blocks") or []:
        lines.append(
            f"### {block['id']} · {block['title']} · {block['channel']}/{block['confidence']}"
        )
        lines.append("")
        lines.append(block["statement"])
        lines.append("")
        if block.get("evidence"):
            lines.append(f"- 证据：{', '.join(block['evidence'])}")
            lines.append("")

    lines.append("## 电源树")
    lines.append("")
    lines.append("| 轨 | 类别 | 电压线索 | 来源 | 拉载/连接 | 去耦 |")
    lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
    for rail in (bf.get("power") or {}).get("rails") or []:
        hint = rail.get("voltage_hint")
        source_text = "、".join(
            (
                f"{s.get('designator')}.{s.get('pin')}"
                if s.get("kind") == "regulator_output"
                else f"{s.get('designator')}（连接器引脚 {s.get('pin')}）"
                if s.get("kind") == "connector_external"
                else f"{s.get('from')} 经 {'+'.join(s.get('via') or [])}"
            )
            for s in rail.get("source") or []
        ) or "未识别"
        consumers = "、".join(f"{c['designator']}.{c['pin']}" for c in rail.get("consumers") or []) or "-"
        caps = "、".join(f"{c['designator']}({c['value'] or '?'})" for c in rail.get("decoupling") or []) or "0 颗"
        lines.append(
            f"| {rail['net']} | {rail['class']} | "
            f"{(str(hint['value_v']) + 'V（按网名推断）') if hint else '-'} | {source_text} | {consumers} | {caps} |"
        )
    lines.append("")
    for chain in (bf.get("power") or {}).get("filter_chains") or []:
        lines.append(
            f"- 滤波/隔离链：{chain['from']} → {' → '.join(chain['via'])} → {chain['to']}"
        )
    if (bf.get("power") or {}).get("filter_chains"):
        lines.append("")

    lines.append("## 接口与信号路径")
    lines.append("")
    for interface in bf.get("interfaces") or []:
        lines.append(
            f"### {interface['designator']} · {interface['label']} · "
            f"{interface['pin_count']} 脚（已连 {interface['connected_pins']}，未连 {interface['unconnected_pins']}）"
        )
        lines.append("")
        if interface.get("signals"):
            lines.append("| 脚 | 网络 | 角色 | 去向 |")
            lines.append("| :--- | :--- | :--- | :--- |")
            for signal in interface["signals"]:
                paths = []
                for path in signal.get("paths") or []:
                    via = " → ".join(f"{c['designator']}({c['value'] or '?'})" for c in path.get("series") or [])
                    to = "、".join(path.get("to") or [])
                    paths.append(f"{via} → {to}" if via else f"直接接 {to}")
                lines.append(
                    f"| {signal['pad']} | {signal['net']} | {signal['role']} | "
                    f"{'；'.join(paths) or '未定位到 IC 引脚'} |"
                )
            lines.append("")
        if interface.get("power_pins"):
            lines.append(
                "- 电源脚："
                + "、".join(f"{p['pad']}→{p['net']}" for p in interface["power_pins"])
            )
        if interface.get("ground_pins"):
            lines.append(f"- 地脚：{', '.join(interface['ground_pins'])}")
        lines.append("")

    lines.append("## 控制网络与时钟")
    lines.append("")
    for item in bf.get("control_nets") or []:
        lines.append(f"- {item['net']}（{item['role']}）：{'、'.join(item['nodes'])}")
    for clock in bf.get("clocks") or []:
        lines.append(
            f"- 时钟 {clock['designator']}（{clock.get('frequency_hint') or '频率未知'}）："
            f"接 {'、'.join(clock.get('to') or []) or '（未接 IC）'}"
            + (
                "；负载电容 "
                + "、".join(f"{c['designator']}({c['value'] or '?'})" for c in clock.get("load_caps") or [])
                if clock.get("load_caps")
                else ""
            )
        )
    if not (bf.get("control_nets") or bf.get("clocks")):
        lines.append("无。")
    lines.append("")

    lines.append("## 未知项（功能假设层面）")
    lines.append("")
    if bf.get("unknowns"):
        for index, item in enumerate(bf["unknowns"], 1):
            lines.append(f"- U-{index:02d}（{item['about']}）：{item['missing']} —— {item['how_to_get']}")
    else:
        lines.append("无。")
    lines.append("")

    if bf.get("corrections_applied"):
        lines.append("## 已应用的结构化更正（待再次确认）")
        lines.append("")
        for item in bf["corrections_applied"]:
            lines.append(
                f"- {item.get('id')}（{item.get('question')}/{item.get('block')} · {item.get('kind')} · 来源 {item.get('source')}）："
                f"对象 `{json.dumps(item.get('target'), ensure_ascii=False)}` → `{item.get('value')}`；"
                f"原话「{item.get('quote')}」；字段 `{item.get('field')}`"
            )
        lines.append("")
        superseded = [
            item for item in (bf.get("correction_history") or [])
            if item.get("superseded_by")
        ]
        if superseded:
            lines.append(
                "- 更正历史（已被覆盖，不生效）："
                + "；".join(
                    f"{item.get('id')} {item.get('target', {}).get('interface')}.{item.get('target', {}).get('net')}="
                    f"{item.get('value')} 被 {item.get('superseded_by')} 覆盖"
                    for item in superseded
                )
            )
            lines.append("")
        lines.append(
            "功能假设每次都从原始工程事实 + 当前生效更正重算（同一 (接口, 网络) 仅最新值生效）；"
            "这些更正已改写对应模块/电源树与后续问题，但仍需用户对更正后的假设再次 `confirm`；"
            "答题文件必须带匹配的 `hypothesis_revision`，旧答卷会被拒绝。"
            "在此之前不得用于 `intent` 或 `review --params`。"
        )
        lines.append("")

    if not bf.get("confirmed"):
        lines.append("## 需要你确认的问题")
        lines.append("")
        lines.append("逐条回答 `yes` / `no` / `corrected`（corrected 需写明正确说法）：")
        lines.append("")
        for question in bf.get("questions") or []:
            lines.append(f"- **{question['id']}**（{question['block']}）{question['question']}")
        lines.append("")
        lines.append(
            "确认方式：把 answers.template.json 复制为 answers.json，逐条填写 answer（必要时填 correction），"
            "删除 `_status` 后运行 `confirm`。"
        )
        lines.append("")
    else:
        lines.append("## 确认记录")
        lines.append("")
        for answer in conf.get("answers") or []:
            suffix = f"；更正：{answer['correction']}" if answer.get("correction") else ""
            lines.append(
                f"- {answer['question']}（{answer.get('block')}）→ `{answer['answer']}`{suffix}"
            )
        lines.append("")
        if conf.get("mismatches"):
            lines.append("## 不一致项（功能假设与用户答复不同）")
            lines.append("")
            for index, item in enumerate(conf["mismatches"], 1):
                lines.append(f"### M-{index:02d} · {item['question']}（{item.get('block')}）")
                lines.append("")
                lines.append(f"- 我读作：{item['claimed']}")
                lines.append(
                    f"- 你的答复：`{item['answer']}`"
                    + (f"；更正：{item['correction']}" if item.get("correction") else "")
                )
                lines.append(f"- 相关证据：{', '.join(item.get('evidence') or []) or '-'}")
                lines.append("- 建议核对：")
                for check in item.get("suggested_checks") or []:
                    lines.append(f"  - {check}")
                lines.append("")

    lines.append("## 证据索引")
    lines.append("")
    lines.append("| 编号 | 来源 | 定位 | 摘录 |")
    lines.append("| :--- | :--- | :--- | :--- |")
    for ref in bf.get("evidence") or []:
        lines.append(f"| {ref['id']} | {ref['source']} | {ref['locator']} | `{ref['excerpt']}` |")
    lines.append("")
    return "\n".join(lines)


def _dump_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def answers_template(bf: dict) -> dict:
    carried_list = [c for c in (bf.get("carried_over_answers") or []) if isinstance(c, dict)]
    carried_ids = {c.get("question") for c in carried_list}
    questions = list(bf.get("questions") or [])
    required_questions = (
        [q for q in questions if q["id"] not in carried_ids] if carried_ids else questions
    )
    note = (
        "逐条把 answer 改为 yes / no / corrected（corrected 必须填 correction），"
        "删除 _status 后用 confirm 提交；hypothesis_revision 绑定问题清单版本，请勿改动。"
    )
    if carried_ids:
        note += (
            " 已应用结构化更正：仅需回答受更正影响/新增的问题；"
            "carried_over 中未变块沿用上次确认（也可在 answers 中显式覆盖）。"
        )
    scope = bf.get("confirmation_scope")
    template = {
        "schema_version": SCHEMA_VERSION,
        "project": {"name": (bf.get("project") or {}).get("name"), "digest": (bf.get("project") or {}).get("digest")},
        "hypothesis_revision": hypothesis_revision(bf),
        "answers": {
            question["id"]: {"answer": "", "correction": ""} for question in required_questions
        },
        "_status": "unconfirmed_template",
        "_note": note,
    }
    if carried_ids:
        template["carried_over"] = [
            {
                "question": c.get("question"),
                "block": c.get("block"),
                "answer": c.get("answer"),
                "claim": c.get("claim"),
                "reason": c.get("reason") or "未变块沿用上次确认",
            }
            for c in carried_list
        ]
    if isinstance(scope, dict) and scope.get("mode") == "rule_focus":
        template["confirmation_scope"] = {
            "mode": "rule_focus",
            "rules": list(scope.get("rules") or []),
            "target_nets": list(scope.get("target_nets") or []),
            "label": scope.get("label"),
            "partial": True,
            "whole_board_confirmed": False,
        }
        template["_note"] = (
            f"本次仅确认 {scope.get('label') or '、'.join(scope.get('rules') or [])}："
            "只回答与目标规则相关的问题；该确认不代表整板功能已确认。 " + template["_note"]
        )
    return template


def write_describe(bf: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / "board_function.json", out / "board_function.md", out / "answers.template.json"]
    paths[0].write_text(_dump_json(bf), encoding="utf-8", newline="\n")
    paths[1].write_text(render_hypothesis_markdown(bf), encoding="utf-8", newline="\n")
    paths[2].write_text(_dump_json(answers_template(bf)), encoding="utf-8", newline="\n")
    return paths


def write_confirmed(bf: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / "board_function.confirmed.json", out / "board_function.confirmed.md"]
    paths[0].write_text(_dump_json(bf), encoding="utf-8", newline="\n")
    paths[1].write_text(render_hypothesis_markdown(bf), encoding="utf-8", newline="\n")
    return paths
