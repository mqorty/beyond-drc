"""Strict schema validation for --params design-intent JSON.

Every section is validated up front so malformed input produces a precise
``ValueError`` (CLI exit code 2, JSON ``ok:false``) instead of silently
skipping a rule or crashing with AttributeError/TypeError deep inside a rule.
Semantic gaps (referenced net/pin missing from the project) remain unknowns
in the rule output; only structure, types, units and interval ordering are
checked here.
"""
from __future__ import annotations

import math

TOP_LEVEL_KEYS = {
    "schema_version",
    "_note",
    "_meta",
    "pullups",
    "rails",
    "signals",
    "states",
    "roles",
    "injection_checks",
    "interlocks",
    "rc_models",
    "protection",
    "fuses",
    "timing",
    "sequence_requirements",
    "power_budget",
    "geometry",
    "routing",
}

_RANGE_KEYS = (
    ("min", "max"),
    ("min_v", "max_v"),
    ("min_ms", "max_ms"),
    ("lo", "hi"),
)


def _err(path: str, message: str):
    raise ValueError(f"{path}: {message}")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _number(value, path: str, *, positive=False, nonneg=False) -> float:
    if not _is_number(value):
        _err(path, "必须是有限数值")
    number = float(value)
    if positive and number <= 0:
        _err(path, "必须是正的有限数值")
    if nonneg and number < 0:
        _err(path, "必须是非负有限数值")
    return number


def _int(value, path: str, *, nonneg=False):
    if isinstance(value, bool) or not isinstance(value, int):
        _err(path, "必须是整数")
    if nonneg and value < 0:
        _err(path, "必须是非负整数")
    return value


def _text(value, path: str, *, allow_empty=False) -> str:
    if not isinstance(value, str):
        _err(path, "必须是非空字符串")
    if not allow_empty and not value.strip():
        _err(path, "必须是非空字符串")
    return value


def _ref(value, path: str) -> str:
    text = _text(value, path)
    if "." not in text or text.startswith(".") or text.endswith("."):
        _err(path, "引脚引用格式应为 '位号.引脚'（例如 U1.8 或 U1.VDD）")
    return text


def _range(value, path: str, *, positive=False, nonneg=False):
    """Validate a numeric interval; returns (lo, hi). Rejects inverted ranges."""
    if isinstance(value, (list, tuple)):
        if len(value) != 2:
            _err(path, "区间必须是长度为 2 的数组 [min, max]")
        lo_raw, hi_raw = value
    elif isinstance(value, dict):
        lo_raw = hi_raw = None
        for lo_key, hi_key in _RANGE_KEYS:
            if lo_key in value or hi_key in value:
                lo_raw, hi_raw = value.get(lo_key), value.get(hi_key)
                break
        if lo_raw is None or hi_raw is None:
            _err(path, "区间对象必须同时包含 min/max（或 min_v/max_v、min_ms/max_ms）")
    else:
        _err(path, "必须是 [min, max] 数值区间或 {min,max} 对象")
    lo = _number(lo_raw, f"{path}[0]", positive=positive, nonneg=nonneg)
    hi = _number(hi_raw, f"{path}[1]", positive=positive, nonneg=nonneg)
    if lo > hi:
        _err(path, f"区间下限 {lo} 不能大于上限 {hi}")
    return lo, hi


def _scalar_or_range(value, path: str, *, positive=False, nonneg=False):
    if isinstance(value, (list, tuple, dict)):
        return _range(value, path, positive=positive, nonneg=nonneg)
    number = _number(value, path, positive=positive, nonneg=nonneg)
    return number, number


def _check_keys(obj: dict, allowed, path: str) -> None:
    unknown = sorted(k for k in obj if k not in allowed and not str(k).startswith("_") and k not in ("note", "description", "name"))
    if unknown:
        _err(path, f"含未知字段 {unknown}；允许字段：{sorted(allowed)}")


def _dict(value, path: str) -> dict:
    if not isinstance(value, dict):
        _err(path, "必须是对象")
    return value


