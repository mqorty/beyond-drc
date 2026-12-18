"""Offline copper connectivity and polygon/region boolean helpers.

Works on the geometry dict produced by ``bdrc.geometry.extract_geometry``.

Model
-----
Copper primitives on the same net that touch on a shared layer are connected:
- pad       : axis-aligned rectangle at board coordinates (through-hole pads span
              all layers; SMD pads only on their component side)
- track     : segment with width (capsule)
- via       : circle; through vias (viaType NORMAL/missing) span all layers
- pour fill : filled region (outer ring + holes, even-odd) or stroked polyline
              with width, from POURED fill geometry

Connectivity is computed with Union-Find per net. Datasets that cannot be fully
represented (unparsed pour fill, via with unknown layer span, pad without
geometry) mark the affected net as ``unknown`` so rules emit an unknown instead
of a false open/short conclusion.
"""
from __future__ import annotations

import heapq
import math
from collections import defaultdict

EPS = 1e-6


# --------------------------------------------------------------------------- #
# Basic geometry helpers
# --------------------------------------------------------------------------- #

def point_in_rings(rings, x, y):
    """Even-odd point-in-region test across all rings (outer + holes)."""
    inside = False
    for ring in rings or []:
        count = len(ring)
        if count < 2:
            continue
        j = count - 1
        for i in range(count):
            xi, yi = ring[i]
            xj, yj = ring[j]
            if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi):
                inside = not inside
            j = i
    return inside


