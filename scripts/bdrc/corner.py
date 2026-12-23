"""Corner (bend) and meander-amplitude geometric quality (v0.20.0, R-025).

Applies to nets declaring ``routing.*.corner`` and/or ``routing.*.amplitude``.

- **Corner** ``corner.max_turn_deg``: at every vertex where two or more track
  segments of the net meet on the same layer (endpoints quantised to 0.001mm),
  the traversal turn angle (0 deg = straight, 45 deg = miter, 90 deg = square,
  > 90 deg = acute/re-entrant) is computed; any vertex whose worst incident
  pair exceeds the limit is reported.  Sampled arcs appear as many small turns
  and therefore pass; arc radius itself is not modelled.
- **Amplitude** ``amplitude{min_mm, max_mm, max_delta_mm}``: for each hairpin
  pair of the net - two parallel same-net segments (<= 5 deg apart, overlapping
  projection, copper not touching) that are linked at one end by a rung of at
  most 2 segments - the amplitude is the centreline distance between the two
  legs (edge gap + both half widths).  Too small / too large / inconsistent
  amplitudes (max - min across hairpin pairs) are reported.

Channels: ``deterministic`` when geometry is complete and the net has no
unknown issue; otherwise ``inferred``.  Only tracks are measured (no arcs as
primitives, vias, pads or pours).
"""
from __future__ import annotations

import math

from .eprj3 import natural_key
from .meander import _pair_evidence, _same_net_parallel_pairs, _seg_info
from .routing import _Geo, _hit, _param_evidence, _source

TURN_EPS = 1e-6
ANGLE_TOL_DEG = 0.05
HAIRPIN_MAX_RUNG_SEGMENTS = 2
COLLINEAR_SIN = math.sin(math.radians(0.05))
VERTEX_QUANT_MM = 0.001


def _infos_for(tracks):
    infos = []
    for index, track in enumerate(tracks):
        info = _seg_info(track)
        info["index"] = index
        info["source_indexes"] = [index]
        info["source_ids"] = [track.get("primitive_id")] if track.get("primitive_id") else []
        infos.append(info)
    return infos


def _source_label(info):
    ids = [str(x) for x in info.get("source_ids") or []]
    idx = ",".join(str(i) for i in info.get("source_indexes") or [])
    if ids:
        return f"图元 {','.join(ids)}" + (f"（段 {idx}）" if idx else "")
    return f"段 {idx}" if idx else "段 ?"