def _list(value, path: str) -> list:
    if not isinstance(value, list):
        _err(path, "必须是数组")
    return value


def _check_pullups(value):
    for index, spec in enumerate(_list(value, "pullups")):
        where = f"pullups[{index}]"
        spec = _dict(spec, where)
        _check_keys(
            spec,
            {"net", "rail", "min_ohm", "max_ohm", "origin", "quote", "source", "id"},
            where,
        )
        for key in ("net", "rail"):
            if key not in spec:
                _err(f"{where}.{key}", "缺少必填字段")
            _text(spec.get(key), f"{where}.{key}")
        origin = spec.get("origin", "required")
        if origin not in ("required", "observed"):
            _err(f"{where}.origin", "必须是 required（独立声明要求）或 observed（工程现状观测）之一")
        bounds = {}
        for key in ("min_ohm", "max_ohm"):
            if spec.get(key) is not None:
                bounds[key] = _number(spec[key], f"{where}.{key}", positive=True)
        if "min_ohm" in bounds and "max_ohm" in bounds and bounds["min_ohm"] > bounds["max_ohm"]:
            _err(where, "min_ohm 不能大于 max_ohm")
        if origin == "observed" and bounds:
            _err(
                where,
                "origin=observed 只记录工程现状，不能声明 min_ohm/max_ohm 要求；"
                "独立阻值范围请使用 origin=required（缺省）",
            )
        for key in ("quote", "source", "id"):
            if spec.get(key) is not None:
                _text(spec[key], f"{where}.{key}")


def _check_rails(value):
    for net, spec in _dict(value, "rails").items():
        where = f"rails[{net}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"voltage_v"}, where)
        if "voltage_v" not in spec:
            _err(f"{where}.voltage_v", "缺少必填字段（电压区间 [min,max] V）")
        _range(spec["voltage_v"], f"{where}.voltage_v")


def _check_signals(value):
    for net, spec in _dict(value, "signals").items():
        where = f"signals[{net}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"high_v", "low_v", "active_states"}, where)
        if "high_v" not in spec:
            _err(f"{where}.high_v", "缺少必填字段（高电平区间 [min,max] V）")
        _range(spec["high_v"], f"{where}.high_v")
        if spec.get("low_v") is not None:
            _range(spec["low_v"], f"{where}.low_v")
        if spec.get("active_states") is not None:
            for index, state in enumerate(_list(spec["active_states"], f"{where}.active_states")):
                _text(state, f"{where}.active_states[{index}]")


def _check_states(value):
    for state, rails in _dict(value, "states").items():
        where = f"states[{state}]"
        rails = _dict(rails, where)
        if not rails:
            _err(where, "至少声明一条电源轨的 on/off 状态")
        for net, level in rails.items():
            _text(net, f"{where}.<net>")
            if not isinstance(level, str) or level.lower() not in ("on", "off"):
                _err(f"{where}[{net}]", "取值必须是 'on' 或 'off'")


_ROLE_KINDS = ("diode", "mos", "decoupling", "thermal_pad")


