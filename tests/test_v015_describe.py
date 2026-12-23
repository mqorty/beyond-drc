"""Tests for v0.15.0 describe (board-function hypothesis) and its confirmation gate."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from bdrc.describe import (  # noqa: E402
    apply_answers,
    describe_facts,
    render_hypothesis_markdown,
    validate_hypothesis,
    verify_confirmed,
    write_describe,
)
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.report import build_report  # noqa: E402
from bdrc.rules import run_rules  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AD5941-EIS"
CLI = ROOT / "scripts" / "beyond_drc.py"


def all_yes(bf):
    return {
        "schema_version": "1.0",
        "project": {"digest": bf["project"]["digest"]},
        "answers": {q["id"]: {"answer": "yes"} for q in bf["questions"]},
    }


def comp(designator, pins, mpn=None, value=None):
    return {
        "designator": designator,
        "device": mpn or designator,
        "manufacturer_part": mpn,
        "value": value,
        "pins": [
            {"pad": str(i), "pin": pin, "net": net, "type": None} for i, (pin, net) in enumerate(pins, 1)
        ],
    }


def synthetic_facts(components):
    nets = {}
    for item in components:
        for pin in item["pins"]:
            if pin["net"]:
                nets.setdefault(pin["net"], []).append(
                    {"designator": item["designator"], "pad": pin["pad"], "pin": pin["pin"]}
                )
    return {
        "project": {
            "name": "SYN",
            "files": {"SYN.eprj3": "0" * 64},
            "pcb_files": ["pcb/PCB1.epcb2"],
            "stats": {"components": len(components), "nets": len(nets)},
        },
        "components": components,
        "nets": nets,
    }


class DescribeFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")

    def test_shape_and_headline(self):
        bf = self.bf
        self.assertEqual(bf["kind"], "board_function_hypothesis")
        self.assertFalse(bf["confirmed"])
        self.assertIsNone(bf["confirmation"])
        headline = bf["summary"]["headline"]
        self.assertIn("AD5941BCPZ", headline)
        self.assertIn("接口 2 个", headline)
        self.assertIn("AVDD/DVDD/IOVDD", headline)
        self.assertIn("16MHz", headline)
        self.assertEqual(sorted(bf["summary"]["external_rails"]), ["AVDD", "DVDD", "IOVDD"])
        self.assertIn("VREF_2V5", bf["summary"]["internal_rails"])

    def test_power_devices(self):
        devices = {d["designator"]: d for d in self.bf["power"]["devices"]}
        self.assertEqual(devices["U2"]["kind"], "voltage_supervisor")
        self.assertEqual(devices["U2"]["vin_net"], "DVDD")
        self.assertEqual(devices["U2"]["reset_net"], "IOVDD_EN")
        self.assertEqual(devices["U3"]["kind"], "power_switch_or_linear")
        self.assertEqual(devices["U3"]["vin_net"], "DVDD")
        self.assertEqual(devices["U3"]["vout_net"], "IOVDD")
        self.assertEqual(devices["U3"]["enable_net"], "IOVDD_EN")
        self.assertNotIn("U1", devices)

    def test_rails_sources_and_consumers(self):
        rails = {r["net"]: r for r in self.bf["power"]["rails"]}
        self.assertEqual(rails["DVDD"]["class"], "external")
        self.assertEqual(rails["DVDD"]["source"][0]["kind"], "connector_external")
        self.assertEqual(rails["DVDD"]["source"][0]["designator"], "J2")
        self.assertEqual(rails["IOVDD"]["source"][0]["kind"], "regulator_output")
        self.assertEqual(
            [c["designator"] for c in rails["IOVDD"]["consumers"]], ["U1"]
        )
        self.assertEqual(rails["AVDD"]["source"][0]["kind"], "rail_filter_chain")
        self.assertEqual(rails["AVDD"]["source"][0]["via"], ["FB1", "R1"])
        self.assertEqual(rails["AVDD_REG"]["class"], "internal")
        self.assertEqual(rails["DVDD_REG_1V8"]["voltage_hint"]["value_v"], 1.8)
        self.assertEqual(
            [c["designator"] for c in rails["DVDD"]["decoupling"]], ["C1", "C6", "C7"]
        )
        self.assertEqual(self.bf["power"]["filter_chains"][0]["to"], "AVDD")

    def test_passives_exclude_rail_chain(self):
        passives = self.bf["passives"]
        self.assertEqual([p["designator"] for p in passives["pullups"]], ["R3", "R12", "R13"])
        self.assertEqual([p["designator"] for p in passives["pulldowns"]], ["R4"])
        self.assertEqual(
            [p["designator"] for p in passives["series"]], ["R6", "R8", "R9", "R10", "R11"]
        )
        self.assertNotIn("R1", [p["designator"] for p in passives["series"]])

    def test_interfaces(self):
        interfaces = {i["designator"]: i for i in self.bf["interfaces"]}
        self.assertEqual(interfaces["J1"]["kinds"], ["electrode"])
        self.assertEqual(interfaces["J1"]["label"], "电极/模拟接口")
        j2 = interfaces["J2"]
        self.assertIn("spi", j2["kinds"])
        self.assertIn("power", j2["kinds"])
        signals = {s["net"]: s for s in j2["signals"]}
        spi_path = signals["HOST_CS#"]["paths"][0]
        self.assertEqual(spi_path["series"][0]["designator"], "R8")
        self.assertEqual(spi_path["to"], ["U1.CS#"])
        self.assertEqual(signals["RESET#"]["paths"][0]["to"], ["U1.RESET#"])
        self.assertEqual(signals["RESET#"]["paths"][0]["series"], [])
        self.assertEqual(
            j2["power_pins"],
            [{"pad": "1", "net": "DVDD", "direction": "undetermined", "direction_source": "netlist_only"}],
        )
        self.assertEqual(j2["unconnected_pins"], 2)

    def test_clock_and_control(self):
        self.assertEqual(len(self.bf["clocks"]), 1)
        clock = self.bf["clocks"][0]
        self.assertEqual(clock["designator"], "Y1")
        self.assertEqual(clock["frequency_hint"], "16MHz")
        self.assertEqual(sorted(clock["to"]), ["U1.XTALI", "U1.XTALO"])
        self.assertEqual([c["designator"] for c in clock["load_caps"]], ["C20", "C21"])
        control = {c["net"]: c for c in self.bf["control_nets"]}
        self.assertEqual(control["IOVDD_EN"]["role"], "enable")
        self.assertEqual(control["RESET#"]["role"], "reset")

    def test_questions_cover_only_inferred_blocks(self):
        bf = self.bf
        evidence_ids = {e["id"] for e in bf["evidence"]}
        for block in bf["blocks"]:
            self.assertTrue(block["evidence"], block["id"])
            self.assertTrue(set(block["evidence"]) <= evidence_ids, block["id"])
            self.assertIn(block["channel"], ("deterministic", "inferred"))
        inferred = [b for b in bf["blocks"] if b["channel"] == "inferred"]
        questioned = {q["block"] for q in bf["questions"]}
        self.assertEqual(questioned, {b["id"] for b in inferred})
        for question in bf["questions"]:
            self.assertTrue(question["claim"])
            self.assertIn(question["block"], {b["id"] for b in bf["blocks"]})
        deterministic = [b for b in bf["blocks"] if b["channel"] == "deterministic"]
        self.assertIn("decoupling", [b["area"] for b in deterministic])
        for q in bf["questions"]:
            self.assertNotIn(q["block"], {b["id"] for b in deterministic})
        # deterministic blocks must not appear in the question list
        self.assertNotIn("保护", "".join(b["title"] for b in deterministic))

    def test_render_markdown(self):
        md = render_hypothesis_markdown(self.bf)
        self.assertIn("待用户确认", md)
        self.assertIn("## 需要你确认的问题", md)
        self.assertIn("C-01", md)
        self.assertIn("电源树", md)
        self.assertIn("## 证据索引", md)

    def test_describe_is_deterministic(self):
        again = describe_facts(build_facts(FIXTURE), "tests/fixtures/AD5941-EIS")
        self.assertEqual(
            json.dumps(again, ensure_ascii=False, sort_keys=True),
            json.dumps(self.bf, ensure_ascii=False, sort_keys=True),
        )


class ConfirmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bf = describe_facts(build_facts(FIXTURE), "tests/fixtures/AD5941-EIS")

    def test_template_and_missing_answers_rejected(self):
        with self.assertRaises(ValueError):
            apply_answers(self.bf, {"answers": {}, "_status": "unconfirmed_template"})
        with self.assertRaises(ValueError) as ctx:
            apply_answers(self.bf, {"answers": {"C-01": {"answer": "yes"}}})
        self.assertIn("未回答", str(ctx.exception))

    def test_invalid_answers_rejected(self):
        answers = all_yes(self.bf)
        answers["answers"]["C-01"]["answer"] = "maybe"
        with self.assertRaises(ValueError):
            apply_answers(self.bf, answers)
        answers = all_yes(self.bf)
        answers["answers"]["C-01"] = {"answer": "corrected"}
        with self.assertRaises(ValueError):
            apply_answers(self.bf, answers)
        answers = all_yes(self.bf)
        answers["answers"]["C-99"] = {"answer": "yes"}
        with self.assertRaises(ValueError):
            apply_answers(self.bf, answers)
        answers = all_yes(self.bf)
        answers["project"]["digest"] = "sha256:" + "0" * 64
        with self.assertRaises(ValueError):
            apply_answers(self.bf, answers)

    def test_all_yes_confirms(self):
        confirmed = apply_answers(self.bf, all_yes(self.bf))
        self.assertTrue(confirmed["confirmed"])
        self.assertEqual(confirmed["confirmation"]["status"], "confirmed")
        self.assertEqual(confirmed["confirmation"]["mismatches"], [])
        self.assertEqual(confirmed["confirmation"]["answered"], len(self.bf["questions"]))
        validate_hypothesis(confirmed)
        # original hypothesis is untouched
        self.assertFalse(self.bf["confirmed"])
        # cannot re-confirm an already confirmed file
        with self.assertRaises(ValueError):
            apply_answers(confirmed, all_yes(self.bf))

    def test_revised_records_mismatches(self):
        answers = all_yes(self.bf)
        answers["answers"]["C-02"] = {"answer": "corrected", "correction": "J1 是三针调试口"}
        confirmed = apply_answers(self.bf, answers)
        self.assertEqual(confirmed["confirmation"]["status"], "revised")
        mismatch = confirmed["confirmation"]["mismatches"][0]
        self.assertEqual(mismatch["question"], "C-02")
        self.assertEqual(mismatch["correction"], "J1 是三针调试口")
        self.assertTrue(mismatch["claimed"])
        self.assertTrue(mismatch["evidence"])
        self.assertTrue(mismatch["suggested_checks"])
        validate_hypothesis(confirmed)
        md = render_hypothesis_markdown(confirmed)
        self.assertIn("不一致项", md)
        self.assertIn("M-01", md)

    def test_tampered_hypothesis_rejected(self):
        confirmed = apply_answers(self.bf, all_yes(self.bf))
        tampered = copy.deepcopy(confirmed)
        tampered["blocks"][0]["statement"] = "被改过的断言"
        with self.assertRaises(ValueError) as ctx:
            validate_hypothesis(tampered)
        self.assertIn("digest", str(ctx.exception))
        tampered = copy.deepcopy(confirmed)
        tampered["confirmation"]["answers"][0]["answer"] = "no"
        with self.assertRaises(ValueError):
            validate_hypothesis(tampered)

    def test_verify_confirmed_project_digest(self):
        facts = build_facts(FIXTURE)
        unconfirmed = describe_facts(facts, "x")
        with self.assertRaises(ValueError) as ctx:
            verify_confirmed(unconfirmed, facts)
        self.assertIn("尚未经用户确认", str(ctx.exception))
        confirmed = apply_answers(unconfirmed, all_yes(unconfirmed))
        verify_confirmed(confirmed, facts)
        changed = copy.deepcopy(facts)
        changed["project"]["files"]["pcb/PCB1.epcb2"] = "f" * 64
        with self.assertRaises(ValueError) as ctx:
            verify_confirmed(confirmed, changed)
        self.assertIn("已变化", str(ctx.exception))


class SyntheticDescribeTests(unittest.TestCase):
    def test_unknown_rail_and_missing_part(self):
        components = [
            comp("U1", [("VIN", "VBUS"), ("VOUT", "VOUT1"), ("EN", "EN1"), ("GND", "GND")]),
            comp("C1", [("1", "VOUT1"), ("2", "GND")], value="1uF"),
            comp("C2", [("1", "VOUT1"), ("2", "GND")], value="100nF"),
            comp("C3", [("1", "N1"), ("2", "GND")], value="100nF"),
            comp("U2", [("VDD", "N1"), ("GND", "GND")]),
        ]
        facts = synthetic_facts(components)
        bf = describe_facts(facts)
        rails = {r["net"]: r for r in bf["power"]["rails"]}
        self.assertEqual(rails["VOUT1"]["source"][0]["kind"], "regulator_output")
        self.assertEqual(rails["N1"]["class"], "unknown")
        self.assertTrue(any(u["about"] == "rail:N1" for u in bf["unknowns"]))
        self.assertTrue(any(u["about"] == "component:U1" for u in bf["unknowns"]))
        device = bf["power"]["devices"][0]
        self.assertEqual(device["kind"], "power_switch_or_linear")
        self.assertEqual(device["enable_net"], "EN1")

    def test_switching_regulator_and_differential_pairs(self):
        components = [
            comp("U1", [("VIN", "VIN"), ("SW", "SW"), ("FB", "FB"), ("GND", "GND")], mpn="BUCK123"),
            comp("L1", [("1", "SW"), ("2", "VOUT"), ("3", "VOUT")]),
            comp("R1", [("1", "VOUT"), ("2", "FB")], value="10k"),
            comp("J1", [("1", "USB_DP"), ("2", "USB_DM"), ("3", "GND")]),
            comp("U2", [("1", "USB_DP"), ("2", "USB_DM"), ("3", "GND")], mpn="ESD123"),
        ]
        bf = describe_facts(synthetic_facts(components))
        kinds = [d["kind"] for d in bf["power"]["devices"]]
        self.assertIn("switching_regulator", kinds)
        pairs = bf["differential_pairs"]
        self.assertEqual(len(pairs), 1)
        self.assertEqual(sorted(pairs[0]["pair"]), ["USB_DM", "USB_DP"])
        self.assertIn("usb", bf["interfaces"][0]["kinds"])
        self.assertTrue(all(q["block"] in {b["id"] for b in bf["blocks"]} for q in bf["questions"]))


class ReportAndCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, all_yes(cls.bf))
        cls.runs, cls.hits, cls.loose = run_rules(cls.facts, None)

    def _report(self, board_function):
        return build_report(
            self.facts, self.runs, self.hits, list(self.loose), "in", "cmd",
            drc=None, board_function=board_function,
        )

    def test_verdict_from_board_function_status(self):
        base = self._report(None)
        self.assertIsNone(base["board_function"])
        self.assertNotIn("## 功能假设", render_hypothesis_markdown(self.bf))
        paid = self._report(self.confirmed)
        self.assertEqual(paid["summary"]["board_function"]["status"], "confirmed")
        self.assertEqual(paid["board_function"]["headline"], self.bf["summary"]["headline"])
        answers = all_yes(self.bf)
        answers["answers"]["C-01"] = {"answer": "no"}
        revised = apply_answers(self.bf, answers)
        report = self._report(revised)
        self.assertEqual(report["summary"]["board_function"]["mismatches"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            from bdrc.report import render_markdown

            md = render_markdown(report, self.facts)
            self.assertIn("## 功能假设（已答复，尚未达成一致）", md)
            self.assertIn("M-01", md)
            self.assertIn("revised", md)

    def test_report_verdict_flips_on_revised_only(self):
        clean_facts = build_facts(FIXTURE)
        runs, hits, loose = run_rules(clean_facts, None)
        hits = [h for h in hits if h["rule"] in ("R-009",)]
        revised = apply_answers(
            self.bf, {**all_yes(self.bf), "answers": {**all_yes(self.bf)["answers"], "C-01": {"answer": "no"}}}
        )
        report = build_report(
            clean_facts, runs, [], [], "in", "cmd", drc={"summary": {"all_green": True, "complete": True}}, board_function=revised
        )
        self.assertEqual(report["summary"]["verdict"], "review_required")
        ok = build_report(
            clean_facts, runs, [], [], "in", "cmd", drc={"summary": {"all_green": True, "complete": True}},
            board_function=self.confirmed,
        )
        self.assertEqual(ok["summary"]["verdict"], "no_finding_within_scope")

    def test_cli_describe_confirm_review_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out = tmp_path / "desc"
            proc = subprocess.run(
                [sys.executable, str(CLI), "describe", str(FIXTURE), "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(payload["ok"])
            self.assertGreater(payload["questions"], 0)
            for name in ("board_function.json", "board_function.md", "answers.template.json"):
                self.assertTrue((out / name).is_file(), name)
            bf = json.loads((out / "board_function.json").read_text(encoding="utf-8"))

            # review with unconfirmed hypothesis must be rejected
            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--board-function", str(out / "board_function.json"), "--out", str(tmp_path / "r0")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("尚未经用户确认", json.loads(proc.stdout.strip().splitlines()[-1])["error"])

            # template answers rejected
            proc = subprocess.run(
                [sys.executable, str(CLI), "confirm", str(out / "board_function.json"),
                 "--answers", str(out / "answers.template.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)

            ans_file = tmp_path / "answers.json"
            ans_file.write_text(json.dumps(all_yes(bf), ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(CLI), "confirm", str(out / "board_function.json"),
                 "--answers", str(ans_file)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            confirm_payload = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(confirm_payload["status"], "confirmed")
            confirmed_path = out / "board_function.confirmed.json"
            self.assertTrue(confirmed_path.is_file())

            proc = subprocess.run(
                [sys.executable, str(CLI), "review", str(FIXTURE),
                 "--board-function", str(confirmed_path), "--out", str(tmp_path / "r1")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((tmp_path / "r1" / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["board_function"]["status"], "confirmed")
            self.assertEqual(report["meta"]["input"]["board_function"]["status"], "confirmed")
            md = (tmp_path / "r1" / "report.md").read_text(encoding="utf-8")
            self.assertIn("## 功能假设（已达成一致）", md)
            self.assertLess(md.index("## 功能假设"), md.index("## 覆盖与未知项"))

    def test_cli_describe_rejects_out_inside_project(self):
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            shutil.copytree(FIXTURE, project)
            inner = project / "out"
            proc = subprocess.run(
                [sys.executable, str(CLI), "describe", str(project), "--out", str(inner)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertFalse((inner / "board_function.json").exists())


if __name__ == "__main__":
    unittest.main()
