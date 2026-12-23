"""High-speed routing topology (R-022) and matched-length groups (R-023).

R-022 builds a small copper topology graph per declared net from its tracks,
vias and pads (centerline segments, vertices quantised to 0.001mm, touching
points <= 0.02mm) and reports:

- dangling copper stubs (branch ending at a track end not on any pad/via),
- branches off the main path (tree diameter between the two farthest pad
  terminals) longer than the declared ``max_stub_mm``,
- violations of a declared ``topology: "point_to_point"`` requirement
  (more than 2 pad terminals or any branch).

R-023 compares routed copper lengths (centerline length, no via barrel) inside
declared ``routing.length_groups``: (longest - shortest) <= ``max_delta_mm``.

Channels: topology branches and group lengths are ``deterministic`` only when
the geometry is complete and the involved nets have no unknown issue; they are
``inferred`` otherwise with the limiting reason.  No dielectric delay and no
via vertical length are modelled.
"""
from __future__ import annotations

import math

from .eprj3 import natural_key
from .routing import (
    _Geo,
    _hit,
    _net_stats,
    _param_evidence,
    _source,
    _track_evidence,
)

TOUCH_TOL_MM = 0.02
LEN_EPS = 1e-9


# --------------------------------------------------------------------------- #
# topology graph


class _Topo:
    def __init__(self):
        self.vertices = {}
        self.edges = []

    def vertex(self, layer, x, y):
        key = (int(layer), round(float(x), 3), round(float(y), 3))
        if key not in self.vertices:
            self.vertices[key] = {
                "key": key, "layer": int(layer), "x": float(x), "y": float(y),
                "terminal": False, "pad": None, "via": False,
            }
        return key

    def edge(self, u, v, length, kind):
        if u == v:
            return
        self.edges.append({"u": u, "v": v, "len": float(length), "kind": kind})


def _net_pads(ctx, net):
    pads = []
    for designator in sorted(ctx.pads, key=natural_key):
        for pad_num, pad in sorted((ctx.pads[designator] or {}).items()):
            if pad.get("net") != net:
                continue
            layers = pad.get("layers")
            if layers is None:
                layers = [1, 2] if pad.get("through") else [pad.get("layer", 1)]
            layers = sorted({int(layer) for layer in layers if layer in (1, 2)})
            if not layers:
                continue
            pads.append((designator, str(pad_num), pad, layers))
    return pads


def build_net_topology(ctx, net):
    """Build the copper topology graph (vertices/edges) for one net."""
    topo = _Topo()
    pads = _net_pads(ctx, net)
    for designator, pad_num, pad, layers in pads:
        keys = [topo.vertex(layer, pad["x_mm"], pad["y_mm"]) for layer in layers]
        label = f"{designator}.{pad.get('pin') or pad_num}"
        for key in keys:
            topo.vertices[key]["terminal"] = True
            topo.vertices[key]["pad"] = label
        for a, b in zip(keys, keys[1:]):
            topo.edge(a, b, 0.0, "pad")

    for via in ctx.vias_by_net.get(net) or []:
        if via.get("via_type") not in (None, "NORMAL"):
            continue
        k1 = topo.vertex(1, via["x_mm"], via["y_mm"])
        k2 = topo.vertex(2, via["x_mm"], via["y_mm"])
        topo.vertices[k1]["via"] = True
        topo.vertices[k2]["via"] = True
        topo.edge(k1, k2, 0.0, "via")

    tracks = ctx.by_net.get(net) or []
    for track in tracks:
        topo.vertex(track["layer"], track["x1_mm"], track["y1_mm"])
        topo.vertex(track["layer"], track["x2_mm"], track["y2_mm"])

    for track in tracks:
        layer = track["layer"]
        x1, y1 = float(track["x1_mm"]), float(track["y1_mm"])
        x2, y2 = float(track["x2_mm"]), float(track["y2_mm"])
        length = math.hypot(x2 - x1, y2 - y1)
        if length <= 0 or layer not in (1, 2):
            continue
        cuts = []
        for key, vertex in topo.vertices.items():
            if vertex["layer"] != layer:
                continue
            px, py = vertex["x"], vertex["y"]
            t = ((px - x1) * (x2 - x1) + (py - y1) * (y2 - y1)) / (length * length)
            if t < -1e-6 or t > 1 + 1e-6:
                continue
            t = max(0.0, min(1.0, t))
            proj_x = x1 + t * (x2 - x1)
            proj_y = y1 + t * (y2 - y1)
            if math.hypot(px - proj_x, py - proj_y) <= TOUCH_TOL_MM:
                cuts.append((t, key))
        cuts.sort(key=lambda item: (item[0], item[1]))
        chain = []
        for t, key in cuts:
            if chain and chain[-1][1] == key:
                continue
            chain.append((t, key))
        start = topo.vertex(layer, x1, y1)
        end = topo.vertex(layer, x2, y2)
        if not chain or chain[0][1] != start:
            chain.insert(0, (0.0, start))
        if chain[-1][1] != end:
            chain.append((1.0, end))
        for (ta, ka), (tb, kb) in zip(chain, chain[1:]):
            piece = (tb - ta) * length
            if ka == kb or piece <= 1e-9:
                continue
            topo.edge(ka, kb, piece, "track")
    return topo, tracks, pads


