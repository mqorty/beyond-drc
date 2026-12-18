"""v0.14 Soundness & Reproducibility regression tests."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.schema import validate_params
from bdrc.datasheet import load_datasheet, lookup
from bdrc.copper import build_copper_graph
from bdrc.report import build_report
from bdrc.rules import (
    _find_pin,
    _pad_rect_overlap,
    rule_abs_max_voltage,
    rule_backfeed_injection,
    rule_copper_open,
    rule_fuse_protection,
    rule_keepout_clearance,
    rule_power_budget,
    rule_pullup_network,
    rule_relative_supply_limit,
    rule_supply_decoupling,
    run_rules,
)
from bdrc.io_guard import ensure_output_safe
from beyond_drc import apply_netlist_gate


def comp(des, pins, mpn=None, value=None):
    return {
        "designator": des, "device": mpn or "PART", "manufacturer_part": mpn, "value": value,
        "value_source": "schematic_instance" if value else None,
        "pins": [{"pad": str(p), "pin": pin, "net": net, "type": None, "net_known": True}
                 for p, pin, net in pins],
    }


def fact(fid, mpn, pin, prop, value, unit, kind="guaranteed", condition=None):
    d = {"id": fid, "mpn": mpn, "pin": pin, "property": prop, "value": value, "unit": unit,
         "kind": kind, "source": {"file": "f.pdf", "sha256": "a" * 64, "revision": "A",
                                  "page": 1, "quote": "quote"}}
    if condition is not None:
        d["condition"] = condition
    return d


def facts(components, nets=None, geo=None, ds=None, project_extra=None):
    project = {"pcb_files": ["pcb/PCB1.epcb2"], "stats": {"components": len(components), "nets": len(nets or {})}}
    if project_extra:
        project.update(project_extra)
    return {"project": project, "components": components, "nets": nets or {},
            "geometry": geo or {}, "_datasheet": ds}


def ds(facts_list, version=3):
    return {"path": "mem.json", "sha256": "b" * 64, "schema_version": version, "facts": facts_list}


def pad(x, y, net="N", shape="RECT", rot=0.0, w=1.0, h=1.0):
    return {"x_mm": x, "y_mm": y, "net": net, "width_mm": w, "height_mm": h,
            "nominal_width_mm": w, "nominal_height_mm": h, "shape": shape,
            "rotation_deg": rot, "layer": 1, "layers": [1], "through": False,
            "hole": False, "plated": True}


class DatasheetStrengthTests(unittest.TestCase):
    def test_schema3_requires_kind_and_missing_kind_is_unspecified(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ds.json"
            entry = fact("DS-1", "M1", "1", "pin.abs_max_voltage", 3.6, "V")
            entry.pop("kind")
            p.write_text(json.dumps({"schema_version": 3, "facts": [entry]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_datasheet(p)
            p.write_text(json.dumps({"schema_version": 2, "facts": [entry]}), encoding="utf-8")
            loaded = load_datasheet(p)
            self.assertEqual(loaded["facts"][0]["kind"], "unspecified")
            f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")], {"SIG": []}, ds=loaded)
            hits, _ = rule_abs_max_voltage(f, {"signals": {"SIG": {"high_v": [4.0, 4.2]}}})
            self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
            self.assertIn("kind=unspecified", hits[0]["claim"])

    def test_int_and_float_signatures_do_not_conflict(self):
        a = fact("DS-1", "M1", "1", "pin.abs_max_voltage", 4, "V")
        b = fact("DS-2", "M1", "1", "pin.abs_max_voltage", 4.0, "V")
        status, hit = lookup(ds([a, b]), {"M1"}, "1", "pin.abs_max_voltage")
        self.assertEqual(status, "ok")
        self.assertEqual(hit["id"], "DS-1")

    def test_inverted_range_and_nonfinite_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ds.json"
            for value in ({"min": 5, "max": 2}, float("nan")):
                entry = fact("DS-1", "M1", "1", "pin.abs_max_voltage", value, "V")
                p.write_text(json.dumps({"schema_version": 3, "facts": [entry]}, allow_nan=True), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_datasheet(p)

    def test_invalid_unit_or_condition_key_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ds.json"
            bad = fact("DS-1", "M1", None, "regulator.output_current_max", 100, "V")
            p.write_text(json.dumps({"schema_version": 3, "facts": [bad]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_datasheet(p)
            bad = fact("DS-1", "M1", None, "regulator.output_current_max", 100, "mA")
            bad["condition"] = {"typo_key": 1}
            p.write_text(json.dumps({"schema_version": 3, "facts": [bad]}), encoding="utf-8")
            loaded = load_datasheet(p)
            # unverified condition blocks P0 at rule level, not loader schema
            self.assertEqual(loaded["facts"][0]["condition"]["typo_key"], 1)

    def test_recommended_and_assumed_facts_downgrade_p0(self):
        f = facts([comp("U1", [(1, "VDD", "3V3")]), comp("U3", [(5, "OUT", "3V3")], mpn="REG")],
                  {"3V3": []},
                  ds=ds([fact("DS-1", "REG", None, "regulator.output_current_max", 100, "mA", kind="recommended",
                               condition={"table": "Recommended Operating Conditions"})]))
        hits, _ = rule_power_budget(f, {"power_budget": {"3V3": {
            "source": "U3", "source_pin": "5", "loads_ma": {"U1": [120, 130]},
            "reserve_ratio": 0.2, "complete": True}}})
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertIn("kind=recommended", hits[0]["claim"])

    def test_unverified_environment_condition_blocks_p0(self):
        f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")], {"SIG": []},
                  ds=ds([fact("DS-1", "M1", "1", "pin.abs_max_voltage", 3.6, "V",
                               condition={"temperature_c": [0, 25]})]))
        hits, _ = rule_abs_max_voltage(f, {"signals": {"SIG": {"high_v": [4.0, 4.2]}}})
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertIn("condition.temperature_c", hits[0]["claim"])


class RuleSoundnessV014Tests(unittest.TestCase):
    def test_assumed_clamp_model_is_inferred_not_p0(self):
        f = facts([comp("U1", [(11, "AIN0", "AIN0")], mpn="ADS1220IPWR")], {"AIN0": []},
                  ds=ds([
                      fact("DS-1", "ADS1220IPWR", "11", "pin.clamp_model",
                           {"type": "diode_to_vdd_and_gnd", "vf_v": 0.3}, None, kind="assumed",
                           condition={"model_note": "turn-on boundary"}),
                      fact("DS-2", "ADS1220IPWR", "11", "pin.injection_current_max", 10, "mA"),
                  ]))
        hits, _ = rule_backfeed_injection(f, {"injection_checks": [{
            "net": "AIN0", "victim": "U1.11", "off_voltage_v": [0.0, 0.2],
            "driver_voltage_v": [5.0, 5.2], "total_resistance_ohm": 100}]})
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertIn("钳位模型假设", hits[0]["claim"])
        self.assertIn("非保证值", hits[0]["claim"])
        self.assertNotIn("下限 45", hits[0]["claim"])

    def test_r014_upper_bound_is_gap_and_min_is_certain(self):
        def run(loads, rating=100):
            f = facts([comp("U1", [(1, "VDD", "3V3")]), comp("U3", [(5, "OUT", "3V3")], mpn="REG")],
                      {"3V3": []},
                      ds=ds([fact("DS-1", "REG", None, "regulator.output_current_max", rating, "mA")]))
            return rule_power_budget(f, {"power_budget": {"3V3": {
                "source": "U3", "source_pin": "5", "loads_ma": loads, "reserve_ratio": 0.0, "complete": True}}})
        hits, _ = run({"U1": [50, 120]})
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertIn("不等同于确定超载", hits[0]["claim"])
        hits, _ = run({"U1": [110, 120]})
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P0", "deterministic"))

    def test_r014_rejects_load_not_on_rail_but_follows_series_bead(self):
        base = [comp("U1", [(1, "DVDD", "DVDD")]), comp("U2", [(1, "VIN", "VIN")]),
                comp("U3", [(5, "OUT", "VIN")], mpn="REG")]
        f_bad = facts(base, {"DVDD": [], "VIN": []},
                      ds=ds([fact("DS-1", "REG", None, "regulator.output_current_max", 300, "mA")]))
        params = {"power_budget": {"VIN": {"source": "U3", "source_pin": "5",
                                           "loads_ma": {"U1": [100, 200]}, "reserve_ratio": 0.2, "complete": True}}}
        hits, unknowns = rule_power_budget(f_bad, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("未确认其确实由该轨供电" in u["missing"] for u in unknowns))
        f_ok = facts(base + [comp("L1", [(1, "1", "VIN"), (2, "2", "DVDD")], value="600R")],
                     {"DVDD": [], "VIN": []},
                     ds=ds([fact("DS-1", "REG", None, "regulator.output_current_max", 300, "mA")]))
        hits, unknowns = rule_power_budget(f_ok, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 0)

    def test_r006_supply_by_pad_must_connect_to_rail(self):
        f = facts([comp("U1", [(1, "IN", "SIG"), (2, "VDD", "3V3")], mpn="M1")], {"SIG": [], "3V3": [], "1V8": []},
                  ds=ds([fact("DS-1", "M1", "1", "pin.max_offset_from_supply", 0.3, "V")]))
        params = {"rails": {"3V3": {"voltage_v": [3.0, 3.3]}, "1V8": {"voltage_v": [1.7, 1.9]}},
                  "signals": {"SIG": {"high_v": [3.5, 3.8]}},
                  "roles": {"U1": {"supply_by_pad": {"1": "1V8"}}}}
        hits, unknowns = rule_relative_supply_limit(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("没有任何引脚连接到该轨" in u["missing"] for u in unknowns))

    def test_r013_ptc_is_not_fuse_and_range_rating_crosses(self):
        ptc = facts([comp("J1", [(1, "1", "VIN")]), comp("F1", [(1, "1", "VIN"), (2, "2", "VOUT")], mpn="PTC1"),
                     comp("U2", [(1, "1", "VOUT")])], {"VIN": [], "VOUT": []},
                    ds=ds([fact("DS-1", "PTC1", None, "ptc.max_fault_current", 10, "A")]))
        hits, unknowns = rule_fuse_protection(ptc, {"fuses": [{"device": "F1", "input": "J1.1", "output": "U2.1",
                                                               "circuit_voltage_v": [4.75, 5.25],
                                                               "short_circuit_current_a": 5}]})
        self.assertEqual(hits, [])
        self.assertTrue(any("PPTC" in u["missing"] for u in unknowns))
        fuse = facts([comp("J1", [(1, "1", "VIN")]), comp("F1", [(1, "1", "VIN"), (2, "2", "VOUT")], mpn="FU1"),
                      comp("U2", [(1, "1", "VOUT")])], {"VIN": [], "VOUT": []},
                     ds=ds([fact("DS-1", "FU1", None, "fuse.rated_voltage", {"min": 20, "max": 32}, "V"),
                            fact("DS-2", "FU1", None, "fuse.breaking_capacity", 50, "A")]))
        hits, unknowns = rule_fuse_protection(fuse, {"fuses": [{"device": "F1", "input": "J1.1", "output": "U2.1",
                                                                "circuit_voltage_v": [24, 24],
                                                                "short_circuit_current_a": 5}]})
        self.assertEqual(hits[0]["severity"], "P2")
        self.assertIn("待验证", hits[0]["claim"])

    def test_dnp_cap_and_value_conflicts(self):
        comps = [comp("U1", [(1, "VDD", "VDD"), (2, "SDA", "SDA"), (3, "GND", "GND")]),
                 comp("C1", [(1, "1", "VDD"), (2, "2", "GND")], value="DNP"),
                 comp("R1", [(1, "1", "SDA"), (2, "2", "VDD")], value="10kΩ")]
        f = facts(comps, {"VDD": [], "SDA": [], "GND": []})
        hits, _ = rule_supply_decoupling(f, {})
        self.assertEqual(len(hits), 1)
        f["project"]["value_conflicts"] = [{"designator": "R1", "field": "value", "values": []}]
        hits, unknowns = rule_pullup_network(f, {"pullups": [{"net": "SDA", "rail": "VDD", "min_ohm": 1000, "max_ohm": 20000}]})
        self.assertEqual(hits, [])
        self.assertTrue(any("冲突" in u["missing"] for u in unknowns))
        hits, unknowns = rule_pullup_network(f, {"pullups": [{"net": "SDA", "rail": "SDA"}]})
        self.assertTrue(any("同名" in u["missing"] for u in unknowns))

    def test_duplicate_pin_names_are_not_arbitrarily_selected(self):
        c = comp("U1", [(1, "EN", "A"), (2, "EN", "B"), (3, "VDD", "V")])
        self.assertIsNone(_find_pin(c, "EN"))
        self.assertEqual(_find_pin(c, "3")["net"], "V")

    def test_r017_rotated_pad_exact_vs_bbox_only(self):
        p = pad(0, 0, shape="RECT", rot=45.0, w=4.0, h=1.0)
        # corner of axis-aligned bbox touches area, but rotated rectangle does not
        # bbox half extents ~1.77; probe a small keepout near (+1.7,+1.7) corner
        self.assertEqual(_pad_rect_overlap(p, [1.6, 1.6, 2.0, 2.0]), "none")
        oval = pad(0, 0, shape="OVAL", w=1.0, h=1.0)
        self.assertEqual(_pad_rect_overlap(oval, [0.4, 0.4, 0.6, 0.6]), "approx")
        f = facts([comp("X1", [(1, "1", "GND")])], {"GND": []},
                  geo={"pads": {"X1": {"1": oval}}, "tracks": [], "vias": [], "pours": []})
        hits, _ = rule_keepout_clearance(f, {"geometry": {"keepouts": [
            {"name": "k", "bbox_mm": [0.4, 0.4, 0.6, 0.6], "forbid": ["components"], "layers": [1]}]}})
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P2", "inferred"))
        self.assertIn("仅按轴向包围盒重叠", hits[0]["claim"])

    def test_copper_exact_simple_requires_complete_geometry(self):
        geo = {"pads": {"A": {"1": pad(0, 0)}, "B": {"1": pad(5, 0)}},
               "tracks": [{"net": "N", "layer": 1, "x1_mm": 0, "y1_mm": 0, "x2_mm": 3, "y2_mm": 0, "width_mm": 0.2}],
               "vias": [], "pours": [],
               "unparsed_primitives": [{"type": "LINE", "net": "N", "reason": "线段缺少坐标"}]}
        summary = build_copper_graph(geo).net_summary("N")
        self.assertFalse(summary["exact_simple"])
        f = facts([comp("A", [(1, "1", "N")]), comp("B", [(1, "1", "N")])],
                  {"N": [{"designator": "A", "pad": "1"}, {"designator": "B", "pad": "1"}]}, geo=geo)
        hits, unknowns = rule_copper_open(f, {})
        self.assertEqual(hits, [])
        self.assertTrue(any("未完整解析" in u["missing"] for u in unknowns))
        # once the unparsed primitive is removed, the simple open net is deterministic
        geo2 = dict(geo, unparsed_primitives=[])
        f2 = facts([comp("A", [(1, "1", "N")]), comp("B", [(1, "1", "N")])],
                   {"N": [{"designator": "A", "pad": "1"}, {"designator": "B", "pad": "1"}]}, geo=geo2)
        hits, unknowns = rule_copper_open(f2, {})
        self.assertEqual(unknowns, [])
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "deterministic"))


class ContractAndToolingV014Tests(unittest.TestCase):
    def test_schema_rejects_inverted_timing_and_nested_typos_and_template(self):
        with self.assertRaises(ValueError):
            validate_params({"timing": {"3V3": {"min_ms": 5, "max_ms": 2}}})
        with self.assertRaises(ValueError):
            validate_params({"timing": {"3V3": {"min_ms": 5}}})
        with self.assertRaises(ValueError):
            validate_params({"power_budget": {"3V3": {"source": "U1", "loads_ma": {"U2": 1},
                                                     "reserve_rato": 0.1, "complete": True}}})
        with self.assertRaises(ValueError):
            validate_params({"pullups": [], "_status": "unconfirmed_template"})
        validate_params({"timing": {"3V3": {"min_ms": 1, "max_ms": 2}}})

    def test_output_guard_rejects_project_inside_and_template_cli(self):
        project = ROOT / "tests" / "fixtures" / "AD5941-EIS"
        with self.assertRaises(ValueError):
            ensure_output_safe(project, project / "subdir")
        with self.assertRaises(ValueError):
            ensure_output_safe(project, project)
        import importlib.util
        spec = importlib.util.spec_from_file_location("template_facts", ROOT / "scripts" / "template_facts.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        inside = project / "__should_not_exist__"
        rc = mod.main([str(project), "--out", str(inside)])
        self.assertEqual(rc, 2)
        self.assertFalse(inside.exists())

    def test_report_schema_fingerprint_reason_codes_and_questions(self):
        ds_file = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")], {"SIG": []},
                        ds=ds([fact("DS-1", "M1", "1", "pin.abs_max_voltage", 3.6, "V")]))
        runs, hits, unknowns = run_rules(ds_file, {"signals": {"SIG": {"high_v": [4.0, 4.2]}}})
        # add a params-like evidence locator by constructing a synthetic unknown
        unknowns.append({"about": "R-007", "missing": "injection_checks[0] 缺少 pin.clamp_model 手册事实",
                         "how_to_get": "补充 DS-1"})
        report = build_report(ds_file, runs, hits, unknowns, "tests/fixtures/AD5941-EIS", "cmd")
        self.assertEqual(report["schema_version"], "1.1")
        self.assertTrue(report["findings"][0]["fingerprint"].startswith("sha256:"))
        self.assertTrue(report["findings"][0]["target_key"])
        self.assertIn("abs_max_voltage.violation", report["findings"][0]["reason_code"])
        self.assertTrue(report["next_questions"])
        self.assertTrue(report["unknowns"][0]["target"])
        self.assertTrue(report["unknowns"][0]["reason_code"])
        self.assertIn("field", report["unknowns"][0])
        # source path/array-index changes must not change structural tokens
        from bdrc.report import _stable_tokens
        h1 = {"evidence": [{"source": "a/params.json", "locator": "injection_checks[0]（victim=U1.5）"}]}
        h2 = {"evidence": [{"source": "b/params.json", "locator": "injection_checks[7]（victim=U1.5）"}]}
        self.assertEqual(_stable_tokens(h1), _stable_tokens(h2))

    def test_netlist_gate_keeps_r009_and_marks_info(self):
        hits = [
            {"rule": "R-009", "severity": "P1", "channel": "deterministic", "claim": "timing"},
            {"rule": "R-003", "severity": "INFO", "channel": "deterministic", "claim": "info"},
            {"rule": "R-004", "severity": "P1", "channel": "deterministic", "claim": "pullup"},
        ]
        loose = []
        affected = apply_netlist_gate(hits, loose, {"summary": {"netlist_errors": 1}})
        self.assertEqual(affected, 2)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "deterministic"))
        self.assertEqual((hits[1]["severity"], hits[1]["channel"]), ("INFO", "inferred"))
        self.assertEqual((hits[2]["severity"], hits[2]["channel"]), ("P2", "inferred"))
        self.assertTrue(any("Netlist Error" in u["missing"] for u in loose))

    def test_benchmark_project_resolution_and_public_replay(self):
        spec = __import__("importlib.util").util.spec_from_file_location(
            "benchmark_project", ROOT / "tools" / "benchmark_project.py")
        mod = __import__("importlib.util").util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIsNone(mod.resolve_project("local:NotThere", None))
        res = mod.run_case({"id": "X", "capability": "c", "kind": "violation", "expected": {"rule": "R-005"}},
                           "tests/fixtures/AD5941-EIS", ROOT / "out", None) if False else None
        manifest = json.loads((ROOT / "benchmark" / "replay_manifest_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["cases"]), 16)
        for case in manifest["cases"]:
            if case.get("params"):
                validate_params(case["params"])


if __name__ == "__main__":
    unittest.main()
