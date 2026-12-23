"""Serpentine / length-tuning quality: self-coupling and spacing (v0.19.0, R-024).

Applied to nets that declare ``routing.*.meander``.  Measures directly from
the offline track geometry (centerline segments, per-layer):

1. **Self-coupling gap** – parallel runs of the *same* net (<= 5 deg apart,
   overlapping projection, copper not touching) whose edge gap
   (centerline distance minus both half widths) is below ``min_self_gap_mm``.
2. **Self-coupled length** – when ``coupling_range_mm`` and
   ``max_coupled_length_mm`` are declared: sum of overlap lengths of same-net
   parallel pairs whose edge gap <= coupling range must not exceed the limit.
3. **Spacing to other nets** – when ``min_other_gap_mm`` is declared: minimum
   edge gap between this net's tracks and any other net's tracks on the same
   layer (the differential-pair partner is excluded for pair members, because
   that gap is the intended coupling).

Channels: ``deterministic`` when geometry is complete and the net has no
unknown issue (spacing check additionally requires no unparsed primitive);
otherwise ``inferred`` with the limiting reason.  Only tracks are measured
(no vias/pads/pours), and corners/arcs are compared as straight segments.
"""
from __future__ import annotations

import math

from .copper import segment_segment_distance
from .eprj3 import natural_key
from .routing import _Geo, _hit, _param_evidence, _source

PARALLEL_SIN = math.sin(math.radians(5.0))
MIN_CLEAR_EDGE_MM = 0.005
MIN_OVERLAP_MM = 0.01
LEN_EPS = 1e-9


def _seg_info(track):
    x1, y1 = float(track["x1_mm"]), float(track["y1_mm"])
    x2, y2 = float(track["x2_mm"]), float(track["y2_mm"])
    length = math.hypot(x2 - x1, y2 - y1)
    return {
        "track": track,
        "layer": track.get("layer"),
        "x1": x1, "y1": y1, "x2": x2, "y2": y2,
        "len": length,
        "ux": (x2 - x1) / length if length > 0 else 0.0,
        "uy": (y2 - y1) / length if length > 0 else 0.0,
        "width": float(track.get("width_mm") or 0.0),
    }


def _same_net_parallel_pairs(infos):
    """Parallel same-net segment pairs that overlap in projection and are not
    touching; returns list of {a, b, gap, center, overlap}."""
    pairs = []
    count = len(infos)
    for i in range(count):
        a = infos[i]
        if a["len"] <= 0 or a["layer"] not in (1, 2):
            continue
        for j in range(i + 1, count):
            b = infos[j]
            if b["len"] <= 0 or b["layer"] != a["layer"]:
                continue
            cross = abs(a["ux"] * b["uy"] - a["uy"] * b["ux"])
            if cross > PARALLEL_SIN:
                continue
            # overlap of b's projection onto a's axis
            tb1 = (b["x1"] - a["x1"]) * a["ux"] + (b["y1"] - a["y1"]) * a["uy"]
            tb2 = (b["x2"] - a["x1"]) * a["ux"] + (b["y2"] - a["y1"]) * a["uy"]
            lo, hi = min(tb1, tb2), max(tb1, tb2)
            overlap = min(a["len"], hi) - max(0.0, lo)
            if overlap < MIN_OVERLAP_MM:
                continue
            center = segment_segment_distance(
                (a["x1"], a["y1"]), (a["x2"], a["y2"]),
                (b["x1"], b["y1"]), (b["x2"], b["y2"]),
            )
            gap = center - (a["width"] + b["width"]) / 2.0
            if gap <= MIN_CLEAR_EDGE_MM:
                continue  # touching/overlapping copper or collinear continuation
            pairs.append(
                {"a": a, "b": b, "gap": max(0.0, gap), "center": center, "overlap": overlap}
            )
    return pairs


def _pair_evidence(facts, net, pair, detail):
    a, b = pair["a"], pair["b"]
    def _source_text(info):
        idx = info.get("source_indexes")
        ids = info.get("source_ids") or []
        if not idx and not ids:
            return ""
        parts = []
        if ids:
            parts.append("图元 " + ",".join(str(x) for x in ids))
        if idx:
            parts.append("段 " + ",".join(str(x) for x in idx))
        return "（原始 " + " / ".join(parts) + "）"

    return {
        "source": _source(facts),
        "locator": (
            f"网络 {net} 同网平行段：层 {a['layer']} "
            f"({a['x1']:.3f},{a['y1']:.3f})→({a['x2']:.3f},{a['y2']:.3f}) w={a['width']:g}mm 与 "
            f"({b['x1']:.3f},{b['y1']:.3f})→({b['x2']:.3f},{b['y2']:.3f}) w={b['width']:g}mm；"
            f"边缘间距 {pair['gap']:.3f}mm，重叠长度 {pair['overlap']:.3f}mm；{detail}"
            f"{_source_text(a)}{_source_text(b)}"
        ),
        "excerpt": (
            f"MEANDER net={net} layer={a['layer']} gap={pair['gap']:.3f}mm "
            f"overlap={pair['overlap']:.3f}mm center={pair['center']:.3f}mm"
        ),
    }


