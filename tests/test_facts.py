import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.eprj3 import ProjectError, build_facts, extract_schematic_overrides, natural_key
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
            line({"type": "COMPONENT", "ticket": 11, "id": "c1"}, {
                "x": 1, "y": 2, "angle": 0, "layerId": 1, "attrs": {"Value": "22k"},
            }),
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
        self.assertEqual(facts["components"][0]["value"], "22k")


    def test_schematic_value_overrides_pcb_device_default(self):
        import json
        import tempfile

        def line(rec, attrs=None):
            if attrs is None:
                return json.dumps(rec, ensure_ascii=False) + "|||"
            return json.dumps(rec, ensure_ascii=False) + "||" + json.dumps(attrs, ensure_ascii=False) + "|"

        pcb_rows = [
            line({"type": "DOCHEAD", "ticket": 1}, {"docType": "SYMBOL", "uuid": "sym1"}),
            line({"type": "PIN", "ticket": 2, "id": "p1"}),
            line({"type": "ATTR", "ticket": 3, "id": "a1"}, {"parentId": "p1", "key": "Pin Number", "value": "1"}),
            line({"type": "ATTR", "ticket": 4, "id": "a2"}, {"parentId": "p1", "key": "Pin Name", "value": "1"}),
            line({"type": "DOCHEAD", "ticket": 5}, {"docType": "DEVICE", "uuid": "dev1"}),
            line({"type": "META", "ticket": 6, "id": "META"}, {
                "title": "RES", "attributes": {"Symbol": "sym1", "Value": "1k"},
            }),
            line({"type": "DOCHEAD", "ticket": 7}, {"docType": "PCB", "uuid": "pcb1"}),
            line({"type": "COMPONENT", "ticket": 8, "id": "c1"}, {"x": 1, "y": 2, "angle": 0, "layerId": 1}),
            line({"type": "ATTR", "ticket": 9, "id": "b1"}, {"parentId": "c1", "key": "Designator", "value": "R2"}),
            line({"type": "ATTR", "ticket": 10, "id": "b2"}, {"parentId": "c1", "key": "Device", "value": "dev1"}),
            line({"type": "PAD_NET", "ticket": 11, "id": '["PAD_NET","c1","1","e1"]'}, {"padNet": "NET_A"}),
        ]
        sch_rows = [
            line({"type": "DOCHEAD", "ticket": 1}, {"docType": "SCH_PAGE", "uuid": "page1"}),
            line({"type": "COMPONENT", "ticket": 2, "id": "s1"}, {"x": 1, "y": 2}),
            line({"type": "ATTR", "ticket": 3, "id": "sa1"}, {"parentId": "s1", "key": "Designator", "value": "R2"}),
            line({"type": "ATTR", "ticket": 4, "id": "sa2"}, {"parentId": "s1", "key": "Value", "value": "10k"}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mini"
            (root / "pcb").mkdir(parents=True)
            (root / "sch" / "Schematic1").mkdir(parents=True)
            (root / "mini.eprj3").write_text(
                json.dumps({
                    "name": "mini",
                    "profile": {
                        "schematics": {"s": {"name": "Schematic1"}},
                        "sheets": {"p": {"title": "P1", "schematic_uuid": "s"}},
                        "pcbs": {"x": {"title": "PCB1", "uuid": "x"}},
                    },
                }),
                encoding="utf-8",
            )
            (root / "pcb" / "PCB1.epcb2").write_text("\n".join(pcb_rows) + "\n", encoding="utf-8")
            (root / "sch" / "Schematic1" / "P1.esch2").write_text("\n".join(sch_rows) + "\n", encoding="utf-8")
            overrides = extract_schematic_overrides(root / "sch" / "Schematic1" / "P1.esch2")
            facts = build_facts(root)
        self.assertEqual(overrides["R2"]["value"], "10k")
        self.assertEqual(facts["components"][0]["value"], "10k")
        self.assertEqual(facts["project"]["stats"]["schematic_value_overrides"], 1)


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


class ParserBoundaryRegressionTests(unittest.TestCase):
    @staticmethod
    def _line(rec, attrs=None):
        import json
        if attrs is None:
            return json.dumps(rec, ensure_ascii=False) + "|||"
        return json.dumps(rec, ensure_ascii=False) + "||" + json.dumps(attrs, ensure_ascii=False) + "|"

    def _write_project(self, root, pcbs, sheets=None):
        import json
        (root / "pcb").mkdir(parents=True)
        profile = {"pcbs": {f"p{i}": {"title": title, "uuid": f"p{i}"} for i, (title, _) in enumerate(pcbs, 1)}}
        if sheets:
            profile["schematics"] = {f"s{i}": {"name": name} for i, (name, _, _) in enumerate(sheets, 1)}
            profile["sheets"] = {
                f"p{i}": {"title": title, "schematic_uuid": f"s{i}"}
                for i, (_, title, _) in enumerate(sheets, 1)
            }
        (root / "proj.eprj3").write_text(json.dumps({"name": "proj", "profile": profile}), encoding="utf-8")
        for title, rows in pcbs:
            (root / "pcb" / f"{title}.epcb2").write_text("\n".join(rows) + "\n", encoding="utf-8")
        if sheets:
            for name, title, rows in sheets:
                folder = root / "sch" / name
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{title}.esch2").write_text("\n".join(rows) + "\n", encoding="utf-8")

    def _pcb_rows(self, designator="R1", cid="c1", device="dev1", pads=None):
        L = self._line
        rows = [
            L({"type": "DOCHEAD", "ticket": 1}, {"docType": "SYMBOL", "uuid": "sym1"}),
            L({"type": "PIN", "ticket": 2, "id": "p1"}),
            L({"type": "ATTR", "ticket": 3, "id": "a1"}, {"parentId": "p1", "key": "Pin Number", "value": "1"}),
            L({"type": "ATTR", "ticket": 4, "id": "a2"}, {"parentId": "p1", "key": "Pin Name", "value": "1"}),
            L({"type": "DOCHEAD", "ticket": 5}, {"docType": "DEVICE", "uuid": device}),
            L({"type": "META", "ticket": 6, "id": "META"}, {"title": "RES", "attributes": {"Symbol": "sym1", "Value": "1k"}}),
            L({"type": "DOCHEAD", "ticket": 7}, {"docType": "PCB", "uuid": "pcb1"}),
            L({"type": "COMPONENT", "ticket": 8, "id": cid}, {"x": 1, "y": 2, "angle": 0, "layerId": 1}),
            L({"type": "ATTR", "ticket": 9, "id": "b1"}, {"parentId": cid, "key": "Designator", "value": designator}),
            L({"type": "ATTR", "ticket": 10, "id": "b2"}, {"parentId": cid, "key": "Device", "value": device}),
        ]
        for index, (pad, attrs) in enumerate(pads or [], 11):
            rows.append(
                L(
                    {"type": "PAD_NET", "ticket": index, "id": f'["PAD_NET","{cid}","{pad}","e{index}"]'},
                    attrs,
                )
            )
        return rows

    def test_missing_invalid_and_orphan_padnet_are_counted(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            rows = self._pcb_rows(
                pads=[("1", {"padNet": "VDD"}), ("2", {}), ("3", {"padNet": ""})]
            )
            L = self._line
            rows.append(L({"type": "PAD_NET", "ticket": 90, "id": "not-json"}, {"padNet": ""}))
            rows.append(L({"type": "PAD_NET", "ticket": 91, "id": '["PAD_NET","c1"]'}, {"padNet": ""}))
            rows.append(L({"type": "PAD_NET", "ticket": 92, "id": '["PAD_NET","missing","1","e1"]'}, {"padNet": "X"}))
            self._write_project(root, [("PCB1", rows)])
            facts = build_facts(root)
        stats = facts["project"]["stats"]
        self.assertEqual(stats["missing_padnet_fields"], 1)
        self.assertEqual(stats["invalid_padnet_records"], 2)
        self.assertEqual(stats["orphan_padnet_records"], 1)
        pins = {p["pad"]: p for p in facts["components"][0]["pins"]}
        self.assertFalse(pins["2"]["net_known"])
        self.assertTrue(pins["1"]["net_known"])

    def test_multiple_populated_pcbs_are_rejected(self):
        import tempfile
        from bdrc.eprj3 import ProjectError
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            rows_a = self._pcb_rows(designator="R1", cid="c1")
            rows_b = self._pcb_rows(designator="R2", cid="c2")
            self._write_project(root, [("PCB1", rows_a), ("PCB2", rows_b)])
            with self.assertRaises(ProjectError) as ctx:
                build_facts(root)
        self.assertIn("non-empty PCB", str(ctx.exception))

    def test_empty_pcb_file_is_ignored(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            rows = self._pcb_rows(designator="R1", cid="c1", pads=[("1", {"padNet": "VDD"})])
            empty = [self._line({"type": "DOCHEAD", "ticket": 1}, {"docType": "PCB", "uuid": "empty"})]
            self._write_project(root, [("PCB1", rows), ("PCB2", empty)])
            facts = build_facts(root)
        self.assertEqual(facts["project"]["pcb_files"], ["pcb/PCB1.epcb2"])
        self.assertEqual(len(facts["components"]), 1)

    def test_conflicting_schematic_values_are_recorded_not_applied(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            pcb_rows = self._pcb_rows(designator="R2", cid="c1", pads=[("1", {"padNet": "VDD"})])
            L = self._line

            def sheet_rows(value):
                return [
                    L({"type": "DOCHEAD", "ticket": 1}, {"docType": "SCH_PAGE", "uuid": "page"}),
                    L({"type": "COMPONENT", "ticket": 2, "id": "s1"}, {"x": 1, "y": 2}),
                    L({"type": "ATTR", "ticket": 3, "id": "sa1"}, {"parentId": "s1", "key": "Designator", "value": "R2"}),
                    L({"type": "ATTR", "ticket": 4, "id": "sa2"}, {"parentId": "s1", "key": "Value", "value": value}),
                ]

            self._write_project(
                root,
                [("PCB1", pcb_rows)],
                sheets=[("S1", "P1", sheet_rows("10k")), ("S2", "P2", sheet_rows("4.7k"))],
            )
            facts = build_facts(root)
        self.assertEqual(facts["components"][0]["value"], "1k")
        self.assertEqual(facts["components"][0]["value_source"], "device_default")
        self.assertEqual(facts["project"]["stats"]["value_conflicts"], 1)
        self.assertEqual(facts["project"]["value_conflicts"][0]["designator"], "R2")


if __name__ == "__main__":
    unittest.main()