def _check_roles(value):
    for designator, role in _dict(value, "roles").items():
        where = f"roles[{designator}]"
        role = _dict(role, where)
        _check_keys(role, {"role", "supply_net", "supply_pin", "supply_by_pad", "target", "pad",
                           "min_vias", "min_hole_mm", "net", "anode", "cathode", "source",
                           "drain", "channel"}, where)
        kind = role.get("role")
        if kind is not None:
            _text(kind, f"{where}.role")
            kind_l = kind.lower()
            if kind_l not in _ROLE_KINDS:
                _err(f"{where}.role", f"未知角色 {kind!r}，仅支持 {list(_ROLE_KINDS)}")
            role["role"] = kind_l
        else:
            kind_l = None
        if "supply_net" in role and role["supply_net"] is not None:
            _text(role["supply_net"], f"{where}.supply_net")
        if "supply_pin" in role and role["supply_pin"] is not None:
            value = role["supply_pin"]
            if isinstance(value, bool) or not isinstance(value, (str, int)) or str(value) == "":
                _err(f"{where}.supply_pin", "必须是引脚号或引脚名")
        if role.get("supply_by_pad") is not None:
            mapping = _dict(role["supply_by_pad"], f"{where}.supply_by_pad")
            for pad, rail in mapping.items():
                _text(str(pad), f"{where}.supply_by_pad.<pad>")
                _text(rail, f"{where}.supply_by_pad[{pad}]")
        for key in ("anode", "cathode", "source", "drain"):
            if key in role and role[key] is not None:
                value = role[key]
                if isinstance(value, bool) or not isinstance(value, (str, int)) or str(value) == "":
                    _err(f"{where}.{key}", "必须是引脚号或引脚名")
        if kind_l == "decoupling":
            _ref(role.get("target"), f"{where}.target")
        elif kind_l == "thermal_pad":
            pad = role.get("pad")
            if pad is None or isinstance(pad, bool) or not isinstance(pad, (str, int)) or str(pad) == "":
                _err(f"{where}.pad", "必须是焊盘号")
            if role.get("min_vias") is not None:
                _int(role["min_vias"], f"{where}.min_vias", nonneg=True)
            if role.get("min_hole_mm") is not None:
                _number(role["min_hole_mm"], f"{where}.min_hole_mm", nonneg=True)
            if role.get("net") is not None:
                _text(role["net"], f"{where}.net")
        elif kind_l == "mos":
            channel = role.get("channel")
            if not isinstance(channel, str) or channel.lower() not in ("nmos", "pmos"):
                _err(f"{where}.channel", "必须是 'nmos' 或 'pmos'")
            for key in ("source", "drain"):
                if role.get(key) is None:
                    _err(f"{where}.{key}", "mos 角色缺少该引脚")
        elif kind_l == "diode":
            for key in ("anode", "cathode"):
                if role.get(key) is None:
                    _err(f"{where}.{key}", "diode 角色缺少该引脚")


def _check_injection_checks(value):
    for index, spec in enumerate(_list(value, "injection_checks")):
        where = f"injection_checks[{index}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"net", "victim", "off_voltage_v", "driver_voltage_v", "total_resistance_ohm"}, where)
        _ref(spec.get("victim"), f"{where}.victim")
        if spec.get("net") is not None:
            _text(spec["net"], f"{where}.net")
        if "off_voltage_v" not in spec:
            _err(f"{where}.off_voltage_v", "缺少必填字段（断电轨电压区间 [min,max] V）")
        _range(spec["off_voltage_v"], f"{where}.off_voltage_v")
        if spec.get("driver_voltage_v") is not None:
            _range(spec["driver_voltage_v"], f"{where}.driver_voltage_v")
        if "total_resistance_ohm" not in spec:
            _err(f"{where}.total_resistance_ohm", "缺少必填字段（总串联电阻数值或区间 Ω）")
        _scalar_or_range(spec["total_resistance_ohm"], f"{where}.total_resistance_ohm", positive=True)


def _check_interlocks(value):
    for index, spec in enumerate(_list(value, "interlocks")):
        where = f"interlocks[{index}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"pg", "en", "pg_active_level", "en_active_level"}, where)
        _ref(spec.get("pg"), f"{where}.pg")
        _ref(spec.get("en"), f"{where}.en")
        for key in ("pg_active_level", "en_active_level"):
            if spec.get(key) is not None:
                level = spec[key]
                if not isinstance(level, str) or level.lower() not in ("high", "low"):
                    _err(f"{where}.{key}", "必须是 'high' 或 'low'")


