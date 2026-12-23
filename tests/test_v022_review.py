"""Regression tests for the v0.21.0 second-round review (v0.22.0 fixes)."""
import copy
import itertools
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from bdrc.corner import rule_corner_amplitude  # noqa: E402
from bdrc.describe import (  # noqa: E402
    apply_answers,
    apply_corrections,
    describe_facts,
    hypothesis_revision,
)
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.intent import (  # noqa: E402
    analyze_params_provenance,
    build_intent,
    build_intent_plan,
    render_intent_markdown,
)
from bdrc.report import build_report  # noqa: E402
from bdrc.rules import run_rules  # noqa: E402
from test_v021_review import (  # noqa: E402
    FIXTURE,
    _all_yes,
    _answer_plan,
    _comp,
    _facts_with,
    _hairpin,
    _synth_facts,
    _track,
)

CLI = ROOT / "scripts" / "beyond_drc.py"


def _answers(bf, qid=None, answer="yes", correction=""):
    data = {
        "schema_version": "1.0",
        "project": {"digest": bf["project"]["digest"]},
        "hypothesis_revision": hypothesis_revision(bf),
        "answers": {q["id"]: {"answer": "yes"} for q in bf["questions"]},
    }
    if qid:
        data["answers"][qid] = {"answer": answer, "correction": correction}
    return data


def _corr_doc(revised, question, block, interface, net, value, quote):
    return {
        "schema_version": "1.0",
        "project": {"digest": revised["project"]["digest"]},
        "board_function": {"confirmation_digest": revised["confirmation"]["digest"]},
        "corrections": [
            {
                "question": question,
                "block": block,
                "kind": "interface_power_direction",
                "target": {"interface": interface, "net": net},
                "value": value,
                "quote": quote,
                "source": "user",
            }
        ],
    }


# ---------------------------------------------------------------------------
# 1) R-025: record order / endpoint direction must not change the result


class CornerOrderInvarianceTests(unittest.TestCase):
    SPEC = {"corner": {"max_turn_deg": 45}, "amplitude": {"min_mm": 0.8}}

    def _run(self, tracks):
        facts = _facts_with(tracks)
        params = {"routing": {"high_speed": {"nets": {"T": self.SPEC}}}}
        hits, _ = rule_corner_amplitude(facts, params)
        return hits

    def _variants(self, n, exhaustive=True):
        points = [(10.0, 0.6 * i / n) for i in range(n + 1)]
        segments = [(points[i], points[i + 1]) for i in range(n)]
        orders = list(itertools.permutations(range(n)))
        if not exhaustive:
            orders = [tuple(range(n)), tuple(reversed(range(n)))]
        for order in orders:
            for flips in itertools.product((False, True), repeat=n):
                bridge = []
                for idx, flip in zip(order, flips):
                    a, b = segments[idx]
                    if flip:
                        a, b = b, a
                    bridge.append(_track("T", a[0], a[1], b[0], b[1]))
                legs = _hairpin("T", gap=0.6)
                yield [legs[0], *bridge, legs[2]]

    def test_all_698_equivalent_record_representations(self):
        total = 0
        for n, exhaustive in ((1, True), (2, True), (3, True), (4, True), (7, False)):
            for tracks in self._variants(n, exhaustive=exhaustive):
                total += 1
                hits = self._run(tracks)
                claims = [hit["claim"] for hit in hits]
                self.assertTrue(
                    any("共 2 处" in claim for claim in claims),
                    f"n={n} missing 2 corners: {claims}",
                )
                self.assertTrue(
                    any("0.600mm" in claim for claim in claims),
                    f"n={n} missing amplitude hit: {claims}",
                )
        self.assertEqual(total, 2 + 8 + 48 + 384 + 256)


# ---------------------------------------------------------------------------
# 2) intent provenance through the real CLI


class IntentProvenanceCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def _skip_answers(self):
        return {
            "schema_version": "1.0",
            "project": {"digest": self.plan["project_digest"]},
            "board_function": {"confirmation_digest": self.plan["bf_confirmation_digest"]},
            "answers": {q["id"]: {"skip": True} for q in self.plan["questions"]},
        }

    def test_cli_generated_params_verify_and_mutation_is_localized(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            bf_path = tp / "confirmed.json"
            bf_path.write_text(json.dumps(self.confirmed, ensure_ascii=False), encoding="utf-8")
            ans_path = tp / "answers.json"
            ans_path.write_text(json.dumps(self._skip_answers(), ensure_ascii=False), encoding="utf-8")
            out = tp / "intent"
            proc = self._run(
                "intent", str(FIXTURE), "--board-function", str(bf_path),
                "--answers", str(ans_path), "--out", str(out),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            intent_path = out / "intent.json"
            original = json.loads(intent_path.read_text(encoding="utf-8"))

            def review(params_path, out_name):
                proc_r = self._run(
                    "review", str(FIXTURE), "--board-function", str(bf_path),
                    "--params", str(params_path), "--out", str(tp / out_name),
                )
                self.assertEqual(proc_r.returncode, 0, proc_r.stdout + proc_r.stderr)
                report = json.loads((tp / out_name / "report.json").read_text(encoding="utf-8"))
                return report["meta"]["input"]["params"]["provenance"]

            prov = review(intent_path, "r1")
            self.assertTrue(prov["verified"], prov)
            self.assertEqual(prov["modified_sections"], [])
            self.assertEqual(prov["added_sections"], [])

            # same content copied to another directory and re-indented
            moved = tp / "elsewhere" / "renamed.json"
            moved.parent.mkdir()
            moved.write_text(json.dumps(original, ensure_ascii=False, indent=4), encoding="utf-8")
            prov2 = review(moved, "r2")
            self.assertTrue(prov2["verified"], prov2)

            # add only the MISO pull-up requirement -> only pullups flagged
            extended = copy.deepcopy(original)
            extended.setdefault("pullups", []).append({"net": "MISO", "rail": "IOVDD"})
            ext_path = tp / "extended.json"
            ext_path.write_text(json.dumps(extended, ensure_ascii=False), encoding="utf-8")
            prov3 = review(ext_path, "r3")
            self.assertFalse(prov3["verified"])
            self.assertEqual(prov3["modified_sections"], ["pullups"])
            self.assertEqual(prov3["added_sections"], [])
            self.assertEqual(prov3["removed_sections"], [])

    def test_all_skipped_without_any_business_section_is_explicitly_valid(self):
        plan = copy.deepcopy(self.plan)
        plan["derived_pullups"] = []
        skip = {
            "schema_version": "1.0",
            "project": {"digest": plan["project_digest"]},
            "board_function": {"confirmation_digest": plan["bf_confirmation_digest"]},
            "answers": {q["id"]: {"skip": True} for q in plan["questions"]},
        }
        result = build_intent(self.facts, self.confirmed, skip, plan=plan)
        self.assertEqual(result["generated"]["sections"], [])
        prov = analyze_params_provenance(result["params"])
        self.assertTrue(prov["verified"])
        self.assertEqual(prov["sections_declared"], [])
        self.assertIn("未声明业务参数段", prov["summary"])


# ---------------------------------------------------------------------------
# 3) signal groups: Markdown must agree with JSON per net


class SignalGroupMarkdownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.confirmed = apply_answers(cls.bf, _all_yes(cls.bf))
        cls.plan = build_intent_plan(cls.facts, cls.confirmed)

    def _build(self):
        overrides = {}
        for q in self.plan["questions"]:
            if q["kind"] != "signal_high_v":
                continue
            if q["target"] == "connector_side":
                overrides[q["id"]] = {
                    "value": [3.0, 3.6],
                    "exceptions": {"HOST_MISO": [1.7, 1.9]},
                    "unknown": ["GPIO1"],
                }
            elif q["target"] == "device_side_after_series":
                overrides[q["id"]] = {"value": [1.7, 1.9]}
            else:
                overrides[q["id"]] = {"value": [3.2, 3.4]}
        answers = _answer_plan(self.plan, overrides)
        return build_intent(self.facts, self.confirmed, answers, plan=self.plan)

    def test_json_and_markdown_groups_match_per_net(self):
        result = self._build()
        params = result["params"]
        md = render_intent_markdown(result)
        signals = params["signals"]
        # JSON per-net truth
        self.assertEqual(signals["HOST_MISO"]["high_v"], [1.7, 1.9])
        self.assertNotIn("GPIO1", signals)
        self.assertEqual(signals["GPIO0_INT0"]["high_v"], [3.0, 3.6])
        self.assertEqual(signals["IOVDD_EN"]["high_v"], [3.2, 3.4])
        self.assertEqual(sum(1 for v in signals.values() if v["high_v"] == [3.0, 3.6]), 6)
        self.assertEqual(sum(1 for v in signals.values() if v["high_v"] == [1.7, 1.9]), 5)
        self.assertEqual(sum(1 for v in signals.values() if v["high_v"] == [3.2, 3.4]), 1)
        # Markdown derived summary groups each net under its actual range
        line = next(l for l in md.splitlines() if l.startswith("- signals："))
        self.assertIn("6 网 3.0～3.6 V", line)
        self.assertIn("5 网 1.7～1.9 V", line)
        self.assertIn("1 网 3.2～3.4 V", line)
        self.assertIn("1 网未知（GPIO1）", line)
        for net, item in signals.items():
            group = {
                (3.0, 3.6): "3.0～3.6 V",
                (1.7, 1.9): "1.7～1.9 V",
                (3.2, 3.4): "3.2～3.4 V",
            }[tuple(item["high_v"])]
            segment = line.split(group, 1)[1].split("；", 1)[0]
            self.assertIn(net, segment, f"{net} not listed under {group}: {line}")
        # answer record keeps exceptions/unknown
        i04 = next(a for a in result["answered"] if a["kind"] == "signal_high_v"
                   and a["target"] == "connector_side")
        self.assertEqual(i04["exceptions"], {"HOST_MISO": [1.7, 1.9]})
        self.assertEqual(i04["unknown_nets"], ["GPIO1"])
        self.assertIn("例外：HOST_MISO = [1.7, 1.9]", md)
        self.assertIn("未知（不声明）：GPIO1", md)


# ---------------------------------------------------------------------------
# 4) corrections: scoped, recomputed from facts, retractable, bound answers


def _three_connector_facts():
    components = [
        _comp("J1", [("1", "1", "+5V"), ("2", "2", "GND")]),
        _comp("J2", [("1", "1", "+5V"), ("2", "2", "+3.3V"), ("3", "3", "GND")]),
        _comp("J3", [("1", "1", "+3.3V"), ("2", "2", "GND")]),
        _comp("U1", [("1", "VDD", "+3.3V"), ("2", "GND", "GND")], mpn="MCU1"),
        _comp("C1", [("1", "1", "+3.3V"), ("2", "2", "GND")], value="100nF"),
        _comp("C2", [("1", "1", "+5V"), ("2", "2", "GND")], value="100nF"),
    ]
    return _synth_facts(components)


class CorrectionScopeAndRevertTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.bf = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")
        cls.j2q = next(q for q in cls.bf["questions"] if q["block"] == "B-03")

    def test_j2_correction_does_not_touch_other_interfaces(self):
        facts = _three_connector_facts()
        bf = describe_facts(facts)
        j2 = next(i for i in bf["interfaces"] if i["designator"] == "J2")
        j2q = next(q for q in bf["questions"]
                   if q["block"] == next(b["id"] for b in bf["blocks"] if b["title"] == "接口 J2"))
        revised = apply_answers(bf, _answers(bf, j2q["id"], "corrected", "J2 的 +3.3V 是输出"))
        corrected = apply_corrections(
            revised,
            _corr_doc(revised, j2q["id"], j2q["block"], "J2", "+3.3V", "output", "J2 的 +3.3V 是输出"),
            facts,
        )["board_function"]
        new_j2 = next(i for i in corrected["interfaces"] if i["designator"] == "J2")
        pins = {p["net"]: p for p in new_j2["power_pins"]}
        self.assertEqual(pins["+3.3V"]["direction"], "output")
        self.assertEqual(pins["+5V"]["direction"], "undetermined")
        self.assertIn("+5V 方向待确认", new_j2["label"])
        self.assertIn("+3.3V 输出", new_j2["label"])
        # other interfaces keep their original label and pin directions verbatim
        for designator in ("J1", "J3"):
            old_i = next(i for i in bf["interfaces"] if i["designator"] == designator)
            new_i = next(i for i in corrected["interfaces"] if i["designator"] == designator)
            self.assertEqual(new_i["label"], old_i["label"])
            self.assertEqual(new_i["power_pins"], old_i["power_pins"])
            old_block = next(b for b in bf["blocks"] if b["title"] == f"接口 {designator}")
            new_block = next(b for b in corrected["blocks"] if b["title"] == f"接口 {designator}")
            self.assertEqual(new_block["statement"], old_block["statement"])
        # headline mentions only J2's changed rail; J1/J3 stay verbatim
        headline = corrected["summary"]["headline"]
        self.assertIn("J1 电源（方向待确认）", headline)
        self.assertIn("J3 电源（方向待确认）", headline)
        self.assertIn("J2 电源（+5V 方向待确认、+3.3V 输出）", headline)
        self.assertEqual(headline.count("输出"), 1)
        # J2 statement spells out per-rail direction
        j2_block = next(b for b in corrected["blocks"] if b["title"] == "接口 J2")
        self.assertIn("+5V 接 J2.1（方向待确认）", j2_block["statement"])
        self.assertIn("+3.3V 接 J2.2（输出，用户更正 K-01）", j2_block["statement"])

    def test_output_then_input_equals_direct_input_and_history_is_separate(self):
        qid, block = self.j2q["id"], "B-03"

        def norm(value):
            return re.sub(r"K-\d+", "K-XX", json.dumps(value, ensure_ascii=False, sort_keys=True))

        rev_in = apply_answers(self.bf, _answers(self.bf, qid, "corrected", "DVDD 是输入"))
        direct = apply_corrections(
            rev_in, _corr_doc(rev_in, qid, block, "J2", "DVDD", "input", "DVDD 是输入"), self.facts
        )["board_function"]

        rev_out = apply_answers(self.bf, _answers(self.bf, qid, "corrected", "DVDD 是输出"))
        out = apply_corrections(
            rev_out, _corr_doc(rev_out, qid, block, "J2", "DVDD", "output", "DVDD 是输出"), self.facts
        )["board_function"]
        self.assertEqual(out["summary"]["external_rails"], ["IOVDD"])
        self.assertEqual(out["summary"]["unknown_rails"], ["AVDD", "DVDD"])
        self.assertEqual(out["power"]["filter_chains"], [])

        # second round: revised confirmation on the corrected hypothesis
        q2 = next(q for q in out["questions"] if q["block"] == block)
        rev_back = apply_answers(
            out, _answers(out, q2["id"], "corrected", "DVDD 是输入")
        )
        back = apply_corrections(
            rev_back, _corr_doc(rev_back, q2["id"], block, "J2", "DVDD", "input", "DVDD 是输入"), self.facts
        )["board_function"]

        for key in ("summary", "blocks", "interfaces", "power"):
            self.assertEqual(norm(direct[key]), norm(back[key]), key)
        for qa, qb in zip(direct["questions"], back["questions"]):
            clean_a = {k: v for k, v in qa.items() if k != "updated_by_correction"}
            clean_b = {k: v for k, v in qb.items() if k != "updated_by_correction"}
            self.assertEqual(norm(clean_a), norm(clean_b), qa["id"])
        # effective state restored exactly
        self.assertEqual(back["summary"]["external_rails"], ["AVDD", "DVDD", "IOVDD"])
        self.assertEqual(back["summary"]["unknown_rails"], [])
        self.assertEqual(back["power"]["filter_chains"][0]["to"], "AVDD")
        j2 = next(i for i in back["interfaces"] if i["designator"] == "J2")
        self.assertIn("电源输入（用户更正）", j2["label"])
        self.assertIn("输入，用户更正 K-02", next(
            b for b in back["blocks"] if b["id"] == block)["statement"])
        # history vs active
        self.assertEqual([(h["id"], h["value"], h.get("superseded_by"), h["active"])
                          for h in back["correction_history"]],
                         [("K-01", "output", "K-02", False), ("K-02", "input", None, True)])
        self.assertEqual([(c["id"], c["value"]) for c in back["corrections_applied"]],
                         [("K-02", "input")])
        self.assertEqual([(c["id"], c["value"]) for c in back["active_corrections"]],
                         [("K-02", "input")])

    def test_old_or_unbound_answers_cannot_confirm_corrected_hypothesis(self):
        qid = self.j2q["id"]
        revised = apply_answers(self.bf, _answers(self.bf, qid, "corrected", "DVDD 是输出"))
        corrected = apply_corrections(
            revised, _corr_doc(revised, qid, "B-03", "J2", "DVDD", "output", "DVDD 是输出"), self.facts
        )["board_function"]
        # old-style answers (all yes, no binding) prepared for either version
        stale = {
            "schema_version": "1.0",
            "project": {"digest": corrected["project"]["digest"]},
            "answers": {q["id"]: {"answer": "yes"} for q in corrected["questions"]},
        }
        with self.assertRaises(ValueError) as ctx:
            apply_answers(corrected, stale)
        message = str(ctx.exception)
        self.assertIn("hypothesis_revision", message)
        self.assertIn("C-01", message)
        # wrong binding also rejected
        stale["hypothesis_revision"] = hypothesis_revision(self.bf)
        with self.assertRaises(ValueError):
            apply_answers(corrected, stale)
        # fresh template binding is accepted
        good = _answers(corrected)
        result = apply_answers(corrected, good)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["confirmation"]["status"], "confirmed")

    def test_conflicting_same_batch_entries_and_changed_project_rejected(self):
        qid = self.j2q["id"]
        revised = apply_answers(self.bf, _answers(self.bf, qid, "corrected", "DVDD 方向不确定"))
        doc = _corr_doc(revised, qid, "B-03", "J2", "DVDD", "output", "DVDD 是输出")
        doc["corrections"].append(copy.deepcopy(doc["corrections"][0]))
        doc["corrections"][1]["value"] = "input"
        with self.assertRaises(ValueError) as ctx:
            apply_corrections(revised, doc, self.facts)
        self.assertIn("冲突方向", str(ctx.exception))
        # duplicate identical entries collapse instead of double-applying
        same = _corr_doc(revised, qid, "B-03", "J2", "DVDD", "output", "DVDD 是输出")
        same["corrections"].append(copy.deepcopy(same["corrections"][0]))
        result = apply_corrections(revised, same, self.facts)
        self.assertEqual(len(result["applied"]), 1)
        # stale project facts rejected before recompute
        changed = copy.deepcopy(self.facts)
        changed["project"]["files"] = {"changed.eprj3": "1" * 64}
        with self.assertRaises(ValueError):
            apply_corrections(revised, same, changed)


class CorrectionCliBindingTests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_cli_correct_then_old_answers_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            out = tp / "desc"
            proc = self._run("describe", str(FIXTURE), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            bfs = out / "board_function.json"
            bf = json.loads(bfs.read_text(encoding="utf-8"))
            j2q = next(q for q in bf["questions"] if q["block"] == "B-03")
            answers = _answers(bf, j2q["id"], "corrected", "J2 的 DVDD 是输出")
            ans_path = tp / "answers.json"
            ans_path.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
            proc = self._run("confirm", str(bfs), "--answers", str(ans_path), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            confirmed = out / "board_function.confirmed.json"
            revised = json.loads(confirmed.read_text(encoding="utf-8"))
            doc = _corr_doc(revised, j2q["id"], "B-03", "J2", "DVDD", "output", "J2 的 DVDD 是输出")
            doc_path = tp / "corr.json"
            doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            corr_out = tp / "corrected"
            proc = self._run("correct", str(confirmed), "--corrections", str(doc_path),
                             "--out", str(corr_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            corrected = corr_out / "board_function.corrected.json"
            payload = json.loads(corrected.read_text(encoding="utf-8"))
            self.assertEqual(payload["hypothesis_revision"],
                             hypothesis_revision(payload))
            self.assertEqual(payload["corrections_applied"][0]["id"], "K-01")
            # old answers file (bound to the previous revision) must be rejected
            old_ans = tp / "old_answers.json"
            old_ans.write_text(json.dumps(_all_yes(bf), ensure_ascii=False), encoding="utf-8")
            proc = self._run("confirm", str(corrected), "--answers", str(old_ans),
                             "--out", str(tp / "reconfirmed"))
            self.assertEqual(proc.returncode, 2, proc.stdout)
            error = json.loads(proc.stdout.strip().splitlines()[-1])["error"]
            self.assertIn("hypothesis_revision", error)
            self.assertFalse((tp / "reconfirmed" / "board_function.confirmed.json").exists())
            # the freshly generated template binds the corrected revision
            template = json.loads(
                (corr_out / "answers.corrected.template.json").read_text(encoding="utf-8")
            )
            self.assertEqual(template["hypothesis_revision"], hypothesis_revision(payload))
            fresh = _all_yes(payload)
            fresh_path = tp / "fresh_answers.json"
            fresh_path.write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
            proc = self._run("confirm", str(corrected), "--answers", str(fresh_path),
                             "--out", str(tp / "reconfirmed"))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


# ---------------------------------------------------------------------------
# 5) roles / rails / USB candidate / main ranking


class DeviceRoleSemanticsTests(unittest.TestCase):
    def test_opamp_diff_inputs_oppose_power_path(self):
        facts = _synth_facts([
            _comp("U5", [("1", "-IN", "AIN_N"), ("2", "+IN", "AIN_P"),
                         ("3", "V-", "GND"), ("4", "OUT", "AOUT"),
                         ("5", "V+", "+5V")], mpn="OPA192IDR"),
        ])
        bf = describe_facts(facts)
        role = next(d for d in bf["device_roles"] if d["designator"] == "U5")
        cands = {c["kind"]: c for c in role["candidates"]}
        self.assertTrue(cands["analog_amplifier"]["selected"])
        self.assertFalse(cands["power_switch_or_linear"]["selected"])
        self.assertIn("-IN", " ".join(cands["analog_amplifier"]["support"]))
        self.assertTrue(any("模拟输入" in x for x in cands["power_switch_or_linear"]["oppose"]))
        self.assertNotIn("U5", [d["designator"] for d in bf["power"]["devices"]])

    def test_reference_ldo_and_ambiguous_parts_are_distinguished(self):
        facts = _synth_facts([
            _comp("U4", [("1", "IN", "VCC"), ("2", "OUT", "VREF"), ("3", "GND", "GND")],
                  mpn="REF3033AIDBZT"),
            _comp("U2", [("1", "GND", "GND"), ("2", "VO", "+3.3V"), ("3", "VI", "+5V")],
                  value="AMS1117-3.3"),
            _comp("U9", [("1", "IN", "XIN"), ("2", "OUT", "XOUT"), ("3", "GND", "GND")],
                  mpn="MYSTERY123"),
            _comp("J1", [("1", "1", "+5V"), ("2", "2", "+3.3V"), ("3", "3", "GND")]),
            _comp("C1", [("1", "1", "+3.3V"), ("2", "2", "GND")], value="1uF"),
            _comp("C2", [("1", "1", "+5V"), ("2", "2", "GND")], value="1uF"),
        ])
        bf = describe_facts(facts)
        roles = {d["designator"]: {c["kind"]: c for c in d["candidates"]}
                 for d in bf["device_roles"]}
        self.assertTrue(roles["U4"]["voltage_reference"]["selected"])
        self.assertFalse(roles["U4"]["power_switch_or_linear"]["selected"])
        self.assertTrue(roles["U2"]["power_switch_or_linear"]["selected"])
        self.assertFalse(roles["U9"]["power_switch_or_linear"]["selected"])
        self.assertTrue(any("证据不足" in x for x in roles["U9"]["power_switch_or_linear"]["oppose"]))
        device = next(d for d in bf["power"]["devices"] if d["designator"] == "U2")
        self.assertEqual(device["vin_net"], "+5V")
        self.assertEqual(device["vout_net"], "+3.3V")

    def test_unified_rail_table_recognizes_decimal_and_anonymous_supply_nets(self):
        facts = _synth_facts([
            _comp("U1", [("1", "VDD", "ANON_RAIL"), ("2", "NRST", "NRST")], mpn="MCU1"),
            _comp("R1", [("1", "1", "NRST"), ("2", "2", "+3.3V")], value="10kΩ"),
            _comp("R2", [("1", "1", "SIG2"), ("2", "2", "3.3V")], value="10kΩ"),
            _comp("R3", [("1", "1", "SIG3"), ("2", "2", "3V3")], value="10kΩ"),
            _comp("R4", [("1", "1", "SIG4"), ("2", "2", "ANON_RAIL")], value="10kΩ"),
        ])
        bf = describe_facts(facts)
        pullups = {(p["designator"], p["net"], p["rail"]) for p in bf["passives"]["pullups"]}
        self.assertEqual(pullups, {
            ("R1", "NRST", "+3.3V"),
            ("R2", "SIG2", "3.3V"),
            ("R3", "SIG3", "3V3"),
            ("R4", "SIG4", "ANON_RAIL"),
        })
        self.assertIn("ANON_RAIL", bf["summary"]["unknown_rails"])
        self.assertIn("ANON_RAIL", [r["net"] for r in bf["power"]["rails"]])

    def test_usb_candidate_from_differential_pair_keeps_polarity_unverified(self):
        facts = _synth_facts([
            _comp("J1", [("1", "1", "USB_P"), ("2", "2", "USB_N"), ("3", "3", "GND")]),
            _comp("U1", [("1", "PA11", "USB_P"), ("2", "PA12", "USB_N"), ("3", "GND", "GND")],
                  mpn="STM32F103C8Tx"),
        ])
        bf = describe_facts(facts)
        j1 = bf["interfaces"][0]
        self.assertIn("USB（候选，极性待核）", j1["label"])
        cand = j1["protocol_candidates"][0]
        self.assertEqual(cand["protocol"], "usb")
        self.assertEqual(cand["polarity"], "unverified")
        self.assertEqual(set(cand["pair"]), {"USB_P", "USB_N"})

    def test_power_board_main_device_prefers_identified_regulator_over_unknown_ic(self):
        facts = _synth_facts([
            _comp("U1", [("1", "VIN", "VIN"), ("2", "SW", "SW"),
                         ("3", "FB", "FB"), ("4", "GND", "GND"),
                         ("5", "NC", ""), ("6", "NC2", "")], mpn="XL6019E1"),
            _comp("U7", [(str(i + 1), f"P{i}", f"P{i}") for i in range(11)], mpn="CH224K"),
        ])
        bf = describe_facts(facts)
        self.assertEqual(bf["summary"]["core_ics"][0]["designator"], "U1")
        self.assertIn("XL6019E1", bf["summary"]["headline"])


# ---------------------------------------------------------------------------
# 6) report triage: deterministic P2 is a definite conflict; impact separate


class ReportTriageTests(unittest.TestCase):
    def test_deterministic_p2_out_of_range_is_spec_conflict_with_four_fields(self):
        facts = _synth_facts([
            _comp("U1", [("1", "NRST", "NRST"), ("2", "VDD", "+3.3V"), ("3", "GND", "GND")],
                  mpn="MCU1"),
            _comp("R2", [("1", "1", "NRST"), ("2", "2", "+3.3V")], value="100kΩ"),
            _comp("C1", [("1", "1", "+3.3V"), ("2", "2", "GND")], value="100nF"),
        ])
        params = {"schema_version": 2, "pullups": [
            {"net": "NRST", "rail": "+3.3V", "min_ohm": 1000, "max_ohm": 10000}
        ]}
        runs, hits, loose = run_rules(facts, params)
        report = build_report(facts, runs, hits, list(loose), "in", "cmd")
        finding = next(f for f in report["findings"] if f["rule"] == "R-004")
        self.assertEqual(finding["severity"], "P2")
        self.assertEqual(finding["channel"], "deterministic")
        assessment = finding["assessment"]
        self.assertEqual(assessment["consequence"], "spec_conflict")
        self.assertEqual(assessment["priority"], "P2")
        self.assertIn("上拉", assessment["judged_object"])
        self.assertIn("可复算", assessment["known_result"])
        self.assertTrue(assessment["system_impact"])
        self.assertEqual(assessment["next_step"], "verify_and_fix")
        self.assertEqual(report["summary"]["triage"]["spec_conflicts"], 1)


if __name__ == "__main__":
    unittest.main()
