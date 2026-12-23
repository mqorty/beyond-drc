"""High-speed and differential-pair routing checks (v0.17.0, R-019 .. R-021).

All constraints come from ``params.routing``; nothing is guessed.  Measurements
use the offline copper geometry (tracks, vias, pour fills, pads):

- R-019  differential pair routing: both nets routed, same copper layer(s),
         skew (|len_p - len_n|), via count, allowed layers, width range and
         coupled-ratio (edge gap within max_gap_mm along the pair).
- R-020  high-speed single-ended net: routed length, via count, allowed layers
         and width range.
- R-021  reference-plane continuity under declared high-speed / differential
         nets: adjacent-layer copper of the declared reference net(s) along the
         trace centerline must not have uncovered gaps longer than declared.

Channels: length / via / layer / width measurements are ``deterministic`` only
when the geometry needed is complete (``geometry_complete`` and no unknown
issue recorded for the net); otherwise ``inferred`` with the limiting reason.
Coupling ratio and reference-plane coverage are always ``inferred`` because
they are sampled geometry models.  No impedance in ohms is computed: stackup
and dielectric data are not part of ``.eprj3``.
"""
from __future__ import annotations

import math

from .copper import point_in_rings, point_rect_distance, point_segment_distance, split_region_rings
from .eprj3 import natural_key

PAIR_STEP_MM = 0.1
PLANE_STEP_MM = 0.05
LEN_EPS = 1e-9
_DEFAULT_LAYERS = (1, 2)


# ---------------------------------------------------------------------------
# small helpers (kept local to avoid importing rules -> circular import)


def _source(facts) -> str:
    files = facts["project"].get("pcb_files") or ["pcb"]
    return files[0]


def _param_evidence(params, locator, excerpt):
    meta = (params or {}).get("_meta") or {}
    return {
        "source": meta.get("path") or "params",
        "locator": locator,
        "excerpt": excerpt + (f" params_sha256={meta['sha256'][:12]}…" if meta.get("sha256") else ""),
    }


def _track_len(track) -> float:
    return math.hypot(
        float(track["x2_mm"]) - float(track["x1_mm"]),
        float(track["y2_mm"]) - float(track["y1_mm"]),
    )


def _nums(values) -> str:
    return "/".join(f"{v:g}" for v in values)


def _hit(rule, cls, severity, channel, claim, impact, verify, evidence):
    return {
        "rule": rule,
        "cls": cls,
        "severity": severity,
        "channel": channel,
        "claim": claim,
        "impact": impact,
        "verify": verify,
        "evidence": evidence,
        "unknowns": [],
    }


# ---------------------------------------------------------------------------
# geometry context


