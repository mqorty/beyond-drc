import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import ProjectError, build_facts, natural_key
from bdrc.rules import is_capacitor, is_ground_net, is_supply_pin

FIXTURE = ROOT / "fixtures" / "AD5941-EIS"


class NaturalKeyTests(unittest.TestCase):
    def test_numeric_suffix_order(self):
        names = ["C10", "C2", "C1", "R1"]
        self.assertEqual(sorted(names, key=natural_key), ["C1", "C2", "C10", "R1"])


class PinNameTests(unittest.TestCase):
    def test_supply_pin_names(self):
        for name in ("VDD", "AVDD", "IOVDD", "DVDD_REG_1V8", "VIN", "AVDD_REG"):
            self.assertTrue(is_supply_pin(name), name)
        for name in ("GND", "AGND", "VBIAS_CAP", "RC0_0", "CT", "RESET#", "VREF_2V5", "VREF_1V8", None, ""):
            self.assertFalse(is_supply_pin(name), name)

    def test_ground_net_names(self):
        for name in ("GND", "AGND", "DGND", "PGND", "VSS"):
            self.assertTrue(is_ground_net(name), name)
        for name in ("AVDD", "5V", "IOVDD_EN"):
            self.assertFalse(is_ground_net(name), name)

    def test_capacitor_designator(self):
        self.assertTrue(is_capacitor("C1"))
        self.assertTrue(is_capacitor("C22"))
        self.assertFalse(is_capacitor("R1"))
        self.assertFalse(is_capacitor("CN1"))


class FixtureFactsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.components = {c["designator"]: c for c in cls.facts["components"]}

    def test_project_counts(self):
        stats = self.facts["project"]["stats"]
        self.assertEqual(self.facts["project"]["name"], "AD5941-EIS")
        self.assertEqual(stats["components"], 42)
        self.assertEqual(stats["nets"], 36)
        self.assertEqual(stats["connected_pads"], 128)
        self.assertEqual(stats["unconnected_pads"], 20)
        self.assertEqual(stats["unresolved_pins"], 0)
        self.assertEqual(stats["ignored_component_records"], 23)
        self.assertEqual(len(self.facts["components"]), 42)
        self.assertIn("pcb/PCB1.epcb2", self.facts["project"]["pcb_files"])

    def test_components_are_sorted_and_complete(self):
        designators = [c["designator"] for c in self.facts["components"]]
        self.assertEqual(designators, sorted(designators, key=natural_key))
        self.assertIn("U1", designators)
        self.assertEqual(len(self.components["U1"]["pins"]), 49)
        self.assertEqual(self.components["U1"]["device"], "AD5941BCPZ")
        self.assertEqual(self.components["U1"]["manufacturer_part"], "AD5941BCPZ")
        self.assertEqual(self.components["U1"]["placement"]["layer"], "top")
        self.assertEqual(self.components["C1"]["value"], "100nF")

    def test_u1_pin_names_come_from_symbol_table(self):
        pins = {p["pad"]: p for p in self.components["U1"]["pins"]}
        self.assertEqual(pins["30"]["pin"], "AVDD")
        self.assertEqual(pins["30"]["net"], "AVDD")
        self.assertEqual(pins["22"]["pin"], "RESET#")
        self.assertEqual(pins["22"]["net"], "RESET#")
        self.assertEqual(pins["4"]["pin"], "VREF_2V5")
        self.assertEqual(pins["49"]["pin"], "EP")
        self.assertEqual(pins["49"]["net"], "GND")

    def test_netlist_membership(self):
        nets = self.facts["nets"]
        avdd = {(p["designator"], p["pad"]) for p in nets["AVDD"]}
        self.assertEqual(avdd, {("U1", "30"), ("U1", "41"), ("C3", "2"), ("C4", "2"), ("C5", "2"), ("R1", "2")})
        iovdd = {(p["designator"], p["pin"]) for p in nets["IOVDD"]}
        self.assertIn(("U3", "VOUT"), iovdd)
        self.assertIn(("U1", "IOVDD"), iovdd)
        reset = {(p["designator"], p["pin"]) for p in nets["RESET#"]}
        self.assertEqual(reset, {("J2", "7"), ("U1", "RESET#"), ("R13", "1"), ("C19", "2")})

    def test_unconnected_pins_are_kept_with_empty_net(self):
        pins = {(p["designator"], p["pad"]): p for c in self.facts["components"] for p in c["pins"]}
        self.assertEqual(pins[("U2", "4")]["net"], "")
        self.assertEqual(pins[("U2", "4")]["pin"], "CT")
        self.assertEqual(pins[("U3", "4")]["net"], "$1N19")

    def test_facts_are_deterministic(self):
        again = build_facts(FIXTURE)
        self.assertEqual(again, self.facts)

    def test_missing_project_raises(self):
        with self.assertRaises(ProjectError):
            build_facts(ROOT / "fixtures" / "does-not-exist")


if __name__ == "__main__":
    unittest.main()