def _merge_collinear(infos):
    """Merge same-layer, same-width, branch-free collinear consecutive segments.

    Physical geometry must not depend on how many collinear LINE records the
    editor wrote between two corners.  Walking through degree-2 vertices only
    (a T junction keeps its >=3 incident segments separate) keeps every merged
    segment tied to its original primitive IDs / segment indexes.
    """
    usable = [
        info for info in infos
        if info["len"] > 0 and info["layer"] in (1, 2) and info["width"] >= 0
    ]
    if len(usable) < 2:
        merged = []
        for info in usable:
            copy = dict(info)
            merged.append(copy)
        for idx, info in enumerate(merged):
            info["index"] = idx
        return merged

    def vkey(info, end):
        x = info["x1"] if end == 0 else info["x2"]
        y = info["y1"] if end == 0 else info["y2"]
        return (info["layer"], round(x, 3), round(y, 3))

    adj = {}
    for k, info in enumerate(usable):
        for end in (0, 1):
            adj.setdefault(vkey(info, end), []).append((k, end))
    used = set()
    merged = []
    for start_k in range(len(usable)):
        if start_k in used:
            continue
        used.add(start_k)
        seed = usable[start_k]
        chain = [start_k]
        points = []  # (k, end) ordering from one far end to the other

        def extend(k, end):
            """Walk from segment k's endpoint `end` through collinear degree-2 links."""
            current_k, current_end = k, end
            trail = []
            while True:
                key = vkey(usable[current_k], current_end)
                incident = adj.get(key) or []
                if len(incident) != 2:
                    break
                nxt = None
                for other_k, other_end in incident:
                    if other_k == current_k or other_k in used:
                        continue
                    nxt = (other_k, other_end)
                    break
                if nxt is None:
                    break
                other_k, other_end = nxt
                if usable[other_k]["width"] != usable[current_k]["width"]:
                    break
                # direction arriving at the vertex and leaving it
                if current_end == 1:
                    ax = usable[current_k]["x2"] - usable[current_k]["x1"]
                    ay = usable[current_k]["y2"] - usable[current_k]["y1"]
                else:
                    ax = usable[current_k]["x1"] - usable[current_k]["x2"]
                    ay = usable[current_k]["y1"] - usable[current_k]["y2"]
                if other_end == 0:
                    bx = usable[other_k]["x2"] - usable[other_k]["x1"]
                    by = usable[other_k]["y2"] - usable[other_k]["y1"]
                else:
                    bx = usable[other_k]["x1"] - usable[other_k]["x2"]
                    by = usable[other_k]["y1"] - usable[other_k]["y2"]
                la = math.hypot(ax, ay) or 1.0
                lb = math.hypot(bx, by) or 1.0
                cross = abs(ax * by - ay * bx) / (la * lb)
                dot = (ax * bx + ay * by) / (la * lb)
                if cross > COLLINEAR_SIN or dot <= 0:
                    break
                used.add(other_k)
                trail.append((other_k, other_end))
                current_k, current_end = other_k, 1 - other_end
            return trail

        # extend forward from seed end 1, backward from seed end 0
        forward = extend(start_k, 1)
        backward = extend(start_k, 0)
        # Build ordered list of (segment index, direction along chain)
        ordered = []
        for other_k, entry_end in reversed(backward):
            # reversed trail: entry_end is already the far endpoint side
            ordered.append((other_k, entry_end))
        ordered.append((start_k, 1))
        for other_k, entry_end in forward:
            ordered.append((other_k, 1 - entry_end))
        # Determine far endpoints using path orientation
        first_k, first_dir = ordered[0]
        last_k, last_dir = ordered[-1]
        f = usable[first_k]
        l = usable[last_k]
        if first_dir == 1:
            x1, y1 = f["x1"], f["y1"]
        else:
            x1, y1 = f["x2"], f["y2"]
        if last_dir == 1:
            x2, y2 = l["x2"], l["y2"]
        else:
            x2, y2 = l["x1"], l["y1"]
        length = math.hypot(x2 - x1, y2 - y1)
        merged.append(
            {
                "layer": seed["layer"],
                "width": seed["width"],
                "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                "len": length,
                "ux": (x2 - x1) / length if length > 0 else 0.0,
                "uy": (y2 - y1) / length if length > 0 else 0.0,
                "source_indexes": sorted(
                    i for k, _ in ordered for i in usable[k]["source_indexes"]
                ),
                "source_ids": [
                    s for k, _ in ordered for s in usable[k]["source_ids"]
                ],
            }
        )
    for idx, info in enumerate(merged):
        info["index"] = idx
    return merged


def _corner_pieces(infos):
    """Split segments at interior touch points (T junctions) into pieces."""
    pieces = []
    for info in infos:
        if info["len"] <= 0 or info["layer"] not in (1, 2):
            continue
        cuts = {0.0, 1.0}
        for other in infos:
            if other is info or other["len"] <= 0 or other["layer"] != info["layer"]:
                continue
            for ox, oy in ((other["x1"], other["y1"]), (other["x2"], other["y2"])):
                t = ((ox - info["x1"]) * info["ux"] + (oy - info["y1"]) * info["uy"]) / info["len"]
                if t <= 1e-9 or t >= 1.0 - 1e-9:
                    continue
                px = info["x1"] + t * info["len"] * info["ux"]
                py = info["y1"] + t * info["len"] * info["uy"]
                if math.hypot(ox - px, oy - py) <= 0.02:
                    cuts.add(round(t, 9))
        ordered = sorted(cuts)
        for ta, tb in zip(ordered, ordered[1:]):
            if tb - ta <= 1e-9:
                continue
            length = (tb - ta) * info["len"]
            x1 = info["x1"] + ta * info["len"] * info["ux"]
            y1 = info["y1"] + ta * info["len"] * info["uy"]
            x2 = info["x1"] + tb * info["len"] * info["ux"]
            y2 = info["y1"] + tb * info["len"] * info["uy"]
            pieces.append(
                {
                    "layer": info["layer"], "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "ux": info["ux"], "uy": info["uy"], "len": length,
                    "width": info.get("width", 0.0),
                    "source_indexes": list(info.get("source_indexes") or []),
                    "source_ids": list(info.get("source_ids") or []),
                    "index": len(pieces),
                }
            )
    return pieces