def _check_rc_models(value):
    for index, spec in enumerate(_list(value, "rc_models")):
        where = f"rc_models[{index}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"name", "target", "resistor", "capacitor", "vstep_v", "vth_v",
                           "r_tolerance", "c_tolerance", "min_release_ms", "max_release_ms"}, where)
        _ref(spec.get("target"), f"{where}.target")
        _text(spec.get("resistor"), f"{where}.resistor")
        _text(spec.get("capacitor"), f"{where}.capacitor")
        if "vstep_v" not in spec:
            _err(f"{where}.vstep_v", "缺少必填字段（阶跃电压区间 [min,max] V）")
        _range(spec["vstep_v"], f"{where}.vstep_v", positive=True)
        if "vth_v" not in spec:
            _err(f"{where}.vth_v", "缺少必填字段（阈值区间 [min,max] V）")
        _range(spec["vth_v"], f"{where}.vth_v", nonneg=True)
        for key in ("r_tolerance", "c_tolerance"):
            if spec.get(key) is not None:
                tol = _number(spec[key], f"{where}.{key}", nonneg=True)
                if tol >= 1:
                    _err(f"{where}.{key}", "容差必须是 0 ≤ tol < 1 的小数")
        for key in ("min_release_ms", "max_release_ms"):
            if spec.get(key) is not None:
                _number(spec[key], f"{where}.{key}", nonneg=True)
        if (
            spec.get("min_release_ms") is not None
            and spec.get("max_release_ms") is not None
            and float(spec["min_release_ms"]) > float(spec["max_release_ms"])
        ):
            _err(where, "min_release_ms 不能大于 max_release_ms")


def _check_protection(value):
    for index, spec in enumerate(_list(value, "protection")):
        where = f"protection[{index}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"net", "entry", "victim", "device", "pulse", "peak_a", "allow_transient_v"}, where)
        _text(spec.get("net"), f"{where}.net")
        _ref(spec.get("entry"), f"{where}.entry")
        _ref(spec.get("victim"), f"{where}.victim")
        _text(spec.get("device"), f"{where}.device")
        if spec.get("pulse") is not None:
            _text(spec["pulse"], f"{where}.pulse")
        if spec.get("peak_a") is not None:
            _number(spec["peak_a"], f"{where}.peak_a", positive=True)
        if spec.get("allow_transient_v") is not None:
            _scalar_or_range(spec["allow_transient_v"], f"{where}.allow_transient_v", positive=True)


def _check_fuses(value):
    for index, spec in enumerate(_list(value, "fuses")):
        where = f"fuses[{index}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"device", "input", "output", "circuit_voltage_v",
                           "short_circuit_current_a", "max_clear_ms"}, where)
        _text(spec.get("device"), f"{where}.device")
        _ref(spec.get("input"), f"{where}.input")
        _ref(spec.get("output"), f"{where}.output")
        if spec.get("circuit_voltage_v") is not None:
            _range(spec["circuit_voltage_v"], f"{where}.circuit_voltage_v")
        if spec.get("short_circuit_current_a") is not None:
            _scalar_or_range(spec["short_circuit_current_a"], f"{where}.short_circuit_current_a", positive=True)
        if spec.get("max_clear_ms") is not None:
            _number(spec["max_clear_ms"], f"{where}.max_clear_ms", positive=True)


def _check_timing(value):
    for event, raw in _dict(value, "timing").items():
        where = f"timing[{event}]"
        if isinstance(raw, dict):
            _check_keys(raw, {"valid_ms", "time_ms", "delay_ms", "min_ms", "max_ms", "min", "max"}, where)
            range_keys = [k for k in ("valid_ms", "time_ms", "delay_ms") if k in raw]
            if len(range_keys) > 1:
                _err(where, f"同时给出多个等效区间字段 {range_keys}，无法确定采用哪一个")
            if range_keys:
                _scalar_or_range(raw[range_keys[0]], f"{where}.{range_keys[0]}", nonneg=True)
            if ("min_ms" in raw) != ("max_ms" in raw):
                _err(where, "min_ms 与 max_ms 必须同时给出")
            if ("min" in raw) != ("max" in raw):
                _err(where, "min 与 max 必须同时给出")
            if "min_ms" in raw:
                _range([raw["min_ms"], raw["max_ms"]], f"{where}.min_ms/max_ms", nonneg=True)
            if "min" in raw:
                _range([raw["min"], raw["max"]], f"{where}.min/max", nonneg=True)
            if not (range_keys or "min_ms" in raw or "min" in raw or "max_ms" in raw or "max" in raw):
                _err(where, "时间对象必须包含 valid_ms/time_ms/delay_ms 或成对 min_ms/max_ms、min/max")
        else:
            _scalar_or_range(raw, where, nonneg=True)


