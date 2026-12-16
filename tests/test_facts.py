import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import ProjectError, build_facts, natural_key
from bdrc.rules import is_capacitor, is_ground_net, is_supply_pin

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"


class NaturalKeyTests(unittest.TestCase):
    def test_numeric_suffix_order(self):
        names = ["C10", "C2", "C1", "R1"]
        self.assertEqual(sorted(names, key=natural_key), ["C1", "C2", "C10", "R1"])


class PinNameTests(unittest.TestCase):
    def test_supply_pin_names(self):
        for name in ("VDD", "AVDD", "IOVDD", "DVDD_REG_1V8", "VIN", "AVDD_REG", "VDDA", "VDD_1", "VCCIO", "VBUS", "V+"):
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


class ParserEdgeTests(unittest.TestCase):
    def test_empty_pad_number_rows_are_skipped_and_extra_pads_counted(self):
        import json
        import tempfile

        def line(rec, attrs=None):
            if attrs is None:
                return json.dumps(rec, ensure_ascii=False) + "|||"
            return json.dumps(rec, ensure_ascii=False) + "||" + json.dumps(attrs, ensure_ascii=False) + "|"

        rows = [
            line({"type": "DOCHEAD", "ticket": 1}, {"docType": "SYMBOL", "uuid": "sym1"}),
            line({"type": "PIN", "ticket": 2, "id": "p1"}),
            line({"type": "ATTR", "ticket": 3, "id": "a1"}, {"parentId": "p1", "key": "Pin Number", "value": "1"}),
            line({"type": "ATTR", "ticket": 4, "id": "a2"}, {"parentId": "p1", "key": "Pin Name", "value": "VDD"}),
            line({"type": "PIN", "ticket": 5, "id": "p2"}),
            line({"type": "ATTR", "ticket": 6, "id": "a3"}, {"parentId": "p2", "key": "Pin Number", "value": "2"}),
            line({"type": "ATTR", "ticket": 7, "id": "a4"}, {"parentId": "p2", "key": "Pin Name", "value": "GND"}),
            line({"type": "DOCHEAD", "ticket": 8}, {"docType": "DEVICE", "uuid": "dev1"}),
            line({"type": "META", "ticket": 9, "id": "META"}, {
                "title": "CAP", "attributes": {"Symbol": "sym1", "Value": "100nF"},
            }),
            line({"type": "DOCHEAD", "ticket": 10}, {"docType": "PCB", "uuid": "pcb1"}),
            line({"type": "COMPONENT", "ticket": 11, "id": "c1"}, {"x": 1, "y": 2, "angle": 0, "layerId": 1}),
            line({"type": "ATTR", "ticket": 12, "id": "b1"}, {"parentId": "c1", "key": "Designator", "value": "C1"}),
            line({"type": "ATTR", "ticket": 13, "id": "b2"}, {"parentId": "c1", "key": "Device", "value": "dev1"}),
            line({"type": "PAD_NET", "ticket": 14, "id": '["PAD_NET","c1","1","e1"]'}, {"padNet": "VDD"}),
            line({"type": "PAD_NET", "ticket": 15, "id": '["PAD_NET","c1","2","e2"]'}, {"padNet": "GND"}),
            line({"type": "PAD_NET", "ticket": 16, "id": '["PAD_NET","c1","","e3"]'}, {"padNet": ""}),
            line({"type": "PAD_NET", "ticket": 17, "id": '["PAD_NET","c1","","e4"]'}, {"padNet": ""}),
            line({"type": "PAD_NET", "ticket": 18, "id": '["PAD_NET","c1","3","e5"]'}, {"padNet": ""}),
            line({"type": "PAD_NET", "ticket": 19, "id": '["PAD_NET","c1","4","e6"]'}, {"padNet": "VDD"}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mini"
            (root / "pcb").mkdir(parents=True)
            (root / "mini.eprj3").write_text(
                json.dumps({"name": "mini", "profile": {"pcbs": {"p": {"title": "PCB1", "uuid": "p"}}}}),
                encoding="utf-8",
            )
            (root / "pcb" / "PCB1.epcb2").write_text("\n".join(rows) + "\n", encoding="utf-8")
            facts = build_facts(root)
        stats = facts["project"]["stats"]
        self.assertEqual(stats["components"], 1)
        self.assertEqual(stats["pad_rows"], 4)
        self.assertEqual(stats["connected_pads"], 3)
        self.assertEqual(stats["unconnected_pads"], 1)
        self.assertEqual(stats["ignored_padnet_records"], 2)
        self.assertEqual(stats["extra_pads"], 1)
        self.assertEqual(stats["unresolved_pins"], 1)
        pins = facts["components"][0]["pins"]
        self.assertEqual([(p["pad"], p["pin"]) for p in pins], [("1", "VDD"), ("2", "GND"), ("3", None), ("4", None)])
        self.assertEqual(facts["components"][0]["value"], "100nF")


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
        self.assertEqual(stats["extra_pads"], 0)
        self.assertEqual(stats["ignored_padnet_records"], 0)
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
            build_facts(ROOT / "tests" / "fixtures" / "does-not-exist")


if __name__ == "__main__":
    unittest.main()
