import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import build_facts
from bdrc.rules import (
    parse_resistance,
    rule_connector_direct_to_ic,
    rule_floating_control_pin,
    rule_pullup_network,
    rule_supply_decoupling,
    run_rules,
)


def comp(designator, pins, device="TESTPART", value=None):
    return {
        "designator": designator,
        "device": device,
        "value": value,
        "pins": [
            {"pad": str(pad), "pin": pin, "net": net, "type": "Undefined"}
            for pad, pin, net in pins
        ]
    }


def facts(components, nets=None):
    return {
        "project": {"pcb_files": ["pcb/PCB1.epcb2"]},
        "components": components,
        "nets": nets or {},
    }


def net_entry(designator, pad, pin, net):
    return {"designator": designator, "pad": str(pad), "pin": pin, "type": None, "net": net}


class ResistanceParseTests(unittest.TestCase):
    def test_common_formats(self):
        self.assertAlmostEqual(parse_resistance("10kΩ"), 10000.0)
        self.assertAlmostEqual(parse_resistance("4.7k"), 4700.0)
        self.assertAlmostEqual(parse_resistance("4k7"), 4700.0)
        self.assertAlmostEqual(parse_resistance("2.2Ω"), 2.2)
        self.assertAlmostEqual(parse_resistance("0Ω"), 0.0)
        self.assertAlmostEqual(parse_resistance("1MΩ"), 1e6)
        self.assertAlmostEqual(parse_resistance("100R"), 100.0)

    def test_non_resistance_values(self):
        for value in ("100nF", "10uF", None, "", "abc", "16MHz"):
            self.assertIsNone(parse_resistance(value), value)


class SupplyDecouplingTests(unittest.TestCase):
    def test_reports_supply_net_without_capacitor(self):
        f = facts([comp("U1", [(1, "AVDD", "AVDD"), (2, "GND", "GND")])], {"AVDD": [], "GND": []})
        hits, loose = rule_supply_decoupling(f)
        self.assertEqual(loose, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["rule"], "R-001")
        self.assertEqual(hits[0]["severity"], "P2")
        self.assertIn("AVDD", hits[0]["claim"])

    def test_capacitor_to_ground_satisfies_rule(self):
        f = facts(
            [
                comp("U1", [(1, "AVDD", "AVDD")]),
                comp("C1", [(1, "1", "GND"), (2, "2", "AVDD")]),
            ],
            {"AVDD": [], "GND": []},
        )
        self.assertEqual(rule_supply_decoupling(f)[0], [])

    def test_capacitor_to_other_net_does_not_count(self):
        f = facts(
            [
                comp("U1", [(1, "AVDD", "AVDD")]),
                comp("C1", [(1, "1", "SIG"), (2, "2", "AVDD")]),
            ],
            {"AVDD": [], "SIG": []},
        )
        self.assertEqual(len(rule_supply_decoupling(f)[0]), 1)

    def test_signal_net_is_ignored(self):
        f = facts([comp("U1", [(1, "GPIO0", "GPIO0")])], {"GPIO0": []})
        self.assertEqual(rule_supply_decoupling(f)[0], [])

    def test_vref_pin_is_not_treated_as_supply(self):
        f = facts([comp("U1", [(1, "VREF_2V5", "VREF_2V5")])], {"VREF_2V5": []})
        self.assertEqual(rule_supply_decoupling(f)[0], [])


class FloatingControlPinTests(unittest.TestCase):
    def test_unconnected_ct_pin_is_reported(self):
        f = facts([comp("U2", [(4, "CT", ""), (1, "VDD", "VDD")])], {"VDD": []})
        hits = rule_floating_control_pin(f)[0]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["rule"], "R-002")
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertIn("U2.CT", hits[0]["claim"])
        self.assertEqual(hits[0]["evidence"][0]["locator"].count("U2"), 1)

    def test_connected_control_pin_is_not_reported(self):
        f = facts(
            [comp("U2", [(4, "CT", "DELAY")]), comp("R1", [(1, "1", "DELAY")])],
            {"DELAY": [net_entry("U2", 4, "CT", "DELAY"), net_entry("R1", 1, "1", "DELAY")]},
        )
        self.assertEqual(rule_floating_control_pin(f)[0], [])

    def test_single_member_net_is_reported_as_isolated(self):
        f = facts(
            [comp("U2", [(4, "CT", "DELAY")])],
            {"DELAY": [net_entry("U2", 4, "CT", "DELAY")]},
        )
        hits = rule_floating_control_pin(f)[0]
        self.assertEqual(len(hits), 1)
        self.assertIn("仅含该引脚", hits[0]["claim"])

    def test_missing_net_field_is_skipped(self):
        comp_u2 = comp("U2", [(4, "CT", "")])
        comp_u2["pins"][0]["net_known"] = False
        f = facts([comp_u2], {})
        self.assertEqual(rule_floating_control_pin(f)[0], [])

    def test_unconnected_plain_pin_is_not_reported(self):
        f = facts([comp("U1", [(1, "RC0_2", ""), (2, "DNC", "")])])
        self.assertEqual(rule_floating_control_pin(f)[0], [])

    def test_unconnected_status_outputs_are_not_reported(self):
        f = facts([comp("U2", [(5, "PG", ""), (6, "PGOOD", ""), (7, "POK", "")])])
        self.assertEqual(rule_floating_control_pin(f)[0], [])


