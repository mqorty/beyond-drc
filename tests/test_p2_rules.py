import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import build_facts
from bdrc.geometry import parse_pour_path
from bdrc.rules import rule_fuse_protection, rule_keepout_clearance


def comp(designator, pins, device="PART", mpn=None, value=None):
    return {
        "designator": designator,
        "device": device,
        "manufacturer_part": mpn,
        "value": value,
        "value_source": "schematic_instance" if value else None,
        "pins": [
            {"pad": str(pad), "pin": pin, "net": net, "type": None, "net_known": True}
            for pad, pin, net in pins
        ],
    }


def make_ds(entries):
    facts = []
    for index, entry in enumerate(entries, 1):
        mpn, pin, prop, value, unit = entry[:5]
        condition = entry[5] if len(entry) > 5 else None
        fact = {
            "id": f"DS-{index:03d}",
            "mpn": mpn,
            "pin": pin,
            "property": prop,
            "value": value,
            "unit": unit,
            "kind": "guaranteed",
            "source": {
                "file": "demo.pdf", "sha256": "a" * 64, "revision": "A",
                "page": 1, "quote": "demo quote",
            },
        }
        if condition is not None:
            fact["condition"] = condition
        facts.append(fact)
    return {"path": "demo-facts.json", "sha256": "b" * 64, "facts": facts}


def facts(components, nets=None, geo=None, ds=None):
    return {
        "project": {"pcb_files": ["pcb/PCB1.epcb2"]},
        "components": components,
        "nets": nets or {},
        "geometry": geo or {},
        "_datasheet": ds,
    }


