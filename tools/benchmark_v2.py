#!/usr/bin/env python3
"""beyond-drc benchmark_v2: synthetic rule-level verification matrix.

Each case is built from explicit, hand-written facts (never from the code
under test) and carries a pre-declared expectation: violation finding
(rule/severity/channel), counterexample (no finding), or missing-fact
abstention (unknown). Run with ``--out`` to write JSON results.

Scope disclosure: these are synthetic in-memory facts that exercise rule
semantics and interval boundaries. They do NOT replace real-board DRC or
independent-blind testing; real-board evidence lives in docs/validation-boards.md,
docs/mutations.md and docs/blind-test.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.rules import (  # noqa: E402
    rule_abs_max_voltage,
    rule_backfeed_injection,
    rule_backfeed_path,
    rule_copper_open,
    rule_decap_distance,
    rule_fuse_protection,
    rule_power_budget,
    rule_power_sequence,
    rule_relative_supply_limit,
    rule_tvs_protection,
)


def comp(designator, pins, mpn=None, value=None):
    return {
        "designator": designator,
        "device": "PART",
        "manufacturer_part": mpn,
        "value": value,
        "value_source": "schematic_instance" if value else None,
        "pins": [
            {"pad": str(pad), "pin": pin, "net": net, "type": None, "net_known": True}
            for pad, pin, net in pins
        ],
    }


def ds(entries):
    facts = []
    for index, entry in enumerate(entries, 1):
        mpn, pin, prop, value, unit = entry[:5]
        condition = entry[5] if len(entry) > 5 else None
        fact = {
            "id": f"DS-{index:03d}", "mpn": mpn, "pin": pin, "property": prop,
            "value": value, "unit": unit, "kind": "guaranteed",
            "source": {"file": "bench.pdf", "sha256": "a" * 64, "revision": "A", "page": 1, "quote": "bench"},
        }
        if condition is not None:
            fact["condition"] = condition
        facts.append(fact)
    return {"path": "bench-facts.json", "sha256": "b" * 64, "schema_version": 2, "facts": facts}


def facts(components, nets=None, geo=None, datasheet=None):
    return {
        "project": {"pcb_files": ["pcb/PCB1.epcb2"]},
        "components": components,
        "nets": nets if nets is not None else {},
        "geometry": geo or {},
        "_datasheet": datasheet,
    }


def pad(x, y, net="N", w=1.0, h=1.0, layer=1):
    return {"x_mm": x, "y_mm": y, "net": net, "width_mm": w, "height_mm": h,
            "nominal_width_mm": w, "nominal_height_mm": h, "shape": "RECT",
            "rotation_deg": 0.0, "layer": layer, "layers": [layer],
            "through": False, "hole": False, "plated": True}


def track(x1, y1, x2, y2, net="N", layer=1, width=0.2):
    return {"net": net, "layer": layer, "x1_mm": x1, "y1_mm": y1,
            "x2_mm": x2, "y2_mm": y2, "width_mm": width}


BASIC_COMPONENTS = [
    comp("J1", [(1, "VBUS", "VBUS"), (2, "GND", "GND")]),
    comp("U2", [(1, "VBUS", "VBUS"), (8, "IN", "SIG")], mpn="V1"),
    comp("D1", [(1, "1", "VBUS"), (2, "2", "GND")], mpn="T1"),
]
BASIC_NETS = {"VBUS": [], "GND": [], "SIG": []}


def build_cases():
    cases = []

    def add(cid, capability, kind, expect, func, f, p):
        cases.append({"id": cid, "capability": capability, "kind": kind, "expect": expect,
                      "func": func, "facts": f, "params": p})

    # --- R-005 abs max -----------------------------------------------------
    ds_abs = ds([("M1", "1", "pin.abs_max_voltage", 3.6, "V")])
    f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")], {"SIG": []}, datasheet=ds_abs)
    add("ABS-01", "abs_max", "violation", {"finding": True, "rule": "R-005", "severity": "P0", "channel": "deterministic"},
        rule_abs_max_voltage, f, {"signals": {"SIG": {"high_v": [3.7, 4.0]}}})
    add("ABS-02", "abs_max", "counterexample", {"finding": False},
        rule_abs_max_voltage, f, {"signals": {"SIG": {"high_v": [3.0, 3.6]}}})
    add("ABS-03", "abs_max", "unknown", {"finding": False, "unknown": True},
        rule_abs_max_voltage, facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")], {"SIG": []}, datasheet=ds([])),
        {"signals": {"SIG": {"high_v": [3.7, 4.0]}}})

    # --- R-006 relative supply --------------------------------------------
    ds_rel = ds([("M2", "1", "pin.max_offset_from_supply", 0.3, "V")])
    f_rel = facts([comp("U1", [(1, "IN", "SIG"), (2, "VDD", "3V3")], mpn="M2")],
                  {"SIG": [], "3V3": []}, datasheet=ds_rel)
    add("REL-01", "relative_supply", "violation", {"finding": True, "rule": "R-006", "severity": "P0", "channel": "deterministic"},
        rule_relative_supply_limit, f_rel, {"rails": {"3V3": {"voltage_v": [1.71, 1.89]}}, "signals": {"SIG": {"high_v": [3.0, 3.3]}}})
    add("REL-02", "relative_supply", "counterexample", {"finding": False},
        rule_relative_supply_limit, f_rel, {"rails": {"3V3": {"voltage_v": [3.1, 3.4]}}, "signals": {"SIG": {"high_v": [2.5, 3.0]}}})
    f_multi = facts([comp("U1", [(1, "IN", "SIG"), (2, "VDD", "3V3"), (3, "VDDIO", "1V8")], mpn="M2")],
                    {"SIG": [], "3V3": [], "1V8": []}, datasheet=ds_rel)
    add("REL-03", "relative_supply", "unknown", {"finding": False, "unknown": True},
        rule_relative_supply_limit, f_multi,
        {"rails": {"3V3": {"voltage_v": [3.1, 3.4]}, "1V8": {"voltage_v": [1.7, 1.9]}}, "signals": {"SIG": {"high_v": [2.5, 3.0]}}})

    # --- R-007 injection ---------------------------------------------------
    ds_inj = ds([
        ("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None),
        ("M1", "5", "pin.injection_current_max", 5, "mA"),
    ])
    f_inj = facts([comp("U2", [(5, "PA1", "SIG")], mpn="M1")], {"SIG": []}, datasheet=ds_inj)
    add("INJ-01", "backfeed_injection", "violation", {"finding": True, "rule": "R-007", "severity": "P0", "channel": "deterministic"},
        rule_backfeed_injection, f_inj,
        {"injection_checks": [{"net": "SIG", "victim": "U2.5", "off_voltage_v": [0.0, 0.2], "driver_voltage_v": [3.0, 3.3], "total_resistance_ohm": 100}]})
    add("INJ-02", "backfeed_injection", "counterexample", {"finding": False},
        rule_backfeed_injection, f_inj,
        {"injection_checks": [{"net": "SIG", "victim": "U2.5", "off_voltage_v": [0.0, 0.2], "driver_voltage_v": [1.0, 1.2], "total_resistance_ohm": 1000}]})
    add("INJ-03", "backfeed_injection", "unknown", {"finding": False, "unknown": True},
        rule_backfeed_injection, facts([comp("U2", [(5, "PA1", "REAL")], mpn="M1")], {"REAL": []}, datasheet=ds_inj),
        {"injection_checks": [{"net": "SIG", "victim": "U2.5", "off_voltage_v": [0.0, 0.2], "driver_voltage_v": [3.0, 3.3], "total_resistance_ohm": 100}]})

    # --- R-008 backfeed path ----------------------------------------------
    f_path = facts([comp("D1", [(1, "A", "3V3"), (2, "K", "1V8")])], {"3V3": [], "1V8": []})
    add("PATH-01", "backfeed_path", "violation", {"finding": True, "rule": "R-008", "severity": "P1", "channel": "inferred"},
        rule_backfeed_path, f_path,
        {"roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}}, "states": {"startup": {"3V3": "on", "1V8": "off"}}})
    add("PATH-02", "backfeed_path", "counterexample", {"finding": False},
        rule_backfeed_path, facts([comp("D1", [(1, "A", "1V8"), (2, "K", "3V3")])], {"3V3": [], "1V8": []}),
        {"roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}}, "states": {"startup": {"3V3": "on", "1V8": "off"}}})
    add("PATH-03", "backfeed_path", "unknown", {"finding": False, "unknown": True},
        rule_backfeed_path, f_path,
        {"roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}}})

    # --- R-009 timing ------------------------------------------------------
    add("SEQ-01", "timing", "violation", {"finding": True, "rule": "R-009", "severity": "P1", "channel": "deterministic"},
        rule_power_sequence, {}, {"timing": {"3V3": [1, 2], "1V8": [4, 6]},
                                   "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 6}]})
    add("SEQ-02", "timing", "counterexample", {"finding": False},
        rule_power_sequence, {}, {"timing": {"3V3": [1, 2], "1V8": [4, 6]},
                                   "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 1.5}]})
    add("SEQ-03", "timing", "unknown", {"finding": False, "unknown": True},
        rule_power_sequence, {}, {"timing": {"3V3": [1, 2]},
                                   "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 3}]})

    # --- R-012 TVS ---------------------------------------------------------
    ds_tvs = ds([
        ("T1", None, "tvs.vrwm", 5.5, "V"),
        ("T1", None, "tvs.clamping_voltage", 12.0, "V", {"pulse": "8/20us", "current_a": 5}),
        ("V1", "8", "pin.abs_max_voltage", 10.0, "V"),
    ])
    f_tvs = facts([comp("J1", [(1, "VBUS", "VBUS")]),
                   comp("U2", [(8, "VBUS", "VBUS")], mpn="V1"),
                   comp("D1", [(1, "1", "VBUS"), (2, "2", "GND")], mpn="T1")],
                  BASIC_NETS, datasheet=ds_tvs)
    tvs_params = {"rails": {"VBUS": {"voltage_v": [4.75, 5.25]}},
                  "protection": [{"net": "VBUS", "entry": "J1.1", "victim": "U2.VBUS", "device": "D1",
                                  "pulse": "8/20us", "peak_a": 5, "allow_transient_v": 10}]}
    add("TVS-01", "protection_tvs", "violation", {"finding": True, "rule": "R-012", "severity": "P1", "channel": "deterministic"},
        rule_tvs_protection, f_tvs, tvs_params)
    tvs_ok = {"rails": {"VBUS": {"voltage_v": [4.75, 5.25]}},
              "protection": [{"net": "VBUS", "entry": "J1.1", "victim": "U2.VBUS", "device": "D1",
                              "pulse": "8/20us", "peak_a": 5, "allow_transient_v": 15}]}
    add("TVS-02", "protection_tvs", "counterexample", {"finding": False},
        rule_tvs_protection, f_tvs, tvs_ok)
    ds_tvs_hi = ds([("T1", None, "tvs.vrwm", 5.5, "V"),
                    ("T1", None, "tvs.clamping_voltage", 12.0, "V", {"pulse": "8/20us", "current_a": 10}),
                    ("V1", "8", "pin.abs_max_voltage", 10.0, "V")])
    f_tvs_hi = facts([comp("J1", [(1, "VBUS", "VBUS")]), comp("U2", [(8, "VBUS", "VBUS")], mpn="V1"),
                      comp("D1", [(1, "1", "VBUS"), (2, "2", "GND")], mpn="T1")], BASIC_NETS, datasheet=ds_tvs_hi)
    add("TVS-03", "protection_tvs", "unknown", {"finding": False, "unknown": True},
        rule_tvs_protection, f_tvs_hi, tvs_params)

    # --- R-013 fuse --------------------------------------------------------
    f_fuse = facts([
        comp("J1", [(1, "VBUS", "VIN")]),
        comp("F1", [(1, "1", "VIN"), (2, "2", "VOUT")], mpn="FU1"),
        comp("U2", [(1, "VBUS", "VOUT")]),
    ], {"VIN": [], "VOUT": []}, datasheet=ds([
        ("FU1", None, "fuse.rated_voltage", 32.0, "V"),
        ("FU1", None, "fuse.breaking_capacity", 10.0, "A"),
    ]))
    fuse_params = {"fuses": [{"device": "F1", "input": "J1.1", "output": "U2.1",
                              "circuit_voltage_v": [4.75, 5.25], "short_circuit_current_a": 20}]}
    add("FUSE-01", "protection_fuse", "violation", {"finding": True, "rule": "R-013", "severity": "P0", "channel": "deterministic"},
        rule_fuse_protection, f_fuse, fuse_params)
    f_fuse_ok = facts([
        comp("J1", [(1, "VBUS", "VIN")]),
        comp("F1", [(1, "1", "VIN"), (2, "2", "VOUT")], mpn="FU1"),
        comp("U2", [(1, "VBUS", "VOUT")]),
    ], {"VIN": [], "VOUT": []}, datasheet=ds([
        ("FU1", None, "fuse.rated_voltage", 32.0, "V"),
        ("FU1", None, "fuse.breaking_capacity", 50.0, "A"),
    ]))
    add("FUSE-02", "protection_fuse", "counterexample", {"finding": False},
        rule_fuse_protection, f_fuse_ok, fuse_params)
    fuse_unknown = {"fuses": [{"device": "F1", "input": "J1.1", "output": "U2.1",
                               "circuit_voltage_v": [4.75, 5.25]}]}
    add("FUSE-03", "protection_fuse", "unknown", {"finding": False, "unknown": True},
        rule_fuse_protection, f_fuse_ok, fuse_unknown)

    # --- R-014 power budget ------------------------------------------------
    f_pb = facts([
        comp("U1", [(1, "VDD", "3V3")]),
        comp("U2", [(1, "VDD", "3V3")]),
        comp("U3", [(1, "VOUT", "3V3")], mpn="REG"),
    ], {"3V3": []}, datasheet=ds([("REG", None, "regulator.output_current_max", 150, "mA")]))
    pb_params = {"power_budget": {"3V3": {"source": "U3", "loads_ma": {"U1": [90, 100], "U2": [70, 80]},
                                          "reserve_ratio": 0.2, "complete": True}}}
    add("PWR-01", "power_budget", "violation", {"finding": True, "rule": "R-014", "severity": "P0", "channel": "deterministic"},
        rule_power_budget, f_pb, pb_params)
    f_pb_ok = facts([
        comp("U1", [(1, "VDD", "3V3")]), comp("U2", [(1, "VDD", "3V3")]),
        comp("U3", [(1, "VOUT", "3V3")], mpn="REG"),
    ], {"3V3": []}, datasheet=ds([("REG", None, "regulator.output_current_max", 500, "mA")]))
    add("PWR-02", "power_budget", "counterexample", {"finding": False},
        rule_power_budget, f_pb_ok, pb_params)
    pb_incomplete = {"power_budget": {"3V3": {"source": "U3", "loads_ma": {"U1": [50, 100], "U2": [20, 60]},
                                               "reserve_ratio": 0.2}}}
    add("PWR-03", "power_budget", "unknown", {"finding": False, "unknown": True},
        rule_power_budget, f_pb, pb_incomplete)

    # --- R-015 geometry ----------------------------------------------------
    f_geo = facts([comp("C1", [(1, "1", "GND"), (2, "2", "3V3")]),
                   comp("U2", [(8, "VDD", "3V3")])],
                  {"GND": [], "3V3": []},
                  geo={"pads": {"C1": {"2": {"x_mm": 10.0, "y_mm": 10.0, "net": "3V3"}},
                                "U2": {"8": {"x_mm": 14.0, "y_mm": 10.0, "net": "3V3"}}}})
    geo_params = {"geometry": {"decap_max_mm": 2.0},
                  "roles": {"C1": {"role": "decoupling", "target": "U2.8"}}}
    add("GEO-01", "geometry_decap", "violation", {"finding": True, "rule": "R-015", "severity": "P1", "channel": "deterministic"},
        rule_decap_distance, f_geo, geo_params)
    geo_ok = {"geometry": {"decap_max_mm": 5.0},
              "roles": {"C1": {"role": "decoupling", "target": "U2.8"}}}
    add("GEO-02", "geometry_decap", "counterexample", {"finding": False},
        rule_decap_distance, f_geo, geo_ok)
    f_geo_missing = facts([comp("C1", [(1, "1", "GND"), (2, "2", "3V3")]),
                           comp("U2", [(8, "VDD", "3V3")])], {"GND": [], "3V3": []})
    add("GEO-03", "geometry_decap", "unknown", {"finding": False, "unknown": True},
        rule_decap_distance, f_geo_missing, geo_params)

    # --- R-018 copper open -------------------------------------------------
    nets_cu = {"N": [{"designator": "A", "pad": "1"}, {"designator": "B", "pad": "1"}]}
    f_cu = facts([comp("A", [(1, "1", "N")]), comp("B", [(1, "1", "N")])], nets_cu,
                 geo={"pads": {"A": {"1": pad(0, 0)}, "B": {"1": pad(5, 0)}},
                      "tracks": [track(0, 0, 3, 0)], "vias": [], "pours": []})
    add("CU-01", "copper_open", "violation", {"finding": True, "rule": "R-018", "severity": "P1", "channel": "deterministic"},
        rule_copper_open, f_cu, {})
    f_cu_ok = facts([comp("A", [(1, "1", "N")]), comp("B", [(1, "1", "N")])], nets_cu,
                    geo={"pads": {"A": {"1": pad(0, 0)}, "B": {"1": pad(5, 0)}},
                         "tracks": [track(0, 0, 5, 0)], "vias": [], "pours": []})
    add("CU-02", "copper_open", "counterexample", {"finding": False},
        rule_copper_open, f_cu_ok, {})
    f_cu_unknown = facts([comp("A", [(1, "1", "N")]), comp("B", [(1, "1", "N")])], nets_cu,
                         geo={"pads": {"A": {"1": pad(0, 0)}, "B": {"1": pad(5, 0)}},
                              "tracks": [track(0, 0, 3, 0)], "vias": [],
                              "pours": [{"net": "N", "layer": 1, "name": "P1", "polygons": [], "fills": None}]})
    add("CU-03", "copper_open", "unknown", {"finding": False, "unknown": True},
        rule_copper_open, f_cu_unknown, {})

    return cases


def evaluate(case):
    hits, unknowns = case["func"](case["facts"], case["params"])
    expect = case["expect"]
    dynamic_unknowns = [u for u in unknowns if not (isinstance(u, dict) and u.get("residual"))]
    detail = {"hits": [(h["rule"], h["severity"], h["channel"]) for h in hits],
              "unknowns": len(dynamic_unknowns),
              "residual_unknowns": len(unknowns) - len(dynamic_unknowns)}
    if expect.get("finding"):
        match = [
            h for h in hits
            if h["rule"] == expect["rule"]
            and h["severity"] == expect["severity"]
            and h["channel"] == expect["channel"]
        ]
        extras = [
            h for h in hits
            if h["rule"] == expect["rule"] and h not in match
        ]
        ok = bool(match) and not extras
    elif case["kind"] == "counterexample":
        ok = not hits and len(dynamic_unknowns) == 0
    else:  # unknown / abstention
        ok = not hits and len(dynamic_unknowns) > 0
        if expect.get("unknown_contains"):
            ok = ok and any(expect["unknown_contains"] in str(u.get("missing", "")) for u in dynamic_unknowns)
    return {"id": case["id"], "capability": case["capability"], "kind": case["kind"],
            "expect": expect, "pass": ok, "observed": detail}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="write JSON results to this path")
    args = parser.parse_args(argv)
    cases = build_cases()
    results = [evaluate(case) for case in cases]
    total = len(results)
    passed = sum(1 for r in results if r["pass"])
    by_kind = {}
    for kind in ("violation", "counterexample", "unknown"):
        subset = [r for r in results if r["kind"] == kind]
        by_kind[kind] = {"total": len(subset), "passed": sum(1 for r in subset if r["pass"])}
    summary = {
        "suite": "benchmark_v2_synthetic",
        "cases": total,
        "passed": passed,
        "failed": total - passed,
        "by_kind": by_kind,
        "scope_note": "合成事实矩阵，验证规则语义与区间边界；不替代真实板 DRC/独立盲测。",
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    payload = {"summary": summary, "results": results}
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    failed = [r for r in results if not r["pass"]]
    if failed:
        print("FAILED CASES:", file=sys.stderr)
        for item in failed:
            print(json.dumps(item, ensure_ascii=False), file=sys.stderr)
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
