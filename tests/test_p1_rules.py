import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.rules import (
    parse_capacitance,
    rule_backfeed_injection,
    rule_backfeed_path,
    rule_enable_interlock,
    rule_rc_reset_release,
    rule_thermal_vias,
    rule_tvs_protection,
)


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


def nets_of(components):
    table = {}
    for c in components:
        for pin in c["pins"]:
            if pin["net"]:
                table.setdefault(pin["net"], []).append({
                    "designator": c["designator"], "pad": pin["pad"],
                    "pin": pin["pin"], "net": pin["net"],
                })
    return table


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


class BackfeedInjectionTests(unittest.TestCase):
    def _facts(self, clamp=True, limit=True, tolerant=None):
        entries = []
        if clamp:
            entries.append(("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None))
        if limit:
            entries.append(("M1", "5", "pin.injection_current_max", 5, "mA"))
        if tolerant is not None:
            entries.append(("M1", "5", "pin.power_off_tolerant", tolerant, "bool"))
        return facts([comp("U2", [(5, "PA1", "SIG")], mpn="M1")], ds=make_ds(entries))

    def _params(self, off=(0.0, 0.2), r=100, driver=(3.0, 3.3)):
        return {"injection_checks": [{
            "net": "SIG", "victim": "U2.5", "off_voltage_v": list(off),
            "driver_voltage_v": list(driver), "total_resistance_ohm": r,
        }]}

    def test_lower_bound_above_limit_is_p0(self):
        hits, unknowns = rule_backfeed_injection(self._facts(), self._params())
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-007", "P0", "deterministic"))
        self.assertIn("21.00mA", hits[0]["claim"])
        excerpts = " ".join(ref["excerpt"] for ref in hits[0]["evidence"])
        self.assertIn("Iinj = max(0,", excerpts)
        self.assertIn("DS-001", " ".join(ref["locator"] for ref in hits[0]["evidence"]))

    def test_interval_crossing_limit_is_inferred(self):
        f = self._facts(limit=False)
        f["_datasheet"] = make_ds([
            ("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None),
            ("M1", "5", "pin.injection_current_max", 23, "mA"),
        ])
        hits, unknowns = rule_backfeed_injection(f, self._params())
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertTrue(hits[0]["claim"].startswith("待验证："))

    def test_within_limit_passes(self):
        f = self._facts(limit=False)
        f["_datasheet"] = make_ds([
            ("M1", "5", "pin.clamp_model", {"type": "diode_to_vdd", "vf_v": 0.7}, None),
            ("M1", "5", "pin.injection_current_max", 30, "mA"),
        ])
        self.assertEqual(rule_backfeed_injection(f, self._params())[0], [])

    def test_power_off_tolerant_pin_passes(self):
        f = self._facts(tolerant=True)
        hits, unknowns = rule_backfeed_injection(f, self._params())
        self.assertEqual(hits, [])
        self.assertEqual(unknowns, [])

    def test_missing_clamp_model_is_unknown(self):
        hits, unknowns = rule_backfeed_injection(self._facts(clamp=False), self._params())
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)
        self.assertIn("pin.clamp_model", unknowns[0]["missing"])

    def test_missing_off_voltage_is_unknown(self):
        params = self._params()
        del params["injection_checks"][0]["off_voltage_v"]
        hits, unknowns = rule_backfeed_injection(self._facts(), params)
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)
        self.assertIn("off_voltage_v", unknowns[0]["missing"])

    def test_missing_injection_limit_is_unknown(self):
        hits, unknowns = rule_backfeed_injection(self._facts(limit=False), self._params())
        self.assertEqual(hits, [])
        self.assertIn("pin.injection_current_max", unknowns[0]["missing"])

    def test_no_clamp_type_passes(self):
        f = self._facts(clamp=False, limit=False)
        f["_datasheet"] = make_ds([("M1", "5", "pin.clamp_model", {"type": "none"}, None)])
        self.assertEqual(rule_backfeed_injection(f, self._params()), ([], []))

    def test_no_checks_not_applicable(self):
        self.assertEqual(rule_backfeed_injection(self._facts(), {}), ([], []))


class BackfeedPathTests(unittest.TestCase):
    def _diode_facts(self, anode_net="3V3", cathode_net="1V8"):
        return facts(
            [comp("D1", [(1, "A", anode_net), (2, "K", cathode_net)])],
            {"3V3": [], "1V8": []},
        )

    def test_single_diode_path_is_p1(self):
        params = {
            "roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}},
            "states": {"startup": {"3V3": "on", "1V8": "off"}},
        }
        hits, unknowns = rule_backfeed_path(self._diode_facts(), params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-008", "P1", "inferred"))
        self.assertIn("3V3 → 1V8", hits[0]["claim"])
        self.assertIn("D1", hits[0]["claim"])

    def test_reverse_diode_blocks_path(self):
        params = {
            "roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}},
            "states": {"startup": {"3V3": "on", "1V8": "off"}},
        }
        hits, unknowns = rule_backfeed_path(self._diode_facts("1V8", "3V3"), params)
        self.assertEqual(hits, [])
        self.assertEqual(unknowns, [])

    def test_nmos_body_diode_conducts_source_to_drain(self):
        f = facts([comp("Q1", [(1, "G", "GATE"), (2, "S", "3V3"), (3, "D", "1V8")])], {"3V3": [], "1V8": []})
        params = {
            "roles": {"Q1": {"role": "mos", "channel": "nmos", "source": "2", "drain": "3"}},
            "states": {"startup": {"3V3": "on", "1V8": "off"}},
        }
        hits, _ = rule_backfeed_path(f, params)
        self.assertEqual(len(hits), 1)
        self.assertIn("体二极管", hits[0]["claim"])

    def test_pmos_body_diode_points_drain_to_source(self):
        f = facts([comp("Q1", [(1, "G", "GATE"), (2, "S", "3V3"), (3, "D", "1V8")])], {"3V3": [], "1V8": []})
        params = {
            "roles": {"Q1": {"role": "mos", "channel": "pmos", "source": "2", "drain": "3"}},
            "states": {"startup": {"3V3": "on", "1V8": "off"}},
        }
        self.assertEqual(rule_backfeed_path(f, params)[0], [])

    def test_back_to_back_mos_blocks(self):
        f = facts(
            [
                comp("Q1", [(2, "S", "3V3"), (3, "D", "MID")]),
                comp("Q2", [(2, "S", "1V8"), (3, "D", "MID")]),
            ],
            {"3V3": [], "1V8": [], "MID": []},
        )
        params = {
            "roles": {
                "Q1": {"role": "mos", "channel": "nmos", "source": "2", "drain": "3"},
                "Q2": {"role": "mos", "channel": "nmos", "source": "2", "drain": "3"},
            },
            "states": {"startup": {"3V3": "on", "1V8": "off"}},
        }
        self.assertEqual(rule_backfeed_path(f, params)[0], [])

    def test_missing_diode_orientation_is_unknown(self):
        params = {
            "roles": {"D1": {"role": "diode", "anode": "1"}},
            "states": {"startup": {"3V3": "on", "1V8": "off"}},
        }
        hits, unknowns = rule_backfeed_path(self._diode_facts(), params)
        self.assertEqual(hits, [])
        self.assertIn("anode/cathode", unknowns[0]["missing"])

    def test_states_missing_is_unknown_when_roles_present(self):
        params = {"roles": {"D1": {"role": "diode", "anode": "1", "cathode": "2"}}}
        hits, unknowns = rule_backfeed_path(self._diode_facts(), params)
        self.assertEqual(hits, [])
        self.assertIn("states", unknowns[0]["missing"])

    def test_no_roles_not_applicable(self):
        self.assertEqual(rule_backfeed_path(self._diode_facts(), {}), ([], []))


class EnableInterlockTests(unittest.TestCase):
    def _facts(self, en_net="EN", extra_pins=None):
        pins = [(5, "EN", en_net)]
        if extra_pins:
            pins.extend(extra_pins)
        comps = [comp("U1", [(4, "PG", "PG")]), comp("U2", pins)]
        return facts(comps, nets_of(comps))

    def test_en_tied_to_declared_rail_is_p1(self):
        params = {
            "rails": {"3V3": {"voltage_v": [3.3, 3.3]}},
            "interlocks": [{"pg": "U1.PG", "en": "U2.EN"}],
        }
        hits, _ = rule_enable_interlock(self._facts(en_net="3V3"), params)
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-010", "P1", "deterministic"))
        self.assertIn("固定电平", hits[0]["claim"])

    def test_en_pulled_up_by_resistor_is_p1(self):
        f = self._facts(en_net="EN")
        f["components"].append(comp("R5", [(1, "1", "EN"), (2, "2", "3V3")]))
        f["nets"] = nets_of(f["components"])
        params = {
            "rails": {"3V3": {"voltage_v": [3.3, 3.3]}},
            "interlocks": [{"pg": "U1.PG", "en": "U2.EN"}],
        }
        hits, _ = rule_enable_interlock(f, params)
        self.assertEqual(len(hits), 1)
        self.assertIn("R5", hits[0]["claim"])

    def test_direct_pg_to_en_passes(self):
        comps = [comp("U1", [(4, "PG", "PGEN")]), comp("U2", [(5, "EN", "PGEN")])]
        f = facts(comps, nets_of(comps))
        params = {"interlocks": [{"pg": "U1.PG", "en": "U2.EN"}]}
        self.assertEqual(rule_enable_interlock(f, params), ([], []))

    def test_bridging_resistor_with_same_polarity_passes(self):
        comps = [
            comp("U1", [(4, "PG", "PG")]),
            comp("U2", [(5, "EN", "EN")]),
            comp("R7", [(1, "1", "PG"), (2, "2", "EN")]),
        ]
        f = facts(comps, nets_of(comps))
        params = {"interlocks": [{"pg": "U1.PG", "en": "U2.EN", "pg_active_level": "high", "en_active_level": "high"}]}
        self.assertEqual(rule_enable_interlock(f, params), ([], []))

    def test_bridging_resistor_without_polarity_is_unknown(self):
        comps = [
            comp("U1", [(4, "PG", "PG")]),
            comp("U2", [(5, "EN", "EN")]),
            comp("R7", [(1, "1", "PG"), (2, "2", "EN")]),
        ]
        f = facts(comps, nets_of(comps))
        params = {"interlocks": [{"pg": "U1.PG", "en": "U2.EN"}]}
        hits, unknowns = rule_enable_interlock(f, params)
        self.assertEqual(hits, [])
        self.assertTrue(any("无法核对桥接极性" in u["missing"] for u in unknowns))

    def test_bridging_resistor_with_opposite_polarity_is_p1(self):
        comps = [
            comp("U1", [(4, "PG", "PG")]),
            comp("U2", [(5, "EN", "EN")]),
            comp("R7", [(1, "1", "PG"), (2, "2", "EN")]),
        ]
        f = facts(comps, nets_of(comps))
        params = {"interlocks": [{"pg": "U1.PG", "en": "U2.EN", "pg_active_level": "high", "en_active_level": "low"}]}
        hits, _ = rule_enable_interlock(f, params)
        self.assertEqual(len(hits), 1)
        self.assertIn("相反", hits[0]["claim"])

    def test_disconnected_interlock_is_inferred(self):
        params = {"interlocks": [{"pg": "U1.PG", "en": "U2.EN"}]}
        hits, unknowns = rule_enable_interlock(self._facts(), params)
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertTrue(hits[0]["claim"].startswith("待验证："))

    def test_opposite_active_levels_direct_tie_is_p1(self):
        comps = [comp("U1", [(4, "PG", "PGEN")]), comp("U2", [(5, "EN", "PGEN")])]
        f = facts(comps, nets_of(comps))
        params = {"interlocks": [{"pg": "U1.PG", "en": "U2.EN", "pg_active_level": "high", "en_active_level": "low"}]}
        hits, _ = rule_enable_interlock(f, params)
        self.assertEqual(len(hits), 1)
        self.assertIn("相反", hits[0]["claim"])

    def test_foreign_ic_on_en_net_is_unknown(self):
        comps = [
            comp("U1", [(4, "PG", "PG")]),
            comp("U2", [(5, "EN", "EN")]),
            comp("U3", [(1, "Q", "EN")]),
        ]
        f = facts(comps, nets_of(comps))
        params = {"interlocks": [{"pg": "U1.PG", "en": "U2.EN"}]}
        hits, unknowns = rule_enable_interlock(f, params)
        self.assertEqual(hits, [])
        self.assertIn("U3", unknowns[0]["missing"])

    def test_no_interlocks_not_applicable(self):
        self.assertEqual(rule_enable_interlock(self._facts(), {}), ([], []))


class RcResetReleaseTests(unittest.TestCase):
    @staticmethod
    def _facts(r_value="10kΩ", c_value="100nF", extra=None):
        comps = [
            comp("U1", [(6, "NRST", "RESET")]),
            comp("R2", [(1, "1", "RESET"), (2, "2", "3V3")], value=r_value),
            comp("C1", [(1, "1", "RESET"), (2, "2", "GND")], value=c_value),
        ]
        if extra:
            comps.append(extra)
        return facts(comps, nets_of(comps))

    def _params(self, **extra):
        spec = {
            "name": "NRST", "target": "U1.NRST", "resistor": "R2", "capacitor": "C1",
            "vstep_v": [3.135, 3.465], "vth_v": [0.5, 1.2],
        }
        spec.update(extra)
        return {"rc_models": [spec]}

    def test_capacitance_parser(self):
        self.assertAlmostEqual(parse_capacitance("100nF"), 1e-7)
        self.assertAlmostEqual(parse_capacitance("100n"), 1e-7)
        self.assertAlmostEqual(parse_capacitance("4.7uF"), 4.7e-6)
        self.assertAlmostEqual(parse_capacitance("10µF"), 1e-5)
        self.assertAlmostEqual(parse_capacitance("100pF"), 1e-10)
        self.assertIsNone(parse_capacitance("DNP"))

    def test_release_too_fast_is_p1(self):
        hits, unknowns = rule_rc_reset_release(self._facts(), self._params(min_release_ms=1.0))
        self.assertTrue(any("r_tolerance" in u["missing"] for u in unknowns))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-011", "P1", "inferred"))
        self.assertIn("理想阶跃一阶 RC 估算", hits[0]["claim"])
        self.assertIn("[0.156, 0.483]ms", hits[0]["claim"])
        self.assertTrue(hits[0]["claim"].startswith("待验证："))

    def test_boundary_crossing_is_p2(self):
        hits, _ = rule_rc_reset_release(self._facts(), self._params(min_release_ms=0.3))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P2", "inferred"))

    def test_requirement_satisfied_passes(self):
        self.assertEqual(rule_rc_reset_release(self._facts(), self._params(min_release_ms=0.1))[0], [])

    def test_release_too_slow_is_p1(self):
        hits, _ = rule_rc_reset_release(self._facts(), self._params(min_release_ms=0.1, max_release_ms=0.3))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P2")
        hits2, _ = rule_rc_reset_release(self._facts(), self._params(max_release_ms=0.1))
        self.assertEqual(hits2[0]["severity"], "P1")

    def test_tolerance_widens_envelope(self):
        nominal, _ = rule_rc_reset_release(self._facts(), self._params(min_release_ms=0.1, max_release_ms=10))
        wide, _ = rule_rc_reset_release(
            self._facts(), self._params(min_release_ms=0.1, max_release_ms=10, r_tolerance=0.01, c_tolerance=0.1)
        )
        self.assertEqual(nominal, [])
        self.assertEqual(wide, [])
        # 10% capacitor tolerance must push the upper bound past 0.5ms
        hits, _ = rule_rc_reset_release(
            self._facts(), self._params(max_release_ms=0.52, c_tolerance=0.1)
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P2")

    def test_missing_threshold_is_unknown(self):
        params = self._params()
        del params["rc_models"][0]["vth_v"]
        hits, unknowns = rule_rc_reset_release(self._facts(), params)
        self.assertEqual(hits, [])
        self.assertIn("vth_v", unknowns[0]["missing"])

    def test_extra_load_on_net_is_unknown(self):
        f = self._facts(extra=comp("U3", [(1, "IN", "RESET")]))
        hits, unknowns = rule_rc_reset_release(f, self._params(min_release_ms=0.1))
        self.assertEqual(hits, [])
        self.assertIn("U3", unknowns[0]["missing"])

    def test_missing_requirement_is_unknown(self):
        hits, unknowns = rule_rc_reset_release(self._facts(), self._params())
        self.assertEqual(hits, [])
        self.assertTrue(any("min_release_ms" in u["missing"] for u in unknowns))

    def test_capacitor_not_to_ground_is_unknown(self):
        f = self._facts()
        for c in f["components"]:
            if c["designator"] == "C1":
                c["pins"][1]["net"] = "3V3"
        hits, unknowns = rule_rc_reset_release(f, self._params(min_release_ms=0.1))
        self.assertEqual(hits, [])
        self.assertIn("地网络", unknowns[0]["missing"])

    def test_invalid_tolerance_is_unknown(self):
        hits, unknowns = rule_rc_reset_release(self._facts(), self._params(min_release_ms=0.1, c_tolerance=1.5))
        self.assertEqual(hits, [])
        self.assertIn("tol", unknowns[0]["missing"])

    def test_no_models_not_applicable(self):
        self.assertEqual(rule_rc_reset_release(self._facts(), {}), ([], []))


class TvsProtectionTests(unittest.TestCase):
    def _facts(self, ds_entries):
        return facts(
            [
                comp("J1", [(1, "VBUS", "VBUS")]),
                comp("U2", [(8, "VBUS", "VBUS")], mpn="V1"),
                comp("D1", [(1, "1", "VBUS"), (2, "2", "GND")], mpn="T1"),
            ],
            {"VBUS": [], "GND": []},
            ds=make_ds(ds_entries),
        )

    def _base_ds(self, vrwm=5.5, vc=12.0, current=5.0, abs_max=10.0):
        entries = [
            ("T1", None, "tvs.vrwm", vrwm, "V"),
            ("T1", None, "tvs.clamping_voltage", vc, "V", {"pulse": "8/20us", "current_a": current}),
        ]
        if abs_max is not None:
            entries.append(("V1", "8", "pin.abs_max_voltage", abs_max, "V"))
        return entries

    def _params(self, **extra):
        spec = {
            "net": "VBUS", "entry": "J1.1", "victim": "U2.VBUS", "device": "D1",
            "pulse": "8/20us", "peak_a": 5,
        }
        spec.update(extra)
        return {"rails": {"VBUS": {"voltage_v": [4.75, 5.25]}}, "protection": [spec]}

    def test_vc_above_declared_transient_is_p0(self):
        hits, unknowns = rule_tvs_protection(self._facts(self._base_ds()), self._params(allow_transient_v=10))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-012", "P1", "deterministic"))
        self.assertIn("12V", hits[0]["claim"])
        self.assertIn("按保证值选型不满足要求", hits[0]["claim"])
        self.assertTrue(any("走线顺序未验证" in u["missing"] for u in unknowns))

    def test_vc_above_abs_max_uses_inferred(self):
        hits, _ = rule_tvs_protection(self._facts(self._base_ds()), self._params())
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["severity"], hits[0]["channel"]), ("P1", "inferred"))
        self.assertTrue(hits[0]["claim"].startswith("待验证："))

    def test_vc_within_allowed_passes(self):
        hits, _ = rule_tvs_protection(self._facts(self._base_ds(vc=10.0)), self._params(allow_transient_v=15))
        self.assertEqual(hits, [])

    def test_vrwm_below_normal_voltage_is_p1(self):
        params = self._params(allow_transient_v=15)
        params["rails"]["VBUS"]["voltage_v"] = [5.0, 6.0]
        hits, _ = rule_tvs_protection(self._facts(self._base_ds(vrwm=5.5, vc=10.0)), params)
        self.assertEqual(len(hits), 1)
        self.assertIn("VRWM", hits[0]["claim"])

    def test_peak_not_covered_is_unknown(self):
        hits, unknowns = rule_tvs_protection(
            self._facts(self._base_ds(vc=10.0)), self._params(allow_transient_v=15, peak_a=10)
        )
        self.assertEqual(hits, [])
        self.assertTrue(any("未覆盖声明峰值" in u["missing"] for u in unknowns))

    def test_pulse_mismatch_is_unknown(self):
        hits, unknowns = rule_tvs_protection(
            self._facts(self._base_ds(vc=10.0)), self._params(allow_transient_v=15, pulse="10/1000us")
        )
        self.assertEqual(hits, [])
        self.assertTrue(any("脉冲条件" in u["missing"] for u in unknowns))

    def test_device_not_on_net_is_p1(self):
        f = self._facts(self._base_ds())
        for c in f["components"]:
            if c["designator"] == "D1":
                c["pins"][0]["net"] = "OTHER"
        hits, _ = rule_tvs_protection(f, self._params(allow_transient_v=15))
        self.assertEqual(len(hits), 1)
        self.assertIn("未连接到被保护网络", hits[0]["claim"])

    def test_entry_victim_mismatch_is_unknown(self):
        f = self._facts(self._base_ds())
        for c in f["components"]:
            if c["designator"] == "U2":
                c["pins"][0]["net"] = "VIN"
        hits, unknowns = rule_tvs_protection(f, self._params(allow_transient_v=15))
        self.assertEqual(hits, [])
        self.assertTrue(any("不在声明网络" in u["missing"] for u in unknowns))

    def test_missing_datasheet_facts_are_unknowns(self):
        hits, unknowns = rule_tvs_protection(self._facts([]), self._params(allow_transient_v=15))
        self.assertEqual(hits, [])
        missing = " ".join(u["missing"] for u in unknowns)
        self.assertIn("tvs.vrwm", missing)
        self.assertIn("tvs.clamping_voltage", missing)

    def test_no_protection_not_applicable(self):
        self.assertEqual(rule_tvs_protection(self._facts([]), {}), ([], []))


class ThermalViaTests(unittest.TestCase):
    def _geo(self, vias=None):
        return {
            "pads": {
                "U1": {"9": {"x_mm": 10.0, "y_mm": 10.0, "width_mm": 4.0, "height_mm": 4.0, "net": "GND"}},
            },
            "vias": vias if vias is not None else [
                {"x_mm": 9.0, "y_mm": 10.0, "net": "GND", "hole_mm": 0.3, "diameter_mm": 0.6, "via_type": "NORMAL"},
                {"x_mm": 11.0, "y_mm": 11.0, "net": "GND", "hole_mm": 0.3, "diameter_mm": 0.6, "via_type": "NORMAL"},
                {"x_mm": 20.0, "y_mm": 10.0, "net": "GND", "hole_mm": 0.3, "diameter_mm": 0.6, "via_type": "NORMAL"},
                {"x_mm": 10.0, "y_mm": 9.0, "net": "OTHER", "hole_mm": 0.3, "diameter_mm": 0.6, "via_type": "NORMAL"},
                {"x_mm": 9.5, "y_mm": 9.5, "net": "GND", "hole_mm": 0.2, "diameter_mm": 0.4, "via_type": "NORMAL"},
            ],
        }

    def _facts(self, geo=None):
        return facts(
            [comp("U1", [(9, "EP", "GND")])],
            {"GND": []},
            geo=geo if geo is not None else self._geo(),
        )

    def _params(self, **extra):
        role = {"role": "thermal_pad", "pad": "9", "min_vias": 4, "min_hole_mm": 0.3}
        role.update(extra)
        return {"roles": {"U1": role}}

    def test_too_few_vias_is_p1_with_coordinates(self):
        hits, unknowns = rule_thermal_vias(self._facts(), self._params())
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0]["rule"], hits[0]["severity"], hits[0]["channel"]), ("R-016", "P1", "deterministic"))
        self.assertIn("过孔数为 2", hits[0]["claim"])
        self.assertTrue(any("(9.0,10.0)mm" in ref["locator"] for ref in hits[0]["evidence"]))
        self.assertTrue(any("层跨度" in u["missing"] for u in unknowns))

    def test_enough_vias_passes(self):
        hits, unknowns = rule_thermal_vias(self._facts(), self._params(min_vias=2))
        self.assertEqual(hits, [])
        self.assertTrue(any("层跨度" in u["missing"] for u in unknowns))

    def test_global_min_vias_is_used(self):
        params = {"geometry": {"thermal_via_min": 5},
                  "roles": {"U1": {"role": "thermal_pad", "pad": "9", "min_hole_mm": 0.3}}}
        hits, _ = rule_thermal_vias(self._facts(), params)
        self.assertEqual(len(hits), 1)
        self.assertIn("少于声明要求 5", hits[0]["claim"])

    def test_missing_pad_geometry_is_unknown(self):
        hits, unknowns = rule_thermal_vias(self._facts(geo={}), self._params())
        self.assertEqual(hits, [])
        self.assertIn("焊盘几何坐标", unknowns[0]["missing"])

    def test_incomplete_via_attributes_inside_region_is_unknown(self):
        geo = self._geo(vias=[{"x_mm": 10.0, "y_mm": 10.0, "net": None, "hole_mm": 0.0}])
        hits, unknowns = rule_thermal_vias(self._facts(geo=geo), self._params())
        self.assertEqual(hits, [])
        self.assertIn("缺少网络/孔径属性", unknowns[0]["missing"])

    def test_missing_min_vias_is_unknown(self):
        params = {"roles": {"U1": {"role": "thermal_pad", "pad": "9"}}}
        hits, unknowns = rule_thermal_vias(self._facts(), params)
        self.assertEqual(hits, [])
        self.assertIn("min_vias", unknowns[0]["missing"])

    def test_no_thermal_role_not_applicable(self):
        params = {"roles": {"C1": {"role": "decoupling", "target": "U2.8"}}}
        self.assertEqual(rule_thermal_vias(self._facts(), params), ([], []))


if __name__ == "__main__":
    unittest.main()