def analyze_topology(topo) -> dict:
    """Analyze the topology of one net: tree check, main path, branches, stubs."""
    adjacency = {key: [] for key in topo.vertices}
    for index, edge in enumerate(topo.edges):
        adjacency[edge["u"]].append((edge["v"], edge["len"], index))
        adjacency[edge["v"]].append((edge["u"], edge["len"], index))

    def vinfo(key):
        return topo.vertices[key]

    terminals = sorted(
        (key for key, vertex in topo.vertices.items() if vertex["terminal"]),
        key=lambda k: (natural_key(vinfo(k)["pad"] or ""), k),
    )
    terminal_labels = []
    for key in terminals:
        label = vinfo(key)["pad"]
        if label not in terminal_labels:
            terminal_labels.append(label)
    active = [key for key in topo.vertices if adjacency[key] or vinfo(key)["terminal"]]
    seen = set()
    components = []
    for start in active:
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        comp = []
        while stack:
            key = stack.pop()
            comp.append(key)
            for nb, _, _ in adjacency[key]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        components.append(comp)

    base = {
        "terminal_count": len(terminal_labels),
        "terminals": terminal_labels,
        "components": len(components),
    }
    if len(components) != 1:
        return {**base, "ok": False, "reason": "components"}
    comp = components[0]
    edge_ids = set()
    for key in comp:
        for _, _, idx in adjacency[key]:
            edge_ids.add(idx)
    if len(edge_ids) > len(comp) - 1:
        return {**base, "ok": False, "reason": "cycle"}
    if len(terminal_labels) < 2:
        return {**base, "ok": False, "reason": "terminals"}

    def bfs(source):
        dist = {source: 0.0}
        parent = {source: None}
        stack = [source]
        while stack:
            key = stack.pop()
            for nb, weight, idx in adjacency[key]:
                if nb in dist:
                    continue
                dist[nb] = dist[key] + weight
                parent[nb] = (key, idx)
                stack.append(nb)
        return dist, parent

    # main path = tree diameter between the two farthest pad terminals
    best = {"a": None, "b": None, "len": -1.0, "parent": None}
    for a in terminals:
        dist, parent = bfs(a)
        for b in terminals:
            if b != a and dist.get(b, -1.0) > best["len"]:
                best = {"a": a, "b": b, "len": dist[b], "parent": parent}
    a, b, main_len = best["a"], best["b"], best["len"]
    parent = best["parent"]
    path_nodes = set()
    path_edges = set()
    cursor = b
    while cursor is not None:
        path_nodes.add(cursor)
        if cursor == a:
            break
        prev, edge_idx = parent[cursor]
        path_edges.add(edge_idx)
        cursor = prev

    def walk(node, parent_node, dist):
        ends = []
        for nb, weight, _ in adjacency[node]:
            if nb == parent_node:
                continue
            ends.extend(walk(nb, node, dist + weight))
        if not ends:
            ends.append((node, dist))
        return ends

    branches = []
    for index, edge in enumerate(topo.edges):
        if index in path_edges:
            continue
        u, v = edge["u"], edge["v"]
        if u in path_nodes and v not in path_nodes:
            attach, first = u, v
        elif v in path_nodes and u not in path_nodes:
            attach, first = v, u
        else:
            continue
        ends = walk(first, attach, edge["len"])
        max_dist = max(dist for _, dist in ends)
        branches.append({"attach": attach, "length": max_dist, "ends": ends})

    def end_kind(key):
        vertex = vinfo(key)
        if vertex["terminal"]:
            return {"kind": "pad", "label": vertex["pad"], "x": vertex["x"], "y": vertex["y"], "layer": vertex["layer"]}
        return {"kind": "dangling", "x": vertex["x"], "y": vertex["y"], "layer": vertex["layer"]}

    farthest = None
    for branch in branches:
        attach = vinfo(branch["attach"])
        for key, dist in branch["ends"]:
            if farthest is None or dist > farthest["distance_mm"]:
                farthest = {
                    "distance_mm": dist,
                    "branch_length_mm": branch["length"],
                    "end": end_kind(key),
                    "attach": {"x": attach["x"], "y": attach["y"], "layer": attach["layer"]},
                }
    stub_max = max((branch["length"] for branch in branches), default=0.0)
    dangling = any(
        end_kind(key)["kind"] == "dangling" for branch in branches for key, _ in branch["ends"]
    )
    return {
        **base,
        "ok": True,
        "main_len_mm": main_len,
        "main_ends": [vinfo(a)["pad"], vinfo(b)["pad"]],
        "branches": branches,
        "branch_count": len(branches),
        "stub_max_mm": stub_max,
        "farthest": farthest,
        "dangling": dangling,
        "tree_vertices": len(comp),
        "tree_edges": len(edge_ids),
    }