class _Geo:
    """Indexed view of the PCB geometry with completeness diagnostics."""

    def __init__(self, facts):
        geo = facts.get("geometry") or {}
        self.geo = geo
        self.tracks = geo.get("tracks") or []
        self.vias = geo.get("vias") or []
        self.pours = geo.get("pours") or []
        self.pads = geo.get("pads") or {}
        self.complete = bool(geo.get("geometry_complete"))
        layers_seen = [layer for layer in (geo.get("layers_seen") or []) if layer is not None]
        self.unsupported_layers = sorted({layer for layer in layers_seen if layer not in _DEFAULT_LAYERS})
        self.by_net = {}
        for track in self.tracks:
            net = track.get("net")
            if net:
                self.by_net.setdefault(net, []).append(track)
        self.vias_by_net = {}
        for via in self.vias:
            net = via.get("net")
            if net:
                self.vias_by_net.setdefault(net, []).append(via)
        self.nets_known = set(facts.get("nets") or {})
        self._ref_cache = {}

    def net_issues(self, net) -> list:
        issues = []
        if not self.complete:
            issues.append("geometry_complete=false（存在未完整解析的几何）")
        if self.unsupported_layers:
            issues.append(f"含未标定层 {self.unsupported_layers}")
        for track in self.by_net.get(net, []):
            if track.get("layer") is None:
                issues.append("走线缺少层属性")
        for via in self.vias_by_net.get(net, []):
            if via.get("via_type") not in (None, "NORMAL"):
                issues.append(f"过孔类型 {via.get('via_type')} 的层跨度未定义")
        for item in self.geo.get("unparsed_primitives") or []:
            if isinstance(item, dict) and item.get("net") == net:
                issues.append(item.get("reason") or "存在未解析图元")
        for item in self.geo.get("incomplete_pads") or []:
            if isinstance(item, dict) and item.get("net") == net:
                issues.append(item.get("reason") or "焊盘几何不完整")
        for item in self.geo.get("duplicate_pads") or []:
            if isinstance(item, dict) and item.get("net") == net:
                issues.append("存在重复焊盘号")
        return list(dict.fromkeys(issues))

    # -- reference copper index ------------------------------------------- #
    def ref_index(self, ref_nets):
        key = tuple(sorted(ref_nets))
        cached = self._ref_cache.get(key)
        if cached is not None:
            return cached
        refs = set(ref_nets)
        index = {
            "regions": {1: [], 2: []},
            "segments": {1: [], 2: []},  # ((x1,y1,x2,y2), half_width)
            "rects": {1: [], 2: []},  # (cx, cy, hw, hh)
        }
        for pour in self.pours:
            if pour.get("net") not in refs or pour.get("layer") not in _DEFAULT_LAYERS:
                continue
            layer = pour["layer"]
            for fill in pour.get("fills") or []:
                if fill.get("fill"):
                    for region in split_region_rings(fill.get("polygons") or []):
                        index["regions"][layer].append(region)
                else:
                    half = float(fill.get("width_mm") or 0) / 2.0
                    if half <= 0:
                        continue
                    for stroke in fill.get("strokes") or []:
                        for i in range(len(stroke) - 1):
                            index["segments"][layer].append(
                                ((stroke[i][0], stroke[i][1], stroke[i + 1][0], stroke[i + 1][1]), half)
                            )
        for track in self.tracks:
            if track.get("net") in refs and track.get("layer") in _DEFAULT_LAYERS:
                index["segments"][track["layer"]].append(
                    (
                        (float(track["x1_mm"]), float(track["y1_mm"]),
                         float(track["x2_mm"]), float(track["y2_mm"])),
                        float(track.get("width_mm") or 0) / 2.0,
                    )
                )
        for via in self.vias:
            if via.get("net") not in refs or via.get("via_type") not in (None, "NORMAL"):
                continue
            radius = float(via.get("diameter_mm") or via.get("hole_mm") or 0) / 2.0
            if radius <= 0:
                continue
            x, y = float(via["x_mm"]), float(via["y_mm"])
            for layer in _DEFAULT_LAYERS:
                index["segments"][layer].append(((x, y, x, y), radius))
        for pad_map in self.pads.values():
            for pad in (pad_map or {}).values():
                if pad.get("net") not in refs:
                    continue
                layers = pad.get("layers")
                if layers is None:
                    layers = [1, 2] if pad.get("through") else [pad.get("layer", 1)]
                hw = float(pad.get("width_mm") or 0) / 2.0
                hh = float(pad.get("height_mm") or 0) / 2.0
                if hw <= 0 or hh <= 0:
                    continue
                for layer in layers:
                    if layer in _DEFAULT_LAYERS:
                        index["rects"][layer].append(
                            (float(pad["x_mm"]), float(pad["y_mm"]), hw, hh)
                        )
        self._ref_cache[key] = index
        return index


def _ref_covered(index, layer, x, y) -> bool:
    for region in index["regions"].get(layer, []):
        if point_in_rings(region, x, y):
            return True
    for (seg, half) in index["segments"].get(layer, []):
        if point_segment_distance(x, y, seg[0], seg[1], seg[2], seg[3]) <= half + 1e-9:
            return True
    for (cx, cy, hw, hh) in index["rects"].get(layer, []):
        if point_rect_distance(x, y, cx, cy, hw, hh) <= 1e-9:
            return True
    return False


