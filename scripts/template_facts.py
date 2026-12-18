#!/usr/bin/env python3
"""Generate unconfirmed params / datasheet templates from project facts.

Usage:
    python scripts/template_facts.py <project> --out out/templates

The templates only contain candidates read from the project (designators,
MPNs, pin names, nets, geometries). Every electrical value and provenance
field is left empty on purpose: the Agent must ask the user to confirm and
fill them, never treat the template as verified data.

Outputs:
    params.template.json             (valid params skeleton + _candidates)
    datasheet_facts.template.json    (schema_version 2, facts=[] + _candidates)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import ProjectError, build_facts  # noqa: E402
from bdrc.io_guard import ensure_output_safe  # noqa: E402
from bdrc.rules import is_ground_net, is_supply_pin  # noqa: E402

_DATASHEET_HINTS = [
    "pin.abs_max_voltage",
    "pin.max_offset_from_supply",
    "pin.clamp_model",
    "pin.injection_current_max",
    "pin.power_off_tolerant",
    "regulator.output_current_max",
    "tvs.vrwm",
    "tvs.clamping_voltage",
    "fuse.rated_voltage",
    "fuse.breaking_capacity",
    "fuse.trip_time",
]


def build_templates(facts: dict) -> tuple[dict, dict]:
    components = facts.get("components") or []
    nets = facts.get("nets") or {}
    supply_nets = sorted({
        pin.get("net") for c in components for pin in c.get("pins", [])
        if pin.get("net") and is_supply_pin(pin.get("pin")) and not is_ground_net(pin.get("net"))
    })
    signal_nets = sorted(n for n in nets if n not in supply_nets and not is_ground_net(n))
    pullup_candidates = []
    for comp in components:
        if not str(comp.get("designator", "")).upper().startswith("R"):
            continue
        pin_nets = sorted({p.get("net") for p in comp.get("pins", []) if p.get("net")})
        if len(pin_nets) == 2:
            pullup_candidates.append({
                "resistor": comp["designator"], "value": comp.get("value"), "nets": pin_nets,
            })
    control_pins = []
    control_tokens = {
        "EN", "ENABLE", "RESET", "NRST", "RST", "MR", "CT", "PG", "PGOOD",
        "POK", "BOOT", "BOOT0", "FB", "ON", "OFF", "CS", "CE", "SS", "SHDN",
    }
    for comp in components:
        for pin in comp.get("pins", []):
            tokens = {part for part in re.split(r"[^A-Za-z0-9]+", str(pin.get("pin") or "").upper()) if part}
            if tokens & control_tokens:
                control_pins.append({
                    "ref": f"{comp['designator']}.{pin.get('pin') or pin.get('pad')}",
                    "designator": comp["designator"], "pad": str(pin.get("pad")),
                    "pin": pin.get("pin"), "net": pin.get("net"),
                })
    ic_candidates = []
    for comp in components:
        des = str(comp.get("designator") or "")
        if not des.upper().startswith(("U", "IC", "D", "F", "Q")):
            continue
        ic_candidates.append({
            "designator": des,
            "device": comp.get("device"),
            "mpn": comp.get("manufacturer_part"),
            "value": comp.get("value"),
            "pins": [
                {"pad": str(p.get("pad")), "pin": p.get("pin"), "net": p.get("net")}
                for p in comp.get("pins", [])
            ],
        })
    params = {
        "schema_version": 2,
        "_status": "unconfirmed_template",
        "_note": "由工程 facts 生成候选，不含任何经过确认的数值/手册事实；请用户逐项确认、删除 _status 后再用于 review（validate_params 会拒绝未确认模板）。",
        "_candidates": {
            "supply_nets": supply_nets,
            "signal_nets": signal_nets[:300],
            "signal_nets_total": len(signal_nets),
            "signal_nets_truncated": len(signal_nets) > 300,
            "pullup_candidates": pullup_candidates,
            "control_pins": control_pins,
            "active_components": ic_candidates[:200],
            "active_components_total": len(ic_candidates),
            "active_components_truncated": len(ic_candidates) > 200,
        },
        "pullups": [],
        "rails": {},
        "signals": {},
        "states": {},
        "roles": {},
        "injection_checks": [],
        "interlocks": [],
        "rc_models": [],
        "protection": [],
        "fuses": [],
        "timing": {},
        "sequence_requirements": [],
        "power_budget": {},
        "geometry": {},
    }
    datasheet = {
        "schema_version": 2,
        "_status": "unconfirmed_template",
        "_note": "facts 为空。请从器件手册逐条填写 value/unit/condition/kind 与 source{file,sha256,revision,page,quote}；缺失 kind 按 unspecified 处理，仅 kind=guaranteed 且条件可核验的事实才能支撑 P0。",
        "_property_hints": _DATASHEET_HINTS,
        "_candidates": ic_candidates,
        "facts": [],
    }
    return params, datasheet


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", help=".eprj3 folder or index file")
    parser.add_argument("--out", default="out/templates", help="output directory")
    args = parser.parse_args(argv)
    out = Path(args.out)
    try:
        ensure_output_safe(
            args.project, out, ("params.template.json", "datasheet_facts.template.json")
        )
        facts = build_facts(args.project)
    except (ProjectError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    params, datasheet = build_templates(facts)
    out.mkdir(parents=True, exist_ok=True)
    params_path = out / "params.template.json"
    ds_path = out / "datasheet_facts.template.json"
    params_path.write_text(json.dumps(params, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    ds_path.write_text(json.dumps(datasheet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({
        "ok": True,
        "out": out.as_posix(),
        "files": [params_path.name, ds_path.name],
        "candidates": {
            "supply_nets": len(params["_candidates"]["supply_nets"]),
            "signal_nets": len(params["_candidates"]["signal_nets"]),
            "control_pins": len(params["_candidates"]["control_pins"]),
            "active_components": len(params["_candidates"]["active_components"]),
        },
        "note": "模板未包含任何已确认电气数值，使用前必须由用户确认并填写。",
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
