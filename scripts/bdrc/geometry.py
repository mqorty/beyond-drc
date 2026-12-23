"""Offline PCB geometry extraction (pad centres, tracks, vias, pours).

Units in .epcb2 geometry are mil; distances are converted to mm (1 mil = 0.0254 mm).
Only pad centre points and simple primitives are extracted in this version;
pad-outline boolean geometry is intentionally left for a later phase.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict

from .records import read_documents

MIL_TO_MM = 0.0254


def _rotate(lx, ly, angle):
    rad = math.radians(angle or 0)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    return lx * cos_a - ly * sin_a, lx * sin_a + ly * cos_a


def _footprint_pads(docs):
    table = {}
    for doc in docs:
        if doc.doc_type != "FOOTPRINT":
            continue
        pads = []
        for item in doc.items:
            if item.record.get("type") != "PAD":
                continue
            attrs = item.attrs
            num = str(attrs.get("num", "")).strip()
            if not num:
                continue
            default = attrs.get("defaultPad") or {}
            pads.append(
                {
                    "num": num,
                    "x": float(attrs.get("centerX") or 0),
                    "y": float(attrs.get("centerY") or 0),
                    "shape": default.get("padType"),
                    "width": default.get("width"),
                    "height": default.get("height"),
                    "hole": attrs.get("hole"),
                    "plated": attrs.get("plated"),
                }
            )
        table[doc.uuid] = pads
    return table




def _mm(value):
    return round(float(value) * MIL_TO_MM, 4)


def parse_pour_path(path):
    """Parse a POUR boundary path into polygons in mm.

    Supports [["R", x, y, w, h...]] rectangles and flat point rings
    [x, y, "L", x, y, ...]. Returns None when a ring cannot be parsed so
    callers can degrade to an unknown instead of guessing geometry.
    """
    if not isinstance(path, list) or not path:
        return None
    polygons = []
    for ring in path:
        if not isinstance(ring, list) or not ring:
            return None
        if isinstance(ring[0], str):
            if ring[0].upper() != "R" or len(ring) < 5:
                return None
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in ring[1:5]):
                return None
            x, y, w, h = [float(v) for v in ring[1:5]]
            x0, x1 = sorted([_mm(x), _mm(x + w)])
            y0, y1 = sorted([_mm(y), _mm(y + h)])
            polygons.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
            continue
        points = []
        index = 0
        while index < len(ring):
            value = ring[index]
            if isinstance(value, str):
                if value.upper() != "L":
                    return None
                index += 1
                continue
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                return None
            if index + 1 >= len(ring):
                return None
            nxt = ring[index + 1]
            if isinstance(nxt, str) or not isinstance(nxt, (int, float)) or isinstance(nxt, bool):
                return None
            points.append((_mm(value), _mm(nxt)))
            index += 2
        if len(points) < 3:
            return None
        polygons.append(points)
    return polygons


POURED_UNIT_MM = 0.254  # POURED paths store 0.01 inch units (10 mil); other records use mil


def _poured_mm(value):
    return round(float(value) * POURED_UNIT_MM, 4)


ARC_SAGITTA_MM = 0.01  # target maximum chord sagitta error for sampled arcs


def _arc_points(x0, y0, x1, y1, sweep_deg, sagitta_units=None):
    """Sample a circular arc from (x0,y0) to (x1,y1) with signed sweep (CCW positive).

    Sampling step is adaptive: at most 15 degrees, and smaller when needed to
    keep the chord sagitta under ``ARC_SAGITTA_MM`` (coordinates here are in
    POURED path units, 0.254 mm each).
    """
    dx, dy = x1 - x0, y1 - y0
    chord = math.hypot(dx, dy)
    sweep = float(sweep_deg)
    if chord <= 1e-9 or abs(sweep) <= 1e-9:
        return [(x1, y1)]
    half = math.radians(abs(sweep)) / 2.0
    sin_half = math.sin(half)
    if sin_half <= 1e-9:
        return [(x1, y1)]
    radius = chord / (2.0 * sin_half)
    mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    nx, ny = -dy / chord, dx / chord  # left normal of chord
    dist = chord / (2.0 * math.tan(half)) if math.tan(half) != 0 else 0.0
    sign = 1.0 if sweep > 0 else -1.0
    cx = mx + sign * nx * dist
    cy = my + sign * ny * dist
    start_angle = math.atan2(y0 - cy, x0 - cx)
    total = math.radians(sweep)
    tol = sagitta_units if sagitta_units is not None else ARC_SAGITTA_MM / POURED_UNIT_MM
    max_step_deg = 15.0
    if radius > tol > 0:
        adaptive_deg = math.degrees(2.0 * math.acos(max(-1.0, min(1.0, 1.0 - tol / radius))))
        if adaptive_deg > 0:
            max_step_deg = min(max_step_deg, adaptive_deg)
    steps = max(2, int(math.ceil(abs(sweep) / max_step_deg)))
    points = []
    for step in range(1, steps + 1):
        angle = start_angle + total * step / steps
        points.append((
            round(cx + radius * math.cos(angle), 4),
            round(cy + radius * math.sin(angle), 4),
        ))
    return points


def parse_poured_ring(path):
    """Parse one POURED fill ring with 'L' and 'ARC' commands into mm points.

    Grammar observed in .epcb2: [x, y, "L", x, y, ..., "ARC", sweep_deg, x, y, ...].
    ARCs are sampled to polylines (<=15 deg per chord, error bounded by sagitta).
    Returns None when the ring uses unsupported commands or is malformed.
    """
    if not isinstance(path, list) or len(path) < 4:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in path[:2]):
        return None
    cx, cy = float(path[0]), float(path[1])
    points = [(_poured_mm(cx), _poured_mm(cy))]
    index = 2
    count = len(path)
    while index < count:
        token = path[index]
        if token == "L":
            index += 1
            moved = False
            while index + 1 < count and isinstance(path[index], (int, float)) and isinstance(path[index + 1], (int, float)):
                if isinstance(path[index], bool) or isinstance(path[index + 1], bool):
                    return None
                nx, ny = float(path[index]), float(path[index + 1])
                points.append((_poured_mm(nx), _poured_mm(ny)))
                cx, cy = nx, ny
                index += 2
                moved = True
            if not moved:
                return None
        elif token == "ARC":
            index += 1
            if index + 2 >= count:
                return None
            sweep = path[index]
            ex, ey = path[index + 1], path[index + 2]
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (sweep, ex, ey)):
                return None
            for px, py in _arc_points(cx, cy, float(ex), float(ey), float(sweep)):
                points.append((_poured_mm(px), _poured_mm(py)))
            cx, cy = float(ex), float(ey)
            index += 3
        else:
            return None
    if len(points) < 2:
        return None
    return points


def parse_poured_fills(pour_fill):
    """Parse POURED.pourFill -> list of regions, each {'polygons': [outer, holes...]}."""
    if not isinstance(pour_fill, list) or not pour_fill:
        return None
    fills = []
    for fill in pour_fill:
        if not isinstance(fill, dict):
            return None
        rings_in = fill.get("path")
        if not isinstance(rings_in, list) or not rings_in:
            return None
        rings = []
        for ring in rings_in:
            parsed = parse_poured_ring(ring)
            if parsed is None:
                return None
            rings.append(parsed)
        is_fill = bool(fill.get("fill", True))
        width_mm = round(max(float(fill.get("strokeWidth") or 0), 0.0) * POURED_UNIT_MM, 4)
        if is_fill:
            if any(len(ring) < 3 for ring in rings):
                return None
            fills.append({"fill": True, "polygons": rings, "strokes": [], "width_mm": width_mm})
        else:
            fills.append({"fill": False, "polygons": [], "strokes": rings, "width_mm": width_mm})
    return fills


def extract_geometry(paths, components, nets):
    """Return geometry dict for the PCB files.

    pads: designator -> pad number -> {x_mm, y_mm, net, width_mm, height_mm, layer}
    tracks: [{net, layer, x1_mm, y1_mm, x2_mm, y2_mm, width_mm}]
    vias: [{net, x_mm, y_mm, diameter_mm, hole_mm}]
    """
    pad_net = defaultdict(dict)
    for net, pins in (nets or {}).items():
        for pin in pins:
            pad_net[pin["designator"]][str(pin["pad"])] = net
    placement = {c["designator"]: c.get("placement") or {} for c in components or []}
    pin_names = {}
    for comp in components or []:
        for pin in comp.get("pins", []):
            if pin.get("pad") is not None:
                pin_names[(comp["designator"], str(pin["pad"]))] = pin.get("pin")
    pad_by_designator = defaultdict(dict)
    tracks, vias, pours = [], [], []
    errors = []
    duplicate_pads = []
    incomplete_pads = []
    unparsed_primitives = []
    layers_seen = set()
    for path in paths:
        docs = read_documents(path)
        footprints = _footprint_pads(docs)
        for doc in docs:
            if doc.doc_type != "PCB":
                continue
            attrs = defaultdict(dict)
            comps = {}
            poured_map = {}
            for item in doc.items:
                if item.record.get("type") == "POURED":
                    raw_id = item.record.get("id")
                    pour_id = None
                    if isinstance(raw_id, str) and raw_id.startswith("["):
                        try:
                            parsed_id = json.loads(raw_id)
                        except json.JSONDecodeError:
                            parsed_id = None
                        if isinstance(parsed_id, list) and len(parsed_id) >= 2 and parsed_id[0] == "POURED":
                            pour_id = parsed_id[1]
                    elif isinstance(raw_id, str):
                        pour_id = raw_id
                    if pour_id:
                        poured_map[pour_id] = item
            for item in doc.items:
                rtype = item.record.get("type")
                if rtype == "ATTR" and item.attrs.get("parentId"):
                    attrs[item.attrs["parentId"]][item.attrs.get("key")] = item.attrs.get("value")
                elif rtype == "COMPONENT":
                    comps[item.record.get("id")] = item.attrs
                elif rtype == "LINE" and "netName" in item.attrs:
                    a = item.attrs
                    net_name = a.get("netName")
                    required = ("layerId", "startX", "startY", "endX", "endY")
                    if any(a.get(k) is None for k in required):
                        unparsed_primitives.append({
                            "type": "LINE", "net": net_name,
                            "reason": "线段缺少坐标或层属性，未纳入铜图",
                        })
                        continue
                    if a.get("layerId") is not None:
                        layers_seen.add(a.get("layerId"))
                    try:
                        track = {
                            "net": net_name,
                            "layer": a.get("layerId"),
                            "x1_mm": round(float(a.get("startX")) * MIL_TO_MM, 4),
                            "y1_mm": round(float(a.get("startY")) * MIL_TO_MM, 4),
                            "x2_mm": round(float(a.get("endX")) * MIL_TO_MM, 4),
                            "y2_mm": round(float(a.get("endY")) * MIL_TO_MM, 4),
                            "width_mm": round(float(a.get("width") or 0) * MIL_TO_MM, 4),
                        }
                        if item.record.get("id") is not None:
                            track["primitive_id"] = str(item.record.get("id"))
                    except (TypeError, ValueError):
                        unparsed_primitives.append({
                            "type": "LINE", "net": net_name, "reason": "线段数值属性无法解析",
                        })
                        continue
                    tracks.append(track)
                elif rtype == "VIA" and "netName" in item.attrs:
                    a = item.attrs
                    net_name = a.get("netName")
                    if any(a.get(k) is None for k in ("centerX", "centerY")):
                        unparsed_primitives.append({
                            "type": "VIA", "net": net_name,
                            "reason": "过孔缺少中心坐标，未纳入铜图",
                        })
                        continue
                    try:
                        via = {
                            "net": net_name,
                            "x_mm": round(float(a.get("centerX")) * MIL_TO_MM, 4),
                            "y_mm": round(float(a.get("centerY")) * MIL_TO_MM, 4),
                            "diameter_mm": round(float(a.get("viaDiameter") or 0) * MIL_TO_MM, 4),
                            "hole_mm": round(float(a.get("holeDiameter") or 0) * MIL_TO_MM, 4),
                            "via_type": a.get("viaType"),
                        }
                    except (TypeError, ValueError):
                        unparsed_primitives.append({
                            "type": "VIA", "net": net_name, "reason": "过孔数值属性无法解析",
                        })
                        continue
                    vias.append(via)
                elif rtype == "POUR":
                    a = item.attrs or {}
                    if not a or a.get("layerId") is None:
                        # Attribute-less POUR rows are legacy/history records with no geometry.
                        continue
                    if a.get("layerId") is not None:
                        layers_seen.add(a.get("layerId"))
                    polygons = parse_pour_path(a.get("path"))
                    if polygons is None:
                        errors.append(f"POUR {a.get('name') or item.record.get('id')}: 边界路径无法解析")
                    fill_source = poured_map.get(item.record.get("id"))
                    fills = None
                    if fill_source is not None:
                        fills = parse_poured_fills(fill_source.attrs.get("pourFill"))
                        if fills is None:
                            errors.append(
                                f"POUR {a.get('name') or item.record.get('id')}: POURED 填充路径无法解析"
                            )
                    if polygons is None or (fill_source is not None and fills is None):
                        unparsed_primitives.append({
                            "type": "POUR", "net": a.get("netName"),
                            "reason": f"覆铜 {a.get('name') or item.record.get('id')} 边界/填充路径无法完整解析",
                        })
                    pours.append({
                        "net": a.get("netName"),
                        "layer": a.get("layerId"),
                        "name": a.get("name"),
                        "polygons": polygons,
                        "fills": fills,
                    })
            for cid, a in comps.items():
                designator = attrs.get(cid, {}).get("Designator")
                if not designator:
                    continue
                fp_uuid = attrs.get(cid, {}).get("Footprint")
                if fp_uuid is None:
                    continue
                place = placement.get(designator) or {}
                raw_cx = a.get("x", place.get("x"))
                raw_cy = a.get("y", place.get("y"))
                if raw_cx is None or raw_cy is None:
                    for pad in footprints.get(fp_uuid, []):
                        incomplete_pads.append({
                            "designator": designator, "pad": pad["num"],
                            "net": pad_net.get(designator, {}).get(pad["num"]),
                            "reason": "器件 PCB 坐标缺失，未生成焊盘几何",
                        })
                    continue
                try:
                    cx = float(raw_cx)
                    cy = float(raw_cy)
                    angle = float(a.get("angle", place.get("angle") or 0))
                except (TypeError, ValueError):
                    for pad in footprints.get(fp_uuid, []):
                        incomplete_pads.append({
                            "designator": designator, "pad": pad["num"],
                            "net": pad_net.get(designator, {}).get(pad["num"]),
                            "reason": "器件坐标或角度无法解析，未生成焊盘几何",
                        })
                    continue
                layer_id = a.get("layerId", 1)
                if layer_id is not None:
                    layers_seen.add(layer_id)
                for pad in footprints.get(fp_uuid, []):
                    # Calibrated against lceda-pro 4.1.128:
                    #   top:    center + R(angle) * (local_x, local_y)
                    #   bottom: center + R(angle) * (local_x, -local_y)
                    # Verified with Q1 (SOT-23, asymmetric 3-pin) on both
                    # layers at 0/90/180/270 degrees (8 samples, 2026-12-23);
                    # a bottom footprint is mirrored about its local X axis
                    # before rotation.  Symmetric 2-pin passives are unchanged.
                    local_x, local_y = pad["x"], pad["y"]
                    if layer_id == 2:
                        local_y = -local_y
                    rx, ry = _rotate(local_x, local_y, angle)
                    hole = pad.get("hole")
                    plated = pad.get("plated")
                    through = bool(hole) and plated is not False
                    nominal_w = float(pad["width"] or 0) * MIL_TO_MM
                    nominal_h = float(pad["height"] or 0) * MIL_TO_MM
                    rad = math.radians(angle or 0)
                    cos_a, sin_a = abs(math.cos(rad)), abs(math.sin(rad))
                    # axial bounding box of the rotated rectangular pad; exact
                    # for 90/180/270 degrees, conservative bbox for other angles
                    box_w = nominal_w * cos_a + nominal_h * sin_a
                    box_h = nominal_w * sin_a + nominal_h * cos_a
                    net = pad_net.get(designator, {}).get(pad["num"])
                    if nominal_w <= 0 or nominal_h <= 0:
                        incomplete_pads.append({
                            "designator": designator, "pad": pad["num"], "net": net,
                            "reason": "封装焊盘宽/高缺失或为 0",
                        })
                    if pad["num"] in pad_by_designator[designator]:
                        duplicate_pads.append({
                            "designator": designator, "pad": pad["num"], "net": net,
                        })
                    pad_by_designator[designator][pad["num"]] = {
                        "x_mm": round((cx + rx) * MIL_TO_MM, 4),
                        "y_mm": round((cy + ry) * MIL_TO_MM, 4),
                        "net": net,
                        "pin": pin_names.get((designator, pad["num"])),
                        "shape": pad["shape"],
                        "width_mm": round(box_w, 4),
                        "height_mm": round(box_h, 4),
                        "nominal_width_mm": round(nominal_w, 4),
                        "nominal_height_mm": round(nominal_h, 4),
                        "rotation_deg": round(angle or 0, 4),
                        "layer": layer_id,
                        "layers": ([1, 2] if through else ([layer_id] if plated is not False or not hole else [])),
                        "through": through,
                        "hole": bool(hole),
                        "plated": plated,
                    }
    return {
        "units": "mm",
        "transform": "top: center + rot(angle)*local; bottom: center + rot(angle)*(local_x, -local_y) (calibrated with lceda-pro 4.1.128 Q1 8 samples); pad rects are rotated axial bounding boxes",
        "pads": {k: dict(sorted(v.items())) for k, v in sorted(pad_by_designator.items())},
        "tracks": tracks,
        "vias": vias,
        "pours": pours,
        "poured_unit_mm": POURED_UNIT_MM,
        "arc_sagitta_mm": ARC_SAGITTA_MM,
        "layers_seen": sorted(layers_seen),
        "duplicate_pads": duplicate_pads,
        "incomplete_pads": incomplete_pads,
        "unparsed_primitives": unparsed_primitives,
        "geometry_complete": not (errors or duplicate_pads or incomplete_pads or unparsed_primitives),
        "errors": errors,
    }