def _end_text(end) -> str:
    if end["kind"] == "pad":
        return f"焊盘 {end['label']}（层 {end['layer']}）"
    return f"悬空走线端（层 {end['layer']} @ ({end['x']:.2f},{end['y']:.2f})mm）"


# --------------------------------------------------------------------------- #
# R-022 stub / branch topology


def _topology_targets(routing):
    targets = []
    hs = routing.get("high_speed") or {}
    for net in sorted((hs.get("nets") or {}), key=natural_key):
        spec = hs["nets"][net]
        if spec.get("max_stub_mm") is None and spec.get("topology") is None:
            continue
        targets.append(
            {
                "label": f"高速网 {net}",
                "net": net,
                "max_stub_mm": spec.get("max_stub_mm"),
                "topology": spec.get("topology"),
                "where": f"routing.high_speed.nets[{net}]",
            }
        )
    for index, spec in enumerate(routing.get("diff_pairs") or []):
        if spec.get("max_stub_mm") is None and spec.get("topology") is None:
            continue
        name = spec.get("name") or f"{spec['p']}/{spec['n']}"
        for role, net in (("P", spec["p"]), ("N", spec["n"])):
            targets.append(
                {
                    "label": f"差分对 {name} 的 {role} 网 {net}",
                    "net": net,
                    "max_stub_mm": spec.get("max_stub_mm"),
                    "topology": spec.get("topology"),
                    "where": f"routing.diff_pairs[{index}]",
                }
            )
    return targets


def topology_configured(params) -> bool:
    routing = (params or {}).get("routing")
    if not isinstance(routing, dict):
        return False
    return bool(_topology_targets(routing))