def _coupled_ratio(owner_tracks, other_tracks, max_gap_mm, layers=None, step=PAIR_STEP_MM):
    """Fraction of the owner net's track length whose edge gap to the other net
    is <= max_gap_mm on a shared layer (sampled along the centerline)."""
    total = covered = 0.0
    segs = []
    for track in other_tracks:
        layer = track.get("layer")
        if layers is not None and layer not in layers:
            continue
        segs.append(
            (
                float(track["x1_mm"]), float(track["y1_mm"]),
                float(track["x2_mm"]), float(track["y2_mm"]),
                float(track.get("width_mm") or 0) / 2.0,
                layer,
            )
        )
    if not segs:
        return 0.0
    for track in owner_tracks:
        layer = track.get("layer")
        if layers is not None and layer not in layers:
            continue
        length = _track_len(track)
        if length <= 0:
            continue
        half_own = float(track.get("width_mm") or 0) / 2.0
        cand = [seg for seg in segs if seg[5] == layer]
        n = max(1, int(math.ceil(length / step)))
        piece = length / n
        for i in range(n):
            f = (i + 0.5) / n
            x = float(track["x1_mm"]) + (float(track["x2_mm"]) - float(track["x1_mm"])) * f
            y = float(track["y1_mm"]) + (float(track["y2_mm"]) - float(track["y1_mm"])) * f
            best = None
            for (x1, y1, x2, y2, half_other, _) in cand:
                edge = point_segment_distance(x, y, x1, y1, x2, y2) - half_own - half_other
                if best is None or edge < best:
                    best = edge
            total += piece
            if best is not None and best <= max_gap_mm + 1e-9:
                covered += piece
    return (covered / total) if total > 0 else 0.0


def _plane_scan(ctx, tracks, ref_nets, max_gap_mm):
    """Scan the centerline of tracks for runs without reference copper on the
    adjacent layer.  Returns (gaps, notes).  Each gap: {track, layer, adjacent,
    length_mm, start:(x,y), position_mm}."""
    index = ctx.ref_index(ref_nets)
    gaps = []
    for track in tracks:
        layer = track.get("layer")
        if layer not in _DEFAULT_LAYERS:
            continue
        adjacent = 2 if layer == 1 else 1
        length = _track_len(track)
        if length <= 0:
            continue
        n = max(1, int(math.ceil(length / PLANE_STEP_MM)))
        piece = length / n
        run_len = 0.0
        run_start = None
        run_pos = 0.0
        for i in range(n):
            f = (i + 0.5) / n
            x = float(track["x1_mm"]) + (float(track["x2_mm"]) - float(track["x1_mm"])) * f
            y = float(track["y1_mm"]) + (float(track["y2_mm"]) - float(track["y1_mm"])) * f
            if _ref_covered(index, adjacent, x, y):
                if run_len > max_gap_mm + 1e-9:
                    gaps.append(
                        {
                            "track": track,
                            "layer": layer,
                            "adjacent": adjacent,
                            "length_mm": run_len,
                            "start": run_start,
                            "position_mm": run_pos,
                        }
                    )
                run_len = 0.0
                run_start = None
                continue
            if run_start is None:
                run_start = (x, y)
                run_pos = f * length
            run_len += piece
        if run_len > max_gap_mm + 1e-9:
            gaps.append(
                {
                    "track": track,
                    "layer": layer,
                    "adjacent": adjacent,
                    "length_mm": run_len,
                    "start": run_start,
                    "position_mm": run_pos,
                }
            )
    return gaps


# ---------------------------------------------------------------------------
# R-019 differential pairs


def _net_stats(ctx, net):
    tracks = ctx.by_net.get(net) or []
    return {
        "net": net,
        "tracks": tracks,
        "len": sum(_track_len(t) for t in tracks),
        "layers": sorted({t["layer"] for t in tracks if t.get("layer") is not None}),
        "widths": sorted({round(float(t.get("width_mm") or 0.0), 4) for t in tracks}),
        "vias": len(ctx.vias_by_net.get(net) or []),
    }