def _check_sequence_requirements(value):
    for index, spec in enumerate(_list(value, "sequence_requirements")):
        where = f"sequence_requirements[{index}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"first", "second", "min_delay_ms"}, where)
        _text(spec.get("first"), f"{where}.first")
        _text(spec.get("second"), f"{where}.second")
        if "min_delay_ms" not in spec:
            _err(f"{where}.min_delay_ms", "缺少必填字段（最小间隔 ms）")
        _number(spec["min_delay_ms"], f"{where}.min_delay_ms", nonneg=True)


def _check_power_budget(value):
    for rail, spec in _dict(value, "power_budget").items():
        where = f"power_budget[{rail}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"source", "source_pin", "loads_ma", "reserve_ratio", "complete"}, where)
        _text(spec.get("source"), f"{where}.source")
        if spec.get("source_pin") is not None:
            value = spec["source_pin"]
            if isinstance(value, bool) or not isinstance(value, (str, int)) or str(value) == "":
                _err(f"{where}.source_pin", "必须是引脚号或引脚名")
        loads = _dict(spec.get("loads_ma"), f"{where}.loads_ma")
        if not loads:
            _err(f"{where}.loads_ma", "至少声明一项负载电流")
        for load, raw in loads.items():
            _text(load, f"{where}.loads_ma.<name>")
            _scalar_or_range(raw, f"{where}.loads_ma[{load}]", nonneg=True)
        if spec.get("reserve_ratio") is not None:
            ratio = _number(spec["reserve_ratio"], f"{where}.reserve_ratio", nonneg=True)
            if ratio >= 1:
                _err(f"{where}.reserve_ratio", "必须是 0 ≤ reserve_ratio < 1 的小数")
        if spec.get("complete") is not None and not isinstance(spec["complete"], bool):
            _err(f"{where}.complete", "必须是 true/false")


_KEEPOUT_FORBID = ("tracks", "vias", "pours", "components")


def _check_geometry(value):
    geo = _dict(value, "geometry")
    _check_keys(geo, {"decap_max_mm", "thermal_via_min", "keepouts"}, "geometry")
    if geo.get("decap_max_mm") is not None:
        _number(geo["decap_max_mm"], "geometry.decap_max_mm", positive=True)
    if geo.get("thermal_via_min") is not None:
        _int(geo["thermal_via_min"], "geometry.thermal_via_min", nonneg=True)
    if geo.get("keepouts") is None:
        return
    for index, spec in enumerate(_list(geo["keepouts"], "geometry.keepouts")):
        where = f"geometry.keepouts[{index}]"
        spec = _dict(spec, where)
        _check_keys(spec, {"name", "bbox_mm", "component", "margin_mm", "layers", "forbid",
                           "exempt_components", "exempt_nets"}, where)
        has_bbox = spec.get("bbox_mm") is not None
        has_comp = spec.get("component") is not None
        if has_bbox:
            bbox = spec["bbox_mm"]
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                _err(f"{where}.bbox_mm", "必须是 [x_min,y_min,x_max,y_max] 毫米坐标")
            for i, raw in enumerate(bbox):
                _number(raw, f"{where}.bbox_mm[{i}]")
            x0, x1 = sorted([float(bbox[0]), float(bbox[2])])
            y0, y1 = sorted([float(bbox[1]), float(bbox[3])])
            if x1 <= x0 or y1 <= y0:
                _err(f"{where}.bbox_mm", "矩形面积必须大于 0")
        if has_comp:
            _text(spec["component"], f"{where}.component")
        if not has_bbox and not has_comp:
            _err(where, "需要 component 或 bbox_mm 定义禁布区")
        if spec.get("margin_mm") is not None:
            _number(spec["margin_mm"], f"{where}.margin_mm", nonneg=True)
        if spec.get("layers") is not None:
            layers = _list(spec["layers"], f"{where}.layers")
            if not layers:
                _err(f"{where}.layers", "不能为空数组")
            for layer in layers:
                _int(layer, f"{where}.layers[]")
                if layer not in (1, 2):
                    _err(f"{where}.layers[]", "当前仅支持已标定双层板层号 1/2；其他层号的几何未标定")
        if spec.get("forbid") is not None:
            forbid = _list(spec["forbid"], f"{where}.forbid")
            if not forbid:
                _err(f"{where}.forbid", "不能为空数组")
            for item in forbid:
                if not isinstance(item, str) or item not in _KEEPOUT_FORBID:
                    _err(f"{where}.forbid", f"仅支持 {list(_KEEPOUT_FORBID)} 中的类别")
        for key in ("exempt_components", "exempt_nets"):
            if spec.get(key) is not None:
                for i, item in enumerate(_list(spec[key], f"{where}.{key}")):
                    _text(item, f"{where}.{key}[{i}]")