class ConnectorDirectTests(unittest.TestCase):
    SIGNAL_NET = {
        "SIG": [
            {"designator": "J1", "pad": "1", "pin": "1", "type": "Undefined"},
            {"designator": "U1", "pad": "5", "pin": "PA0", "type": "Undefined"},
        ]
    }

    def test_connector_and_ic_on_same_net_is_reported(self):
        f = facts(
            [
                comp("J1", [(1, "1", "SIG")]),
                comp("U1", [(5, "PA0", "SIG")]),
            ],
            self.SIGNAL_NET,
        )
        hits = rule_connector_direct_to_ic(f)[0]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "INFO")
        self.assertEqual(hits[0]["rule"], "R-003")
        self.assertIn("J1", hits[0]["claim"])
        self.assertIn("U1.PA0", hits[0]["claim"])
        self.assertIn("网络 SIG", hits[0]["evidence"][0]["locator"])

    def test_other_device_on_net_prevents_hit(self):
        f = facts(
            [
                comp("J1", [(1, "1", "SIG")]),
                comp("D1", [(1, "1", "SIG"), (2, "2", "GND")]),
                comp("U1", [(5, "PA0", "SIG")]),
            ],
            {
                "SIG": [
                    {"designator": "J1", "pad": "1", "pin": "1", "type": None},
                    {"designator": "D1", "pad": "1", "pin": "1", "type": None},
                    {"designator": "U1", "pad": "5", "pin": "PA0", "type": None},
                ]
            },
        )
        self.assertEqual(rule_connector_direct_to_ic(f)[0], [])

    def test_hits_are_aggregated_per_connector(self):
        f = facts(
            [
                comp("J1", [(1, "1", "SIG_A"), (2, "2", "SIG_B")]),
                comp("U1", [(5, "PA0", "SIG_A"), (6, "PA1", "SIG_B")]),
            ],
            {
                "SIG_A": [
                    {"designator": "J1", "pad": "1", "pin": "1", "type": None},
                    {"designator": "U1", "pad": "5", "pin": "PA0", "type": None},
                ],
                "SIG_B": [
                    {"designator": "J1", "pad": "2", "pin": "2", "type": None},
                    {"designator": "U1", "pad": "6", "pin": "PA1", "type": None},
                ],
            },
        )
        hits = rule_connector_direct_to_ic(f)[0]
        self.assertEqual(len(hits), 1)
        self.assertIn("2 个引脚", hits[0]["claim"])
        self.assertIn("SIG_A", hits[0]["claim"])
        self.assertIn("SIG_B", hits[0]["claim"])
        self.assertEqual(len(hits[0]["evidence"]), 4)

    def test_series_resistor_breaks_direct_path(self):
        f = facts(
            [
                comp("J1", [(1, "1", "HOST_SIG")]),
                comp("R1", [(1, "1", "HOST_SIG"), (2, "2", "SIG")]),
                comp("U1", [(5, "PA0", "SIG")]),
            ],
            {
                "HOST_SIG": [{"designator": "J1", "pad": "1", "pin": "1", "type": None}],
                "SIG": [{"designator": "U1", "pad": "5", "pin": "PA0", "type": None}],
            },
        )
        self.assertEqual(rule_connector_direct_to_ic(f)[0], [])

    def test_power_and_ground_nets_are_skipped(self):
        f = facts(
            [
                comp("J2", [(1, "1", "DVDD"), (2, "2", "GND")]),
                comp("U1", [(1, "DVDD", "DVDD"), (2, "GND", "GND")]),
            ],
            {"DVDD": [], "GND": []},
        )
        self.assertEqual(rule_connector_direct_to_ic(f)[0], [])

    def test_fixture_rule_runs(self):
        facts_data = build_facts(ROOT / "tests" / "fixtures" / "AD5941-EIS")
        runs, hits, _ = run_rules(facts_data)
        self.assertEqual(
            [r["rule"] for r in runs],
            ["R-001", "R-002", "R-003", "R-004", "R-005", "R-006", "R-007", "R-008", "R-009", "R-010", "R-011", "R-012", "R-013", "R-014", "R-015", "R-016", "R-017", "R-018", "R-019", "R-020", "R-021", "R-022", "R-023", "R-024", "R-025"],
        )
        by_rule = {}
        for hit in hits:
            by_rule[hit["rule"]] = by_rule.get(hit["rule"], 0) + 1
        self.assertEqual(by_rule, {"R-002": 1, "R-003": 2, "R-018": 1})