def point_segment_distance(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-18:
        return math.hypot(px - x1, py - y1)
    t = ((px - x1) * dx + (py - y1) * dy) / length_sq
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def segments_intersect(a, b, c, d, eps=1e-9):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    # collinear / touching endpoints handled by distance check in callers;
    # treat exact endpoint contact as intersection for connectivity.
    for o, p, q, r in ((o1, a, b, c), (o2, a, b, d), (o3, c, d, a), (o4, c, d, b)):
        if abs(o) <= eps:
            if (
                min(p[0], q[0]) - eps <= r[0] <= max(p[0], q[0]) + eps
                and min(p[1], q[1]) - eps <= r[1] <= max(p[1], q[1]) + eps
            ):
                return True
    return False


def segment_segment_distance(a, b, c, d):
    if segments_intersect(a, b, c, d):
        return 0.0
    return min(
        point_segment_distance(a[0], a[1], c[0], c[1], d[0], d[1]),
        point_segment_distance(b[0], b[1], c[0], c[1], d[0], d[1]),
        point_segment_distance(c[0], c[1], a[0], a[1], b[0], b[1]),
        point_segment_distance(d[0], d[1], a[0], a[1], b[0], b[1]),
    )


def point_rect_distance(px, py, cx, cy, hw, hh):
    dx = max(abs(px - cx) - hw, 0.0)
    dy = max(abs(py - cy) - hh, 0.0)
    return math.hypot(dx, dy)


def segment_rect_distance(x1, y1, x2, y2, cx, cy, hw, hh):
    """Minimum distance between a segment and an axis-aligned rectangle.

    Handles the case where the rectangle edge (not its corners) is closest to
    an interior point of the segment, which endpoint-only distances miss.
    """
    rx0, rx1 = cx - hw, cx + hw
    ry0, ry1 = cy - hh, cy + hh
    if rx0 - EPS <= x1 <= rx1 + EPS and ry0 - EPS <= y1 <= ry1 + EPS:
        return 0.0
    if rx0 - EPS <= x2 <= rx1 + EPS and ry0 - EPS <= y2 <= ry1 + EPS:
        return 0.0
    corners = [(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1)]
    distances = []
    for i in range(4):
        a = corners[i]
        b = corners[(i + 1) % 4]
        edge_dist = segment_segment_distance((x1, y1), (x2, y2), a, b)
        if edge_dist <= EPS:
            return 0.0
        distances.append(edge_dist)
    return min(distances)


def rects_overlap(a, b, eps=EPS):
    return (
        abs(a["cx"] - b["cx"]) <= a["hw"] + b["hw"] + eps
        and abs(a["cy"] - b["cy"]) <= a["hh"] + b["hh"] + eps
    )


def point_in_rect(px, py, cx, cy, hw, hh, eps=EPS):
    return abs(px - cx) <= hw + eps and abs(py - cy) <= hh + eps


def _ring_segments(rings):
    for ring in rings or []:
        count = len(ring)
        if count < 2:
            continue
        for i in range(count):
            yield ring[i], ring[(i + 1) % count]


def point_rings_touch_circle(x, y, radius, rings):
    if point_in_rings(rings, x, y):
        return True
    for a, b in _ring_segments(rings):
        if point_segment_distance(x, y, a[0], a[1], b[0], b[1]) <= radius + EPS:
            return True
    return False


def segment_rings_touch(x1, y1, x2, y2, half_width, rings):
    if point_in_rings(rings, x1, y1) or point_in_rings(rings, x2, y2):
        return True
    a = (x1, y1)
    b = (x2, y2)
    for p, q in _ring_segments(rings):
        if segment_segment_distance(a, b, p, q) <= half_width + EPS:
            return True
    return False


def rect_rings_touch(cx, cy, hw, hh, rings):
    corners = [
        (cx - hw, cy - hh), (cx + hw, cy - hh),
        (cx + hw, cy + hh), (cx - hw, cy + hh),
    ]
    for corner in corners:
        if point_in_rings(rings, corner[0], corner[1]):
            return True
    for px, py in ((cx, cy),):
        if point_in_rings(rings, px, py):
            return True
    for p, q in _ring_segments(rings):
        if point_in_rect(p[0], p[1], cx, cy, hw, hh):
            return True
        if point_in_rect(q[0], q[1], cx, cy, hw, hh):
            return True
        for i in range(4):
            if segment_segment_distance(corners[i], corners[(i + 1) % 4], p, q) <= EPS:
                return True
    return False


def rings_touch(rings_a, rings_b):
    for p, q in _ring_segments(rings_a):
        # vertex of A inside B or edge intersection
        if point_in_rings(rings_b, p[0], p[1]):
            return True
        for r, s in _ring_segments(rings_b):
            if segment_segment_distance(p, q, r, s) <= EPS:
                return True
    for p, q in _ring_segments(rings_b):
        if point_in_rings(rings_a, p[0], p[1]):
            return True
    return False


# --------------------------------------------------------------------------- #
# Copper graph
# --------------------------------------------------------------------------- #

class UnionFind:
    def __init__(self):
        self.parent = {}

    def add(self, item):
        self.parent.setdefault(item, item)

    def find(self, item):
        root = item
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[item] != root:
            self.parent[item], item = root, self.parent[item]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _point_in_ring(ring, x, y):
    inside = False
    count = len(ring)
    if count < 3:
        return False
    j = count - 1
    for i in range(count):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi):
            inside = not inside
        j = i
    return inside


def _ring_area(ring):
    total = 0.0
    count = len(ring)
    for i in range(count):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % count]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def split_region_rings(rings):
    """Split POURED rings into independent copper islands with their holes.

    Even-odd parity alone tells whether a point is copper, but multiple outer
    rings in one fill may be disconnected islands. This groups each outer
    ring (containment depth even) with the odd-depth holes directly inside it.
    """
    cleaned = [list(ring) for ring in rings or [] if len(ring) >= 3]
    if not cleaned:
        return []
    contained_by = []
    for i, ring in enumerate(cleaned):
        probe = ring[0]
        containers = []
        for j, other in enumerate(cleaned):
            if i == j:
                continue
            if _point_in_ring(other, probe[0], probe[1]):
                containers.append(j)
        contained_by.append(containers)
    groups = {}
    for i, ring in enumerate(cleaned):
        depth = len(contained_by[i])
        if depth % 2 == 0:
            groups[i] = [ring]
    for i, ring in enumerate(cleaned):
        if len(contained_by[i]) % 2 == 0:
            continue
        candidates = [j for j in contained_by[i] if j in groups]
        if candidates:
            owner = min(candidates, key=lambda j: _ring_area(cleaned[j]))
            groups[owner].append(ring)
        else:
            # orphan hole: keep it as its own region so the copper is not silently dropped
            groups[i] = [ring]
    return [groups[key] for key in sorted(groups)]