_ROUTING_NET_KEYS = {
    "max_length_mm", "max_skew_mm", "max_vias", "layers", "min_width_mm", "max_width_mm",
    "reference_nets", "max_plane_gap_mm", "coupled", "name", "p",
}


def _routing_net_list(value, path):
    items = _list(value, path)
    if not items:
        _err(path, "不能为空数组")
    for i, item in enumerate(items):
        _text(item, f"{path}[{i}]")


_MEANDER_KEYS = ("min_self_gap_mm", "coupling_range_mm", "max_coupled_length_mm", "min_other_gap_mm")


def _check_meander(value, where):
    path = f"{where}.meander"
    meander = _dict(value, path)
    _check_keys(meander, set(_MEANDER_KEYS), path)
    if not meander:
        _err(path, "不能为空对象（至少声明 min_self_gap_mm）")
    if "min_self_gap_mm" not in meander:
        _err(f"{path}.min_self_gap_mm", "缺少必填字段（同网平行段最小边缘间距 mm）")
    _number(meander["min_self_gap_mm"], f"{path}.min_self_gap_mm", positive=True)
    has_range = meander.get("coupling_range_mm") is not None
    has_len = meander.get("max_coupled_length_mm") is not None
    if has_range != has_len:
        _err(path, "coupling_range_mm 与 max_coupled_length_mm 必须同时给出")
    if has_range:
        _number(meander["coupling_range_mm"], f"{path}.coupling_range_mm", positive=True)
        _number(meander["max_coupled_length_mm"], f"{path}.max_coupled_length_mm", positive=True)
    if meander.get("min_other_gap_mm") is not None:
        _number(meander["min_other_gap_mm"], f"{path}.min_other_gap_mm", positive=True)


def _check_corner(value, where):
    path = f"{where}.corner"
    corner = _dict(value, path)
    _check_keys(corner, {"max_turn_deg"}, path)
    if "max_turn_deg" not in corner:
        _err(f"{path}.max_turn_deg", "缺少必填字段（单次转折角上限，度）")
    deg = _number(corner["max_turn_deg"], f"{path}.max_turn_deg", positive=True)
    if deg >= 180:
        _err(f"{path}.max_turn_deg", "必须小于 180 度")


def _check_amplitude(value, where):
    path = f"{where}.amplitude"
    amplitude = _dict(value, path)
    _check_keys(amplitude, {"min_mm", "max_mm", "max_delta_mm"}, path)
    if not amplitude:
        _err(path, "不能为空对象（至少声明 min_mm / max_mm / max_delta_mm 之一）")
    lo = hi = None
    if amplitude.get("min_mm") is not None:
        lo = _number(amplitude["min_mm"], f"{path}.min_mm", positive=True)
    if amplitude.get("max_mm") is not None:
        hi = _number(amplitude["max_mm"], f"{path}.max_mm", positive=True)
    if lo is not None and hi is not None and lo > hi:
        _err(path, "min_mm 不能大于 max_mm")
    if amplitude.get("max_delta_mm") is not None:
        _number(amplitude["max_delta_mm"], f"{path}.max_delta_mm", positive=True)