def _corner_events(infos):
    """Worst traversal turn angle at each vertex where >=2 segments meet."""
    pieces = _corner_pieces(infos)
    vertices = {}
    for info in pieces:
        k1 = (info["layer"], round(info["x1"], 3), round(info["y1"], 3))
        k2 = (info["layer"], round(info["x2"], 3), round(info["y2"], 3))
        vertices.setdefault(k1, []).append((info, info["ux"], info["uy"]))
        vertices.setdefault(k2, []).append((info, -info["ux"], -info["uy"]))
    events = []
    for (layer, rx, ry), items in vertices.items():
        if len(items) < 2:
            continue
        worst = None
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                info_a, ax, ay = items[i]
                info_b, bx, by = items[j]
                if info_a["index"] == info_b["index"]:
                    continue
                dot = max(-1.0, min(1.0, ax * bx + ay * by))
                turn = 180.0 - math.degrees(math.acos(dot))
                if worst is None or turn > worst["turn_deg"]:
                    worst = {"turn_deg": turn, "a": info_a, "b": info_b}
        if worst is None:
            continue
        events.append(
            {
                "layer": layer, "x": rx, "y": ry,
                "turn_deg": worst["turn_deg"], "a": worst["a"], "b": worst["b"],
                "incident": len({entry[0]["index"] for entry in items}),
            }
        )
    events.sort(key=lambda e: (-e["turn_deg"], e["layer"], e["x"], e["y"]))
    return events


def _hairpin_pairs(infos):
    """Parallel same-net leg pairs joined at one end by a rung (<= 2 segments)."""
    pairs = _same_net_parallel_pairs(infos)
    if not pairs:
        return []

    def key_of(info, end):
        if end == 0:
            return (info["layer"], round(info["x1"], 3), round(info["y1"], 3))
        return (info["layer"], round(info["x2"], 3), round(info["y2"], 3))

    adjacency = {}
    for info in infos:
        if info["len"] <= 0 or info["layer"] not in (1, 2):
            continue
        k1, k2 = key_of(info, 0), key_of(info, 1)
        adjacency.setdefault(k1, []).append((info["index"], k2))
        adjacency.setdefault(k2, []).append((info["index"], k1))

    def linked(index_a, index_b):
        a_keys = [key_of(infos[index_a], 0), key_of(infos[index_a], 1)]
        b_keys = {key_of(infos[index_b], 0), key_of(infos[index_b], 1)}
        frontier = [(key, 0) for key in a_keys]
        seen = set(a_keys)
        while frontier:
            key, depth = frontier.pop(0)
            if depth >= HAIRPIN_MAX_RUNG_SEGMENTS:
                continue
            for seg_index, other in adjacency.get(key, []):
                if seg_index in (index_a, index_b):
                    continue
                if other in b_keys:
                    return True
                if other not in seen:
                    seen.add(other)
                    frontier.append((other, depth + 1))
        return False

    return [pair for pair in pairs if linked(pair["a"]["index"], pair["b"]["index"])]


def _quality_targets(routing):
    targets = []
    hs = routing.get("high_speed") or {}
    for net in sorted((hs.get("nets") or {}), key=natural_key):
        spec = hs["nets"][net]
        corner, amplitude = spec.get("corner"), spec.get("amplitude")
        if isinstance(corner, dict) or isinstance(amplitude, dict):
            targets.append(
                {
                    "label": f"高速网 {net}", "net": net, "corner": corner,
                    "amplitude": amplitude, "where": f"routing.high_speed.nets[{net}]",
                }
            )
    for index, spec in enumerate(routing.get("diff_pairs") or []):
        corner, amplitude = spec.get("corner"), spec.get("amplitude")
        if not (isinstance(corner, dict) or isinstance(amplitude, dict)):
            continue
        name = spec.get("name") or f"{spec['p']}/{spec['n']}"
        for role, net in (("P", spec["p"]), ("N", spec["n"])):
            targets.append(
                {
                    "label": f"差分对 {name} 的 {role} 网 {net}", "net": net, "corner": corner,
                    "amplitude": amplitude, "where": f"routing.diff_pairs[{index}]",
                }
            )
    return targets


def corner_amplitude_configured(params) -> bool:
    routing = (params or {}).get("routing")
    if not isinstance(routing, dict):
        return False
    return bool(_quality_targets(routing))


