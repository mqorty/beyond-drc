import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.datasheet import load_datasheet, lookup
from bdrc.eprj3 import build_facts
from bdrc.rules import (
    rule_abs_max_voltage,
    rule_decap_distance,
    rule_power_budget,
    rule_power_sequence,
    rule_relative_supply_limit,
)


def comp(designator, pins, device="PART", mpn=None):
    return {
        "designator": designator,
        "device": device,
        "manufacturer_part": mpn,
        "value": None,
        "pins": [
            {"pad": str(pad), "pin": pin, "net": net, "type": None, "net_known": True}
            for pad, pin, net in pins
        ],
    }


def make_ds(entries):
    facts = []
    for index, (mpn, pin, prop, value, unit) in enumerate(entries, 1):
        facts.append({
            "id": f"DS-{index:03d}", "mpn": mpn, "pin": pin, "property": prop,
            "value": value, "unit": unit, "kind": "guaranteed",
            "source": {"file": "demo.pdf", "sha256": "a" * 64, "revision": "A", "page": 1, "quote": "demo quote"},
        })
    return {"path": "demo-facts.json", "sha256": "b" * 64, "facts": facts}


def facts(components, geo=None, ds=None):
    return {"project": {"pcb_files": ["pcb/PCB1.epcb2"]}, "components": components, "nets": {},
            "geometry": geo or {}, "_datasheet": ds}


class AbsMaxVoltageTests(unittest.TestCase):
    def test_range_above_abs_max_is_p0(self):
        f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")],
                  ds=make_ds([("M1", "1", "pin.abs_max_voltage", 3.5, "V")]))
        hits, unknowns = rule_abs_max_voltage(f, {"signals": {"SIG": {"high_v": [3.6, 3.9]}}})
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-005", "P0", "deterministic"))
        self.assertTrue(any("DS-001" in ref["locator"] for ref in hits[0]["evidence"]))

    def test_range_within_limit_passes(self):
        f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")],
                  ds=make_ds([("M1", "1", "pin.abs_max_voltage", 4.0, "V")]))
        self.assertEqual(rule_abs_max_voltage(f, {"signals": {"SIG": {"high_v": [3.0, 3.6]}}})[0], [])

    def test_missing_datasheet_fact_is_unknown(self):
        f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")], ds=make_ds([]))
        hits, unknowns = rule_abs_max_voltage(f, {"signals": {"SIG": {"high_v": [3.0, 3.6]}}})
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)
        self.assertIn("pin.abs_max_voltage", unknowns[0]["missing"])

    def test_no_voltage_intent_is_not_applicable(self):
        f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")])
        self.assertEqual(rule_abs_max_voltage(f, {}), ([], []))


