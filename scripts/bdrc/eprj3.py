"""Turn an .eprj3 project folder into deterministic facts.

Sources (v0.2):
- the ``.eprj3`` index file (project name, boards, sheets, pcbs);
- ``pcb/*.epcb2`` (component placement, pad nets, device/symbol metadata).

Every value in the output is read from the project files; nothing is guessed.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .geometry import extract_geometry
from .records import RecordError, read_documents


class ProjectError(ValueError):
    """Raised when the project cannot be read as an .eprj3 folder project."""


@dataclass
class Project:
    root: Path
    index: Path
    name: str
    boards: list = field(default_factory=list)
    sheets: list = field(default_factory=list)
    pcbs: list = field(default_factory=list)


_NAT_RE = re.compile(r"(\d+)")


def natural_key(text: str):
    """Sort key so that C2 < C10 and pad 2 < pad 10."""
    parts = _NAT_RE.split(str(text))
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts if p != "")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_index(path: Path) -> Path:
    path = Path(path)
    if path.is_dir():
        candidates = sorted(path.glob("*.eprj3"))
        if len(candidates) != 1:
            raise ProjectError(
                f"{path}: expected exactly one .eprj3 index file, found {len(candidates)}"
            )
        return candidates[0]
    if path.suffix == ".eprj3" and path.is_file():
        return path
    raise ProjectError(f"{path}: not an .eprj3 folder project or index file")


def load_project(path) -> Project:
    index = _resolve_index(Path(path))
    root = index.parent
    try:
        meta = json.loads(index.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProjectError(f"{index}: index is not valid JSON ({exc.msg})") from exc

    profile = meta.get("profile") or {}
    boards = [
        {"uuid": uuid, "title": info.get("title", "")}
        for uuid, info in (profile.get("boards") or {}).items()
    ]

    schematic_names = {
        uuid: info.get("name", "")
        for uuid, info in (profile.get("schematics") or {}).items()
    }
    sheets = []
    for uuid, info in (profile.get("sheets") or {}).items():
        sch_name = schematic_names.get(info.get("schematic_uuid", ""), "")
        rel = Path("sch") / sch_name / f"{info.get('title', '')}.esch2"
        sheets.append(
            {
                "uuid": uuid,
                "title": info.get("title", ""),
                "schematic": sch_name,
                "path": rel.as_posix(),
                "exists": (root / rel).is_file(),
            }
        )

    pcbs = []
    for uuid, info in (profile.get("pcbs") or {}).items():
        rel = Path("pcb") / f"{info.get('title', '')}.epcb2"
        pcbs.append(
            {
                "uuid": uuid,
                "title": info.get("title", ""),
                "path": rel.as_posix(),
                "exists": (root / rel).is_file(),
            }
        )

    return Project(
        root=root,
        index=index,
        name=str(meta.get("name") or index.stem),
        boards=boards,
        sheets=sheets,
        pcbs=pcbs,
    )


def project_files(project: Project) -> dict:
    """Relative path -> sha256 for every source file known to the project."""
    files = {project.index.name: _sha256(project.index)}
    for entry in project.sheets + project.pcbs:
        path = project.root / entry["path"]
        if path.is_file():
            files[entry["path"]] = _sha256(path)
    if project.sheets:
        cfg = project.root / "sch" / project.sheets[0]["schematic"] / (
            project.sheets[0]["schematic"] + ".ecfg"
        )
        if cfg.is_file():
            rel = cfg.relative_to(project.root).as_posix()
            files[rel] = _sha256(cfg)
    return dict(sorted(files.items()))


def _attr_map(items) -> dict:
    """parentId -> {key: value}; later (larger) tickets win."""
    latest = {}
    for item in items:
        if item.record.get("type") != "ATTR":
            continue
        parent = item.attrs.get("parentId")
        key = item.attrs.get("key")
        if parent is None or key is None:
            continue
        ticket = item.record.get("ticket", 0)
        slot = (parent, key)
        if slot not in latest or ticket >= latest[slot][0]:
            latest[slot] = (ticket, item.attrs.get("value"))
    result = defaultdict(dict)
    for (parent, key), (_, value) in latest.items():
        result[parent][key] = value
    return result


def _symbol_pin_tables(docs) -> dict:
    """symbol uuid -> {pin number: {name, type}}."""
    tables = {}
    for doc in docs:
        if doc.doc_type != "SYMBOL":
            continue
        attrs = _attr_map(doc.items)
        table = {}
        for item in doc.items:
            if item.record.get("type") != "PIN":
                continue
            pin_attrs = attrs.get(item.record.get("id"), {})
            number = pin_attrs.get("Pin Number")
            if number is None:
                continue
            table[str(number)] = {
                "name": pin_attrs.get("Pin Name"),
                "type": pin_attrs.get("Pin Type"),
            }
        tables[doc.uuid] = table
    return tables


def _device_table(docs) -> dict:
    """device uuid -> {title, attributes}."""
    table = {}
    for doc in docs:
        if doc.doc_type != "DEVICE":
            continue
        meta = {}
        for item in doc.items:
            if item.record.get("type") == "META":
                meta = item.attrs
                break
        table[doc.uuid] = {
            "title": meta.get("title"),
            "attributes": meta.get("attributes") or {},
        }
    return table


_LAYERS = {1: "top", 2: "bottom"}


def extract_pcb_facts(path: Path, source: str) -> dict:
    """Read one .epcb2 file into components and a pad-level netlist."""
    docs = read_documents(path)
    pcb_docs = [doc for doc in docs if doc.doc_type == "PCB"]
    if not pcb_docs:
        raise ProjectError(f"{source}: no PCB document found")

    symbols = _symbol_pin_tables(docs)
    devices = _device_table(docs)

    comp_data = {}
    nets = defaultdict(list)
    ignored_components = 0
    unresolved_pins = 0
    extra_pads = 0
    ignored_padnet = 0
    invalid_padnet = 0
    missing_padnet = 0
    orphan_padnet = 0
    pad_rows = 0

    for doc in pcb_docs:
        attrs = _attr_map(doc.items)

        placed = {}
        for item in doc.items:
            if item.record.get("type") != "COMPONENT":
                continue
            cid = item.record.get("id")
            if not item.attrs:
                ignored_components += 1
                continue
            placed[cid] = {
                "x": item.attrs.get("x"),
                "y": item.attrs.get("y"),
                "angle": item.attrs.get("angle"),
                "layer": _LAYERS.get(item.attrs.get("layerId"), item.attrs.get("layerId")),
                "instance": item.attrs.get("attrs") or {},
            }

        for cid, placement in placed.items():
            a = attrs.get(cid, {})
            designator = a.get("Designator")
            if not designator:
                ignored_components += 1
                continue
            device = devices.get(a.get("Device"), {})
            device_attrs = device.get("attributes") or {}
            instance = placement.get("instance") or {}
            symbol_uuid = device_attrs.get("Symbol")
            if instance.get("Value") is not None:
                value = instance.get("Value")
                value_source = "pcb_instance"
            elif device_attrs.get("Value") is not None:
                value = device_attrs.get("Value")
                value_source = "device_default"
            else:
                value = None
                value_source = None
            comp_data[cid] = {
                "designator": designator,
                "device": device.get("title"),
                "manufacturer_part": instance.get("Manufacturer Part")
                or device_attrs.get("Manufacturer Part"),
                "supplier_part": instance.get("Supplier Part") or device_attrs.get("Supplier Part"),
                "value": value,
                "value_source": value_source,
                "symbol": symbol_uuid,
                "footprint": a.get("Footprint"),
                "placement": {
                    "x": placement.get("x"),
                    "y": placement.get("y"),
                    "angle": placement.get("angle"),
                    "layer": placement.get("layer"),
                },
                "pins": [],
            }

        for item in doc.items:
            if item.record.get("type") != "PAD_NET":
                continue
            try:
                key = json.loads(item.record.get("id", "null"))
            except (TypeError, json.JSONDecodeError):
                key = None
            if not isinstance(key, list) or len(key) < 3 or not isinstance(key[1], str):
                invalid_padnet += 1
                continue
            cid = key[1]
            raw_pad = key[2]
            pad = "" if raw_pad is None else str(raw_pad).strip()
            if not pad:
                # PAD_NET rows keyed without a pad number are primitive-level
                # history entries; they carry no pad/net mapping.
                ignored_padnet += 1
                continue
            comp = comp_data.get(cid)
            if comp is None:
                orphan_padnet += 1
                continue
            pad_rows += 1
            if "padNet" not in item.attrs:
                missing_padnet += 1
                net = ""
                net_known = False
            else:
                raw_net = item.attrs.get("padNet")
                net = raw_net if isinstance(raw_net, str) else ("" if raw_net is None else str(raw_net))
                net_known = True
            pin_def = symbols.get(comp["symbol"], {}).get(pad)
            if pin_def is None:
                if net:
                    unresolved_pins += 1
                else:
                    extra_pads += 1
                pin_def = {"name": None, "type": None}
            entry = {
                "designator": comp["designator"],
                "pad": pad,
                "pin": pin_def.get("name"),
                "type": pin_def.get("type"),
                "net": net,
                "net_known": net_known,
            }
            comp["pins"].append(entry)
            if net:
                nets[net].append({k: entry[k] for k in ("designator", "pad", "pin", "type")})

    components_out = sorted(comp_data.values(), key=lambda c: natural_key(c["designator"]))
    for comp in components_out:
        comp["pins"].sort(key=lambda p: natural_key(p["pad"]))

    nets_out = {}
    for name in sorted(nets):
        nets_out[name] = sorted(
            nets[name], key=lambda p: (natural_key(p["designator"]), natural_key(p["pad"]))
        )

    return {
        "components": components_out,
        "nets": nets_out,
        "stats": {
            "sources": [source],
            "components": len(components_out),
            "pad_rows": pad_rows,
            "connected_pads": sum(len(v) for v in nets_out.values()),
            "unconnected_pads": sum(
                1 for c in components_out for p in c["pins"] if not p["net"]
            ),
            "nets": len(nets_out),
            "ignored_component_records": ignored_components,
            "ignored_padnet_records": ignored_padnet,
            "invalid_padnet_records": invalid_padnet,
            "missing_padnet_fields": missing_padnet,
            "orphan_padnet_records": orphan_padnet,
            "unresolved_pins": unresolved_pins,
            "extra_pads": extra_pads,
        },
    }


def extract_schematic_overrides(path: Path) -> dict:
    """designator -> instance attribute overrides stored on schematic pages.

    In EasyEDA Pro folder projects the PCB file can embed library-default
    DEVICE attributes while the schematic page carries the real instance
    ``Value`` (e.g. 10k vs library default 1k). Only non-null values are kept.
    """
    result = {}
    for doc in read_documents(path):
        if doc.doc_type != "SCH_PAGE":
            continue
        attrs = _attr_map(doc.items)
        for item in doc.items:
            if item.record.get("type") != "COMPONENT":
                continue
            a = attrs.get(item.record.get("id"), {})
            designator = a.get("Designator")
            if not designator:
                continue
            slot = result.setdefault(designator, {})
            for key, dest in (
                ("Value", "value"),
                ("Manufacturer Part", "manufacturer_part"),
                ("Supplier Part", "supplier_part"),
            ):
                if a.get(key) is not None:
                    slot[dest] = a[key]
    return result


def build_facts(project_path) -> dict:
    """Return {"project": ..., "components": [...], "nets": {...}}."""
    project = load_project(project_path)
    files = project_files(project)

    override_records = {}
    parsed_sheets = 0
    missing_sheets = []
    for sheet in project.sheets:
        sheet_path = project.root / sheet["path"]
        if not sheet_path.is_file():
            missing_sheets.append(sheet["path"])
            continue
        parsed_sheets += 1
        for designator, attr in extract_schematic_overrides(sheet_path).items():
            slot = override_records.setdefault(designator, {})
            for key, value in attr.items():
                slot.setdefault(key, []).append((sheet["path"], value))

    overrides = {}
    value_conflicts = []
    for designator in sorted(override_records):
        for key in sorted(override_records[designator]):
            records = override_records[designator][key]
            unique = {json.dumps(value, ensure_ascii=False, sort_keys=True) for _, value in records}
            if len(unique) == 1:
                overrides.setdefault(designator, {})[key] = records[0][1]
            else:
                value_conflicts.append(
                    {
                        "designator": designator,
                        "field": key,
                        "values": [{"source": source, "value": value} for source, value in records],
                    }
                )

    components = []
    nets = defaultdict(dict)
    stats = defaultdict(int)
    pcb_sources = []

    pcb_entries = [p for p in project.pcbs if (project.root / p["path"]).is_file()]
    if not pcb_entries:
        raise ProjectError(f"{project.root}: no PCB file found for this project")

    parts = []
    for entry in pcb_entries:
        part = extract_pcb_facts(project.root / entry["path"], entry["path"])
        if part["components"]:
            parts.append((entry, part))
    if not parts:
        raise ProjectError(f"{project.root}: no populated PCB board found")
    if len(parts) > 1:
        titles = ", ".join(entry["title"] for entry, _ in parts)
        raise ProjectError(
            f"{project.root}: {len(parts)} non-empty PCB boards ({titles}); "
            "multiple populated boards are not supported in one review"
        )

    for entry, part in parts:
        pcb_sources.append(entry["path"])
        for comp in part["components"]:
            if comp["designator"] in {c["designator"] for c in components}:
                raise ProjectError(f"duplicate designator {comp['designator']} across PCB files")
            components.append(comp)
        for net, pins in part["nets"].items():
            nets[net].update({(p["designator"], p["pad"]): p for p in pins})
        for key, value in part["stats"].items():
            if key != "sources":
                stats[key] += value

    components.sort(key=lambda c: natural_key(c["designator"]))
    overrides_applied = 0
    for comp in components:
        attr = overrides.get(comp["designator"]) or {}
        if attr.get("value") is not None:
            comp["value"] = attr["value"]
            comp["value_source"] = "schematic_instance"
            overrides_applied += 1
        for key in ("manufacturer_part", "supplier_part"):
            if attr.get(key):
                comp[key] = attr[key]
    nets_out = {
        name: sorted(
            pins.values(), key=lambda p: (natural_key(p["designator"]), natural_key(p["pad"]))
        )
        for name, pins in sorted(nets.items())
    }

    project_facts = {
        "name": project.name,
        "index_file": project.index.name,
        "boards": project.boards,
        "sheets": project.sheets,
        "pcbs": project.pcbs,
        "pcb_files": pcb_sources,
        "files": files,
        "stats": {
            "components": len(components),
            "nets": len(nets_out),
            "connected_pads": stats.get("connected_pads", 0),
            "unconnected_pads": stats.get("unconnected_pads", 0),
            "pad_rows": stats.get("pad_rows", 0),
            "ignored_component_records": stats.get("ignored_component_records", 0),
            "ignored_padnet_records": stats.get("ignored_padnet_records", 0),
            "invalid_padnet_records": stats.get("invalid_padnet_records", 0),
            "missing_padnet_fields": stats.get("missing_padnet_fields", 0),
            "orphan_padnet_records": stats.get("orphan_padnet_records", 0),
            "unresolved_pins": stats.get("unresolved_pins", 0),
            "extra_pads": stats.get("extra_pads", 0),
            "schematic_value_overrides": overrides_applied,
            "value_conflicts": len(value_conflicts),
            "sheets_declared": len(project.sheets),
            "sheets_parsed": parsed_sheets,
            "missing_sheets": len(missing_sheets),
        },
        "value_conflicts": value_conflicts,
        "missing_sheets": missing_sheets,
    }

    geometry = extract_geometry(
        [project.root / rel for rel in pcb_sources], components, nets_out
    )
    return {"project": project_facts, "components": components, "nets": nets_out, "geometry": geometry}


def write_facts(facts: dict, out_dir) -> list:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "project.json": facts["project"],
        "components.json": facts["components"],
        "nets.json": facts["nets"],
        "geometry.json": facts.get("geometry") or {},
    }
    written = []
    for name, data in payload.items():
        target = out / name
        target.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        written.append(target)
    return written