def _meander_targets(routing):
    targets = []
    hs = routing.get("high_speed") or {}
    for net in sorted((hs.get("nets") or {}), key=natural_key):
        spec = hs["nets"][net]
        meander = spec.get("meander")
        if isinstance(meander, dict):
            targets.append(
                {
                    "label": f"高速网 {net}",
                    "net": net,
                    "meander": meander,
                    "where": f"routing.high_speed.nets[{net}]",
                    "exclude": (),
                }
            )
    for index, spec in enumerate(routing.get("diff_pairs") or []):
        meander = spec.get("meander")
        if not isinstance(meander, dict):
            continue
        name = spec.get("name") or f"{spec['p']}/{spec['n']}"
        for role, net, partner in (("P", spec["p"], spec["n"]), ("N", spec["n"], spec["p"])):
            targets.append(
                {
                    "label": f"差分对 {name} 的 {role} 网 {net}",
                    "net": net,
                    "meander": meander,
                    "where": f"routing.diff_pairs[{index}]",
                    "exclude": (partner,),
                }
            )
    return targets


def meander_configured(params) -> bool:
    routing = (params or {}).get("routing")
    if not isinstance(routing, dict):
        return False
    return bool(_meander_targets(routing))


def rule_meander_quality(facts, params=None):
    """R-024: meander self-coupling gap / coupled length and spacing to other nets."""
    routing = (params or {}).get("routing") or {}
    targets = _meander_targets(routing)
    hits, unknowns = [], []
    ctx = _Geo(facts)
    has_unparsed = bool(ctx.geo.get("unparsed_primitives"))
    all_infos = {}
    for net, tracks in ctx.by_net.items():
        all_infos[net] = [_seg_info(track) for track in tracks]

    for target in targets:
        label, net = target["label"], target["net"]
        meander = target["meander"]
        where = target["where"]
        infos = all_infos.get(net) or []
        if not infos:
            unknowns.append(
                {
                    "missing": f"{label} 在 PCB 几何中没有走线，等长绕线自耦合/间距未检查",
                    "how_to_get": "确认该网络已布线，或核对 routing 中的网络名",
                }
            )
            continue
        issues = ctx.net_issues(net)
        channel = "deterministic" if not issues else "inferred"
        prefix = "" if channel == "deterministic" else (
            "待验证（几何不完备：" + "；".join(sorted(set(issues)))[:80] + "）："
        )

        # ---- same-net parallel runs: self-coupling gap & coupled length ----
        pairs = _same_net_parallel_pairs(infos)
        min_self_gap = float(meander["min_self_gap_mm"])

        if pairs:
            too_close = [pair for pair in pairs if pair["gap"] < min_self_gap - LEN_EPS]
            if too_close:
                worst = min(too_close, key=lambda pair: (pair["gap"], -pair["overlap"]))
                overlap_sum = sum(pair["overlap"] for pair in too_close)
                hits.append(
                    _hit(
                        "R-024", "FC-G09", "P1", channel,
                        f"{prefix}{label} 存在同网平行段自耦合间距不足：最小边缘间距 {worst['gap']:.3f}mm"
                        f" 小于声明 min_self_gap_mm={min_self_gap:g}mm（共 {len(too_close)} 对平行段，"
                        f"重叠长度合计 {overlap_sum:.3f}mm；该对重叠 {worst['overlap']:.3f}mm，"
                        f"位于层 {worst['a']['layer']} ({worst['a']['x1']:.2f},{worst['a']['y1']:.2f})mm 附近）",
                        "蛇形/等长绕线的相邻平行段离得过近会形成同网自耦合：附加电容使等效阻抗下降、"
                        "实际延时增量小于预期，并让绕线的等长效果打折、引发振铃。",
                        "加大相邻绕线段的间距（常见做法为 ≥3× 线宽）或减小蛇形幅度；保持绕线间距 ≥ 声明值后复检。",
                        [
                            _pair_evidence(facts, net, worst, "触发 min_self_gap_mm"),
                            _param_evidence(
                                params, f"{where}.meander.min_self_gap_mm（{label}）",
                                f"min_self_gap_mm={min_self_gap:g}",
                            ),
                        ],
                    )
                )

            if meander.get("max_coupled_length_mm") is not None:
                coupling_range = float(meander["coupling_range_mm"])
                limit_len = float(meander["max_coupled_length_mm"])
                near = [pair for pair in pairs if pair["gap"] <= coupling_range + LEN_EPS]
                coupled = sum(pair["overlap"] for pair in near)
                if near and coupled > limit_len + LEN_EPS:
                    widest = max(near, key=lambda pair: pair["overlap"])
                    hits.append(
                        _hit(
                            "R-024", "FC-G09", "P1", channel,
                            f"{prefix}{label} 同网自耦合累计长度 {coupled:.3f}mm 超过声明 "
                            f"max_coupled_length_mm={limit_len:g}mm（边缘间距 ≤ coupling_range_mm={coupling_range:g}mm "
                            f"的平行段 {len(near)} 对，按成对重叠长度合计；最长一对 {widest['overlap']:.3f}mm，"
                            f"间距 {widest['gap']:.3f}mm）",
                            "自耦合长度越长，绕线附加延时越偏离按几何长度估算的值，同时串扰/反射风险增大。",
                            "把蛇形改用更小的幅度（缩短相邻平行段重叠）或更大的段间距，使自耦合长度降到声明阈值内后复检。",
                            [
                                _pair_evidence(facts, net, widest, "触发 max_coupled_length_mm"),
                                _param_evidence(
                                    params,
                                    f"{where}.meander.coupling_range_mm/max_coupled_length_mm（{label}）",
                                    f"coupling_range_mm={coupling_range:g} max_coupled_length_mm={limit_len:g}",
                                ),
                            ],
                        )
                    )

        # ---- spacing to other nets on the same layer -----------------------
        if meander.get("min_other_gap_mm") is not None:
            other_limit = float(meander["min_other_gap_mm"])
            exclude = set(target.get("exclude") or ())
            spacing_issues = list(issues)
            if has_unparsed:
                spacing_issues.append("工程存在未解析图元，邻近网络走线可能不完整")
            spacing_channel = "deterministic" if not spacing_issues else "inferred"
            spacing_prefix = "" if spacing_channel == "deterministic" else (
                "待验证（几何不完备：" + "；".join(sorted(set(spacing_issues)))[:80] + "）："
            )
            best = None
            for other_net in sorted(all_infos, key=natural_key):
                if other_net == net or other_net in exclude:
                    continue
                for a in infos:
                    if a["len"] <= 0 or a["layer"] not in (1, 2):
                        continue
                    for b in all_infos[other_net]:
                        if b["len"] <= 0 or b["layer"] != a["layer"]:
                            continue
                        center = segment_segment_distance(
                            (a["x1"], a["y1"]), (a["x2"], a["y2"]),
                            (b["x1"], b["y1"]), (b["x2"], b["y2"]),
                        )
                        raw_gap = center - (a["width"] + b["width"]) / 2.0
                        if best is None or raw_gap < best["raw_gap"]:
                            best = {"raw_gap": raw_gap, "a": a, "b": b, "other": other_net}
            if best is not None and best["raw_gap"] < other_limit - LEN_EPS:
                gap = max(0.0, best["raw_gap"])
                a, b = best["a"], best["b"]
                overlap_text = "（两段走线铜重叠或相交）" if best["raw_gap"] <= MIN_CLEAR_EDGE_MM else ""
                hits.append(
                    _hit(
                        "R-024", "FC-G09", "P1", spacing_channel,
                        f"{spacing_prefix}{label} 与其它网络走线的最小边缘间距 {gap:.3f}mm 小于声明 "
                        f"min_other_gap_mm={other_limit:g}mm{overlap_text}：最近为网络 {best['other']} 的走线"
                        f"（层 {b['layer']} ({b['x1']:.2f},{b['y1']:.2f})→({b['x2']:.2f},{b['y2']:.2f})mm，"
                        f"本网段 ({a['x1']:.2f},{a['y1']:.2f})→({a['x2']:.2f},{a['y2']:.2f})mm）",
                        "绕线/蛇形靠近其它网络时产生容性与感性串扰，等长组内相邻线、时钟与数据之间尤其敏感。",
                        "调整绕线位置或收紧蛇形幅度，使与邻近网络的边缘间距 ≥ 声明值（常见为 3× 线宽）；"
                        "如确实需靠近，核对该间距是否为有意耦合。",
                        [
                            {
                                "source": _source(facts),
                                "locator": (
                                    f"网络 {net} 走线 层 {a['layer']} ({a['x1']:.3f},{a['y1']:.3f})→({a['x2']:.3f},{a['y2']:.3f}) "
                                    f"与 网络 {best['other']} 走线 ({b['x1']:.3f},{b['y1']:.3f})→({b['x2']:.3f},{b['y2']:.3f})："
                                    f"边缘间距 {gap:.3f}mm（中心线距 {best['raw_gap'] + (a['width'] + b['width']) / 2.0:.3f}mm）"
                                ),
                                "excerpt": (
                                    f"SPACING net={net} other={best['other']} layer={a['layer']} "
                                    f"edge_gap={gap:.3f}mm limit={other_limit:g}mm"
                                ),
                            },
                            _param_evidence(
                                params, f"{where}.meander.min_other_gap_mm（{label}）",
                                f"min_other_gap_mm={other_limit:g}",
                            ),
                        ],
                    )
                )
    return hits, unknowns


__all__ = ["rule_meander_quality", "meander_configured"]