def _track_evidence(facts, stats, extra=""):
    net = stats["net"]
    tracks = stats["tracks"]
    first = tracks[0]
    return {
        "source": _source(facts),
        "locator": (
            f"网络 {net} 走线 {len(tracks)} 段（如 layer={first.get('layer')} "
            f"({float(first['x1_mm']):.3f},{float(first['y1_mm']):.3f})→"
            f"({float(first['x2_mm']):.3f},{float(first['y2_mm']):.3f}) "
            f"w={float(first.get('width_mm') or 0):g}mm）{extra}"
        ),
        "excerpt": (
            f"TRACK net={net} segments={len(tracks)} len={stats['len']:.3f}mm "
            f"layers={stats['layers']} widths={stats['widths']} vias={stats['vias']}"
        ),
    }


def _via_evidence(facts, net, vias, extra=""):
    first = vias[0]
    return {
        "source": _source(facts),
        "locator": (
            f"网络 {net} 过孔 {len(vias)} 个（如 ({float(first['x_mm']):.3f},{float(first['y_mm']):.3f})mm "
            f"孔径 {float(first.get('hole_mm') or 0):g}mm）{extra}"
        ),
        "excerpt": f"VIA net={net} vias={len(vias)}",
    }


def rule_diff_pair_routing(facts, params=None):
    """R-019: declared differential pairs: same layer, skew, vias, width, coupling."""
    routing = (params or {}).get("routing") or {}
    pairs = routing.get("diff_pairs") or []
    hits, unknowns = [], []
    ctx = _Geo(facts)
    if not ctx.tracks and not ctx.vias:
        unknowns.append(
            {
                "missing": "工程缺少可解析的走线/过孔几何（tracks/vias 为空），差分对走线未检查",
                "how_to_get": "确认工程包含已布线的 PCB（.epcb2 含 LINE/VIA 记录）后重新运行",
            }
        )
        return hits, unknowns

    for index, spec in enumerate(pairs):
        p, n = spec["p"], spec["n"]
        name = spec.get("name") or f"{p}/{n}"
        where = f"routing.diff_pairs[{index}]"
        param_ref = _param_evidence(params, f"{where}（{name}: p={p}, n={n}）", f"diff_pairs[{index}] p={p} n={n}")

        sp = _net_stats(ctx, p)
        sn = _net_stats(ctx, n)
        missing = False
        for stats, role in ((sp, "P"), (sn, "N")):
            if not stats["tracks"]:
                missing = True
                known = "（在工程网表中存在，但 PCB 中没有走线）" if stats["net"] in ctx.nets_known else "（也不在工程网表中）"
                unknowns.append(
                    {
                        "missing": f"差分对 {name} 的 {role} 网络 {stats['net']} 在 PCB 几何中没有走线{known}，无法测量长度/层/间距",
                        "how_to_get": f"确认 {stats['net']} 已布线，或核对 routing.diff_pairs[{index}] 的网络名",
                    }
                )
        if missing:
            continue

        issues = ctx.net_issues(p) + ctx.net_issues(n)
        channel = "deterministic" if not issues else "inferred"
        prefix = "" if channel == "deterministic" else (
            "待验证（几何不完备：" + "；".join(sorted(set(issues)))[:80] + "）："
        )
        ev_p = _track_evidence(facts, sp)
        ev_n = _track_evidence(facts, sn)

        # 1) same layer(s): both nets on exactly one common layer
        layers_p, layers_n = sp["layers"], sn["layers"]
        if layers_p != layers_n:
            hits.append(
                _hit(
                    "R-019", "FC-G04", "P1", channel,
                    f"{prefix}差分对 {name} 两条网所在铜层不一致：{p} 在层 {layers_p}，{n} 在层 {layers_n}，无法成对耦合走线",
                    "两条网不在同一层时失去紧耦合：差模阻抗不连续、环路面积增大、共模噪声抑制变差。",
                    "将两条网布在同一信号层并按声明间距成对布线后复检；若确需换层，两条网需在同一点一起换层。",
                    [ev_p, ev_n, param_ref],
                )
            )
        elif len(layers_p) > 1:
            hits.append(
                _hit(
                    "R-019", "FC-G04", "P1", channel,
                    f"{prefix}差分对 {name} 两条网均跨层走线（涉及层 {layers_p}），存在换层过渡段",
                    "差分对跨层会引入过孔残桩与阻抗不连续，并削弱层间对称性。",
                    "尽量单层成对布线；必须换层时两条网同点成对换层并核对过孔数。",
                    [ev_p, ev_n, param_ref],
                )
            )

        # 2) skew
        limit = spec.get("max_skew_mm")
        if limit is not None:
            skew = abs(sp["len"] - sn["len"])
            if skew > float(limit) + LEN_EPS:
                hits.append(
                    _hit(
                        "R-019", "FC-G04", "P1", channel,
                        f"{prefix}差分对 {name} 两条网走线长度不相等：{p} {sp['len']:.3f}mm、{n} {sn['len']:.3f}mm，"
                        f"相差 {skew:.3f}mm 超过声明 max_skew_mm={float(limit):g}mm（按走线中心线长度，不含过孔垂直段）",
                        "长度差把差分信号转为共模分量，带来时序偏斜与辐射，高频下压低眼图。",
                        "在较短的一条网上做等长绕线或调整布局，使长度差收敛到声明阈值内后复检。",
                        [
                            ev_p,
                            ev_n,
                            _param_evidence(
                                params, f"{where}.max_skew_mm（{name}）", f"max_skew_mm={float(limit):g}"
                            ),
                        ],
                    )
                )

        # 3) vias per net
        max_vias = spec.get("max_vias")
        if max_vias is not None:
            for stats in (sp, sn):
                vias = ctx.vias_by_net.get(stats["net"]) or []
                if len(vias) > int(max_vias):
                    hits.append(
                        _hit(
                            "R-019", "FC-G04", "P1", channel,
                            f"{prefix}差分对 {name} 的 {stats['net']} 过孔数 {len(vias)} 超过声明 max_vias={int(max_vias)}"
                            "（每次换层会引入残桩与阻抗不连续）",
                            "过孔带来残桩、焊盘电容与阻抗不连续，差分对两条网过孔数不等还会引入偏斜。",
                            "减少换层或改用更小尺寸过孔/背钻；核对两条网过孔数是否对称。",
                            [
                                _via_evidence(facts, stats["net"], vias),
                                ev_p if stats["net"] == p else ev_n,
                                _param_evidence(
                                    params, f"{where}.max_vias（{name}）", f"max_vias={int(max_vias)}"
                                ),
                            ],
                        )
                    )

        # 4) allowed layers
        allowed = spec.get("layers")
        if allowed is not None:
            used = sorted(set(layers_p) | set(layers_n))
            bad = [layer for layer in used if layer not in allowed]
            if bad:
                hits.append(
                    _hit(
                        "R-019", "FC-G04", "P1", channel,
                        f"{prefix}差分对 {name} 走线出现在未声明允许的铜层 {bad}（{where}.layers={allowed}）",
                        "高速差分对偏离声明布线层时，参考平面与阻抗假设不再成立。",
                        "按声明的允许层重新布线，或修正 routing.diff_pairs 中的 layers 声明。",
                        [
                            ev_p,
                            ev_n,
                            _param_evidence(params, f"{where}.layers（{name}）", f"layers={allowed}"),
                        ],
                    )
                )

        # 5) width range (per net)
        lo = spec.get("min_width_mm")
        hi = spec.get("max_width_mm")
        if lo is not None or hi is not None:
            for stats in (sp, sn):
                bad = [
                    w for w in stats["widths"]
                    if (lo is not None and w < float(lo) - LEN_EPS)
                    or (hi is not None and w > float(hi) + LEN_EPS)
                ]
                if bad:
                    window = f"[{float(lo) if lo is not None else '—'}, {float(hi) if hi is not None else '—'}]mm"
                    hits.append(
                        _hit(
                            "R-019", "FC-G04", "P1", channel,
                            f"{prefix}差分对 {name} 的 {stats['net']} 走线线宽 {_nums(bad)}mm 超出声明 min_width_mm/max_width_mm={window}",
                            "线宽决定差分特征阻抗；偏离声明线宽即偏离目标阻抗。",
                            "按声明的线宽范围调整走线宽度（或修正声明）。",
                            [
                                ev_p if stats["net"] == p else ev_n,
                                _param_evidence(
                                    params, f"{where}.min_width_mm/max_width_mm（{name}）", f"width_range={window}"
                                ),
                            ],
                        )
                    )

        # 6) coupling ratio (sampled model -> always inferred)
        coupled = spec.get("coupled")
        if isinstance(coupled, dict):
            gap = float(coupled["max_gap_mm"])
            min_ratio = float(coupled["min_ratio"])
            common = sorted(set(layers_p) & set(layers_n))
            scope = common or sorted(set(layers_p) | set(layers_n))
            rp = _coupled_ratio(sp["tracks"], sn["tracks"], gap, layers=scope)
            rn = _coupled_ratio(sn["tracks"], sp["tracks"], gap, layers=scope)
            if min(rp, rn) + 1e-9 < min_ratio:
                hits.append(
                    _hit(
                        "R-019", "FC-G04", "P1", "inferred",
                        f"待验证：差分对 {name} 成对耦合比例不足：{p} {rp:.0%}、{n} {rn:.0%} 低于声明 min_ratio={min_ratio:.0%}"
                        f"（判据：同层边缘间距 ≤ {gap:g}mm，即中心线距 − 两线半宽之和；按 0.1mm 步长采样）",
                        "两条网大部分区间未紧耦合走线时，差分阻抗与共模抑制不成立，易受串扰与对外辐射。",
                        "检查 fanout/绕线是否让两条网分开；按声明间距成对布线（分叉尽量最短且对称）后复检。",
                        [
                            ev_p,
                            ev_n,
                            _param_evidence(
                                params,
                                f"{where}.coupled（{name}）",
                                f"max_gap_mm={gap:g} min_ratio={min_ratio:g}",
                            ),
                        ],
                    )
                )

    return hits, unknowns