class CopperGraph:
    def __init__(self):
        self.nodes = {}
        self.representative = {}
        self.edges = defaultdict(list)  # net -> [(a, b)]
        self.uf = UnionFind()
        self.unknown_nets = defaultdict(list)
        self.pad_nodes = {}  # (designator, pad) -> node id
        self.net_pad_nodes = defaultdict(list)  # net -> [node id]
        self.net_nodes = defaultdict(list)

    # -- basic queries ------------------------------------------------------ #
    def component_of(self, node_id):
        if node_id is None or node_id not in self.nodes:
            return None
        return self.uf.find(node_id)

    def connected(self, node_a, node_b):
        if node_a is None or node_b is None:
            return False
        if node_a not in self.nodes or node_b not in self.nodes:
            return False
        return self.uf.find(node_a) == self.uf.find(node_b)

    def pad_node(self, designator, pad):
        return self.pad_nodes.get((str(designator), str(pad)))

    def node_component(self, node_id):
        return self.nodes[node_id]

    def net_unknown_reasons(self, net):
        return list(self.unknown_nets.get(net, []))

    def net_summary(self, net, expected_pads=None):
        """Return pad/copper connectivity summary for one net."""
        node_ids = self.net_nodes.get(net, [])
        pad_ids = self.net_pad_nodes.get(net, [])
        unknown = list(self.unknown_nets.get(net, []))
        # Expected pads from netlist facts that have no geometry pad node
        if expected_pads:
            missing = []
            known_pairs = {
                (str(self.nodes[nid]["designator"]), str(self.nodes[nid]["pad"])) for nid in pad_ids
            }
            for entry in expected_pads:
                pair = (str(entry.get("designator")), str(entry.get("pad")))
                if pair not in known_pairs:
                    missing.append(f"{pair[0]}.{pair[1]}")
            if missing:
                unknown.append("缺少焊盘几何坐标：" + ", ".join(sorted(missing)))
        groups = defaultdict(list)
        for nid in pad_ids:
            groups[self.uf.find(nid)].append(nid)
        group_sizes = defaultdict(int)
        for nid in node_ids:
            group_sizes[self.uf.find(nid)] += 1
        pads_out = []
        node_types = {self.nodes[nid]["type"] for nid in node_ids}
        has_pour = bool(node_types & {"pour", "pour_stroke"})
        has_via = "via" in node_types
        approx_pad = any(self.nodes[nid].get("approx_pad") for nid in pad_ids)
        unknown_list = sorted(set(unknown))
        exact_simple = (
            not has_pour and not has_via and not approx_pad and not unknown_list
        )
        for nid in pad_ids:
            node = self.nodes[nid]
            pads_out.append({
                "designator": node["designator"],
                "pad": node["pad"],
                "pin": node.get("pin"),
                "x_mm": node.get("cx"),
                "y_mm": node.get("cy"),
            })
        return {
            "pads": pads_out,
            "pad_count": len(pad_ids),
            "connected_groups": len(groups),
            "groups": [
                sorted(
                    f"{self.nodes[nid]['designator']}.{self.nodes[nid]['pad']} ({self.nodes[nid].get('pin') or '?'})"
                    for nid in ids
                )
                for _, ids in sorted(groups.items(), key=lambda kv: -len(kv[1]))
            ],
            "open_pads": [
                {"designator": self.nodes[nid]["designator"], "pad": self.nodes[nid]["pad"]}
                for nid in pad_ids
                if group_sizes[self.uf.find(nid)] == 1 and len(pad_ids) > 1
            ],
            "unknown": unknown_list,
            "node_count": len(node_ids),
            "has_pour": has_pour,
            "has_via": has_via,
            "exact_simple": exact_simple,
        }

    # -- weighted shortest paths (order checks) ------------------------------ #
    def _adjacency_for(self, net):
        adjacency = defaultdict(dict)
        for a, b in self.edges.get(net, []):
            pa = self.representative[a]
            pb = self.representative[b]
            weight = math.hypot(pa[0] - pb[0], pa[1] - pb[1])
            if weight < adjacency[a].get(b, float("inf")):
                adjacency[a][b] = weight
                adjacency[b][a] = weight
        return adjacency

    def shortest_distances(self, net, source_node):
        if source_node is None or source_node not in self.nodes:
            return None
        adjacency = self._adjacency_for(net)
        distances = {source_node: 0.0}
        heap = [(0.0, source_node)]
        while heap:
            dist, node = heapq.heappop(heap)
            if dist > distances.get(node, float("inf")) + 1e-12:
                continue
            for nxt, weight in adjacency.get(node, {}).items():
                candidate = dist + weight
                if candidate + 1e-12 < distances.get(nxt, float("inf")):
                    distances[nxt] = candidate
                    heapq.heappush(heap, (candidate, nxt))
        return distances

    def net_has_pour(self, net):
        return any(self.nodes[nid]["type"] in ("pour", "pour_stroke") for nid in self.net_nodes.get(net, []))

    def net_is_branching(self, net):
        """True when the copper graph for net has a junction (degree > 2).

        A simple series path (pads + track segments + vias) has max degree 2;
        a T-branch/junction has a node with three or more neighbours, so
        shortest-path entry ordering is not a valid model.
        """
        degree = defaultdict(int)
        for a, b in self.edges.get(net, []):
            degree[a] += 1
            degree[b] += 1
        return any(value > 2 for value in degree.values())