class FuseProtectionTests(unittest.TestCase):
    def _components(self):
        return [
            comp("J1", [(1, "VBUS", "VIN")]),
            comp("F1", [(1, "1", "VIN"), (2, "2", "VBUS_OUT")], device="FUSE", mpn="FU1"),
            comp("U2", [(1, "VBUS", "VBUS_OUT")]),
        ]

    def _facts(self, ds_entries=None):
        if ds_entries is None:
            ds_entries = [
                ("FU1", None, "fuse.rated_voltage", 32.0, "V"),
                ("FU1", None, "fuse.breaking_capacity", 50.0, "A"),
            ]
        return facts(self._components(), {"VIN": [], "VBUS_OUT": []}, ds=make_ds(ds_entries))

    def _params(self, **extra):
        spec = {
            "device": "F1", "input": "J1.1", "output": "U2.1",
            "circuit_voltage_v": [4.75, 5.25], "short_circuit_current_a": 10,
        }
        spec.update(extra)
        return {"fuses": [spec]}

    def test_compliant_fuse_passes(self):
        hits, unknowns = rule_fuse_protection(self._facts(), self._params())
        self.assertEqual(hits, [])
        self.assertTrue(any("走线顺序" in u["missing"] for u in unknowns))

    def test_rated_voltage_below_circuit_is_p0(self):
        f = self._facts([
            ("FU1", None, "fuse.rated_voltage", 16.0, "V"),
            ("FU1", None, "fuse.breaking_capacity", 50.0, "A"),
        ])
        hits, _ = rule_fuse_protection(f, self._params(circuit_voltage_v=[20.0, 24.0]))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-013", "P0", "deterministic"))
        self.assertIn("额定电压 16V", hits[0]["claim"])
        self.assertIn("24V", hits[0]["claim"])

    def test_rated_voltage_interval_crossing_is_inferred(self):
        f = self._facts([
            ("FU1", None, "fuse.rated_voltage", 16.0, "V"),
            ("FU1", None, "fuse.breaking_capacity", 50.0, "A"),
        ])
        hits, _ = rule_fuse_protection(f, self._params(circuit_voltage_v=[12.0, 24.0]))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-013", "P2", "inferred"))
        self.assertTrue(hits[0]["claim"].startswith("待验证："))

    def test_capacitor_across_fuse_is_not_bypass(self):
        f = self._facts()
        f["components"].append(comp("C9", [(1, "1", "VIN"), (2, "2", "VBUS_OUT")], value="100nF"))
        hits, unknowns = rule_fuse_protection(f, self._params())
        self.assertFalse(any("C9" in h["claim"] for h in hits))
        self.assertFalse(any("C9" in u["missing"] for u in unknowns))

    def test_zero_ohm_shunt_across_fuse_is_bypass(self):
        f = self._facts()
        f["components"].append(comp("R9", [(1, "1", "VIN"), (2, "2", "VBUS_OUT")], value="0Ω"))
        hits, _ = rule_fuse_protection(f, self._params())
        self.assertTrue(any("R9" in h["claim"] and "并联路径" in h["claim"] for h in hits))

    def test_unknown_resistor_across_fuse_is_unknown(self):
        f = self._facts()
        f["components"].append(comp("R9", [(1, "1", "VIN"), (2, "2", "VBUS_OUT")], value="??"))
        hits, unknowns = rule_fuse_protection(f, self._params())
        self.assertFalse(any("R9" in h["claim"] for h in hits))
        self.assertTrue(any("R9" in u["missing"] for u in unknowns))

    def test_breaking_capacity_below_short_current_is_p0(self):
        f = self._facts([
            ("FU1", None, "fuse.rated_voltage", 32.0, "V"),
            ("FU1", None, "fuse.breaking_capacity", 20.0, "A"),
        ])
        hits, _ = rule_fuse_protection(f, self._params(short_circuit_current_a=[25, 40]))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P0", "deterministic"))
        self.assertIn("分断能力 20A", hits[0]["claim"])

    def test_breaking_capacity_interval_crossing_is_inferred(self):
        f = self._facts([
            ("FU1", None, "fuse.rated_voltage", 32.0, "V"),
            ("FU1", None, "fuse.breaking_capacity", 15.0, "A"),
        ])
        hits, _ = rule_fuse_protection(f, self._params(short_circuit_current_a=[10, 20]))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertTrue(hits[0]["claim"].startswith("待验证："))

    def test_parallel_bypass_component_is_p1(self):
        f = self._facts()
        f["components"].append(comp("L1", [(1, "1", "VIN"), (2, "2", "VBUS_OUT")]))
        hits, _ = rule_fuse_protection(f, self._params())
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P1")
        self.assertIn("L1", hits[0]["claim"])
        self.assertIn("并联路径", hits[0]["claim"])

    def test_diode_across_fuse_is_unknown_not_bypass(self):
        f = self._facts()
        f["components"].append(comp("D1", [(1, "A", "VIN"), (2, "K", "VBUS_OUT")]))
        hits, unknowns = rule_fuse_protection(f, self._params())
        self.assertFalse(any("D1" in h["claim"] for h in hits))
        self.assertTrue(any("D1" in u["missing"] for u in unknowns))

    def test_same_net_input_output_is_p1(self):
        f = self._facts()
        for c in f["components"]:
            if c["designator"] == "U2":
                c["pins"][0]["net"] = "VIN"
        hits, _ = rule_fuse_protection(f, self._params(output="U2.1"))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P1")
        self.assertIn("未串联", hits[0]["claim"])

    def test_fuse_not_bridging_path_is_p1(self):
        f = self._facts()
        for c in f["components"]:
            if c["designator"] == "F1":
                c["pins"][1]["net"] = "OTHER"
        hits, _ = rule_fuse_protection(f, self._params())
        self.assertEqual(len(hits), 1)
        self.assertIn("未跨接", hits[0]["claim"])

    def test_missing_circuit_voltage_is_unknown(self):
        hits, unknowns = rule_fuse_protection(self._facts(), self._params(circuit_voltage_v=None))
        self.assertEqual(hits, [])
        self.assertTrue(any("circuit_voltage_v" in u["missing"] for u in unknowns))

    def test_rails_fallback_for_circuit_voltage(self):
        params = self._params(circuit_voltage_v=None)
        params["rails"] = {"VIN": {"voltage_v": [30.0, 40.0]}}
        hits, _ = rule_fuse_protection(self._facts(), params)
        self.assertEqual(len(hits), 1)
        self.assertIn("额定电压", hits[0]["claim"])

    def test_missing_short_circuit_current_is_unknown(self):
        hits, unknowns = rule_fuse_protection(self._facts(), self._params(short_circuit_current_a=None))
        self.assertEqual(hits, [])
        self.assertTrue(any("short_circuit_current_a" in u["missing"] for u in unknowns))

    def test_missing_datasheet_facts_are_unknowns(self):
        hits, unknowns = rule_fuse_protection(self._facts([]), self._params())
        self.assertEqual(hits, [])
        missing = " ".join(u["missing"] for u in unknowns)
        self.assertIn("fuse.rated_voltage", missing)
        self.assertIn("fuse.breaking_capacity", missing)

    def test_trip_time_slower_than_allowed_is_inferred(self):
        ds = [
            ("FU1", None, "fuse.rated_voltage", 32.0, "V"),
            ("FU1", None, "fuse.breaking_capacity", 50.0, "A"),
            ("FU1", None, "fuse.trip_time", 8.0, "ms", {"current_a": 10}),
            ("FU1", None, "fuse.trip_time", 2.0, "ms", {"current_a": 20}),
        ]
        hits, _ = rule_fuse_protection(self._facts(ds), self._params(max_clear_ms=5))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertIn("8ms", hits[0]["claim"])
        hits2, _ = rule_fuse_protection(self._facts(ds), self._params(max_clear_ms=10))
        self.assertEqual(hits2, [])

    def test_trip_time_point_not_covering_short_current_is_unknown(self):
        ds = [
            ("FU1", None, "fuse.rated_voltage", 32.0, "V"),
            ("FU1", None, "fuse.breaking_capacity", 50.0, "A"),
            ("FU1", None, "fuse.trip_time", 2.0, "ms", {"current_a": 20}),
        ]
        hits, unknowns = rule_fuse_protection(self._facts(ds), self._params(max_clear_ms=5))
        self.assertEqual(hits, [])
        self.assertTrue(any("fuse.trip_time" in u["missing"] for u in unknowns))

    def test_device_not_in_components_is_unknown(self):
        hits, unknowns = rule_fuse_protection(self._facts(), self._params(device="F9"))
        self.assertEqual(hits, [])
        self.assertIn("F9", unknowns[0]["missing"])

    def test_no_fuses_not_applicable(self):
        self.assertEqual(rule_fuse_protection(self._facts(), {}), ([], []))