class PullupRuleTests(unittest.TestCase):
    def _facts(self, resistor_value, extra=()):
        return facts(
            [
                comp("U1", [(5, "SDA", "SDA")]),
                comp("R1", [(1, "1", "SDA"), (2, "2", "3V3")], value=resistor_value),
                *extra,
            ],
            {
                "SDA": [net_entry("U1", 5, "SDA", "SDA"), net_entry("R1", 1, "1", "SDA")],
                "3V3": [net_entry("R1", 2, "2", "3V3")],
            },
        )

    def test_missing_branch_is_reported(self):
        f = facts(
            [
                comp("U1", [(5, "SDA", "SDA")]),
                comp("R2", [(1, "1", "SDA"), (2, "2", "GND")], value="10kΩ"),
            ],
            {"SDA": [net_entry("U1", 5, "SDA", "SDA")], "3V3": [], "GND": []},
        )
        hits, unknowns = rule_pullup_network(f, {"pullups": [{"net": "SDA", "rail": "3V3"}]})
        self.assertEqual(unknowns, [])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P1")
        self.assertIn("SDA", hits[0]["claim"])
        self.assertIn("3V3", hits[0]["claim"])

    def test_pullup_branch_in_range_passes(self):
        f = self._facts("4.7kΩ")
        hits, unknowns = rule_pullup_network(
            f, {"pullups": [{"net": "SDA", "rail": "3V3", "min_ohm": 1000, "max_ohm": 10000}]}
        )
        self.assertEqual(hits, [])
        self.assertEqual(unknowns, [])

    def test_parallel_equivalent_out_of_range_is_reported(self):
        f = self._facts(
            "4.7kΩ",
            extra=(comp("R2", [(1, "1", "SDA"), (2, "2", "3V3")], value="4.7kΩ"),),
        )
        hits, _ = rule_pullup_network(
            f, {"pullups": [{"net": "SDA", "rail": "3V3", "min_ohm": 3000, "max_ohm": 10000}]}
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P2")
        self.assertIn("2.35kΩ", hits[0]["claim"])

    def test_unparseable_value_becomes_unknown(self):
        f = self._facts("DNP")
        hits, unknowns = rule_pullup_network(
            f, {"pullups": [{"net": "SDA", "rail": "3V3", "min_ohm": 1000, "max_ohm": 10000}]}
        )
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)
        self.assertIn("R1", unknowns[0]["missing"])

    def test_unknown_net_name_becomes_unknown(self):
        f = facts([comp("U1", [(5, "SDA", "SDA")])], {"SDA": []})
        hits, unknowns = rule_pullup_network(f, {"pullups": [{"net": "SDA_X", "rail": "3V3"}]})
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)
        self.assertIn("SDA_X", unknowns[0]["missing"])

    def test_unknown_rail_name_becomes_unknown_not_p1(self):
        f = self._facts("10kΩ")
        hits, unknowns = rule_pullup_network(
            f, {"pullups": [{"net": "SDA", "rail": "3V3_TYPO"}]}
        )
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)
        self.assertIn("3V3_TYPO", unknowns[0]["missing"])

    def test_zero_ohm_without_range_becomes_unknown(self):
        f = self._facts("0Ω")
        hits, unknowns = rule_pullup_network(f, {"pullups": [{"net": "SDA", "rail": "3V3"}]})
        self.assertEqual(hits, [])
        self.assertEqual(len(unknowns), 1)
        self.assertIn("0Ω", unknowns[0]["missing"])

    def test_invalid_bounds_become_unknown_not_exception(self):
        f = self._facts("10kΩ")
        for bad in (
            {"min_ohm": "1k"},
            {"min_ohm": float("inf")},
            {"min_ohm": 10000, "max_ohm": 1000},
        ):
            spec = {"net": "SDA", "rail": "3V3", **bad}
            hits, unknowns = rule_pullup_network(f, {"pullups": [spec]})
            self.assertEqual(hits, [], bad)
            self.assertTrue(unknowns, bad)

    def test_out_of_range_evidence_includes_value_and_params(self):
        f = self._facts("100kΩ")
        params = {
            "pullups": [{"net": "SDA", "rail": "3V3", "min_ohm": 1000, "max_ohm": 10000}],
            "_meta": {"path": "out/intent.json", "sha256": "a" * 64},
        }
        hits, _ = rule_pullup_network(f, params)
        self.assertEqual(len(hits), 1)
        excerpts = " ".join(ref["excerpt"] for ref in hits[0]["evidence"])
        self.assertIn("100kΩ", excerpts)
        self.assertIn("value_source=", excerpts)
        self.assertIn("pullups[0]", excerpts)
        sources = {ref["source"] for ref in hits[0]["evidence"]}
        self.assertIn("out/intent.json", sources)

    def test_no_params_marks_rule_not_configured_without_unknown(self):
        facts_data = build_facts(ROOT / "tests" / "fixtures" / "AD5941-EIS")
        runs, _, loose = run_rules(facts_data)
        r004 = next(r for r in runs if r["rule"] == "R-004")
        self.assertEqual(r004["status"], "not_configured")
        self.assertFalse(any(u["about"] == "R-004" for u in loose))


if __name__ == "__main__":
    unittest.main()
