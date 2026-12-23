"""Tests for v0.21.0 review fixes: grounded geometry, corrections, grouping, provenance."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.corner import _infos_for, _merge_collinear  # noqa: E402
from bdrc.describe import (  # noqa: E402
    apply_answers,
    apply_corrections,
    describe_facts,
    hypothesis_revision,
    validate_hypothesis,
)
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.geometry import extract_geometry  # noqa: E402
from bdrc.intent import (  # noqa: E402
    analyze_params_provenance,
    build_intent,
    build_intent_plan,
)
from bdrc.report import build_report, render_markdown  # noqa: E402
from bdrc.rules import rule_copper_open, run_rules, validate_params  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
CLI = ROOT / "scripts" / "beyond_drc.py"


def _json_line(record, attrs=None):
    if attrs is None:
        return json.dumps(record, ensure_ascii=False) + "|||"
    return json.dumps(record, ensure_ascii=False) + "||" + json.dumps(attrs, ensure_ascii=False) + "|"


# ---------------------------------------------------------------------------
# 1) bottom-side asymmetric footprint transform (calibrated with lceda-pro)


class BottomTransformTests(unittest.TestCase):
    # Editor readback (lceda-pro 4.1.128, 2026-12-23) for Q1 (SOT-23, 3-pin
    # asymmetric): component at (2250.7845, -3382.1415) mil; raw pads
    # 1:(39.37,-37.4), 2:(39.37,37.4), 3:(-39.37,0).  Values below are mil as
    # reported by eda.pcb_PrimitivePad (rounded to 0.1 mil by the editor).
    EXPECTED_MIL = {
        (1, 0): {"1": (2290.2, -3419.5), "2": (2290.2, -3344.7), "3": (2211.4, -3382.1)},
        (1, 90): {"1": (2288.2, -3342.8), "2": (2213.4, -3342.8), "3": (2250.8, -3421.5)},
        (1, 180): {"1": (2211.4, -3344.7), "2": (2211.4, -3419.5), "3": (2290.2, -3382.1)},
        (1, 270): {"1": (2213.4, -3421.5), "2": (2288.2, -3421.5), "3": (2250.8, -3342.8)},
        (2, 0): {"1": (2290.2, -3344.7), "2": (2290.2, -3419.5), "3": (2211.4, -3382.1)},
        (2, 90): {"1": (2213.4, -3342.8), "2": (2288.2, -3342.8), "3": (2250.8, -3421.5)},
        (2, 180): {"1": (2211.4, -3419.5), "2": (2211.4, -3344.7), "3": (2290.2, -3382.1)},
        (2, 270): {"1": (2288.2, -3421.5), "2": (2213.4, -3421.5), "3": (2250.8, -3342.8)},
    }

    def _geometry(self, layer, angle):
        rows = [
            _json_line({"type": "DOCHEAD", "ticket": 1}, {"docType": "FOOTPRINT", "uuid": "fp1"}),
            _json_line({"type": "PAD", "ticket": 2, "id": "p1"},
                       {"num": "1", "centerX": 39.37, "centerY": -37.4,
                        "defaultPad": {"padType": "RECT", "width": 49.213, "height": 27.559},
                        "hole": None, "plated": True}),
            _json_line({"type": "PAD", "ticket": 3, "id": "p2"},
                       {"num": "2", "centerX": 39.37, "centerY": 37.4,
                        "defaultPad": {"padType": "RECT", "width": 49.213, "height": 27.559},
                        "hole": None, "plated": True}),
            _json_line({"type": "PAD", "ticket": 4, "id": "p3"},
                       {"num": "3", "centerX": -39.37, "centerY": 0,
                        "defaultPad": {"padType": "RECT", "width": 49.213, "height": 27.559},
                        "hole": None, "plated": True}),
            _json_line({"type": "DOCHEAD", "ticket": 5}, {"docType": "PCB", "uuid": "pcb1"}),
            _json_line({"type": "COMPONENT", "ticket": 6, "id": "c1"},
                       {"x": 2250.7845, "y": -3382.1415, "angle": angle, "layerId": layer}),
            _json_line({"type": "ATTR", "ticket": 7, "id": "a1"},
                       {"parentId": "c1", "key": "Designator", "value": "Q1"}),
            _json_line({"type": "ATTR", "ticket": 8, "id": "a2"},
                       {"parentId": "c1", "key": "Footprint", "value": "fp1"}),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "PCB1.epcb2"
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
            return extract_geometry([path], [], {})

    def test_eight_editor_samples_top_and_bottom(self):
        for (layer, angle), pads in self.EXPECTED_MIL.items():
            geo = self._geometry(layer, angle)
            for num, (ex, ey) in pads.items():
                computed = geo["pads"]["Q1"][num]
                self.assertAlmostEqual(
                    computed["x_mm"], ex * 0.0254, delta=0.003,
                    msg=f"layer={layer} angle={angle} pad={num} x",
                )
                self.assertAlmostEqual(
                    computed["y_mm"], ey * 0.0254, delta=0.003,
                    msg=f"layer={layer} angle={angle} pad={num} y (bottom must mirror local Y)",
                )

    def test_bottom_transform_prevents_false_open(self):
        geo = self._geometry(2, 0)
        q1 = geo["pads"]["Q1"]
        q1["1"]["net"] = "A"
        q1["2"]["net"] = "B"
        q1["3"]["net"] = "C"
        # track of net A starts exactly at Q1.1 (net A) and ends at R1.1 (net A)
        end = {"x_mm": 70.0, "y_mm": q1["1"]["y_mm"], "net": "A", "width_mm": 1.0,
               "height_mm": 1.0, "layer": 2, "layers": [2], "through": False}
        geo["pads"]["R1"] = {"1": end}
        geo["tracks"] = [{
            "net": "A", "layer": 2, "x1_mm": q1["1"]["x_mm"], "y1_mm": q1["1"]["y_mm"],
            "x2_mm": 70.0, "y2_mm": q1["1"]["y_mm"], "width_mm": 0.2,
        }]
        facts = {
            "project": {"pcb_files": ["pcb/PCB1.epcb2"]},
            "components": [],
            "nets": {"A": [{"designator": "Q1", "pad": "1", "pin": "1"},
                           {"designator": "R1", "pad": "1", "pin": "1"}]},
            "geometry": geo,
        }
        hits, unknowns = rule_copper_open(facts)
        self.assertEqual(hits, [])
        self.assertEqual(unknowns, [])


# ---------------------------------------------------------------------------
# 2) R-025 collinear split invariance / measurable pair honesty


def _track(net, x1, y1, x2, y2, width=0.2, layer=1, primitive_id=None):
    item = {"net": net, "layer": layer, "x1_mm": float(x1), "y1_mm": float(y1),
            "x2_mm": float(x2), "y2_mm": float(y2), "width_mm": float(width)}
    if primitive_id is not None:
        item["primitive_id"] = primitive_id
    return item


def _facts_with(tracks, complete=True):
    names = {t["net"] for t in tracks}
    return {
        "project": {"name": "SPLIT_TEST", "files": {"x.eprj3": "0" * 64},
                    "pcb_files": ["pcb/PCB1.epcb2"],
                    "stats": {"components": 0, "nets": len(names)}},
        "components": [],
        "nets": {n: [] for n in sorted(names)},
        "geometry": {
            "units": "mm", "pads": {}, "tracks": list(tracks), "vias": [], "pours": [],
            "layers_seen": [1, 2], "duplicate_pads": [], "incomplete_pads": [],
            "unparsed_primitives": [], "geometry_complete": bool(complete), "errors": 0,
        },
    }


def _hairpin(net, gap=0.6, length=10.0, y0=0.0):
    return [
        _track(net, 0, y0, length, y0),
        _track(net, length, y0, length, y0 + gap),
        _track(net, length, y0 + gap, 0, y0 + gap),
    ]


def _run_r025(facts, spec):
    runs, hits, loose = run_rules(facts, {"routing": {"high_speed": {"nets": {"T": spec}}}})
    status = next(r["status"] for r in runs if r["rule"] == "R-025")
    return [h for h in hits if h["rule"] == "R-025"], status, loose


class CollinearSplitInvarianceTests(unittest.TestCase):
    def test_split_count_does_not_change_result_and_sources_are_kept(self):
        spec = {"amplitude": {"min_mm": 0.8}}
        claims = []
        for n in (1, 2, 3, 4, 7):
            legs = _hairpin("T", gap=0.6)
            bridge = [_track("T", 10, 0.6 * i / n, 10, 0.6 * (i + 1) / n) for i in range(n)]
            tracks = [legs[0], *bridge, legs[2]]
            hits, status, _ = _run_r025(_facts_with(tracks), spec)
            self.assertEqual(len(hits), 1, f"n={n} status={status}")
            self.assertIn("0.600mm", hits[0]["claim"])
            claims.append(hits[0]["claim"])
            # internal merge keeps every original segment index mapped
            merged = _merge_collinear(_infos_for(tracks))
            rung = next(m for m in merged if abs(m["x1"] - 10) < 1e-6 and abs(m["x2"] - 10) < 1e-6)
            self.assertEqual(rung["source_indexes"], list(range(1, n + 1)))
        self.assertEqual(len(set(claims)), 1)

    def test_reversed_records_translation_rotation_and_rename(self):
        spec = {"amplitude": {"min_mm": 0.8}}
        legs = _hairpin("T", gap=0.6)
        base, _, _ = _run_r025(_facts_with([legs[0], legs[1], legs[2]]), spec)
        self.assertEqual(len(base), 1)
        # reversed record order + reversed endpoints of the bridge
        rev = [_track("T", 10, 0.6, 0, 0.6), _track("T", 10, 0.6, 10, 0),
               _track("T", 10, 0, 0, 0)]
        rev_hits, _, _ = _run_r025(_facts_with(rev), spec)
        self.assertEqual(len(rev_hits), 1)
        self.assertIn("0.600mm", rev_hits[0]["claim"])
        # translate + rotate 90 degrees + rename net
        import math

        def tf(x, y):
            # rotate 90 CCW then translate
            return (-y + 3.5, x - 2.25)

        rot = [_track("RENAMED", *tf(t["x1_mm"], t["y1_mm"]), *tf(t["x2_mm"], t["y2_mm"]))
               for t in legs]
        runs, hits, _ = run_rules(
            _facts_with(rot), {"routing": {"high_speed": {"nets": {"RENAMED": spec}}}}
        )
        r025 = [h for h in hits if h["rule"] == "R-025"]
        self.assertEqual(len(r025), 1)
        self.assertIn("0.600mm", r025[0]["claim"])
        self.assertIn("RENAMED", r025[0]["claim"])

    def test_no_identifiable_hairpin_is_reported_as_unmeasurable(self):
        facts = _facts_with([_track("T", 0, 0, 10, 0)])
        hits, status, loose = _run_r025(facts, {"amplitude": {"min_mm": 0.5}})
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any(
            u.get("about") == "R-025" and "未发现可测" in u["missing"] for u in loose
        ))

    def test_single_pair_cannot_judge_delta(self):
        facts = _facts_with(_hairpin("T", gap=0.6))
        hits, status, loose = _run_r025(facts, {"amplitude": {"max_delta_mm": 0.1}})
        self.assertEqual(hits, [])
        self.assertEqual(status, "abstained")
        self.assertTrue(any(
            u.get("about") == "R-025" and "只测到 1 对" in u["missing"] for u in loose
        ))

    def test_geometry_incomplete_still_inferred(self):
        legs = _hairpin("T", gap=0.6)
        bridge = [_track("T", 10, 0, 10, 0.2), _track("T", 10, 0.2, 10, 0.6)]
        hits, _, _ = _run_r025(_facts_with([legs[0], *bridge, legs[2]], complete=False),
                               {"amplitude": {"min_mm": 0.8}})
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["channel"], "inferred")


# ---------------------------------------------------------------------------
# 3) describe: role candidates, far-end pin names, interface wording


def _comp(designator, pins, mpn=None, value=None):
    return {
        "designator": designator,
        "device": "PART",
        "manufacturer_part": mpn,
        "value": value,
        "value_source": "schematic_instance" if value else None,
        "pins": [
            {"pad": str(p), "pin": pin, "net": net, "type": None, "net_known": True}
            for p, pin, net in pins
        ],
    }


def _synth_facts(components):
    nets = {}
    for comp in components:
        for pin in comp["pins"]:
            if pin["net"]:
                nets.setdefault(pin["net"], []).append(
                    {"designator": comp["designator"], "pad": pin["pad"],
                     "pin": pin["pin"], "type": None}
                )
    return {
        "project": {"name": "SYN", "files": {"SYN.eprj3": "0" * 64},
                    "pcb_files": ["pcb/PCB1.epcb2"],
                    "stats": {"components": len(components), "nets": len(nets)}},
        "components": components,
        "nets": nets,
    }


class DescribeGroundingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")

    def test_public_interface_wording_and_pad_counts(self):
        j2 = next(i for i in self.bf["interfaces"] if i["designator"] == "J2")
        self.assertEqual(j2["unconnected_pads"], ["11", "12"])
        self.assertNotIn("电源输入", j2["label"])
        self.assertIn("方向待确认", j2["label"])
        self.assertEqual(j2["power_pins"][0]["direction"], "undetermined")
        statement = next(b for b in self.bf["blocks"] if b["title"] == "接口 J2")["statement"]
        self.assertIn("共 12 个焊盘，10 个有网络", statement)
        self.assertIn("未连焊盘 11, 12 待查封装用途", statement)
        self.assertIn("GND 接 J2.2（共 1 个接地焊盘）", statement)
        self.assertIn("DVDD 接 J2.1（方向待确认）", statement)
        self.assertNotIn("地 1 脚", statement)
        self.assertNotIn("J2（12 脚", statement)

    def test_device_roles_have_support_and_oppose_and_power_board_keeps_main(self):
        roles = {d["designator"]: d for d in self.bf["device_roles"]}
        self.assertEqual([x["designator"] for x in self.bf["summary"]["core_ics"]][0], "U1")
        u1 = {c["kind"]: c for c in roles["U1"]["candidates"]}
        self.assertIn("voltage_supervisor", u1)
        self.assertFalse(u1["voltage_supervisor"]["selected"])
        self.assertTrue(u1["voltage_supervisor"]["oppose"])
        self.assertTrue(any(c["kind"] == "voltage_supervisor" and c["selected"]
                            for c in roles["U2"]["candidates"]))
        self.assertTrue(any(c["kind"] == "power_switch_or_linear" and c["selected"]
                            for c in roles["U3"]["candidates"]))

    def test_mcu_not_misclassified_as_supervisor(self):
        components = [
            _comp("U1", [(str(i + 1), f"PA{i}", f"PA{i}") for i in range(10)] + [
                ("11", "SWDIO", "SWDIO"), ("12", "SWCLK", "SWCLK"),
                ("13", "XTALI", "XTALI"), ("14", "XTALO", "XTALO"),
                ("15", "BOOT0", "BOOT0"), ("16", "NRST", "NRST"),
                ("17", "VDD", "+3.3V"), ("18", "VSS", "GND"),
            ], mpn="STM32F103C8Tx"),
            _comp("U2", [("1", "RESET#", "NRST_RAIL"), ("2", "VDD", "+3.3V"),
                         ("3", "GND", "GND"), ("4", "CT", "CT_N"), ("5", "SENSE", "SENSE_N"),
                         ("6", "MR#", "MR_N")], mpn="TPS3808G33DBVR"),
        ]
        bf = describe_facts(_synth_facts(components))
        roles = {d["designator"]: d for d in bf["device_roles"]}
        u1 = {c["kind"]: c for c in roles["U1"]["candidates"]}
        self.assertTrue(u1["mcu"]["selected"])
        self.assertFalse(u1["voltage_supervisor"]["selected"])
        self.assertTrue(u1["voltage_supervisor"]["oppose"])
        self.assertIn("MCU", " ".join(u1["voltage_supervisor"]["oppose"]))
        self.assertEqual([x["designator"] for x in bf["summary"]["core_ics"]][0], "U1")
        self.assertIn("STM32F103C8Tx", bf["summary"]["headline"])
        self.assertNotIn("U1", [d["designator"] for d in bf["power"]["devices"]])
        self.assertIn("U2", [d["designator"] for d in bf["power"]["devices"]])

    def test_series_far_pin_name_drives_interface_role(self):
        components = [
            _comp("J1", [("1", "1", "CON_CS"), ("2", "2", "CON_SCLK")]),
            _comp("R1", [("1", "1", "CON_CS"), ("2", "2", "CS#")], value="22Ω"),
            _comp("R2", [("1", "1", "CON_SCLK"), ("2", "2", "SCLK")], value="22Ω"),
            _comp("U1", [("1", "CS#", "CS#"), ("2", "SCLK", "SCLK"), ("3", "VDD", "+3.3V"),
                         ("4", "GND", "GND")], mpn="ADC123"),
        ]
        bf = describe_facts(_synth_facts(components))
        iface = bf["interfaces"][0]
        self.assertIn("spi", iface["kinds"])
        self.assertIn("SPI", iface["label"])
        roles = {s["net"]: s["role"] for s in iface["signals"]}
        self.assertEqual(roles["CON_CS"], "spi")
        self.assertEqual(roles["CON_SCLK"], "spi")


# ---------------------------------------------------------------------------
# 4) intent grouping, exceptions/unknown, correction propagation, provenance


def _all_yes(bf):
    return {
        "schema_version": "1.0",
        "project": {"digest": bf["project"]["digest"]},
        "hypothesis_revision": hypothesis_revision(bf),
        "answers": {q["id"]: {"answer": "yes"} for q in bf["questions"]},
    }


def _answer_plan(plan, overrides=None):
    answers = {
        "schema_version": "1.0",
        "project": {"digest": plan["project_digest"]},
        "board_function": {"confirmation_digest": plan["bf_confirmation_digest"]},
        "answers": {},
    }
    for q in plan["questions"]:
        if q["kind"] == "rail_voltage":
            answers["answers"][q["id"]] = {"value": [3.0, 3.6]}
        elif q["kind"] == "rc_reset":
            answers["answers"][q["id"]] = {
                "value": {"vstep_v": [1.7, 1.9], "vth_v": [0.6, 0.9],
                          "min_release_ms": 1, "max_release_ms": 20}
            }
        elif q["kind"] == "role_supply_domain":
            answers["answers"][q["id"]] = {"value": q["options"][0]}
        elif q["kind"] == "signal_high_v":
            answers["answers"][q["id"]] = {"value": [1.71, 1.89]}
    for qid, value in (overrides or {}).items():
        answers["answers"][qid] = value
    return answers


class IntentGroupingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)

    def test_signal_groups_are_disjoint_and_explicit(self):
        groups = {g["id"]: g for g in self.plan["signal_groups"]}
        self.assertEqual(list(groups), [
            "connector_side", "device_side_after_series", "onboard_control_clock"
        ])
        self.assertEqual(set(groups["connector_side"]["nets"]), {
            "GPIO0_INT0", "GPIO1", "GPIO2", "HOST_CS#", "HOST_MISO", "HOST_MOSI",
            "HOST_SCLK", "RESET#",
        })
        self.assertEqual(set(groups["device_side_after_series"]["nets"]),
                         {"CS#", "MISO", "MOSI", "SCLK"})
        self.assertEqual(groups["onboard_control_clock"]["nets"], ["IOVDD_EN"])
        all_nets = [n for g in groups.values() for n in g["nets"]]
        self.assertEqual(len(all_nets), len(set(all_nets)))
        self.assertEqual(len(all_nets), len(self.plan["signal_nets"]))
        signal_qs = [q for q in self.plan["questions"] if q["kind"] == "signal_high_v"]
        self.assertEqual([q["target"] for q in signal_qs], list(groups))
        for q in signal_qs:
            for net in groups[q["target"]]["nets"]:
                self.assertIn(net, q["question"])
            self.assertIn("exceptions", q["question"])
            self.assertIn("unknown", q["question"])

    def test_group_answer_with_exceptions_and_unknown(self):
        q = next(q for q in self.plan["questions"]
                 if q["kind"] == "signal_high_v" and q["target"] == "connector_side")
        nets = q["nets"]
        overrides = {
            q["id"]: {
                "value": [3.0, 3.6],
                "exceptions": {nets[0]: [1.7, 1.9]},
                "unknown": [nets[-1]],
            }
        }
        result = build_intent(self.facts, self.confirmed,
                              _answer_plan(self.plan, overrides), plan=self.plan)
        params = result["params"]
        validate_params(params)
        self.assertEqual(params["signals"][nets[0]]["high_v"], [1.7, 1.9])
        self.assertNotIn(nets[-1], params["signals"])
        self.assertEqual(params["signals"][nets[1]]["high_v"], [3.0, 3.6])
        answered = next(a for a in result["answered"] if a["id"] == q["id"])
        self.assertEqual(answered["unknown_nets"], [nets[-1]])
        self.assertEqual(answered["exceptions"], {nets[0]: [1.7, 1.9]})

    def test_invalid_group_answers_rejected(self):
        q = next(q for q in self.plan["questions"]
                 if q["kind"] == "signal_high_v" and q["target"] == "connector_side")
        bad_cases = [
            {"value": [3.0, 3.6], "exceptions": {"NOT_IN_GROUP": [1.7, 1.9]}},
            {"value": [3.0, 3.6], "unknown": ["NOT_IN_GROUP"]},
            {"value": [3.0, 3.6], "exceptions": {q["nets"][0]: [1.7, 1.9]}, "unknown": [q["nets"][0]]},
            {"value": [3.0, 3.6], "exceptions": {}},
        ]
        for bad in bad_cases:
            with self.assertRaises(ValueError, msg=str(bad)):
                build_intent(self.facts, self.confirmed,
                             _answer_plan(self.plan, {q["id"]: bad}), plan=self.plan)
        rail_q = next(q for q in self.plan["questions"] if q["kind"] == "rail_voltage")
        with self.assertRaises(ValueError):
            build_intent(
                self.facts, self.confirmed,
                _answer_plan(self.plan, {rail_q["id"]: {"value": [3.0, 3.6],
                                                        "exceptions": {"X": [1, 2]}}}),
                plan=self.plan,
            )

    def test_provenance_clean_and_modified(self):
        params = build_intent(self.facts, self.confirmed,
                              _answer_plan(self.plan), plan=self.plan)["params"]
        prov = analyze_params_provenance(params)
        self.assertTrue(prov["verified"])
        self.assertEqual(prov["modified_sections"], [])
        self.assertEqual(prov["added_sections"], [])
        labels = {s["section"]: s["source"] for s in prov["sections"]}
        self.assertIn("工程观察", labels["pullups"])
        self.assertIn("用户确认", labels["rails"])
        modified = copy.deepcopy(params)
        modified["pullups"].append({"net": "MISO", "rail": "IOVDD"})
        modified["extra_section"] = {"x": 1}
        prov2 = analyze_params_provenance(modified)
        self.assertFalse(prov2["verified"])
        self.assertIn("pullups", prov2["modified_sections"])
        self.assertEqual(prov2["added_sections"], ["extra_section"])
        labels2 = {s["section"]: s["source"] for s in prov2["sections"]}
        self.assertIn("外部补充", labels2["pullups"])
        self.assertIn("手工添加", labels2["extra_section"])
        self.assertIn("pullups", prov2["summary"])
        self.assertIn("extra_section", prov2["summary"])


class CorrectionPropagationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        answers = _all_yes(cls.bf)
        cls.j2q = next(q for q in cls.bf["questions"] if q["block"] == "B-03")
        answers["answers"][cls.j2q["id"]] = {
            "answer": "corrected",
            "correction": "J2 的 DVDD 是电源输出，不是输入",
        }
        cls.revised = apply_answers(cls.bf, answers)

    def _corr_doc(self, revised=None, **overrides):
        bf = revised or self.revised
        entry = {
            "question": self.j2q["id"],
            "block": "B-03",
            "kind": "interface_power_direction",
            "target": {"interface": "J2", "net": "DVDD"},
            "value": "output",
            "quote": "J2 的 DVDD 是电源输出，不是输入",
            "source": "user",
        }
        entry.update(overrides)
        return {
            "schema_version": "1.0",
            "project": {"digest": bf["project"]["digest"]},
            "board_function": {"confirmation_digest": bf["confirmation"]["digest"]},
            "corrections": [entry],
        }

    def test_revised_marks_unresolved_and_blocks_intent_and_params(self):
        conf = self.revised["confirmation"]
        self.assertEqual(conf["status"], "revised")
        self.assertEqual(conf["unresolved_blocks"], ["B-03"])
        self.assertEqual(conf["unresolved_questions"], [self.j2q["id"]])
        self.assertEqual(conf["mismatches"][0]["status"], "unresolved")
        with self.assertRaises(ValueError) as ctx:
            build_intent_plan(self.facts, self.revised)
        self.assertIn("尚未达成一致", str(ctx.exception))
        self.assertIn("B-03", str(ctx.exception))

    def test_apply_corrections_updates_power_tree_questions_and_keeps_original(self):
        before = json.dumps(self.revised, ensure_ascii=False, sort_keys=True)
        result = apply_corrections(self.revised, self._corr_doc(), self.facts)
        self.assertEqual(json.dumps(self.revised, ensure_ascii=False, sort_keys=True), before)
        corrected = result["board_function"]
        self.assertFalse(corrected["confirmed"])
        self.assertIsNone(corrected["confirmation"])
        validate_hypothesis(corrected)
        self.assertEqual(corrected["summary"]["external_rails"], ["IOVDD"])
        self.assertEqual(corrected["summary"]["unknown_rails"], ["AVDD", "DVDD"])
        rails = {r["net"]: r for r in corrected["power"]["rails"]}
        self.assertEqual(rails["DVDD"]["class"], "unknown")
        self.assertEqual(rails["AVDD"]["class"], "unknown")
        self.assertEqual(rails["IOVDD"]["class"], "external")
        self.assertEqual(corrected["power"]["filter_chains"], [])
        j2 = next(i for i in corrected["interfaces"] if i["designator"] == "J2")
        self.assertIn("电源输出（用户更正）", j2["label"])
        self.assertEqual(j2["power_directions"][0]["direction"], "output")
        block = next(b for b in corrected["blocks"] if b["id"] == "B-03")
        self.assertIn("输出，用户更正 K-01", block["statement"])
        self.assertIn("DVDD 接 J2.1（输出，用户更正 K-01）", block["statement"])
        topo = next(b for b in corrected["blocks"] if b["id"] == "B-01")
        self.assertEqual(topo["statement"], corrected["summary"]["headline"])
        self.assertIn("供电轨 IOVDD", topo["statement"])
        self.assertIn("2 个未识别来源轨", topo["statement"])
        applied = corrected["corrections_applied"]
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["quote"], "J2 的 DVDD 是电源输出，不是输入")
        self.assertEqual(applied[0]["source"], "user")
        self.assertEqual(applied[0]["field"], "interfaces.J2.power_pins[DVDD].direction")
        self.assertTrue(any(u["about"] == "rail:DVDD" for u in corrected["unknowns"]))
        self.assertTrue(any(u["about"] == "rail:AVDD" for u in corrected["unknowns"]))
        # questions for changed blocks show corrected claims
        q = next(q for q in corrected["questions"] if q["id"] == self.j2q["id"])
        self.assertEqual(q["claim"], block["statement"])
        self.assertIn("输出，用户更正", q["claim"])
        self.assertEqual(result["impact"]["removed_chains"][0]["to"], "AVDD")

    def test_reconfirm_after_correction_changes_intent_questions(self):
        corrected = apply_corrections(self.revised, self._corr_doc(), self.facts)["board_function"]
        reconfirmed = apply_answers(corrected, _all_yes(corrected))
        self.assertTrue(reconfirmed["confirmed"])
        self.assertEqual(reconfirmed["confirmation"]["status"], "confirmed")
        self.assertNotEqual(
            reconfirmed["confirmation"]["digest"], self.revised["confirmation"]["digest"]
        )
        self.assertTrue(reconfirmed["confirmation"]["after_corrections"])
        self.assertEqual(len(reconfirmed["corrections_applied"]), 1)
        plan = build_intent_plan(self.facts, reconfirmed)
        self.assertEqual(plan["external_rails"], ["IOVDD"])
        rail_targets = [q["target"] for q in plan["questions"] if q["kind"] == "rail_voltage"]
        self.assertEqual(rail_targets, ["IOVDD"])
        self.assertFalse(any(q["kind"] == "role_supply_domain" for q in plan["questions"]))
        self.assertNotIn("DVDD", [q["target"] for q in plan["questions"]])

    def test_invalid_or_unparseable_corrections_are_rejected(self):
        bad_docs = [
            self._corr_doc(kind="free_text"),
            self._corr_doc(target={"interface": "J9", "net": "DVDD"}),
            self._corr_doc(target={"interface": "J2", "net": "GND"}),
            self._corr_doc(quote="   "),
            self._corr_doc(source="guess"),
            self._corr_doc(question="C-01"),
            self._corr_doc(block="B-04"),
            self._corr_doc(value="sideways"),
            {**self._corr_doc(), "extra": 1},
        ]
        wrong_digest = self._corr_doc()
        wrong_digest["board_function"]["confirmation_digest"] = "sha256:" + "0" * 64
        bad_docs.append(wrong_digest)
        wrong_project = self._corr_doc()
        wrong_project["project"]["digest"] = "sha256:" + "0" * 64
        bad_docs.append(wrong_project)
        for doc in bad_docs:
            with self.assertRaises(ValueError, msg=str(doc)):
                apply_corrections(self.revised, doc, self.facts)
        # corrected/confirmed (not revised) records cannot take corrections
        corrected = apply_corrections(self.revised, self._corr_doc(), self.facts)["board_function"]
        dummy = self._corr_doc()
        dummy["project"]["digest"] = corrected["project"]["digest"]
        with self.assertRaises(ValueError):
            apply_corrections(corrected, dummy, self.facts)


class ReportGroundingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.runs, cls.hits, cls.loose = run_rules(cls.facts, None)

    def test_evidence_namespaces_triage_and_headings(self):
        report = build_report(
            self.facts, self.runs, self.hits, list(self.loose), "in", "cmd",
            board_function=self.confirmed,
        )
        top_ids = {e["id"] for e in report["evidence"]}
        bf_ids = {e["id"] for e in report["board_function"]["evidence"]}
        self.assertTrue(all(i.startswith("E-") for i in top_ids))
        self.assertTrue(all(i.startswith("BF-E-") for i in bf_ids))
        self.assertFalse(top_ids & bf_ids)
        for block in report["board_function"]["blocks"]:
            self.assertTrue(all(e.startswith("BF-E-") for e in block["evidence"]))
        triage = report["summary"]["triage"]
        for key in ("spec_conflicts", "risks_to_verify", "observations",
                    "evidence_strength", "pending_unknowns", "next_actions"):
            self.assertIn(key, triage)
        for finding in report["findings"]:
            self.assertIn("assessment", finding)
            self.assertIn(finding["assessment"]["consequence"],
                          ("spec_conflict", "risk_to_verify", "observation"))
        md = render_markdown(report, self.facts)
        self.assertIn("## 功能假设（已达成一致）", md)
        self.assertIn("分栏：明确规格冲突", md)
        self.assertIn("BF-E-", md)

    def test_revised_report_heading_and_unresolved_blocks(self):
        answers = _all_yes(self.bf)
        j2q = next(q for q in self.bf["questions"] if q["block"] == "B-03")
        answers["answers"][j2q["id"]] = {"answer": "no"}
        revised = apply_answers(self.bf, answers)
        report = build_report(
            self.facts, self.runs, self.hits, list(self.loose), "in", "cmd",
            board_function=revised,
        )
        self.assertEqual(report["summary"]["verdict"], "review_required")
        self.assertFalse(report["board_function"]["agreed"])
        self.assertEqual(report["board_function"]["unresolved_blocks"], ["B-03"])
        md = render_markdown(report, self.facts)
        self.assertIn("## 功能假设（已答复，尚未达成一致）", md)
        self.assertIn("尚未解决的块：B-03", md)

    def test_corrected_report_shows_correction_and_agreed_heading(self):
        answers = _all_yes(self.bf)
        j2q = next(q for q in self.bf["questions"] if q["block"] == "B-03")
        answers["answers"][j2q["id"]] = {"answer": "no", "correction": "J2 的 DVDD 是输出"}
        revised = apply_answers(self.bf, answers)
        doc = {
            "schema_version": "1.0",
            "project": {"digest": revised["project"]["digest"]},
            "board_function": {"confirmation_digest": revised["confirmation"]["digest"]},
            "corrections": [{
                "question": j2q["id"], "block": "B-03",
                "kind": "interface_power_direction",
                "target": {"interface": "J2", "net": "DVDD"},
                "value": "output", "quote": "J2 的 DVDD 是输出", "source": "user",
            }],
        }
        corrected = apply_corrections(revised, doc, self.facts)["board_function"]
        reconfirmed = apply_answers(corrected, _all_yes(corrected))
        report = build_report(
            self.facts, self.runs, self.hits, list(self.loose), "in", "cmd",
            board_function=reconfirmed,
        )
        self.assertTrue(report["board_function"]["agreed"])
        self.assertEqual(len(report["board_function"]["corrections_applied"]), 1)
        md = render_markdown(report, self.facts)
        self.assertIn("## 功能假设（已达成一致）", md)
        self.assertIn("结构化更正 K-01", md)
        self.assertIn("J2 的 DVDD 是输出", md)


# ---------------------------------------------------------------------------
# 5) CLI full chain: revised gate, correct, reconfirm, intent, review


class ReviewFixCliTests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_correct_flow_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out = tmp_path / "desc"
            proc = self._run("describe", str(FIXTURE), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            bf = json.loads((out / "board_function.json").read_text(encoding="utf-8"))
            j2q = next(q for q in bf["questions"] if q["block"] == "B-03")
            answers = _all_yes(bf)
            answers["answers"][j2q["id"]] = {
                "answer": "corrected", "correction": "J2 的 DVDD 是电源输出，不是输入",
            }
            ans_path = tmp_path / "answers.json"
            ans_path.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
            proc = self._run("confirm", str(out / "board_function.json"),
                             "--answers", str(ans_path))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(json.loads(proc.stdout.strip().splitlines()[-1])["status"], "revised")
            confirmed_path = out / "board_function.confirmed.json"

            # revised blocks intent and --params
            proc = self._run("intent", str(FIXTURE),
                             "--board-function", str(confirmed_path),
                             "--out", str(tmp_path / "intent_bad"))
            self.assertEqual(proc.returncode, 2)
            self.assertIn("尚未达成一致", json.loads(proc.stdout.strip().splitlines()[-1])["error"])
            proc = self._run("review", str(FIXTURE),
                             "--board-function", str(confirmed_path),
                             "--params", str(ROOT / "examples" / "routing.example.json"),
                             "--out", str(tmp_path / "r_bad"))
            self.assertEqual(proc.returncode, 2)
            self.assertIn("不得继续生效", json.loads(proc.stdout.strip().splitlines()[-1])["error"])

            # review without params continues project-only checks and flags revised
            proc = self._run("review", str(FIXTURE),
                             "--board-function", str(confirmed_path),
                             "--out", str(tmp_path / "r_rev"))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            r_rev = json.loads((tmp_path / "r_rev" / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(r_rev["summary"]["verdict"], "review_required")
            self.assertEqual(r_rev["summary"]["coverage"]["rules_configured"], 4)
            self.assertEqual(r_rev["board_function"]["status"], "revised")
            self.assertIn("## 功能假设（已答复，尚未达成一致）",
                          (tmp_path / "r_rev" / "report.md").read_text(encoding="utf-8"))

            # invalid correction keeps record unresolved and writes nothing
            bad_corr = {
                "schema_version": "1.0",
                "project": {"digest": r_rev["meta"]["input"]["board_function"] and bf["project"]["digest"]},
                "board_function": {"confirmation_digest": r_rev["board_function"]["digest"]},
                "corrections": [{
                    "question": j2q["id"], "block": "B-03", "kind": "free_text",
                    "target": {"interface": "J2", "net": "DVDD"}, "value": "output",
                    "quote": "J2 输出", "source": "user",
                }],
            }
            bad_path = tmp_path / "bad_corr.json"
            bad_path.write_text(json.dumps(bad_corr, ensure_ascii=False), encoding="utf-8")
            bad_out = tmp_path / "corrected_bad"
            proc = self._run("correct", str(confirmed_path), "--corrections", str(bad_path),
                             "--out", str(bad_out))
            self.assertEqual(proc.returncode, 2)
            self.assertFalse((bad_out / "board_function.corrected.json").exists())

            # valid correction -> corrected unconfirmed -> reconfirm -> intent works
            corr = copy.deepcopy(bad_corr)
            corr["corrections"][0]["kind"] = "interface_power_direction"
            corr_path = tmp_path / "corr.json"
            corr_path.write_text(json.dumps(corr, ensure_ascii=False), encoding="utf-8")
            corr_out = tmp_path / "corrected"
            proc = self._run("correct", str(confirmed_path), "--corrections", str(corr_path),
                             "--out", str(corr_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["external_rails"], ["IOVDD"])
            self.assertEqual(payload["unknown_rails"], ["AVDD", "DVDD"])
            corrected_path = corr_out / "board_function.corrected.json"
            corrected = json.loads(corrected_path.read_text(encoding="utf-8"))
            self.assertFalse(corrected["confirmed"])

            # intent must reject the unconfirmed corrected draft
            proc = self._run("intent", str(FIXTURE), "--board-function", str(corrected_path),
                             "--out", str(tmp_path / "intent_unconf"))
            self.assertEqual(proc.returncode, 2)
            self.assertIn("尚未经用户确认", json.loads(proc.stdout.strip().splitlines()[-1])["error"])

            ans2 = _all_yes(corrected)
            ans2_path = tmp_path / "answers2.json"
            ans2_path.write_text(json.dumps(ans2, ensure_ascii=False), encoding="utf-8")
            re_out = tmp_path / "reconfirmed"
            proc = self._run("confirm", str(corrected_path), "--answers", str(ans2_path),
                             "--out", str(re_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            re_payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(re_payload["status"], "confirmed")
            confirmed2 = re_out / "board_function.confirmed.json"
            # original confirmed file was not rewritten
            self.assertNotEqual(confirmed_path.read_bytes(), confirmed2.read_bytes())

            intent_out = tmp_path / "intent_ok"
            proc = self._run("intent", str(FIXTURE), "--board-function", str(confirmed2),
                             "--out", str(intent_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            draft = json.loads((intent_out / "intent.draft.json").read_text(encoding="utf-8"))
            rail_qs = [q for q in draft["_questions"] if q["kind"] == "rail_voltage"]
            self.assertEqual([q["target"] for q in rail_qs], ["IOVDD"])
            self.assertFalse(any(q["kind"] == "role_supply_domain" for q in draft["_questions"]))

    def test_extended_params_provenance_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            facts = build_facts(FIXTURE)
            bf = describe_facts(facts, "tests/fixtures/AD5941-EIS")
            confirmed = apply_answers(bf, _all_yes(bf))
            plan = build_intent_plan(facts, confirmed)
            params = build_intent(facts, confirmed, _answer_plan(plan), plan=plan)["params"]
            params["pullups"].append({"net": "MISO", "rail": "IOVDD"})
            params_path = tmp_path / "intent_extended.json"
            params_path.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
            confirmed_path = tmp_path / "confirmed.json"
            confirmed_path.write_text(json.dumps(confirmed, ensure_ascii=False), encoding="utf-8")
            proc = self._run("review", str(FIXTURE), "--board-function", str(confirmed_path),
                             "--params", str(params_path), "--out", str(tmp_path / "r"))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((tmp_path / "r" / "report.json").read_text(encoding="utf-8"))
            prov = report["meta"]["input"]["params"]["provenance"]
            self.assertFalse(prov["verified"])
            self.assertIn("pullups", prov["modified_sections"])
            md = (tmp_path / "r" / "report.md").read_text(encoding="utf-8")
            self.assertIn("## 意图参数来源", md)
            self.assertIn("外部补充", md)
            self.assertIn("pullups", md)


if __name__ == "__main__":
    unittest.main()