# ---------------------------------------------------------------------------
# R-020 high-speed single-ended nets


def rule_high_speed_routing(facts, params=None):
    """R-020: declared high-speed nets: length, vias, allowed layers, width range."""
    routing = (params or {}).get("routing") or {}
    nets = ((routing.get("high_speed") or {}).get("nets")) or {}
    hits, unknowns = [], []
    ctx = _Geo(facts)
    if not ctx.tracks:
        unknowns.append(
            {
                "missing": "工程缺少可解析的走线几何（tracks 为空），高速网走线未检查",
                "how_to_get": "确认工程包含已布线的 PCB（.epcb2 含 LINE 记录）后重新运行",
            }
        )
        return hits, unknowns

    for net in sorted(nets, key=natural_key):
        spec = nets[net]
        where = f"routing.high_speed.nets[{net}]"
        stats = _net_stats(ctx, net)
        if not stats["tracks"]:
            known = "（在工程网表中存在，但 PCB 中没有走线）" if net in ctx.nets_known else "（也不在工程网表中）"
            unknowns.append(
                {
                    "missing": f"声明的高速网 {net} 在 PCB 几何中没有走线{known}，长度/过孔/线宽/层未检查",
                    "how_to_get": f"确认 {net} 已布线，或核对 routing.high_speed.nets 中的网络名",
                }
            )
            continue
        issues = ctx.net_issues(net)
        channel = "deterministic" if not issues else "inferred"
        prefix = "" if channel == "deterministic" else (
            "待验证（几何不完备：" + "；".join(sorted(set(issues)))[:80] + "）："
        )
        ev = _track_evidence(facts, stats)

        limit = spec.get("max_length_mm")
        if limit is not None and stats["len"] > float(limit) + LEN_EPS:
            hits.append(
                _hit(
                    "R-020", "FC-G05", "P1", channel,
                    f"{prefix}高速网 {net} 走线总长 {stats['len']:.3f}mm 超过声明 max_length_mm={float(limit):g}mm"
                    "（按走线中心线长度，不含过孔垂直段）",
                    "走线过长会增加传播延迟与偏斜、削弱时序余量并放大天线效应。",
                    "缩短走线或调整布局（源端串阻/端接需按器件手册另行核对）；若阈值不合理则修正声明。",
                    [
                        ev,
                        _param_evidence(
                            params, f"{where}.max_length_mm", f"max_length_mm={float(limit):g}"
                        ),
                    ],
                )
            )

        max_vias = spec.get("max_vias")
        if max_vias is not None and stats["vias"] > int(max_vias):
            hits.append(
                _hit(
                    "R-020", "FC-G05", "P1", channel,
                    f"{prefix}高速网 {net} 过孔数 {stats['vias']} 超过声明 max_vias={int(max_vias)}"
                    "（换层引入残桩与阻抗不连续）",
                    "过孔与残桩是高速走线的主要阻抗不连续与反射来源。",
                    "减少换层，或改用更小过孔/背钻工艺；核对参考平面在过孔处是否连续。",
                    [
                        _via_evidence(facts, net, ctx.vias_by_net.get(net) or []),
                        ev,
                        _param_evidence(params, f"{where}.max_vias", f"max_vias={int(max_vias)}"),
                    ],
                )
            )

        allowed = spec.get("layers")
        if allowed is not None:
            bad = [layer for layer in stats["layers"] if layer not in allowed]
            if bad:
                hits.append(
                    _hit(
                        "R-020", "FC-G05", "P1", channel,
                        f"{prefix}高速网 {net} 走线出现在未声明允许的铜层 {bad}（{where}.layers={allowed}）",
                        "高速网偏离声明布线层时，参考平面与阻抗假设不再成立。",
                        "按声明的允许层重新布线，或修正 routing.high_speed.nets 中的 layers 声明。",
                        [ev, _param_evidence(params, f"{where}.layers", f"layers={allowed}")],
                    )
                )

        lo = spec.get("min_width_mm")
        if lo is not None:
            bad = [w for w in stats["widths"] if w < float(lo) - LEN_EPS]
            if bad:
                hits.append(
                    _hit(
                        "R-020", "FC-G05", "P1", channel,
                        f"{prefix}高速网 {net} 走线线宽 {_nums(bad)}mm 小于声明 min_width_mm={float(lo):g}mm",
                        "线宽不足会抬高特征阻抗并降低载流/良率，细颈处成为阻抗不连续点。",
                        "按声明的最小线宽加宽走线，或修正声明。",
                        [ev, _param_evidence(params, f"{where}.min_width_mm", f"min_width_mm={float(lo):g}")],
                    )
                )
        hi = spec.get("max_width_mm")
        if hi is not None:
            bad = [w for w in stats["widths"] if w > float(hi) + LEN_EPS]
            if bad:
                hits.append(
                    _hit(
                        "R-020", "FC-G05", "P1", channel,
                        f"{prefix}高速网 {net} 走线线宽 {_nums(bad)}mm 大于声明 max_width_mm={float(hi):g}mm",
                        "线宽超出声明范围会改变特征阻抗（通常偏低）并增大对地电容。",
                        "按声明的线宽范围收窄走线，或修正声明。",
                        [ev, _param_evidence(params, f"{where}.max_width_mm", f"max_width_mm={float(hi):g}")],
                    )
                )

    return hits, unknowns