def _bbox(node):
    kind = node["type"]
    if kind == "pad":
        return (node["cx"] - node["hw"], node["cy"] - node["hh"],
                node["cx"] + node["hw"], node["cy"] + node["hh"])
    if kind == "track":
        half = node["width"] / 2.0
        return (min(node["x1"], node["x2"]) - half, min(node["y1"], node["y2"]) - half,
                max(node["x1"], node["x2"]) + half, max(node["y1"], node["y2"]) + half)
    if kind == "via":
        return (node["x"] - node["r"], node["y"] - node["r"],
                node["x"] + node["r"], node["y"] + node["r"])
    if kind == "pour":
        xs, ys = [], []
        for ring in node["rings"]:
            for x, y in ring:
                xs.append(x)
                ys.append(y)
        if not xs:
            return (0.0, 0.0, 0.0, 0.0)
        return (min(xs), min(ys), max(xs), max(ys))
    if kind == "pour_stroke":
        xs, ys = [], []
        half = node["width"] / 2.0
        for seg in node["segments"]:
            xs += [seg[0], seg[2]]
            ys += [seg[1], seg[3]]
        if not xs:
            return (0.0, 0.0, 0.0, 0.0)
        return (min(xs) - half, min(ys) - half, max(xs) + half, max(ys) + half)
    return (0.0, 0.0, 0.0, 0.0)


