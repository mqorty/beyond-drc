import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import build_facts
from bdrc.rules import (
    rule_connector_direct_to_ic,
    rule_floating_control_pin,
    rule_supply_decoupling,
    run_rules,
)


def comp(designator, pins, device="TESTPART"):
    return {
        "designator": designator,
        "device": device,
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


class SupplyDecouplingTests(unittest.TestCase):
    def test_reports_supply_net_without_capacitor(self):
        f = facts([comp("U1", [(1, "AVDD", "AVDD"), (2, "GND", "GND")])], {"AVDD": [], "GND": []})
        hits = rule_supply_decoupling(f)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["rule"], "R-001")
        self.assertEqual(hits[0]["severity"], "P1")
        self.assertIn("AVDD", hits[0]["claim"])

    def test_capacitor_to_ground_satisfies_rule(self):
        f = facts(
            [
                comp("U1", [(1, "AVDD", "AVDD")]),
                comp("C1", [(1, "1", "GND"), (2, "2", "AVDD")]),
            ],
            {"AVDD": [], "GND": []},
        )
        self.assertEqual(rule_supply_decoupling(f), [])

    def test_capacitor_to_other_net_does_not_count(self):
        f = facts(
            [
                comp("U1", [(1, "AVDD", "AVDD")]),
                comp("C1", [(1, "1", "SIG"), (2, "2", "AVDD")]),
            ],
            {"AVDD": [], "SIG": []},
        )
        self.assertEqual(len(rule_supply_decoupling(f)), 1)

    def test_signal_net_is_ignored(self):
        f = facts([comp("U1", [(1, "GPIO0", "GPIO0")])], {"GPIO0": []})
        self.assertEqual(rule_supply_decoupling(f), [])


class FloatingControlPinTests(unittest.TestCase):
    def test_unconnected_ct_pin_is_reported(self):
        f = facts([comp("U2", [(4, "CT", ""), (1, "VDD", "VDD")])], {"VDD": []})
        hits = rule_floating_control_pin(f)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["rule"], "R-002")
        self.assertEqual(hits[0]["channel"], "inferred")
        self.assertIn("U2.CT", hits[0]["claim"])
        self.assertEqual(hits[0]["evidence"][0]["locator"].count("U2"), 1)

    def test_connected_control_pin_is_not_reported(self):
        f = facts([comp("U2", [(4, "CT", "DELAY")])], {"DELAY": []})
        self.assertEqual(rule_floating_control_pin(f), [])

    def test_unconnected_plain_pin_is_not_reported(self):
        f = facts([comp("U1", [(1, "RC0_2", ""), (2, "DNC", "")])])
        self.assertEqual(rule_floating_control_pin(f), [])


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
        hits = rule_connector_direct_to_ic(f)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["severity"], "P2")
        self.assertEqual(hits[0]["rule"], "R-003")
        self.assertIn("J1", hits[0]["claim"])
        self.assertIn("U1.PA0", hits[0]["claim"])
        self.assertIn("网络 SIG", hits[0]["evidence"][0]["locator"])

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
        self.assertEqual(rule_connector_direct_to_ic(f), [])

    def test_power_and_ground_nets_are_skipped(self):
        f = facts(
            [
                comp("J2", [(1, "1", "DVDD"), (2, "2", "GND")]),
                comp("U1", [(1, "DVDD", "DVDD"), (2, "GND", "GND")]),
            ],
            {"DVDD": [], "GND": []},
        )
        self.assertEqual(rule_connector_direct_to_ic(f), [])

    def test_fixture_rule_runs(self):
        facts_data = build_facts(ROOT / "fixtures" / "AD5941-EIS")
        runs, hits, _ = run_rules(facts_data)
        self.assertEqual([r["rule"] for r in runs], ["R-001", "R-002", "R-003"])
        by_rule = {}
        for hit in hits:
            by_rule[hit["rule"]] = by_rule.get(hit["rule"], 0) + 1
        self.assertEqual(by_rule, {"R-002": 1, "R-003": 7})


if __name__ == "__main__":
    unittest.main()