# ---------------------------------------------------------------------------
# R-021 reference plane continuity


def _plane_targets(routing):
    targets = []
    global_refs = routing.get("reference_nets")
    global_gap = routing.get("max_plane_gap_mm")
    hs_nets = ((routing.get("high_speed") or {}).get("nets")) or {}
    for net in sorted(hs_nets, key=natural_key):
        spec = hs_nets[net]
        refs = spec.get("reference_nets") if spec.get("reference_nets") is not None else global_refs
        gap = spec.get("max_plane_gap_mm") if spec.get("max_plane_gap_mm") is not None else global_gap
        targets.append(
            {
                "label": f"高速网 {net}",
                "net": net,
                "refs": refs,
                "gap": gap,
                "where": f"routing.high_speed.nets[{net}]",
            }
        )
    for index, spec in enumerate(routing.get("diff_pairs") or []):
        name = spec.get("name") or f"{spec['p']}/{spec['n']}"
        refs = spec.get("reference_nets") if spec.get("reference_nets") is not None else global_refs
        gap = spec.get("max_plane_gap_mm") if spec.get("max_plane_gap_mm") is not None else global_gap
        for net in (spec["p"], spec["n"]):
            targets.append(
                {
                    "label": f"差分对 {name} 的 {net}",
                    "net": net,
                    "refs": refs,
                    "gap": gap,
                    "where": f"routing.diff_pairs[{index}]",
                }
            )
    return targets