class KeepoutClearanceTests(unittest.TestCase):
    def _pads(self):
        return {
            "X1": {
                "1": {"x_mm": 10.0, "y_mm": 10.0, "width_mm": 2.0, "height_mm": 1.5, "layer": 1, "net": "XTAL1"},
                "2": {"x_mm": 12.5, "y_mm": 10.0, "width_mm": 2.0, "height_mm": 1.5, "layer": 1, "net": "XTAL2"},
            },
            "R1": {
                "1": {"x_mm": 25.0, "y_mm": 25.0, "width_mm": 1.0, "height_mm": 0.6, "layer": 1, "net": "A"},
            },
        }

    def _geo(self):
        return {
            "pads": self._pads(),
            "tracks": [
                {"net": "SIG", "layer": 1, "x1_mm": 5.0, "y1_mm": 10.0, "x2_mm": 15.0, "y2_mm": 10.0, "width_mm": 0.2},
                {"net": "FAR", "layer": 1, "x1_mm": 30.0, "y1_mm": 30.0, "x2_mm": 35.0, "y2_mm": 30.0, "width_mm": 0.2},
                {"net": "L2", "layer": 2, "x1_mm": 10.0, "y1_mm": 8.0, "x2_mm": 10.0, "y2_mm": 12.0, "width_mm": 0.2},
            ],
            "vias": [
                {"net": "GND", "x_mm": 10.5, "y_mm": 10.0, "diameter_mm": 0.6, "hole_mm": 0.3, "via_type": "NORMAL"},
                {"net": "FAR", "x_mm": 30.0, "y_mm": 10.0, "diameter_mm": 0.6, "hole_mm": 0.3, "via_type": "NORMAL"},
            ],
            "pours": [
                {"net": "GND", "layer": 1, "name": "P1", "polygons": [[(0.0, 5.0), (20.0, 5.0), (20.0, 15.0), (0.0, 15.0)]]},
                {"net": "FAR", "layer": 2, "name": "P2", "polygons": [[(40.0, 40.0), (50.0, 40.0), (50.0, 50.0), (40.0, 50.0)]]},
            ],
        }

    def _facts(self, geo=None):
        comps = [
            comp("X1", [(1, "1", "XTAL1"), (2, "2", "XTAL2")]),
            comp("R1", [(1, "1", "A")]),
        ]
        return facts(comps, {"XTAL1": [], "XTAL2": [], "A": []}, geo=geo if geo is not None else self._geo())

    def _params(self, **extra):
        spec = {"name": "X1 keepout", "component": "X1"}
        spec.update(extra)
        return {"geometry": {"keepouts": [spec]}}

    def test_keepout_detects_tracks_vias_pours_components(self):
        hits, unknowns = rule_keepout_clearance(self._facts(), self._params(forbid=["tracks", "vias", "pours", "components"], layers=[1]))
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        hit = hits[0]
        self.assertEqual((hit["rule"], hit["severity"], hit["channel"]), ("R-017", "P1", "deterministic"))
        self.assertIn("走线 SIG", hit["claim"])
        self.assertIn("过孔 GND", hit["claim"])
        self.assertIn("覆铜 P1", hit["claim"])
        # R1 is outside the X1 region; no component conflict here
        self.assertNotIn("器件 R1", hit["claim"])

    def test_component_overlap_is_detected_unless_exempt(self):
        geo = self._geo()
        geo["pads"]["R1"]["1"].update({"x_mm": 10.5, "y_mm": 10.5})
        params = self._params(forbid=["components"], exempt_components=[])
        hits, _ = rule_keepout_clearance(self._facts(geo), params)
        self.assertEqual(len(hits), 1)
        self.assertIn("器件 R1", hits[0]["claim"])
        params_ex = self._params(forbid=["components"], exempt_components=["R1"])
        self.assertEqual(rule_keepout_clearance(self._facts(geo), params_ex)[0], [])

    def test_layer_filter_excludes_other_layer(self):
        params = self._params(forbid=["tracks", "pours"], layers=[2])
        hits, _ = rule_keepout_clearance(self._facts(), params)
        self.assertEqual(len(hits), 1)
        # only L2 track intersects; P1 is on layer 1 and must be ignored
        self.assertIn("走线 L2", hits[0]["claim"])
        self.assertNotIn("覆铜 P1", hits[0]["claim"])

    def test_exempt_nets_remove_copper_conflicts(self):
        params = self._params(forbid=["tracks", "vias", "pours"], layers=[1], exempt_nets=["GND", "SIG"])
        hits, _ = rule_keepout_clearance(self._facts(), params)
        self.assertEqual(hits, [])

    def test_clean_keepout_passes(self):
        geo = self._geo()
        geo["tracks"] = [geo["tracks"][1]]
        geo["vias"] = [geo["vias"][1]]
        geo["pours"] = [geo["pours"][1]]
        geo["pads"].pop("R1")
        self.assertEqual(rule_keepout_clearance(self._facts(geo), self._params())[0], [])

    def test_bbox_mm_region_works_without_component(self):
        params = {"geometry": {"keepouts": [{"name": "manual", "bbox_mm": [9.0, 9.0, 11.0, 11.0], "forbid": ["vias"]}]}}
        hits, _ = rule_keepout_clearance(self._facts(), params)
        self.assertEqual(len(hits), 1)
        self.assertIn("过孔 GND", hits[0]["claim"])
        self.assertIn("bbox [9,9,11,11]mm", hits[0]["claim"])

    def test_track_crossing_rect_without_endpoint_inside(self):
        geo = self._geo()
        geo["tracks"] = [
            {"net": "CROSS", "layer": 1, "x1_mm": 0.0, "y1_mm": 10.0, "x2_mm": 20.0, "y2_mm": 10.0, "width_mm": 0.2}
        ]
        geo["vias"] = []
        geo["pours"] = []
        params = self._params(forbid=["tracks"], layers=[1])
        hits, _ = rule_keepout_clearance(self._facts(geo), params)
        self.assertEqual(len(hits), 1)
        self.assertIn("走线 CROSS", hits[0]["claim"])

    def test_pour_polygon_containing_region_is_detected(self):
        geo = self._geo()
        geo["tracks"] = []
        geo["vias"] = []
        geo["pours"] = [
            {"net": "BIG", "layer": 1, "name": "BIG", "polygons": [[(0.0, 0.0), (50.0, 0.0), (50.0, 50.0), (0.0, 50.0)]]}
        ]
        params = self._params(forbid=["pours"], layers=[1])
        hits, _ = rule_keepout_clearance(self._facts(geo), params)
        self.assertEqual(len(hits), 1)
        self.assertIn("覆铜 BIG", hits[0]["claim"])

    def test_margin_expands_region(self):
        geo = self._geo()
        geo["tracks"] = [
            {"net": "EDGE", "layer": 1, "x1_mm": 14.2, "y1_mm": 10.0, "x2_mm": 14.2, "y2_mm": 11.0, "width_mm": 0.2}
        ]
        geo["vias"] = []
        geo["pours"] = []
        params = self._params(forbid=["tracks"], layers=[1], margin_mm=0.0)
        # X1 pads span x in [9,13.5]; track at 14.2 is outside without margin
        self.assertEqual(rule_keepout_clearance(self._facts(geo), params)[0], [])
        params_m = self._params(forbid=["tracks"], layers=[1], margin_mm=1.0)
        self.assertEqual(len(rule_keepout_clearance(self._facts(geo), params_m)[0]), 1)

    def test_missing_source_component_geometry_is_unknown(self):
        hits, unknowns = rule_keepout_clearance(self._facts(), {"geometry": {"keepouts": [{"component": "X9"}]}})
        self.assertEqual(hits, [])
        self.assertIn("焊盘几何", unknowns[0]["missing"])

    def test_missing_region_definition_is_unknown(self):
        hits, unknowns = rule_keepout_clearance(self._facts(), {"geometry": {"keepouts": [{"name": "bad"}]}})
        self.assertEqual(hits, [])
        self.assertIn("component 或 bbox_mm", unknowns[0]["missing"])

    def test_empty_copper_geometry_is_unknown(self):
        geo = {"pads": self._pads(), "tracks": [], "vias": [], "pours": []}
        hits, unknowns = rule_keepout_clearance(self._facts(geo), self._params(forbid=["tracks"]))
        self.assertEqual(hits, [])
        self.assertIn("未解析到走线/过孔/覆铜几何", unknowns[0]["missing"])

    def test_unparsed_pour_geometry_is_unknown(self):
        geo = self._geo()
        geo["pours"].append({"net": "BAD", "layer": 1, "name": "BAD", "polygons": None})
        hits, unknowns = rule_keepout_clearance(self._facts(geo), self._params(forbid=["pours"]))
        self.assertTrue(any("缺少可解析的填充/边界几何" in u["missing"] for u in unknowns))
        # the other parseable pour must still be checked (partial abstention)
        self.assertTrue(any("覆铜" in h["claim"] for h in hits))

    def test_invalid_margin_is_unknown(self):
        hits, unknowns = rule_keepout_clearance(self._facts(), self._params(margin_mm=-1))
        self.assertEqual(hits, [])
        self.assertIn("margin_mm", unknowns[0]["missing"])

    def test_bad_forbid_category_is_unknown(self):
        hits, unknowns = rule_keepout_clearance(self._facts(), self._params(forbid=["silkscreen"]))
        self.assertEqual(hits, [])
        self.assertIn("未知类别", unknowns[0]["missing"])

    def test_no_keepouts_not_applicable(self):
        self.assertEqual(rule_keepout_clearance(self._facts(), {}), ([], []))

    def test_pour_path_parser(self):
        rect = parse_pour_path([["R", 0, 0, 100, 50, 0, 0]])
        self.assertEqual(len(rect), 1)
        self.assertEqual(len(rect[0]), 4)
        poly = parse_pour_path([[0, 0, "L", 100, 0, 100, 50, 0, 50, 0, 0]])
        self.assertEqual(len(poly[0]), 5)
        self.assertIsNone(parse_pour_path([[0, 0, "ARC", 90, 10, 10]]))
        self.assertIsNone(parse_pour_path([]))

    def test_fixture_geometry_pours_have_polygons(self):
        f = build_facts(ROOT / "tests" / "fixtures" / "AD5941-EIS")
        self.assertTrue(any(p.get("polygons") for p in f["geometry"]["pours"]))


if __name__ == "__main__":
    unittest.main()
