"""Tests for v0.11.0 trust & soundness changes (schema, intervals, datasheet v2, report)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.datasheet import load_datasheet, lookup
from bdrc.interval import compare_upper, normalize
from bdrc.rules import (
    rule_abs_max_voltage,
    rule_backfeed_injection,
    rule_backfeed_path,
    rule_power_budget,
    rule_relative_supply_limit,
    rule_tvs_protection,
    run_rules,
    validate_params,
)
from bdrc.report import build_report

CLI = ROOT / "scripts" / "beyond_drc.py"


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


def facts(components, nets=None, geo=None, ds=None, params=None):
    return {
        "project": {"pcb_files": ["pcb/PCB1.epcb2"]},
        "components": components,
        "nets": nets if nets is not None else {},
        "geometry": geo or {},
        "_datasheet": ds,
    }


class SchemaTests(unittest.TestCase):
    def test_example_constraints_passes(self):
        payload = json.loads((ROOT / "examples" / "constraints.example.json").read_text(encoding="utf-8"))
        validate_params(payload)

    def test_malformed_sections_rejected(self):
        bad = [
            {"rails": []},
            {"rails": {"3V3": {}}},
            {"rails": {"3V3": {"voltage_v": [3.6, 3.3]}}},
            {"rails": {"3V3": {"voltage_v": [3.3, "x"]}}},
            {"signals": ["SIG"]},
            {"signals": {"SIG": {"high_v": [3.0, 3.3], "active_states": "normal"}}},
            {"states": {"startup": {"3V3": "maybe"}}},
            {"roles": {"C1": {"role": "decoupling"}}},
            {"roles": {"U9": {"role": "thermal_pad", "pad": "9", "min_vias": 2.5}}},
            {"roles": {"Q1": {"role": "mos", "channel": "jfet", "source": "1", "drain": "2"}}},
            {"injection_checks": [{"victim": "U1.1", "total_resistance_ohm": 100}]},
            {"injection_checks": [{"victim": "U1.1", "off_voltage_v": 0, "total_resistance_ohm": 0}]},
            {"interlocks": [{"pg": "U1.PG", "en": "U2.EN", "pg_active_level": "rising"}]},
            {"rc_models": [{"target": "U1.1", "resistor": "R1", "capacitor": "C1", "vstep_v": [3.0, 3.3], "vth_v": [1.0, 0.5]}]},
            {"rc_models": [{"target": "U1.1", "resistor": "R1", "capacitor": "C1", "vstep_v": [3.0, 3.3], "vth_v": [0.5, 1.0], "r_tolerance": 1.0}]},
            {"protection": [{"net": "VBUS", "entry": "J1.1", "victim": "U1.1", "device": "D1", "peak_a": 0}]},
            {"fuses": [{"device": "F1", "input": "J1.1"}]},
            {"timing": {"3V3": [-1, 2]}},
            {"sequence_requirements": [{"first": "3V3", "second": "1V8"}]},
            {"power_budget": {"3V3": {"source": "U3", "loads_ma": {"U1": [10, -5]}, "complete": True}}},
            {"power_budget": {"3V3": {"source": "U3", "loads_ma": {"U1": 10}, "complete": "yes"}}},
            {"geometry": "bad"},
            {"geometry": {"keepouts": [{"bbox_mm": [0, 0, 0, 1]}]}},
            {"geometry": {"keepouts": [{"bbox_mm": [0, 0, 1, 1], "forbid": ["silkscreen"]}]}},
            {"unknown_section": {}},
        ]
        for payload in bad:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    validate_params(payload)

    def test_cli_invalid_params_exit_2_without_traceback(self):
        for payload in ({"power_budget": []}, {"geometry": "bad"}, {"signals": [1]}, {"rails": {"A": {"voltage_v": [2, 1]}}}):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "p.json"
                path.write_text(json.dumps(payload), encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, str(CLI), "review", str(ROOT / "tests" / "fixtures" / "AD5941-EIS"),
                     "--params", str(path), "--out", str(Path(tmp) / "out")],
                    capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                result = json.loads(proc.stdout.strip().splitlines()[-1])
                self.assertFalse(result["ok"])
                self.assertIn("error", result)


class IntervalAndRuleTests(unittest.TestCase):
    def test_inverted_range_rejected_and_compare_crossing(self):
        self.assertIsNone(normalize([3.6, 3.3]))
        self.assertEqual(compare_upper((3.0, 3.6), (3.5, 3.5)), "crossing")
        self.assertEqual(compare_upper((3.6, 3.9), (3.5, 3.5)), "exceeds")
        self.assertEqual(compare_upper((3.0, 3.4), (3.5, 3.5)), "within")

    def test_relative_supply_multi_rail_requires_binding(self):
        f = facts([comp("U1", [(1, "IN", "SIG"), (2, "VDD", "3V3"), (3, "VDDIO", "1V8")], mpn="M1")],
                  ds=make_ds([("M1", "1", "pin.max_offset_from_supply", 0.3, "V")]))
        params = {"rails": {"3V3": {"voltage_v": [3.135, 3.465]}, "1V8": {"voltage_v": [1.71, 1.89]}},
                  "signals": {"SIG": {"high_v": [2.5, 3.0]}}}
        hits, unknowns = rule_relative_supply_limit(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("多个已声明电源轨" in u["missing"] for u in unknowns))
        params["roles"] = {"U1": {"supply_pin": "3"}}
        hits, unknowns = rule_relative_supply_limit(f, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P0", "deterministic"))

    def test_relative_supply_crossing_is_inferred_not_p0(self):
        f = facts([comp("U1", [(1, "IN", "SIG"), (2, "VDD", "3V3")], mpn="M1")],
                  ds=make_ds([("M1", "1", "pin.max_offset_from_supply", 0.3, "V")]))
        params = {"rails": {"3V3": {"voltage_v": [3.1, 3.4]}},
                  "signals": {"SIG": {"high_v": [3.2, 3.5]}}}
        hits, unknowns = rule_relative_supply_limit(f, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P2", "inferred"))

    def test_injection_net_mismatch_is_unknown(self):
        f = facts([comp("U2", [(5, "PA1", "REAL")], mpn="M1")],
                  ds=make_ds([
                      ("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None),
                      ("M1", "5", "pin.injection_current_max", 5, "mA"),
                  ]))
        params = {"injection_checks": [{"net": "DECLARED", "victim": "U2.5", "off_voltage_v": [0, 0.2],
                                        "driver_voltage_v": [3.0, 3.3], "total_resistance_ohm": 100}]}
        hits, unknowns = rule_backfeed_injection(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("不一致" in u["missing"] for u in unknowns))

    def test_symmetric_injection_limit_magnitude_handles_zero_current(self):
        f = facts([comp("U2", [(5, "PA1", "SIG")], mpn="M1")],
                  ds=make_ds([
                      ("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None),
                      ("M1", "5", "pin.injection_current_max", {"min": -5, "max": 5}, "mA"),
                  ]))
        params = {"injection_checks": [{"net": "SIG", "victim": "U2.5", "off_voltage_v": [1.0, 1.2],
                                        "driver_voltage_v": [1.5, 1.6], "total_resistance_ohm": 1000}]}
        hits, unknowns = rule_backfeed_injection(f, params)
        self.assertEqual(hits, [])
        self.assertEqual(unknowns, [])

    def test_backfeed_path_reports_all_off_targets(self):
        f = facts([comp("D1", [(1, "A", "3V3"), (2, "K", "1V8")]),
                   comp("D2", [(1, "A", "3V3"), (2, "K", "2V5")])],
                  {"3V3": [], "1V8": [], "2V5": []})
        params = {
            "roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"},
                      "D2": {"role": "diode", "anode": "1", "cathode": "2"}},
            "states": {"startup": {"3V3": "on", "1V8": "off", "2V5": "off"}},
        }
        hits, unknowns = rule_backfeed_path(f, params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 2)
        claims = " ".join(h["claim"] for h in hits)
        self.assertIn("1V8", claims)
        self.assertIn("2V5", claims)

    def test_backfeed_path_bad_state_level_is_unknown(self):
        f = facts([comp("D1", [(1, "A", "3V3"), (2, "K", "1V8")])], {"3V3": [], "1V8": []})
        params = {"roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}},
                  "states": {"startup": {"3V3": "on", "1V8": "offf"}}}
        hits, unknowns = rule_backfeed_path(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("on/off" in u["missing"] for u in unknowns))


class DatasheetV2Tests(unittest.TestCase):
    def _write(self, tmp, payload):
        path = Path(tmp) / "ds.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return load_datasheet(path)

    def _base(self, facts_entries):
        return {"schema_version": 2, "facts": facts_entries}

    def _fact(self, fid="DS-1", pin="1", value=3.6, **extra):
        entry = {
            "id": fid, "mpn": "M1", "pin": pin, "property": "pin.abs_max_voltage",
            "value": value, "unit": "V", "kind": "guaranteed",
            "source": {"file": "a.pdf", "sha256": "a" * 64, "revision": "A", "page": 1, "quote": "q"},
        }
        entry.update(extra)
        return entry

    def test_duplicate_id_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                self._write(tmp, self._base([self._fact("DS-1"), self._fact("DS-1", pin="2")]))

    def test_bad_sha256_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = self._fact()
            bad["source"]["sha256"] = "not-a-sha"
            with self.assertRaises(ValueError):
                self._write(tmp, self._base([bad]))

    def test_typical_kind_cannot_support_p0(self):
        f = facts([comp("U1", [(1, "IN", "SIG")], mpn="M1")],
                  ds=make_ds([("M1", "1", "pin.abs_max_voltage", 3.5, "V")], kind="typical"))
        hits, unknowns = rule_abs_max_voltage(f, {"signals": {"SIG": {"high_v": [3.6, 3.9]}}})
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P2", "inferred"))
        self.assertIn("典型值", hits[0]["claim"])

    def test_pin_lookup_is_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._write(tmp, self._base([
                self._fact("DS-1", pin="1"),
                self._fact("DS-2", pin=None, value=5.0),
            ]))
            status, fact = lookup(ds, {"M1"}, "1", "pin.abs_max_voltage")
            self.assertEqual(status, "ok")
            self.assertEqual(fact["id"], "DS-1")
            status, fact = lookup(ds, {"M1"}, "2", "pin.abs_max_voltage")
            self.assertEqual(status, "missing")

    def test_condition_difference_is_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._write(tmp, self._base([
                self._fact("DS-1", condition={"temperature_c": [0, 25]}),
                self._fact("DS-2", condition={"temperature_c": [-40, 125]}),
            ]))
            status, hits = lookup(ds, {"M1"}, "1", "pin.abs_max_voltage")
            self.assertEqual(status, "conflict")
            self.assertEqual(len(hits), 2)


class ReportContractTests(unittest.TestCase):
    def test_unconfigured_rules_are_not_reported_as_evaluated(self):
        f = facts([comp("U1", [(1, "VDD", "VDD")])])
        params = {"pullups": [{"net": "NOPE", "rail": "VDD"}]}
        runs, hits, unknowns = run_rules(f, params)
        report = build_report(f, runs, hits, unknowns, "proj", "cmd", generated_at="2026-12-17T00:00:00+08:00")
        statuses = {r["rule"]: r["status"] for r in report["rule_runs"]}
        self.assertEqual(statuses["R-004"], "abstained")
        self.assertEqual(statuses["R-014"], "not_configured")
        self.assertIn("R-014", [m["rule"] for m in report["missing_inputs"]])
        self.assertEqual(report["summary"]["coverage"]["rules_not_configured"], 18)

    def test_unknown_dedup_keeps_about(self):
        f = facts([comp("U1", [(1, "VDD", "VDD")])])
        runs, hits, unknowns = run_rules(f, {"power_budget": {"VDD": {"source": "U9", "loads_ma": {"U1": 1}, "complete": True}}})
        loose = list(unknowns) + [
            {"about": "R-014", "missing": "相同缺失", "how_to_get": "x"},
            {"about": "R-005", "missing": "相同缺失", "how_to_get": "x"},
        ]
        report = build_report(f, runs, hits, loose, "proj", "cmd", generated_at="2026-12-17T00:00:00+08:00")
        matching = [u for u in report["unknowns"] if u["missing"] == "相同缺失"]
        self.assertEqual({u["about"] for u in matching}, {"R-014", "R-005"})


if __name__ == "__main__":
    unittest.main()