def rule_routing_topology(facts, params=None):
    """R-022: dangling stubs / off-main-path branches longer than declared limit,
    or violation of a declared point_to_point topology."""
    routing = (params or {}).get("routing") or {}
    hits, unknowns = [], []
    ctx = _Geo(facts)
    for target in _topology_targets(routing):
        label, net = target["label"], target["net"]
        tracks = ctx.by_net.get(net) or []
        if not tracks:
            unknowns.append(
                {
                    "missing": f"{label} 在 PCB 几何中没有走线，桩线/分支拓扑未判定",
                    "how_to_get": "确认该网络已布线，或核对 routing 中的网络名",
                }
            )
            continue
        topo, _, _ = build_net_topology(ctx, net)
        result = analyze_topology(topo)
        if not result["ok"]:
            reason = result["reason"]
            if reason == "components":
                detail = f"铜层分成 {result['components']} 个连通部分（开路或仅鼠线连接）"
            elif reason == "cycle":
                detail = "走线存在环路或并行路径，不是树拓扑"
            else:
                detail = f"焊盘终端少于 2 个（{result['terminal_count']} 个）"
            unknowns.append(
                {
                    "missing": f"{label}：{detail}，桩线/分支拓扑未判定",
                    "how_to_get": "先解决该网络的连通/拓扑问题（参见 R-018）后重新运行 review",
                }
            )
            continue

        issues = ctx.net_issues(net)
        channel = "deterministic" if not issues else "inferred"
        prefix = "" if channel == "deterministic" else (
            "待验证（几何不完备：" + "；".join(sorted(set(issues)))[:80] + "）："
        )
        topo_evidence = {
            "source": _source(facts),
            "locator": (
                f"网络 {net} 走线拓扑：{len(tracks)} 段，{result['terminal_count']} 个焊盘终端"
                f"（{'、'.join(result['terminals'])}），主路径 {result['main_len_mm']:.3f}mm"
                f"（{result['main_ends'][0]} ↔ {result['main_ends'][1]}），分支 {result['branch_count']} 个，"
                f"最长桩线 {result['stub_max_mm']:.3f}mm"
            ),
            "excerpt": (
                f"TOPO net={net} terminals={result['terminal_count']} main={result['main_len_mm']:.3f}mm "
                f"branches={result['branch_count']} stub_max={result['stub_max_mm']:.3f}mm "
                f"dangling={str(result['dangling']).lower()}"
            ),
        }

        if target["topology"] == "point_to_point":
            bad_terminals = result["terminal_count"] != 2
            bad_branches = result["branch_count"] > 0
            if bad_terminals or bad_branches:
                parts = []
                if bad_terminals:
                    parts.append(
                        f"{result['terminal_count']} 个焊盘终端（{'、'.join(result['terminals'])}）"
                    )
                if bad_branches:
                    far = result["farthest"]
                    parts.append(
                        f"{result['branch_count']} 个分支（最长 {result['stub_max_mm']:.3f}mm，"
                        f"自 ({far['attach']['x']:.2f},{far['attach']['y']:.2f})mm 延伸至 {_end_text(far['end'])}）"
                    )
                hits.append(
                    _hit(
                        "R-022", "FC-G07", "P1", channel,
                        f"{prefix}{label} 声明拓扑 point_to_point，但实际为 " + "，".join(parts)
                        + f"；主路径 {result['main_len_mm']:.3f}mm（{result['main_ends'][0]} ↔ {result['main_ends'][1]}）",
                        "高速网不是点到点（存在多余终端、T 型分支或悬空桩线）时，分支端会形成反射/残桩，破坏信号完整性。",
                        "把拓扑改为点到点（移除多余分支/过孔过渡），或按实际拓扑修正 routing 中的 topology 声明。",
                        [
                            topo_evidence,
                            _param_evidence(
                                params, f"{target['where']}.topology（{label}）", "topology=point_to_point"
                            ),
                        ],
                    )
                )

        limit = target["max_stub_mm"]
        if limit is not None and result["stub_max_mm"] > float(limit) + LEN_EPS:
            far = result["farthest"]
            hits.append(
                _hit(
                    "R-022", "FC-G07", "P1", channel,
                    f"{prefix}{label} 存在超过声明 max_stub_mm={float(limit):g}mm 的桩线/分支：最长 "
                    f"{result['stub_max_mm']:.3f}mm，自主路径（{result['main_ends'][0]} ↔ {result['main_ends'][1]}，"
                    f"{result['main_len_mm']:.3f}mm）上的 ({far['attach']['x']:.2f},{far['attach']['y']:.2f})mm 处"
                    f"延伸至 {_end_text(far['end'])}（共 {result['branch_count']} 个分支）",
                    "桩线/分支在高速网中形成开路残桩与阻抗不连续，产生反射与谐振；悬空铜端还会成为辐射源。",
                    "移除桩线或把分支改为点到点；悬空走线端直接删掉，分支长度收敛到声明阈值内后复检。",
                    [
                        topo_evidence,
                        _param_evidence(
                            params,
                            f"{target['where']}.max_stub_mm（{label}）",
                            f"max_stub_mm={float(limit):g}",
                        ),
                    ],
                )
            )
    return hits, unknowns