def _bbox_gap(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    dx = max(bx0 - ax1, ax0 - bx1, 0.0)
    dy = max(by0 - ay1, ay0 - by1, 0.0)
    return math.hypot(dx, dy)


def _nodes_touch(a, b):
    ta, tb = a["type"], b["type"]
    if ta == "pour" and tb == "pour":
        return rings_touch(a["rings"], b["rings"])
    if ta == "pour" and tb == "pour_stroke":
        return _pour_stroke_touches_rings(b, a["rings"])
    if ta == "pour_stroke" and tb == "pour":
        return _pour_stroke_touches_rings(a, b["rings"])
    if ta == "pour_stroke" and tb == "pour_stroke":
        for sa in a["segments"]:
            for sb in b["segments"]:
                if segment_segment_distance((sa[0], sa[1]), (sa[2], sa[3]),
                                            (sb[0], sb[1]), (sb[2], sb[3])) <= (a["width"] + b["width"]) / 2.0 + EPS:
                    return True
        return False
    if ta == "pour":
        return _pour_touches(b, a["rings"])
    if tb == "pour":
        return _pour_touches(a, b["rings"])
    if ta == "pour_stroke":
        return _pour_stroke_touches_shape(a, b)
    if tb == "pour_stroke":
        return _pour_stroke_touches_shape(b, a)

    # simple shapes
    if ta == "pad" and tb == "pad":
        return rects_overlap(a, b)
    if ta == "pad" and tb == "track":
        return segment_rect_distance(b["x1"], b["y1"], b["x2"], b["y2"],
                                     a["cx"], a["cy"], a["hw"], a["hh"]) <= b["width"] / 2.0 + EPS
    if ta == "track" and tb == "pad":
        return _nodes_touch(b, a)
    if ta == "pad" and tb == "via":
        return point_rect_distance(b["x"], b["y"], a["cx"], a["cy"], a["hw"], a["hh"]) <= b["r"] + EPS
    if ta == "via" and tb == "pad":
        return _nodes_touch(b, a)
    if ta == "track" and tb == "track":
        return segment_segment_distance((a["x1"], a["y1"]), (a["x2"], a["y2"]),
                                        (b["x1"], b["y1"]), (b["x2"], b["y2"])) <= (a["width"] + b["width"]) / 2.0 + EPS
    if ta == "track" and tb == "via":
        return point_segment_distance(b["x"], b["y"], a["x1"], a["y1"], a["x2"], a["y2"]) <= b["r"] + a["width"] / 2.0 + EPS
    if ta == "via" and tb == "track":
        return _nodes_touch(b, a)
    if ta == "via" and tb == "via":
        return math.hypot(a["x"] - b["x"], a["y"] - b["y"]) <= a["r"] + b["r"] + EPS
    return False


def _pour_touches(shape, rings):
    kind = shape["type"]
    if kind == "pad":
        return rect_rings_touch(shape["cx"], shape["cy"], shape["hw"], shape["hh"], rings)
    if kind == "track":
        return segment_rings_touch(shape["x1"], shape["y1"], shape["x2"], shape["y2"],
                                   shape["width"] / 2.0, rings)
    if kind == "via":
        return point_rings_touch_circle(shape["x"], shape["y"], shape["r"], rings)
    return False


def _pour_stroke_touches_rings(stroke, rings):
    half = stroke["width"] / 2.0
    for seg in stroke["segments"]:
        if segment_rings_touch(seg[0], seg[1], seg[2], seg[3], half, rings):
            return True
    return False


def _pour_stroke_touches_shape(stroke, shape):
    kind = shape["type"]
    half = stroke["width"] / 2.0
    if kind == "pad":
        for seg in stroke["segments"]:
            if segment_rect_distance(seg[0], seg[1], seg[2], seg[3],
                                     shape["cx"], shape["cy"], shape["hw"], shape["hh"]) <= half + EPS:
                return True
        return False
    if kind == "track":
        for seg in stroke["segments"]:
            if segment_segment_distance((seg[0], seg[1]), (seg[2], seg[3]),
                                        (shape["x1"], shape["y1"]), (shape["x2"], shape["y2"])) <= half + shape["width"] / 2.0 + EPS:
                return True
        return False
    if kind == "via":
        for seg in stroke["segments"]:
            if point_segment_distance(shape["x"], shape["y"], seg[0], seg[1], seg[2], seg[3]) <= half + shape["r"] + EPS:
                return True
        return False
    return False


def build_copper_graph(geometry):
    """Build and return a CopperGraph from geometry facts."""
    graph = CopperGraph()
    geometry = geometry or {}
    pads = geometry.get("pads") or {}
    tracks = geometry.get("tracks") or []
    vias = geometry.get("vias") or []
    pours = geometry.get("pours") or []

    def add_node(node, rep):
        nid = len(graph.nodes)
        node["id"] = nid
        graph.nodes[nid] = node
        graph.representative[nid] = rep
        graph.uf.add(nid)
        graph.net_nodes[node["net"]].append(nid)
        return nid

    layers_seen = [layer for layer in (geometry.get("layers_seen") or []) if layer is not None]
    unsupported_layers = sorted({layer for layer in layers_seen if layer not in (1, 2)})
    for item in geometry.get("duplicate_pads") or []:
        if isinstance(item, dict) and item.get("net"):
            graph.unknown_nets[item["net"]].append(
                f"位号 {item.get('designator')}.{item.get('pad')} 存在多个同号物理焊盘，焊盘映射不唯一"
            )
    for item in geometry.get("incomplete_pads") or []:
        if isinstance(item, dict) and item.get("net"):
            graph.unknown_nets[item["net"]].append(
                f"焊盘 {item.get('designator')}.{item.get('pad')} 几何不完整：{item.get('reason') or '尺寸/坐标缺失'}"
            )
    for item in geometry.get("unparsed_primitives") or []:
        if isinstance(item, dict) and item.get("net"):
            graph.unknown_nets[item["net"]].append(
                f"{item.get('type') or '图元'} 未完整解析：{item.get('reason') or '属性缺失'}"
            )

    if unsupported_layers:
        reason = f"工程包含未标定层 {unsupported_layers}（当前仅支持双层 1/2）"
        for pour in pours:
            if pour.get("net"):
                graph.unknown_nets[pour["net"]].append(reason)
        for track in tracks:
            if track.get("net"):
                graph.unknown_nets[track["net"]].append(reason)
        for via in vias:
            if via.get("net"):
                graph.unknown_nets[via["net"]].append(reason)
        for pad_group in pads.values():
            for pad in pad_group.values():
                if pad.get("net"):
                    graph.unknown_nets[pad["net"]].append(reason)

    # pads
    for designator in sorted(pads):
        for pad_num, pad in sorted((pads[designator] or {}).items()):
            net = pad.get("net")
            if not net:
                continue
            if pad.get("plated") is False and (pad.get("hole") or pad.get("through")):
                graph.unknown_nets[net].append(
                    f"焊盘 {designator}.{pad_num} 为非金属化孔但带网络，无法按铜层连接判定"
                )
                continue
            layers = pad.get("layers")
            if layers is None:
                layers = [1, 2] if pad.get("through") else [pad.get("layer", 1)]
            rotation = pad.get("rotation_deg")
            shape = pad.get("shape")
            approx_pad = (
                (rotation is not None and abs(float(rotation) % 90.0) > 1e-6)
                or (shape is None or str(shape).upper() not in ("RECT",))
                or float(pad.get("width_mm") or 0) <= 0
                or float(pad.get("height_mm") or 0) <= 0
            )
            node = {
                "type": "pad", "net": net, "designator": designator, "pad": str(pad_num),
                "pin": pad.get("pin"),
                "cx": float(pad.get("x_mm", 0)), "cy": float(pad.get("y_mm", 0)),
                "hw": float(pad.get("width_mm") or 0) / 2.0,
                "hh": float(pad.get("height_mm") or 0) / 2.0,
                "layers": set(layers),
                "approx_pad": approx_pad,
            }
            nid = add_node(node, (node["cx"], node["cy"]))
            graph.pad_nodes[(designator, str(pad_num))] = nid
            graph.net_pad_nodes[net].append(nid)

    # tracks
    for track in tracks:
        net = track.get("net")
        layer = track.get("layer")
        if not net or layer is None:
            continue
        node = {
            "type": "track", "net": net, "layers": {layer},
            "x1": float(track.get("x1_mm", 0)), "y1": float(track.get("y1_mm", 0)),
            "x2": float(track.get("x2_mm", 0)), "y2": float(track.get("y2_mm", 0)),
            "width": float(track.get("width_mm") or 0),
        }
        add_node(node, ((node["x1"] + node["x2"]) / 2.0, (node["y1"] + node["y2"]) / 2.0))

    # vias (through unless a non-NORMAL type is recorded)
    for via in vias:
        net = via.get("net")
        if not net:
            continue
        x, y = float(via.get("x_mm", 0)), float(via.get("y_mm", 0))
        radius = float(via.get("diameter_mm") or via.get("hole_mm") or 0) / 2.0
        via_type = via.get("via_type")
        if via_type not in (None, "NORMAL"):
            graph.unknown_nets[net].append(
                f"过孔 ({x},{y})mm 类型 {via_type} 的层跨度未定义"
            )
        node = {
            "type": "via", "net": net, "x": x, "y": y, "r": radius,
            "layers": None,  # None = all layers (through-hole)
            "via_type": via_type,
        }
        add_node(node, (x, y))

    # pours
    for pour in pours:
        net = pour.get("net")
        layer = pour.get("layer")
        if not net or layer is None:
            continue
        label = pour.get("name") or "POUR"
        if "fills" in pour:
            fills = pour.get("fills")
            if fills is None:
                graph.unknown_nets[net].append(f"覆铜 {label} 缺少可解析的 POURED 填充几何")
                continue
        else:
            # legacy geometry without POURED: use boundary polygon as region
            polygons = pour.get("polygons")
            if not polygons:
                graph.unknown_nets[net].append(f"覆铜 {label} 缺少边界/填充几何")
                continue
            fills = [{"fill": True, "polygons": polygons, "strokes": [], "width_mm": 0.0}]
        for fill in fills:
            if fill.get("fill"):
                rings = fill.get("polygons") or []
                if not rings:
                    continue
                for region in split_region_rings(rings):
                    xs = [pt[0] for pt in region[0]]
                    ys = [pt[1] for pt in region[0]]
                    rep = (sum(xs) / len(xs), sum(ys) / len(ys))
                    node = {
                        "type": "pour", "net": net, "layers": {layer},
                        "rings": region, "name": label,
                    }
                    add_node(node, rep)
            else:
                width = float(fill.get("width_mm") or 0)
                polylines = fill.get("strokes") or []
                if width <= 0 or not polylines:
                    continue
                for polyline in polylines:
                    segments = []
                    for i in range(len(polyline) - 1):
                        segments.append((
                            polyline[i][0], polyline[i][1],
                            polyline[i + 1][0], polyline[i + 1][1],
                        ))
                    if not segments:
                        continue
                    node = {
                        "type": "pour_stroke", "net": net, "layers": {layer},
                        "segments": segments, "width": width, "name": label,
                    }
                    seg0 = segments[0]
                    add_node(node, ((seg0[0] + seg0[2]) / 2.0, (seg0[1] + seg0[3]) / 2.0))

    # pair-wise touch per net/layer (with bbox rejection)
    net_groups = defaultdict(list)
    for nid, node in graph.nodes.items():
        net_groups[node["net"]].append(nid)
    for net, node_ids in net_groups.items():
        layer_buckets = defaultdict(list)
        for nid in node_ids:
            node = graph.nodes[nid]
            layers = node["layers"]
            if layers is None:  # through via: include in every layer present in this net
                candidate_layers = set()
                for other in node_ids:
                    other_layers = graph.nodes[other]["layers"]
                    if other_layers is not None:
                        candidate_layers |= other_layers
                layers = candidate_layers or {1, 2}
            for layer in layers:
                layer_buckets[layer].append(nid)
        for layer, bucket in layer_buckets.items():
            # de-duplicate through vias that appear in multiple layer buckets
            seen = set()
            bucket = [nid for nid in bucket if not (nid in seen or seen.add(nid))]
            bboxes = {nid: _bbox(graph.nodes[nid]) for nid in bucket}
            for i in range(len(bucket)):
                a = bucket[i]
                for j in range(i + 1, len(bucket)):
                    b = bucket[j]
                    if _bbox_gap(bboxes[a], bboxes[b]) > 0.05:
                        continue
                    if _nodes_touch(graph.nodes[a], graph.nodes[b]):
                        graph.edges[net].append((a, b))
                        graph.uf.union(a, b)
    return graph


def get_copper_graph(facts):
    """Lazily build and cache the copper graph inside facts."""
    graph = facts.get("_copper_graph")
    if graph is None:
        graph = build_copper_graph(facts.get("geometry") or {})
        facts["_copper_graph"] = graph
    return graph


def region_intersects_rect(rings, rect):
    """Does a filled region (outer ring + holes, even-odd) intersect an AABB rect?"""
    x0, y0, x1, y1 = rect
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for corner in corners:
        if point_in_rings(rings, corner[0], corner[1]):
            return True
    for p, q in _ring_segments(rings):
        if x0 - EPS <= p[0] <= x1 + EPS and y0 - EPS <= p[1] <= y1 + EPS:
            return True
        if x0 - EPS <= q[0] <= x1 + EPS and y0 - EPS <= q[1] <= y1 + EPS:
            return True
        for i in range(4):
            if segment_segment_distance(corners[i], corners[(i + 1) % 4], p, q) <= EPS:
                return True
    return False