def _routing_constraints(spec, where):
    for key in ("max_length_mm", "max_skew_mm"):
        if spec.get(key) is not None:
            _number(spec[key], f"{where}.{key}", positive=True)
    if spec.get("max_stub_mm") is not None:
        _number(spec["max_stub_mm"], f"{where}.max_stub_mm", nonneg=True)
    if spec.get("topology") is not None:
        if spec["topology"] not in ("point_to_point",):
            _err(f"{where}.topology", "当前仅支持 'point_to_point'")
    if spec.get("meander") is not None:
        _check_meander(spec["meander"], where)
    if spec.get("corner") is not None:
        _check_corner(spec["corner"], where)
    if spec.get("amplitude") is not None:
        _check_amplitude(spec["amplitude"], where)
    if spec.get("max_vias") is not None:
        _int(spec["max_vias"], f"{where}.max_vias", nonneg=True)
    if spec.get("layers") is not None:
        layers = _list(spec["layers"], f"{where}.layers")
        if not layers:
            _err(f"{where}.layers", "不能为空数组")
        for i, layer in enumerate(layers):
            _int(layer, f"{where}.layers[{i}]")
            if layer not in (1, 2):
                _err(f"{where}.layers[{i}]", "当前仅支持已标定双层板层号 1/2")
        if len(set(layers)) != len(layers):
            _err(f"{where}.layers", "层号不能重复")
    lo = hi = None
    if spec.get("min_width_mm") is not None:
        lo = _number(spec["min_width_mm"], f"{where}.min_width_mm", positive=True)
    if spec.get("max_width_mm") is not None:
        hi = _number(spec["max_width_mm"], f"{where}.max_width_mm", positive=True)
    if lo is not None and hi is not None and lo > hi:
        _err(where, "min_width_mm 不能大于 max_width_mm")
    if spec.get("reference_nets") is not None:
        _routing_net_list(spec["reference_nets"], f"{where}.reference_nets")
    if spec.get("max_plane_gap_mm") is not None:
        _number(spec["max_plane_gap_mm"], f"{where}.max_plane_gap_mm", nonneg=True)