# --------------------------------------------------------------------------- #
# R-023 matched-length groups


def length_groups_configured(params) -> bool:
    routing = (params or {}).get("routing")
    if not isinstance(routing, dict):
        return False
    return isinstance(routing.get("length_groups"), list) and bool(routing.get("length_groups"))


def rule_length_group(facts, params=None):
    """R-023: max - min routed length inside a declared group <= max_delta_mm."""
    routing = (params or {}).get("routing") or {}
    groups = routing.get("length_groups") or []
    hits, unknowns = [], []
    ctx = _Geo(facts)
    for index, group in enumerate(groups):
        name = group.get("name") or f"group[{index}]"
        nets = list(group["nets"])
        limit = float(group["max_delta_mm"])
        where = f"routing.length_groups[{index}]"
        stats = {}
        missing = []
        for net in nets:
            item = _net_stats(ctx, net)
            if not item["tracks"]:
                missing.append(net)
                continue
            stats[net] = item
        if missing:
            unknowns.append(
                {
                    "missing": f"等长组 {name} 的网络 {', '.join(missing)} 在 PCB 几何中没有走线，组内等长未判定",
                    "how_to_get": "确认这些网络已布线，或核对 routing.length_groups 中的网络名",
                }
            )
            continue
        issues = []
        for net in nets:
            issues.extend(ctx.net_issues(net))
        channel = "deterministic" if not issues else "inferred"
        prefix = "" if channel == "deterministic" else (
            "待验证（几何不完备：" + "；".join(sorted(set(issues)))[:80] + "）："
        )
        ordered = sorted(nets, key=lambda n: (stats[n]["len"], natural_key(n)))
        shortest, longest = ordered[0], ordered[-1]
        len_short, len_long = stats[shortest]["len"], stats[longest]["len"]
        delta = len_long - len_short
        if delta > limit + LEN_EPS:
            detail = "、".join(f"{n} {stats[n]['len']:.3f}mm" for n in ordered)
            hits.append(
                _hit(
                    "R-023", "FC-G08", "P1", channel,
                    f"{prefix}等长组 {name} 内走线长度差 {delta:.3f}mm 超过声明 max_delta_mm={limit:g}mm："
                    f"最长 {longest} {len_long:.3f}mm，最短 {shortest} {len_short:.3f}mm"
                    f"（共 {len(nets)} 个网络，按走线中心线长度，不含过孔垂直段）",
                    "组内长度不一致会引入通道间时序偏斜，并行总线/时钟组可能建立/保持余量不足或眼图恶化。",
                    "对较短网络做等长绕线或调整布局，使组内长度差收敛到声明阈值内后复检；若阈值本身不合理则修正声明。",
                    [
                        _track_evidence(facts, stats[longest]),
                        _track_evidence(facts, stats[shortest]),
                        _param_evidence(
                            params,
                            f"{where}.max_delta_mm（{name}）",
                            f"max_delta_mm={limit:g}；组内长度：{detail}",
                        ),
                    ],
                )
            )
    return hits, unknowns


__all__ = [
    "build_net_topology",
    "analyze_topology",
    "rule_routing_topology",
    "rule_length_group",
    "topology_configured",
    "length_groups_configured",
]
