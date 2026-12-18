"""Tests for v0.12 evidence & calibration fixes."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.schema import validate_params
from bdrc.rules import (
    parse_capacitance,
    rule_abs_max_voltage,
    rule_backfeed_injection,
    rule_backfeed_path,
    rule_decap_distance,
    rule_fuse_protection,
    rule_keepout_clearance,
    rule_power_budget,
    rule_power_sequence,
    rule_relative_supply_limit,
    rule_thermal_vias,
    rule_tvs_protection,
    run_rules,
)
from bdrc.copper import build_copper_graph
from bdrc.report import build_report
from beyond_drc import apply_netlist_gate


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


def make_ds(entries, kind="guaranteed"):
    facts = []
    for index, entry in enumerate(entries, 1):
        mpn, pin, prop, value, unit = entry[:5]
        condition = entry[5] if len(entry) > 5 else None
        fact = {
            "id": f"DS-{index:03d}", "mpn": mpn, "pin": pin, "property": prop,
            "value": value, "unit": unit,
            "source": {"file": "demo.pdf", "sha256": "a" * 64, "revision": "A", "page": 1, "quote": "demo"},
        }
        if condition is not None:
            fact["condition"] = condition
        if kind is not None:
            fact["kind"] = kind
        facts.append(fact)
    return {"path": "demo-facts.json", "sha256": "b" * 64, "schema_version": 2, "facts": facts}


def facts(components, nets=None, geo=None, ds=None):
    return {
        "project": {"pcb_files": ["pcb/PCB1.epcb2"], "stats": {"components": len(components), "nets": len(nets or {})}},
        "components": components,
        "nets": nets if nets is not None else {},
        "geometry": geo or {},
        "_datasheet": ds,
    }


class SchemaV012Tests(unittest.TestCase):
    def test_role_unknown_rejected_and_case_normalized(self):
        with self.assertRaises(ValueError):
            validate_params({"roles": {"C1": {"role": "decouplng", "target": "U1.1"}}})
        payload = {"roles": {"C1": {"role": "DECOUPLING", "target": "U1.1"}}}
        validate_params(payload)
        self.assertEqual(payload["roles"]["C1"]["role"], "decoupling")

    def test_timing_object_and_layers_and_null(self):
        validate_params({"timing": {"3V3": {"valid_ms": [1, 2]}}})
        with self.assertRaises(ValueError):
            validate_params({"geometry": {"thermal_via_min": 2.5}})
        with self.assertRaises(ValueError):
            validate_params({"geometry": {"keepouts": [{"bbox_mm": [0, 0, 1, 1], "layers": [3]}]}})
        with self.assertRaises(ValueError):
            validate_params({"rails": None})

    def test_source_pin_and_supply_by_pad_accepted(self):
        validate_params({
            "power_budget": {"3V3": {"source": "U3", "source_pin": "2", "loads_ma": {"U1": 10}, "complete": True}},
            "roles": {"U1": {"supply_by_pad": {"5": "IOVDD"}}},
        })


class RuleSemanticsV012Tests(unittest.TestCase):
    def test_r005_passive_with_explicit_fact_is_checked(self):
        f = facts([comp("C1", [(1, "1", "SIG")], mpn="CAP1")], {"SIG": []},
                  ds=make_ds([("CAP1", "1", "pin.abs_max_voltage", 3.5, "V")]))
        hits, _ = rule_abs_max_voltage(f, {"signals": {"SIG": {"high_v": [3.6, 3.9]}}})
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P0")

    def test_r006_supply_by_pad_selects_domain(self):
        f = facts([comp("U1", [(1, "IN", "SIG"), (2, "VDD", "3V3"), (3, "VDDIO", "1V8")], mpn="M1")],
                  {"SIG": [], "3V3": [], "1V8": []},
                  ds=make_ds([("M1", "1", "pin.max_offset_from_supply", 0.3, "V")]))
        params = {"rails": {"3V3": {"voltage_v": [3.1, 3.4]}, "1V8": {"voltage_v": [1.7, 1.9]}},
                  "signals": {"SIG": {"high_v": [2.5, 3.0]}},
                  "roles": {"U1": {"supply_by_pad": {"1": "1V8"}}}}
        hits, unknowns = rule_relative_supply_limit(f, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P0")

    def test_r006_declared_supply_not_connected_is_unknown(self):
        f = facts([comp("U1", [(1, "IN", "SIG"), (2, "VDD", "3V3")], mpn="M1")], {"SIG": [], "3V3": []},
                  ds=make_ds([("M1", "1", "pin.max_offset_from_supply", 0.3, "V")]))
        params = {"rails": {"3V3": {"voltage_v": [3.1, 3.4]}, "1V8": {"voltage_v": [1.7, 1.9]}},
                  "signals": {"SIG": {"high_v": [2.5, 3.0]}},
                  "roles": {"U1": {"supply_net": "1V8"}}}
        hits, unknowns = rule_relative_supply_limit(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("没有任何引脚连接" in u["missing"] for u in unknowns))

    def test_r007_positive_limit_uses_positive_bound(self):
        f = facts([comp("U2", [(5, "PA1", "SIG")], mpn="M1")], {"SIG": []},
                  ds=make_ds([
                      ("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None),
                      ("M1", "5", "pin.injection_current_max", {"min": -20, "max": 2}, "mA"),
                  ]))
        params = {"injection_checks": [{"net": "SIG", "victim": "U2.5", "off_voltage_v": [0.0, 0.2],
                                        "driver_voltage_v": [2.6, 2.7], "total_resistance_ohm": 100}]}
        # (2.6 - 0.2 - 0.7)/100 = 17 mA > 2 mA
        hits, _ = rule_backfeed_injection(f, params)
        self.assertEqual(len(hits), 1)

    def test_r007_empty_victim_net_is_unknown(self):
        f = facts([comp("U2", [(5, "PA1", None)], mpn="M1")], {},
                  ds=make_ds([
                      ("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None),
                      ("M1", "5", "pin.injection_current_max", 5, "mA"),
                  ]))
        params = {"injection_checks": [{"victim": "U2.5", "off_voltage_v": [0, 0.2],
                                        "driver_voltage_v": [3.0, 3.3], "total_resistance_ohm": 100}]}
        hits, unknowns = rule_backfeed_injection(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("未连接任何网络" in u["missing"] for u in unknowns))

    def test_r008_declared_rail_not_in_project_is_unknown(self):
        f = facts([comp("D1", [(1, "A", "3V3"), (2, "K", "1V8")])], {"3V3": [], "1V8": []})
        params = {
            "rails": {"GHOST": {"voltage_v": [1, 2]}},
            "roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}},
            "states": {"startup": {"3V3": "on", "1V8": "off", "GHOST": "off"}},
        }
        hits, unknowns = rule_backfeed_path(f, params)
        self.assertTrue(any("GHOST" in u["missing"] for u in unknowns))

    def test_r009_alias_conflict_is_unknown(self):
        params = {"timing": {"3V3": [1, 2], "3V3.valid_ms": [3, 4], "1V8": [6, 7]},
                  "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 1}]}
        hits, unknowns = rule_power_sequence({}, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("不同" in u["missing"] for u in unknowns))

    def test_r011_vstep_rail_mismatch_and_2f(self):
        self.assertAlmostEqual(parse_capacitance("2F"), 2.0)
        comps = [comp("U1", [(1, "NRST", "RESET")]), comp("R2", [(1, "1", "RESET"), (2, "2", "3V3")], value="10k"),
                 comp("C1", [(1, "1", "RESET"), (2, "2", "GND")], value="100nF")]
        f = facts(comps, {"RESET": [], "3V3": [], "GND": []})
        params = {"rails": {"3V3": {"voltage_v": [3.3, 3.4]}},
                  "rc_models": [{"target": "U1.NRST", "resistor": "R2", "capacitor": "C1",
                                 "vstep_v": [3.0, 3.1], "vth_v": [0.5, 1.0], "min_release_ms": 0.1}]}
        # R-011 is imported lazily below to keep imports grouped
        from bdrc.rules import rule_rc_reset_release
        hits, unknowns = rule_rc_reset_release(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("不一致" in u["missing"] for u in unknowns))

    def test_r012_pulse_unit_normalized_and_guarantee_gap_is_p1(self):
        f = facts([comp("J1", [(1, "VBUS", "VBUS")]), comp("U2", [(8, "VBUS", "VBUS")], mpn="V1"),
                   comp("D1", [(1, "1", "VBUS"), (2, "2", "GND")], mpn="T1")],
                  {"VBUS": [], "GND": []},
                  ds=make_ds([
                      ("T1", None, "tvs.vrwm", 5.5, "V"),
                      ("T1", None, "tvs.clamping_voltage", 12.0, "V", {"pulse": "8/20µs", "current_a": 5}),
                      ("V1", "8", "pin.abs_max_voltage", 10.0, "V"),
                  ]))
        params = {"rails": {"VBUS": {"voltage_v": [4.75, 5.25]}},
                  "protection": [{"net": "VBUS", "entry": "J1.1", "victim": "U2.VBUS", "device": "D1",
                                  "pulse": "8/20us", "peak_a": 5, "allow_transient_v": 10}]}
        hits, _ = rule_tvs_protection(f, params)
        vc_hits = [h for h in hits if "钳位电压" in h["claim"]]
        self.assertEqual(len(vc_hits), 1)
        self.assertEqual((vc_hits[0]["severity"], vc_hits[0]["channel"]), ("P1", "deterministic"))

    def test_r012_return_to_other_rail_is_unknown(self):
        f = facts([comp("J1", [(1, "VBUS", "VBUS")]), comp("U2", [(8, "VBUS", "VBUS")], mpn="V1"),
                   comp("D1", [(1, "1", "VBUS"), (2, "2", "3V3")], mpn="T1")],
                  {"VBUS": [], "3V3": []},
                  ds=make_ds([("T1", None, "tvs.vrwm", 5.5, "V"),
                              ("T1", None, "tvs.clamping_voltage", 10.0, "V", {"pulse": "8/20us", "current_a": 5}),
                              ("V1", "8", "pin.abs_max_voltage", 20.0, "V")]))
        params = {"rails": {"VBUS": {"voltage_v": [4.75, 5.25]}, "3V3": {"voltage_v": [3.3, 3.3]}},
                  "protection": [{"net": "VBUS", "entry": "J1.1", "victim": "U2.VBUS", "device": "D1",
                                  "pulse": "8/20us", "peak_a": 5, "allow_transient_v": 20}]}
        hits, unknowns = rule_tvs_protection(f, params)
        self.assertTrue(any("回流端接地" in u["missing"] for u in unknowns))

    def test_r013_connector_bridge_is_unknown_and_ohm_shunt_bypass(self):
        base = [comp("J1", [(1, "VBUS", "VIN")]), comp("F1", [(1, "1", "VIN"), (2, "2", "VOUT")], mpn="FU1"),
                comp("U2", [(1, "VBUS", "VOUT")])]
        ds = make_ds([("FU1", None, "fuse.rated_voltage", 32.0, "V"),
                      ("FU1", None, "fuse.breaking_capacity", 50.0, "A")])
        params = {"fuses": [{"device": "F1", "input": "J1.1", "output": "U2.1",
                             "circuit_voltage_v": [4.75, 5.25], "short_circuit_current_a": 5}]}
        f1 = facts(base + [comp("CN9", [(1, "1", "VIN"), (2, "2", "VOUT")])], {"VIN": [], "VOUT": []}, ds=ds)
        hits, unknowns = rule_fuse_protection(f1, params)
        self.assertFalse(any("CN9" in h["claim"] for h in hits))
        self.assertTrue(any("CN9" in u["missing"] for u in unknowns))
        f2 = facts(base + [comp("R9", [(1, "1", "VIN"), (2, "2", "VOUT")], value="0.5Ω")], {"VIN": [], "VOUT": []}, ds=ds)
        hits2, _ = rule_fuse_protection(f2, params)
        self.assertTrue(any("R9" in h["claim"] for h in hits2))

    def test_r014_requires_output_like_pin_or_source_pin(self):
        comps = [comp("U1", [(1, "VDD", "3V3")]), comp("U3", [(1, "VIN", "3V3"), (2, "A", "3V3")], mpn="REG")]
        f = facts(comps, {"3V3": []}, ds=make_ds([("REG", None, "regulator.output_current_max", 100, "mA")]))
        params = {"power_budget": {"3V3": {"source": "U3", "loads_ma": {"U1": 120}, "reserve_ratio": 0.2, "complete": True}}}
        hits, unknowns = rule_power_budget(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("source_pin" in u["missing"] or "source_pin" in u["how_to_get"] for u in unknowns))
        params["power_budget"]["3V3"]["source_pin"] = "2"
        hits, unknowns = rule_power_budget(f, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(hits[0]["severity"], "P0")


class GeometryV012Tests(unittest.TestCase):
    def test_npth_pad_with_net_marks_unknown(self):
        geo = {"pads": {"U1": {"1": {"x_mm": 0, "y_mm": 0, "net": "N", "width_mm": 1, "height_mm": 1,
                                     "layer": 1, "layers": [], "through": False, "hole": True, "plated": False}}},
               "tracks": [], "vias": [], "pours": []}
        summary = build_copper_graph(geo).net_summary("N")
        self.assertTrue(any("非金属化孔" in item for item in summary["unknown"]))

    def test_unsupported_layers_marks_unknown(self):
        geo = {"pads": {"A": {"1": {"x_mm": 0, "y_mm": 0, "net": "N", "width_mm": 1, "height_mm": 1,
                                    "layer": 1, "layers": [1], "through": False}}},
               "tracks": [], "vias": [], "pours": [], "layers_seen": [1, 2, 3]}
        summary = build_copper_graph(geo).net_summary("N")
        self.assertTrue(any("未标定层" in item for item in summary["unknown"]))

    def test_r017_corner_expansion_false_positive_removed(self):
        facts_data = {
            "project": {"pcb_files": ["pcb/PCB1.epcb2"]},
            "components": [],
            "nets": {},
            "geometry": {
                "pads": {"X1": {"1": {"x_mm": 0, "y_mm": 0, "net": "A", "width_mm": 1, "height_mm": 1}}},
                "tracks": [{"net": "N", "layer": 1, "x1_mm": 1.08, "y1_mm": 1.08, "x2_mm": 1.08, "y2_mm": 1.08, "width_mm": 0.2}],
                "vias": [], "pours": [],
            },
        }
        params = {"geometry": {"keepouts": [{"bbox_mm": [0, 0, 1, 1], "forbid": ["tracks"], "layers": [1]}]}}
        hits, unknowns = rule_keepout_clearance(facts_data, params)
        self.assertEqual(hits, [])
        self.assertEqual(unknowns, [])

    def test_r015_duplicate_target_pad_is_unknown(self):
        f = facts([comp("C1", [(1, "1", "GND"), (2, "2", "3V3")]), comp("U2", [(8, "VDD", "3V3")])],
                  {"GND": [], "3V3": []},
                  geo={"pads": {"C1": {"2": {"x_mm": 10, "y_mm": 10, "net": "3V3"}},
                                "U2": {"8": {"x_mm": 14, "y_mm": 10, "net": "3V3"}}},
                       "duplicate_pads": [{"designator": "U2", "pad": "8", "net": "3V3"}]})
        params = {"geometry": {"decap_max_mm": 2.0}, "roles": {"C1": {"role": "decoupling", "target": "U2.8"}}}
        hits, unknowns = rule_decap_distance(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("重复" in u["missing"] or "不唯一" in u["missing"] for u in unknowns))


class ReportAndDrcGateV012Tests(unittest.TestCase):
    def _facts(self):
        return facts([comp("U1", [(1, "V", "V")])], {"V": []})

    def test_report_fingerprint_suggestion_and_stable(self):
        hit = {
            "rule": "R-004", "cls": "FC-I04", "severity": "P1", "channel": "deterministic",
            "claim": "claim A", "evidence": [{"source": "pcb/PCB1.epcb2", "locator": "位号 R1", "excerpt": "x"}],
            "impact": "i", "verify": "v", "unknowns": [],
        }
        runs = [{"rule": "R-004", "class": "FC-I04", "title": "t", "findings": 1, "unknowns": 0,
                 "configured": True, "status": "evaluated"}]
        r1 = build_report(self._facts(), runs, [dict(hit)], [], "p", "c", generated_at="2026-12-17T00:00:00+08:00")
        hit2 = dict(hit, claim="claim rewritten")
        r2 = build_report(self._facts(), runs, [hit2], [], "p", "c", generated_at="2026-12-17T00:00:00+08:00")
        self.assertEqual(r1["schema_version"], "1.1")
        self.assertEqual(r1["findings"][0]["fingerprint"], r2["findings"][0]["fingerprint"])
        self.assertEqual(r1["findings"][0]["suggestion"]["action"], "adjust_pullup_branch")
        self.assertTrue(r1["findings"][0]["suggestion"]["requires_confirmation"])

    def test_netlist_gate_downgrades_deterministic(self):
        hits = [{"rule": "R-004", "cls": "FC-I04", "severity": "P0", "channel": "deterministic",
                 "claim": "x", "evidence": [], "impact": "i", "verify": "v", "unknowns": []}]
        loose = []
        affected = apply_netlist_gate(hits, loose, {"summary": {"netlist_errors": 2}})
        self.assertEqual(affected, 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P2", "inferred"))
        self.assertTrue(hits[0]["claim"].startswith("待验证（DRC 报 Netlist Error"))
        self.assertTrue(any("Netlist Error" in item["missing"] for item in loose))

    def test_r016_residual_unknown_status_is_not_abstained(self):
        geo = {"pads": {"U1": {"9": {"x_mm": 0, "y_mm": 0, "net": "GND", "width_mm": 2, "height_mm": 2,
                                      "layer": 1, "layers": [1], "through": False}}},
               "tracks": [], "vias": [{"net": "GND", "x_mm": 0, "y_mm": 0, "diameter_mm": 0.6, "hole_mm": 0.3}],
               "pours": []}
        f = facts([comp("U1", [(9, "EP", "GND")])], {"GND": []}, geo=geo)
        params = {"roles": {"U1": {"role": "thermal_pad", "pad": "9", "min_vias": 1}}, "geometry": {"thermal_via_min": 1}}
        runs, hits, unknowns = run_rules(f, params)
        r016 = next(r for r in runs if r["rule"] == "R-016")
        self.assertEqual(r016["findings"], 0)
        self.assertEqual(r016["status"], "evaluated_with_unknowns")
        self.assertTrue(any(u.get("about") == "R-016" for u in unknowns))


class ToolingV012Tests(unittest.TestCase):
    def test_template_facts_generates_unconfirmed_valid_templates(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("template_facts", ROOT / "scripts" / "template_facts.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        from bdrc.eprj3 import build_facts
        f = build_facts(ROOT / "tests" / "fixtures" / "AD5941-EIS")
        params, datasheet = mod.build_templates(f)
        with self.assertRaises(ValueError):
            validate_params(params)  # template status must be rejected as unconfirmed
        confirmed = {k: v for k, v in params.items() if k != "_status"}
        validate_params(confirmed)
        self.assertEqual(params["pullups"], [])
        self.assertEqual(params["rails"], {})
        self.assertTrue(params["_candidates"]["supply_nets"])
        self.assertEqual(datasheet["facts"], [])
        self.assertEqual(datasheet["schema_version"], 2)
        self.assertTrue(datasheet["_candidates"])

    def test_project_manifest_declares_targets(self):
        manifest = json.loads((ROOT / "benchmark" / "project_manifest_v1.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(manifest["cases"]), 10)
        self.assertTrue((ROOT / manifest["project"]).is_dir())
        for case in manifest["cases"]:
            self.assertIn(case["kind"], ("violation", "counterexample", "unknown"))
            self.assertIn("rule", case["expected"])
            if case["params"] is not None:
                validate_params(case["params"])


    def test_cli_accepts_drc_all_violations_flag(self):
        from beyond_drc import build_parser
        args = build_parser().parse_args(["review", "x", "--drc", "--drc-all-violations"])
        self.assertTrue(args.drc)
        self.assertTrue(args.drc_all_violations)


class RealDatasheetBenchmarkTests(unittest.TestCase):
    def test_real_datasheet_files_load_with_provenance(self):
        from bdrc.datasheet import load_datasheet
        for name in ("public", "ads1220", "stm32rct6"):
            ds = load_datasheet(ROOT / "benchmark" / f"datasheet_facts_{name}.json")
            self.assertGreaterEqual(len(ds["facts"]), 5, name)
            for fact in ds["facts"]:
                self.assertEqual(len(fact["source"]["sha256"]), 64)
                self.assertTrue(fact["source"].get("url", "").startswith("https://"))
                self.assertTrue(fact["source"]["quote"])
            self.assertEqual(ds["schema_version"], 3)

    def test_real_datasheet_manifest_valid(self):
        manifest = json.loads((ROOT / "benchmark" / "real_datasheet_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["cases"]), 18)
        for case in manifest["cases"]:
            self.assertIn(case["kind"], ("violation", "counterexample", "unknown"))
            validate_params(case["params"])
            self.assertTrue((ROOT / case["datasheet"]).is_file())
        caps = {c["capability"] for c in manifest["cases"]}
        self.assertEqual(caps, {"abs_max", "relative_supply", "backfeed_injection",
                                "power_budget", "protection_tvs", "protection_fuse"})


if __name__ == "__main__":
    unittest.main()