def _check_routing(value):
    routing = _dict(value, "routing")
    _check_keys(routing, {"reference_nets", "max_plane_gap_mm", "high_speed", "diff_pairs", "length_groups"}, "routing")
    if routing.get("reference_nets") is not None:
        _routing_net_list(routing["reference_nets"], "routing.reference_nets")
    if routing.get("max_plane_gap_mm") is not None:
        _number(routing["max_plane_gap_mm"], "routing.max_plane_gap_mm", nonneg=True)
    if routing.get("high_speed") is not None:
        hs = _dict(routing["high_speed"], "routing.high_speed")
        _check_keys(hs, {"nets"}, "routing.high_speed")
        if hs.get("nets") is not None:
            for net, spec in _dict(hs["nets"], "routing.high_speed.nets").items():
                where = f"routing.high_speed.nets[{net}]"
                _text(net, "routing.high_speed.nets 的键")
                spec = _dict(spec, where)
                _check_keys(spec, {"max_length_mm", "max_vias", "layers", "min_width_mm",
                                   "max_width_mm", "reference_nets", "max_plane_gap_mm",
                                   "max_stub_mm", "topology", "meander", "corner", "amplitude"}, where)
                _routing_constraints(spec, where)
    if routing.get("diff_pairs") is not None:
        for index, spec in enumerate(_list(routing["diff_pairs"], "routing.diff_pairs")):
            where = f"routing.diff_pairs[{index}]"
            spec = _dict(spec, where)
            _check_keys(spec, {"name", "p", "n", "max_skew_mm", "max_vias", "layers",
                               "min_width_mm", "max_width_mm", "coupled", "reference_nets",
                               "max_plane_gap_mm", "max_stub_mm", "topology", "meander",
                               "corner", "amplitude"}, where)
            for key in ("p", "n"):
                if key not in spec:
                    _err(f"{where}.{key}", "缺少必填字段（网络名）")
                _text(spec.get(key), f"{where}.{key}")
            if spec["p"] == spec["n"]:
                _err(where, "p 与 n 不能是同一网络")
            if spec.get("name") is not None:
                _text(spec["name"], f"{where}.name")
            _routing_constraints(spec, where)
            if spec.get("coupled") is not None:
                coupled = _dict(spec["coupled"], f"{where}.coupled")
                _check_keys(coupled, {"max_gap_mm", "min_ratio"}, f"{where}.coupled")
                if "max_gap_mm" not in coupled:
                    _err(f"{where}.coupled.max_gap_mm", "缺少必填字段（允许的边缘间距 mm）")
                _number(coupled["max_gap_mm"], f"{where}.coupled.max_gap_mm", nonneg=True)
                if "min_ratio" not in coupled:
                    _err(f"{where}.coupled.min_ratio", "缺少必填字段（最小成对耦合比例 0<r≤1）")
                ratio = _number(coupled["min_ratio"], f"{where}.coupled.min_ratio", positive=True)
                if ratio > 1:
                    _err(f"{where}.coupled.min_ratio", "必须在 0<r≤1 之间")
    if routing.get("length_groups") is not None:
        for index, spec in enumerate(_list(routing["length_groups"], "routing.length_groups")):
            where = f"routing.length_groups[{index}]"
            spec = _dict(spec, where)
            _check_keys(spec, {"name", "nets", "max_delta_mm"}, where)
            if spec.get("name") is not None:
                _text(spec["name"], f"{where}.name")
            nets = _list(spec.get("nets"), f"{where}.nets")
            if len(nets) < 2:
                _err(f"{where}.nets", "至少声明 2 个网络")
            seen = set()
            for i, net in enumerate(nets):
                _text(net, f"{where}.nets[{i}]")
                if net in seen:
                    _err(f"{where}.nets[{i}]", f"网络 {net!r} 重复")
                seen.add(net)
            if "max_delta_mm" not in spec:
                _err(f"{where}.max_delta_mm", "缺少必填字段（允许的最大长度差 mm）")
            _number(spec["max_delta_mm"], f"{where}.max_delta_mm", positive=True)


_SECTIONS = (
    ("pullups", _check_pullups),
    ("rails", _check_rails),
    ("signals", _check_signals),
    ("states", _check_states),
    ("roles", _check_roles),
    ("injection_checks", _check_injection_checks),
    ("interlocks", _check_interlocks),
    ("rc_models", _check_rc_models),
    ("protection", _check_protection),
    ("fuses", _check_fuses),
    ("timing", _check_timing),
    ("sequence_requirements", _check_sequence_requirements),
    ("power_budget", _check_power_budget),
    ("geometry", _check_geometry),
    ("routing", _check_routing),
)


def validate_params(params) -> None:
    """Validate all --params sections. Raises ValueError with an exact path."""
    if params is None:
        return
    if not isinstance(params, dict):
        raise ValueError("params 顶层必须是 JSON 对象")
    unknown = sorted(k for k in set(params) - TOP_LEVEL_KEYS if not str(k).startswith("_"))
    if unknown:
        raise ValueError(f"params 含未知顶层字段：{', '.join(unknown)}")
    if params.get("_status") == "unconfirmed_template":
        raise ValueError("params._status=unconfirmed_template：这是未确认模板，不能直接用于 review；请先逐项确认并填写数值后删除 _status")
    if "schema_version" in params and params["schema_version"] is not None:
        version = params["schema_version"]
        if isinstance(version, bool) or not isinstance(version, int) or version not in (1, 2):
            raise ValueError("params.schema_version 必须是 1 或 2")
    for key, _ in _SECTIONS:
        if key in params and params[key] is None:
            raise ValueError(f"{key}: 不能为 null；不需要该参数段时请删除该键")
    for key, checker in _SECTIONS:
        if key in params:
            checker(params[key])
