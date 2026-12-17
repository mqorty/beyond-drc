"""Offline PCB geometry extraction (pad centres, tracks, vias, pours).

Units in .epcb2 geometry are mil; distances are converted to mm (1 mil = 0.0254 mm).
Only pad centre points and simple primitives are extracted in this version;
pad-outline boolean geometry is intentionally left for a later phase.
"""
from __future__ import annotations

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
    pad_by_designator = defaultdict(dict)
    tracks, vias, pours = [], [], []
    errors = []
    for path in paths:
        docs = read_documents(path)
        footprints = _footprint_pads(docs)
        for doc in docs:
            if doc.doc_type != "PCB":
                continue
            attrs = defaultdict(dict)
            comps = {}
            for item in doc.items:
                rtype = item.record.get("type")
                if rtype == "ATTR" and item.attrs.get("parentId"):
                    attrs[item.attrs["parentId"]][item.attrs.get("key")] = item.attrs.get("value")
                elif rtype == "COMPONENT":
                    comps[item.record.get("id")] = item.attrs
                elif rtype == "LINE" and "netName" in item.attrs:
                    a = item.attrs
                    tracks.append({
                        "net": a.get("netName"),
                        "layer": a.get("layerId"),
                        "x1_mm": round(float(a.get("startX", 0)) * MIL_TO_MM, 4),
                        "y1_mm": round(float(a.get("startY", 0)) * MIL_TO_MM, 4),
                        "x2_mm": round(float(a.get("endX", 0)) * MIL_TO_MM, 4),
                        "y2_mm": round(float(a.get("endY", 0)) * MIL_TO_MM, 4),
                        "width_mm": round(float(a.get("width", 0) or 0) * MIL_TO_MM, 4),
                    })
                elif rtype == "VIA" and "netName" in item.attrs:
                    a = item.attrs
                    vias.append({
                        "net": a.get("netName"),
                        "x_mm": round(float(a.get("centerX", 0)) * MIL_TO_MM, 4),
                        "y_mm": round(float(a.get("centerY", 0)) * MIL_TO_MM, 4),
                        "diameter_mm": round(float(a.get("viaDiameter", 0) or 0) * MIL_TO_MM, 4),
                        "hole_mm": round(float(a.get("holeDiameter", 0) or 0) * MIL_TO_MM, 4),
                        "via_type": a.get("viaType"),
                    })
                elif rtype == "POUR":
                    a = item.attrs or {}
                    if not a or a.get("layerId") is None:
                        # Attribute-less POUR rows are legacy/history records with no geometry.
                        continue
                    polygons = parse_pour_path(a.get("path"))
                    if polygons is None:
                        errors.append(f"POUR {a.get('name') or item.record.get('id')}: 边界路径无法解析")
                    pours.append({
                        "net": a.get("netName"),
                        "layer": a.get("layerId"),
                        "name": a.get("name"),
                        "polygons": polygons,
                    })
            for cid, a in comps.items():
                designator = attrs.get(cid, {}).get("Designator")
                if not designator:
                    continue
                fp_uuid = attrs.get(cid, {}).get("Footprint")
                if fp_uuid is None:
                    continue
                place = placement.get(designator) or {}
                cx = float(a.get("x", place.get("x") or 0))
                cy = float(a.get("y", place.get("y") or 0))
                angle = float(a.get("angle", place.get("angle") or 0))
                layer_id = a.get("layerId", 1)
                mirror = layer_id == 2
                for pad in footprints.get(fp_uuid, []):
                    lx, ly = pad["x"], pad["y"]
                    if mirror:
                        lx = -lx
                    rx, ry = _rotate(lx, ly, angle)
                    pad_by_designator[designator][pad["num"]] = {
                        "x_mm": round((cx + rx) * MIL_TO_MM, 4),
                        "y_mm": round((cy + ry) * MIL_TO_MM, 4),
                        "net": pad_net.get(designator, {}).get(pad["num"]),
                        "shape": pad["shape"],
                        "width_mm": round(float(pad["width"] or 0) * MIL_TO_MM, 4),
                        "height_mm": round(float(pad["height"] or 0) * MIL_TO_MM, 4),
                        "layer": layer_id,
                    }
    return {
        "units": "mm",
        "transform": "center + rot(angle) * local, bottom mirrored on x; pad centre distance only",
        "pads": {k: dict(sorted(v.items())) for k, v in sorted(pad_by_designator.items())},
        "tracks": tracks,
        "vias": vias,
        "pours": pours,
        "errors": errors,
    }