def rule_reference_plane(facts, params=None):
    """R-021: gaps in adjacent-layer reference copper under declared nets."""
    routing = (params or {}).get("routing") or {}
    hits, unknowns = [], []
    ctx = _Geo(facts)
    for target in _plane_targets(routing):
        label, net = target["label"], target["net"]
        refs, gap = target["refs"], target["gap"]
        if not refs or gap is None:
            unknowns.append(
                {
                    "missing": f"{label} 未声明参考网络或允许缺口（routing.reference_nets / max_plane_gap_mm），参考平面连续性未检查",
                    "how_to_get": "在 routing（或该网络的 profile）中声明 reference_nets（如 [\"GND\"]）与 max_plane_gap_mm",
                }
            )
            continue
        tracks = ctx.by_net.get(net) or []
        if not tracks:
            unknowns.append(
                {
                    "missing": f"{label} 在 PCB 几何中没有走线，无法检查走线下方的参考平面",
                    "how_to_get": f"确认 {net} 已布线，或核对 routing 中的网络名",
                }
            )
            continue
        if not any(layer in _DEFAULT_LAYERS for layer in (t.get("layer") for t in tracks)):
            unknowns.append(
                {
                    "missing": f"{label} 的走线层 {sorted({t.get('layer') for t in tracks})} 不在已标定双层 1/2 内",
                    "how_to_get": "当前仅支持双层板参考平面检查",
                }
            )
            continue
        gaps = _plane_scan(ctx, tracks, refs, float(gap))
        if not gaps:
            continue
        worst = max(gaps, key=lambda g: g["length_mm"])
        track = worst["track"]
        sx, sy = worst["start"]
        evidence = [
            {
                "source": _source(facts),
                "locator": (
                    f"网络 {net} 走线 layer={worst['layer']} "
                    f"({float(track['x1_mm']):.3f},{float(track['y1_mm']):.3f})→"
                    f"({float(track['x2_mm']):.3f},{float(track['y2_mm']):.3f}) "
                    f"w={float(track.get('width_mm') or 0):g}mm；相邻层 {worst['adjacent']} 参考网络 "
                    f"{'/'.join(refs)} 铜在距起点约 {worst['position_mm']:.2f}mm 处连续 {worst['length_mm']:.2f}mm 无覆盖"
                ),
                "excerpt": (
                    f"PLANE net={net} layer={worst['layer']} adjacent={worst['adjacent']} "
                    f"gap={worst['length_mm']:.2f}mm refs={refs}"
                ),
            },
            _param_evidence(
                params,
                f"{target['where']}（{label} 的参考平面）",
                f"reference_nets={refs} max_plane_gap_mm={float(gap):g}",
            ),
        ]
        hits.append(
            _hit(
                "R-021", "FC-G06", "P1", "inferred",
                f"待验证：{label} 走线下方相邻层（层 {worst['adjacent']}）参考网络 {'/'.join(refs)} 铜存在"
                f" {len(gaps)} 处连续缺口，最长 {worst['length_mm']:.2f}mm 超过声明 max_plane_gap_mm={float(gap):g}mm"
                f"（位于层 {worst['layer']} 走线段距起点约 {worst['position_mm']:.2f}mm，约 ({sx:.2f},{sy:.2f})mm）",
                "高速走线跨过参考平面缺口（分割/长槽/clearance 连片）时回流路径被迫绕行，环路电感增大，产生串扰与辐射。",
                "检查该处是否存在参考层分割、开槽或密集避让；在缺口处换层绕开、调整走线路径或补缝铜/缝合孔后复检。",
                evidence,
            )
        )
    return hits, unknowns


def reference_plane_configured(params) -> bool:
    """True when at least one routing target declares both reference_nets and max_plane_gap_mm."""
    routing = (params or {}).get("routing")
    if not isinstance(routing, dict):
        return False
    for target in _plane_targets(routing):
        if target["refs"] and target["gap"] is not None:
            return True
    return False


__all__ = [
    "rule_diff_pair_routing",
    "rule_high_speed_routing",
    "rule_reference_plane",
    "reference_plane_configured",
]