def rule_corner_amplitude(facts, params=None):
    """R-025: bend turn-angle limit and meander amplitude range/uniformity."""
    routing = (params or {}).get("routing") or {}
    targets = _quality_targets(routing)
    hits, unknowns = [], []
    ctx = _Geo(facts)
    for target in targets:
        label, net = target["label"], target["net"]
        where = target["where"]
        tracks = ctx.by_net.get(net) or []
        if not tracks:
            unknowns.append(
                {
                    "missing": f"{label} 在 PCB 几何中没有走线，拐角/绕线幅度质量未检查",
                    "how_to_get": "确认该网络已布线，或核对 routing 中的网络名",
                }
            )
            continue
        raw_infos = _infos_for(tracks)
        infos = _merge_collinear(raw_infos)
        issues = ctx.net_issues(net)
        channel = "deterministic" if not issues else "inferred"
        prefix = "" if channel == "deterministic" else (
            "待验证（几何不完备：" + "；".join(sorted(set(issues)))[:80] + "）："
        )

        # ---- corner turn angles -------------------------------------------
        corner = target["corner"]
        if isinstance(corner, dict):
            limit = float(corner["max_turn_deg"])
            events = _corner_events(infos)
            bad = [event for event in events if event["turn_deg"] > limit + ANGLE_TOL_DEG]
            if bad:
                worst = bad[0]
                a, b = worst["a"], worst["b"]
                claim = (
                    f"{prefix}{label} 存在转折角超过声明 max_turn_deg={limit:g}° 的拐角：最陡 "
                    f"{worst['turn_deg']:.1f}°，共 {len(bad)} 处（层 {worst['layer']} @ "
                    f"({worst['x']:.3f},{worst['y']:.3f})mm，{worst['incident']} 段交汇；相邻段 "
                    f"({a['x1']:.2f},{a['y1']:.2f})→({a['x2']:.2f},{a['y2']:.2f}) 与 "
                    f"({b['x1']:.2f},{b['y1']:.2f})→({b['x2']:.2f},{b['y2']:.2f})）"
                )
                hits.append(
                    _hit(
                        "R-025", "FC-G10", "P1", channel, claim,
                        "拐角越尖锐（90° 直角、锐角或回折），走线等效阻抗越不连续、容性突变与反射越强；"
                        "45° 斜切或圆弧拐角能减小这种不连续。",
                        "把超限拐角改为 45° 斜切/圆弧，或调整走线路径使单次转折角 ≤ 声明上限后复检。",
                        [
                            {
                                "source": _source(facts),
                                "locator": (
                                    f"网络 {net} 拐角：层 {worst['layer']} ({worst['x']:.3f},{worst['y']:.3f})mm "
                                    f"转折 {worst['turn_deg']:.1f}°（{worst['incident']} 段交汇；"
                                    f"相邻段 {_source_label(a)} / {_source_label(b)}）"
                                ),
                                "excerpt": (
                                    f"BEND net={net} layer={worst['layer']} turn_deg={worst['turn_deg']:.1f} "
                                    f"incident={worst['incident']}"
                                ),
                            },
                            _param_evidence(
                                params, f"{where}.corner.max_turn_deg（{label}）", f"max_turn_deg={limit:g}"
                            ),
                        ],
                    )
                )

        # ---- meander amplitude (hairpin leg spacing) -----------------------
        amplitude = target["amplitude"]
        if isinstance(amplitude, dict):
            pairs = _hairpin_pairs(infos)
            centers = [pair["center"] for pair in pairs]
            if not pairs:
                unknowns.append(
                    {
                        "missing": (
                            f"{label} 声明了 amplitude 绕线幅度约束，但合并共线后未发现可测的 U 形发夹支腿对"
                            f"（测量 0 对；共线合并前 {len(raw_infos)} 段→合并后 {len(infos)} 段），"
                            "无法判定绕线幅度；未发现可测对象不等于通过"
                        ),
                        "how_to_get": (
                            "确认该网络确有蛇形/U 形绕线（两侧支腿平行、投影重叠且一端经 ≤2 段连接），"
                            "或检查 routing 中的网络名与 amplitude 约束是否对应"
                        ),
                    }
                )
            if pairs:
                lo = amplitude.get("min_mm")
                hi = amplitude.get("max_mm")
                delta_limit = amplitude.get("max_delta_mm")
                if lo is not None:
                    bad_pairs = [pair for pair in pairs if pair["center"] < float(lo) - TURN_EPS]
                    if bad_pairs:
                        worst = min(bad_pairs, key=lambda pair: pair["center"])
                        hits.append(
                            _hit(
                                "R-025", "FC-G10", "P1", channel,
                                f"{prefix}{label} 绕线幅度过小（U 形支腿中心距）：同网相邻支腿中心线距 "
                                f"{worst['center']:.3f}mm 小于声明 amplitude.min_mm={float(lo):g}mm"
                                f"（共 {len(bad_pairs)} 对支腿；最严重一对重叠 {worst['overlap']:.3f}mm）",
                                "绕线幅度（相邻支腿中心距）过小会抬高同网耦合电容、降低等效阻抗，"
                                "使绕线带来的延时增量小于按长度估算的值。",
                                "增大蛇形幅度或降低绕线密度，使相邻支腿中心距 ≥ 声明下限后复检。",
                                [
                                    _pair_evidence(facts, net, worst, "触发 amplitude.min_mm"),
                                    _param_evidence(
                                        params, f"{where}.amplitude.min_mm（{label}）",
                                        f"min_mm={float(lo):g}",
                                    ),
                                ],
                            )
                        )
                if hi is not None:
                    bad_pairs = [pair for pair in pairs if pair["center"] > float(hi) + TURN_EPS]
                    if bad_pairs:
                        worst = max(bad_pairs, key=lambda pair: pair["center"])
                        hits.append(
                            _hit(
                                "R-025", "FC-G10", "P1", channel,
                                f"{prefix}{label} 绕线幅度过大（U 形支腿中心距）：同网相邻支腿中心线距 "
                                f"{worst['center']:.3f}mm 大于声明 amplitude.max_mm={float(hi):g}mm"
                                f"（共 {len(bad_pairs)} 对支腿；该对重叠 {worst['overlap']:.3f}mm）",
                                "幅度过大的蛇形占用面积大、环路面积与对参考面/邻近网络的耦合增大，"
                                "整段绕线更接近天线；也拉长绕线行程。",
                                "缩小绕线幅度或改用多段小幅度绕线，使相邻支腿中心距 ≤ 声明上限后复检。",
                                [
                                    _pair_evidence(facts, net, worst, "触发 amplitude.max_mm"),
                                    _param_evidence(
                                        params, f"{where}.amplitude.max_mm（{label}）",
                                        f"max_mm={float(hi):g}",
                                    ),
                                ],
                            )
                        )
                if delta_limit is not None and len(centers) == 1:
                    unknowns.append(
                        {
                            "missing": (
                                f"{label} 声明 amplitude.max_delta_mm，但只测到 1 对 U 形支腿"
                                "，无法判定幅度一致性"
                            ),
                            "how_to_get": "确认绕线是否还有其它支腿对，或去掉 max_delta_mm 约束",
                        }
                    )
                if delta_limit is not None and len(centers) >= 2:
                    delta = max(centers) - min(centers)
                    if delta > float(delta_limit) + TURN_EPS:
                        min_pair = min(pairs, key=lambda pair: pair["center"])
                        max_pair = max(pairs, key=lambda pair: pair["center"])
                        hits.append(
                            _hit(
                                "R-025", "FC-G10", "P1", channel,
                                f"{prefix}{label} 绕线幅度不一致（U 形支腿中心距）：同网相邻支腿中心距极差 {delta:.3f}mm"
                                f"（{min(centers):.3f}–{max(centers):.3f}mm，共 {len(pairs)} 对支腿）"
                                f"超过声明 amplitude.max_delta_mm={float(delta_limit):g}mm",
                                "幅度忽大忽小意味着蛇形绕线不均匀：窄处自耦合强、宽处环路面积大，"
                                "等长效果与串扰风险都难以预期。",
                                "统一蛇形幅度（或按声明分段核对），使幅度极差 ≤ 声明值后复检。",
                                [
                                    _pair_evidence(facts, net, min_pair, "幅度最小支腿对"),
                                    _pair_evidence(facts, net, max_pair, "幅度最大支腿对"),
                                    _param_evidence(
                                        params, f"{where}.amplitude.max_delta_mm（{label}）",
                                        f"max_delta_mm={float(delta_limit):g}",
                                    ),
                                ],
                            )
                        )
    return hits, unknowns


__all__ = ["rule_corner_amplitude", "corner_amplitude_configured"]