class RelativeSupplyLimitTests(unittest.TestCase):
    def test_signal_above_supply_offset_is_p0(self):
        f = facts([comp("U2", [(1, "IN", "SIG"), (8, "VDD", "3V3")], mpn="M2")],
                  ds=make_ds([("M2", "1", "pin.max_offset_from_supply", 0.3, "V")]))
        params = {"rails": {"3V3": {"voltage_v": [1.71, 1.89]}},
                  "signals": {"SIG": {"high_v": [3.0, 3.3]}}}
        hits, unknowns = rule_relative_supply_limit(f, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P0")

    def test_within_offset_passes(self):
        f = facts([comp("U2", [(1, "IN", "SIG"), (8, "VDD", "3V3")], mpn="M2")],
                  ds=make_ds([("M2", "1", "pin.max_offset_from_supply", 2.0, "V")]))
        params = {"rails": {"3V3": {"voltage_v": [1.71, 1.89]}},
                  "signals": {"SIG": {"high_v": [3.0, 3.3]}}}
        self.assertEqual(rule_relative_supply_limit(f, params)[0], [])


class PowerSequenceTests(unittest.TestCase):
    def test_sequence_violation_is_p1(self):
        params = {"timing": {"3V3": [1, 2], "1V8": [4, 6]},
                  "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 6}]}
        hits, unknowns = rule_power_sequence({}, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"]), ("R-009", "P1"))

    def test_sequence_boundary_crossing_is_inferred(self):
        params = {"timing": {"3V3": [1, 2], "1V8": [4, 6]},
                  "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 3}]}
        hits, _ = rule_power_sequence({}, params)
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P2", "inferred"))

    def test_missing_event_timing_is_unknown(self):
        params = {"timing": {"3V3": [1, 2]},
                  "sequence_requirements": [{"first": "3V3", "second": "1V8", "min_delay_ms": 3}]}
        hits, unknowns = rule_power_sequence({}, params)
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)


class PowerBudgetTests(unittest.TestCase):
    def _f(self, rating, unit="mA", complete=True):
        comps = [comp("U1", [(1, "VDD", "3V3")]), comp("U2", [(1, "VDD", "3V3")]), comp("U3", [(1, "VOUT", "3V3")], device="REG", mpn="REG")]
        ds = make_ds([("REG", None, "regulator.output_current_max", rating, unit)])
        params = {"power_budget": {"3V3": {
            "source": "U3", "loads_ma": {"U1": [50, 100], "U2": [20, 60]},
            "reserve_ratio": 0.2, "complete": complete}}}
        return comps, ds, params

    def test_min_total_exceeding_rating_is_p0(self):
        comps, ds, params = self._f(150)
        params["power_budget"]["3V3"]["loads_ma"] = {"U1": [111, 120], "U2": [40, 50]}
        hits, unknowns = rule_power_budget(facts(comps, ds=ds), params)
        self.assertEqual(unknowns, [])
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P0", "deterministic"))
        self.assertIn("151", hits[0]["claim"])
        self.assertIn("170", hits[0]["claim"])

    def test_upper_bound_only_exceeding_rating_is_p1_inferred(self):
        comps, ds, params = self._f(150)
        hits, unknowns = rule_power_budget(facts(comps, ds=ds), params)
        self.assertEqual(unknowns, [])
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertIn("160", hits[0]["claim"])
        self.assertIn("最小合计 70", hits[0]["claim"])
        self.assertIn("不等同于确定超载", hits[0]["claim"])

    def test_exceed_derated_is_p1(self):
        comps, ds, params = self._f(180)
        hits, _ = rule_power_budget(facts(comps, ds=ds), params)
        self.assertEqual(hits[0]["severity"], "P1")
        self.assertIn("144", hits[0]["claim"])

    def test_within_budget_and_amp_unit_pass(self):
        comps, ds, params = self._f(0.5, "A")
        self.assertEqual(rule_power_budget(facts(comps, ds=ds), params)[0], [])

    def test_incomplete_budget_is_unknown(self):
        comps, ds, params = self._f(150, complete=False)
        hits, unknowns = rule_power_budget(facts(comps, ds=ds), params)
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)


class GeometryTests(unittest.TestCase):
    def _geo(self):
        return {"pads": {
            "C1": {"2": {"x_mm": 10.0, "y_mm": 10.0, "net": "3V3"}},
            "U2": {"8": {"x_mm": 14.0, "y_mm": 10.0, "net": "3V3"}},
        }}

    def test_decap_too_far_is_p1_with_coordinates(self):
        f = facts(
            [comp("C1", [(1, "1", "GND"), (2, "2", "3V3")]),
             comp("U2", [(8, "VDD", "3V3")])],
            geo=self._geo(),
        )
        params = {"geometry": {"decap_max_mm": 2.0},
                  "roles": {"C1": {"role": "decoupling", "target": "U2.8"}}}
        hits, unknowns = rule_decap_distance(f, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"]), ("R-015", "P1"))
        self.assertIn("4.000mm", hits[0]["claim"])
        self.assertTrue(any("(14.0,10.0)mm" in ref["locator"] for ref in hits[0]["evidence"]))

    def test_within_threshold_passes(self):
        f = facts(
            [comp("C1", [(1, "1", "GND"), (2, "2", "3V3")]),
             comp("U2", [(8, "VDD", "3V3")])],
            geo=self._geo(),
        )
        params = {"geometry": {"decap_max_mm": 5.0},
                  "roles": {"C1": {"role": "decoupling", "target": "U2.8"}}}
        self.assertEqual(rule_decap_distance(f, params)[0], [])

    def test_missing_geometry_pad_is_unknown(self):
        f = facts([comp("C1", [(2, "2", "3V3")]), comp("U2", [(8, "VDD", "3V3")])], geo={})
        params = {"geometry": {"decap_max_mm": 2.0},
                  "roles": {"C1": {"role": "decoupling", "target": "U2.8"}}}
        hits, unknowns = rule_decap_distance(f, params)
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)


class DatasheetAndGeometryExtractionTests(unittest.TestCase):
    def test_load_and_conflict(self):
        payload = {"schema_version": 1, "facts": [
            {"id": "DS-1", "mpn": "M1", "pin": "1", "property": "pin.abs_max_voltage", "value": 3.5, "unit": "V",
             "source": {"file": "a.pdf", "sha256": "a" * 64, "revision": "A", "page": 1, "quote": "q"}},
            {"id": "DS-2", "mpn": "M1", "pin": "1", "property": "pin.abs_max_voltage", "value": 4.0, "unit": "V",
             "source": {"file": "a.pdf", "sha256": "a" * 64, "revision": "B", "page": 1, "quote": "q"}},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "datasheet.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            ds = load_datasheet(path)
            status, hits = lookup(ds, {"M1"}, "1", "pin.abs_max_voltage")
            self.assertEqual(status, "conflict")
            self.assertEqual(len(hits), 2)

    def test_invalid_datasheet_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text(json.dumps({"facts": [{"id": "x"}]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_datasheet(path)

    def test_fixture_geometry_pads_extracted(self):
        f = build_facts(ROOT / "tests" / "fixtures" / "AD5941-EIS")
        geo = f["geometry"]
        self.assertGreater(len(geo["pads"]), 30)
        self.assertIn("x_mm", next(iter(next(iter(geo["pads"].values())).values())))
        self.assertEqual(geo["units"], "mm")


if __name__ == "__main__":
    unittest.main()
