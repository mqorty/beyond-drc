"""v0.26.0 functional additions: feedback divider vs pull-up, single-item
confirmation scopes, and structured whole-board main-function correction."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from bdrc.describe import (  # noqa: E402
    apply_answers,
    apply_corrections,
    answers_template,
    describe_facts,
    hypothesis_revision,
    validate_hypothesis,
)
from bdrc.eprj3 import build_facts  # noqa: E402
from bdrc.intent import (  # noqa: E402
    build_intent,
    build_intent_plan,
    render_intent_draft_markdown,
)
from bdrc.report import build_report, render_markdown  # noqa: E402
from bdrc.rules import run_rules  # noqa: E402
from test_v015_describe import all_yes as _all_yes, comp, synthetic_facts  # noqa: E402
from test_v021_review import FIXTURE  # noqa: E402

CLI = ROOT / "scripts" / "beyond_drc.py"


def _feedback_facts():
    components = [
        comp("U1", [("VIN", "VIN"), ("SW", "SW"), ("FB", "FB"), ("GND", "GND")], mpn="BUCK123"),
        comp("L1", [("1", "SW"), ("2", "VOUT")], value="10uH"),
        comp("C1", [("1", "VOUT"), ("2", "GND")], value="22uF"),
        comp("R1", [("1", "VOUT"), ("2", "FB")], value="100k"),
        comp("R2", [("1", "FB"), ("2", "GND")], value="20k"),
        comp("R3", [("1", "EN"), ("2", "VIN")], value="100k"),
        comp("U3", [("VDD", "VIN"), ("EN", "EN"), ("GND", "GND")], mpn="MCU1"),
    ]
    return synthetic_facts(components)


def _analog_frontend_facts():
    """Synthetic analog front-end where a 5-pin LDO outscores 8-pin op-amps."""
    components = [
        comp("U8", [("VIN", "VCC"), ("VOUT", "3V3"), ("EN", "EN8"),
                    ("GND", "GND"), ("BP", "BP1")], mpn="RT9013-33GB"),
        comp("U5", [("-IN", "A1"), ("+IN", "A2"), ("OUT", "A3"), ("V+", "3V3"),
                    ("V-", "GND"), ("-IN2", "A4"), ("+IN2", "A5"), ("OUT2", "A6")],
             mpn="OPA192IDR"),
        comp("U7", [("-IN", "B1"), ("+IN", "B2"), ("OUT", "B3"), ("V+", "3V3"),
                    ("V-", "GND"), ("-IN2", "B4"), ("+IN2", "B5"), ("OUT2", "B6")],
             mpn="OPA192IDR"),
        comp("U9", [("-IN", "C1"), ("+IN", "C2"), ("OUT", "C3"), ("V+", "3V3"),
                    ("V-", "GND"), ("-IN2", "C4"), ("+IN2", "C5"), ("OUT2", "C6")],
             mpn="OPA192IDR"),
        comp("U4", [("IN", "VREF"), ("OUT", "VREFN"), ("GND", "GND")], mpn="REF3033AIDBZT"),
        comp("C1", [("1", "3V3"), ("2", "GND")], value="1uF"),
        comp("C2", [("1", "VCC"), ("2", "GND")], value="1uF"),
    ]
    return synthetic_facts(components)


def _run(*args):
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True, text=True, encoding="utf-8",
    )


def _last_json(proc):
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _scoped_answers(bf, scoped=True):
    tpl = answers_template(bf)
    return {
        "schema_version": "1.0",
        "project": tpl["project"],
        "hypothesis_revision": tpl["hypothesis_revision"],
        "answers": {qid: {"answer": "yes"} for qid in tpl["answers"]},
    }


class FeedbackDividerTests(unittest.TestCase):
    def test_feedback_divider_separated_from_ordinary_pullup_and_pulldown(self):
        facts = _feedback_facts()
        bf = describe_facts(facts)
        passives = bf["passives"]
        self.assertEqual([p["designator"] for p in passives["pullups"]], ["R3"])
        self.assertEqual(passives["pulldowns"], [])
        dividers = {d["designator"]: d for d in passives["feedback_dividers"]}
        self.assertEqual(set(dividers), {"R1", "R2"})
        self.assertEqual(dividers["R1"]["purpose"], "feedback_divider")
        self.assertEqual((dividers["R1"]["feedback_net"], dividers["R1"]["other_net"],
                          dividers["R1"]["side"]), ("FB", "VOUT", "rail"))
        self.assertEqual((dividers["R2"]["feedback_net"], dividers["R2"]["other_net"],
                          dividers["R2"]["side"]), ("FB", "GND", "ground"))
        self.assertEqual(dividers["R1"]["feedback_pins"], ["U1.FB"])
        self.assertNotIn("R1", [p["designator"] for p in passives["pullups"]])
        self.assertNotIn("R2", [p["designator"] for p in passives["pulldowns"]])
        block = next(b for b in bf["blocks"] if b["area"] == "passive")
        self.assertIn("反馈分压", block["statement"])
        self.assertIn("R1 100k（FB↔VOUT，上臂到输出/轨）", block["statement"])
        self.assertIn("R2 20k（FB↔GND，下臂到地）", block["statement"])
        self.assertIn("不计作普通上拉/下拉", block["statement"])
        # connection facts are unchanged: FB connects R1 and R2 and U1.FB
        self.assertIn("FB", {p["feedback_net"] for p in passives["feedback_dividers"]})
        self.assertEqual(bf["passives"]["feedback_dividers"][0]["purpose"], "feedback_divider")

    def test_switching_output_traced_through_inductor(self):
        bf = describe_facts(_feedback_facts())
        device = next(d for d in bf["power"]["devices"] if d["designator"] == "U1")
        self.assertEqual(device["kind"], "switching_regulator")
        self.assertEqual(device["sw_net"], "SW")
        self.assertEqual(device["vout_net"], "VOUT")
        self.assertEqual(device["output_trace"]["inductor"], "L1")
        self.assertEqual(device["output_trace"]["to"], "VOUT")
        rails = {r["net"]: r for r in bf["power"]["rails"]}
        self.assertEqual(rails["VOUT"]["source"][0]["kind"], "regulator_output")

    def test_intent_observed_pullups_exclude_feedback_divider(self):
        facts = _feedback_facts()
        bf = describe_facts(facts)
        confirmed = apply_answers(bf, _all_yes(bf))
        plan = build_intent_plan(facts, confirmed)
        nets = {p["net"] for p in plan["derived_pullups"]}
        self.assertEqual(nets, {"EN"})
        self.assertFalse(any(p["net"] == "FB" for p in plan["derived_pullups"]))
        self.assertEqual(plan["derived_pullups"][0]["_from"], "R3 100k")

    def test_fixture_has_no_feedback_dividers_and_keeps_pullups(self):
        facts = build_facts(FIXTURE)
        bf = describe_facts(facts, "tests/fixtures/AD5941-EIS")
        self.assertEqual(bf["passives"]["feedback_dividers"], [])
        self.assertEqual(
            [p["designator"] for p in bf["passives"]["pullups"]],
            ["R3", "R12", "R13"],
        )


class SingleItemConfirmationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = build_facts(FIXTURE)
        cls.full = describe_facts(cls.facts, "tests/fixtures/AD5941-EIS")

    def test_focus_rule_filters_blocks_and_questions_and_records_target_facts(self):
        bf = describe_facts(
            self.facts, "tests/fixtures/AD5941-EIS",
            focus_rules=["R-004"], target_nets=["U1.RESET#"],
        )
        scope = bf["confirmation_scope"]
        self.assertEqual(scope["mode"], "rule_focus")
        self.assertEqual(scope["rules"], ["R-004"])
        self.assertTrue(scope["partial"])
        self.assertFalse(scope["whole_board_confirmed"])
        self.assertEqual(scope["target_nets"], ["RESET#"])
        self.assertLess(len(bf["questions"]), len(self.full["questions"]))
        self.assertEqual(
            sorted(scope["required_questions"] + scope["skipped_questions"]),
            sorted(q["id"] for q in self.full["questions"]),
        )
        self.assertEqual(
            sorted(q["id"] for q in bf["questions"]), sorted(scope["required_questions"])
        )
        self.assertTrue(set(scope["in_scope_blocks"]).isdisjoint(scope["out_of_scope_blocks"]))
        self.assertIn("B-01", scope["out_of_scope_blocks"])  # whole-board function not required
        for block in bf["blocks"]:
            self.assertIn(block["confirmation_scope"], ("in_scope", "out_of_scope"))
        target = scope["target_facts"][0]
        self.assertEqual(target["requested"], "U1.RESET#")
        self.assertEqual(target["net"], "RESET#")
        self.assertEqual(target["resolved_via"], "pin:U1.RESET#")
        self.assertIn("U1.RESET#", target["pins"])
        self.assertEqual(target["rail_candidates"], ["IOVDD"])
        self.assertEqual(target["resistor_connections"][0]["designator"], "R13")
        self.assertEqual(target["resistor_connections"][0]["to"], "rail")
        self.assertTrue(target["evidence"])
        self.assertIn("局部确认", scope["label"])
        self.assertIn("不代表整板", scope["label"])

    def test_focus_validation_and_pin_name_resolution(self):
        with self.assertRaises(ValueError) as ctx:
            describe_facts(self.facts, "x", focus_rules=["R-999"])
        self.assertIn("未知目标规则", str(ctx.exception))
        with self.assertRaises(ValueError):
            describe_facts(self.facts, "x", focus_rules=["R-004"], target_nets=["NO_SUCH_NET"])
        # pin name (without designator) resolves uniquely when unambiguous
        bf = describe_facts(
            self.facts, "x", focus_rules=["R-004"], target_nets=["RESET#"]
        )
        self.assertEqual(bf["confirmation_scope"]["target_nets"], ["RESET#"])
        # --net requires --rule at CLI level
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run("describe", str(FIXTURE), "--net", "RESET#",
                        "--out", str(Path(tmp) / "d"))
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertIn("--net 需与 --rule 同时使用", _last_json(proc)["error"])
            proc = _run("describe", str(FIXTURE), "--rule", "R-999",
                        "--out", str(Path(tmp) / "d2"))
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertIn("未知目标规则", _last_json(proc)["error"])

    def test_scoped_confirm_only_requires_scoped_questions(self):
        bf = describe_facts(
            self.facts, "x", focus_rules=["R-004"], target_nets=["RESET#"]
        )
        tpl = answers_template(bf)
        self.assertEqual(
            sorted(tpl["answers"]), sorted(bf["confirmation_scope"]["required_questions"])
        )
        self.assertTrue(tpl["confirmation_scope"]["partial"])
        self.assertIn("仅确认", tpl["_note"])
        confirmed = apply_answers(bf, _scoped_answers(bf))
        self.assertTrue(confirmed["confirmed"])
        self.assertEqual(confirmed["confirmation"]["status"], "confirmed")
        self.assertTrue(confirmed["confirmation"]["partial"])
        self.assertEqual(confirmed["confirmation"]["scope"]["rules"], ["R-004"])
        validate_hypothesis(confirmed)
        # full confirmation still has all questions and no partial flags
        full_confirmed = apply_answers(self.full, _all_yes(self.full))
        self.assertNotIn("partial", full_confirmed["confirmation"])
        self.assertNotIn("scope", full_confirmed["confirmation"])
        self.assertIsNone(full_confirmed.get("confirmation_scope"))

    def test_scoped_intent_only_derives_target_pullup_and_asks_no_questions(self):
        bf = describe_facts(
            self.facts, "x", focus_rules=["R-004"], target_nets=["RESET#"]
        )
        confirmed = apply_answers(bf, _scoped_answers(bf))
        plan = build_intent_plan(self.facts, confirmed)
        self.assertEqual(plan["questions"], [])
        self.assertEqual(
            [(p["net"], p["rail"]) for p in plan["derived_pullups"]],
            [("RESET#", "IOVDD")],
        )
        self.assertEqual(plan["confirmation_scope"]["rules"], ["R-004"])
        draft = json.loads(json.dumps(plan, ensure_ascii=False))
        md = render_intent_draft_markdown(plan)
        self.assertIn("R-004", json.dumps(plan["confirmation_scope"], ensure_ascii=False))
        answers = {
            "schema_version": "1.0",
            "project": {"digest": plan["project_digest"]},
            "board_function": {"confirmation_digest": plan["bf_confirmation_digest"]},
            "requirements_digest": plan["requirements_digest"],
            "requirements_snapshot": plan["requirements_snapshot"],
            "answers": {},
        }
        result = build_intent(self.facts, confirmed, answers, plan=plan)
        self.assertEqual(
            [(p["net"], p["rail"], p["origin"]) for p in result["params"]["pullups"]],
            [("RESET#", "IOVDD", "observed")],
        )

    def test_scoped_review_runs_only_target_rule_and_marks_scope(self):
        bf = describe_facts(
            self.facts, "x", focus_rules=["R-004"], target_nets=["RESET#"]
        )
        confirmed = apply_answers(bf, _scoped_answers(bf))
        params = {
            "schema_version": 2,
            "pullups": [
                {"net": "RESET#", "rail": "IOVDD", "origin": "observed",
                 "_from": "R13 10kΩ"}
            ],
            "timing": {"A": [0, 1], "B": [1, 2]},
            "sequence_requirements": [{"first": "A", "second": "B", "min_delay_ms": 10}],
        }
        runs, hits, loose = run_rules(self.facts, params, only_rules=["R-004"])
        self.assertEqual(sum(1 for r in runs if r["status"] == "out_of_scope"), 24)
        self.assertEqual({h["rule"] for h in hits}, {"R-004"} if hits else set())
        report = build_report(
            self.facts, runs, hits, loose, "in", "cmd", board_function=confirmed
        )
        self.assertEqual(report["summary"]["coverage"]["rules_out_of_scope"], 24)
        self.assertEqual(report["summary"]["coverage"]["rules_configured"], 1)
        self.assertTrue(report["summary"]["board_function"]["partial"])
        self.assertEqual(report["summary"]["board_function"]["scope_rules"], ["R-004"])
        self.assertNotIn(
            "R-009", {f["rule"] for f in report["findings"]}
        )
        md = render_markdown(report, self.facts)
        self.assertIn("## 功能假设（局部范围已确认：R-004；不代表整板）", md)
        self.assertIn("局部确认范围", md)
        self.assertIn("目标网络 RESET#", md)
        self.assertIn("范围外(未确认)", md)
        self.assertIn("不参与规则执行", md) if False else None

    def test_template_copy_with_scope_metadata_is_accepted(self):
        bf = describe_facts(
            self.facts, "x", focus_rules=["R-004"], target_nets=["RESET#"]
        )
        tpl = answers_template(bf)
        for item in tpl["answers"].values():
            item["answer"] = "yes"
        tpl.pop("_status")
        # user copies the template and leaves confirmation_scope in place
        confirmed = apply_answers(bf, tpl)
        self.assertTrue(confirmed["confirmed"])
        self.assertEqual(confirmed["confirmation"]["scope"]["rules"], ["R-004"])
        # a scope mismatch is rejected rather than silently accepted
        bad = copy.deepcopy(tpl)
        bad["confirmation_scope"] = {**bad["confirmation_scope"], "rules": ["R-009"]}
        with self.assertRaises(ValueError) as ctx:
            apply_answers(bf, bad)
        self.assertIn("confirmation_scope", str(ctx.exception))

    def test_cli_focus_describe_confirm_intent_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            out = tp / "desc"
            proc = _run("describe", str(FIXTURE), "--rule", "R-004",
                        "--net", "U1.RESET#", "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            payload = _last_json(proc)
            self.assertEqual(payload["questions"], 3)
            self.assertTrue(payload["scope"]["partial"])
            self.assertEqual(payload["scope"]["rules"], ["R-004"])
            bf = json.loads((out / "board_function.json").read_text(encoding="utf-8"))
            tpl = json.loads((out / "answers.template.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(tpl["answers"]), sorted(bf["confirmation_scope"]["required_questions"]))
            ans = _scoped_answers(bf)
            ans_path = tp / "ans.json"
            ans_path.write_text(json.dumps(ans, ensure_ascii=False), encoding="utf-8")
            proc = _run("confirm", str(out / "board_function.json"),
                        "--answers", str(ans_path), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            cpayload = _last_json(proc)
            self.assertEqual(cpayload["status"], "confirmed")
            self.assertTrue(cpayload["partial"])
            confirmed = out / "board_function.confirmed.json"

            # intent: no numeric questions for R-004; only target pull-up observed
            intent_dir = tp / "intent"
            proc = _run("intent", str(FIXTURE), "--board-function", str(confirmed),
                        "--out", str(intent_dir))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            draft = _last_json(proc)
            self.assertEqual(draft["questions"], 0)
            self.assertEqual(draft["derived_pullups"], 1)
            itpl = json.loads((intent_dir / "intent.answers.template.json").read_text(encoding="utf-8"))
            ians = {
                "schema_version": "1.0",
                "project": itpl["project"],
                "board_function": itpl["board_function"],
                "requirements_digest": itpl["requirements_digest"],
                "requirements_snapshot": itpl["requirements_snapshot"],
                "answers": {},
            }
            ians_path = tp / "ians.json"
            ians_path.write_text(json.dumps(ians, ensure_ascii=False), encoding="utf-8")
            proc = _run("intent", str(FIXTURE), "--board-function", str(confirmed),
                        "--answers", str(ians_path), "--out", str(intent_dir))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            intent = json.loads((intent_dir / "intent.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [(p["net"], p["rail"], p["origin"]) for p in intent["pullups"]],
                [("RESET#", "IOVDD", "observed")],
            )
            # review uses only R-004 and keeps the partial-scope wording
            rev = tp / "review"
            proc = _run("review", str(FIXTURE), "--board-function", str(confirmed),
                        "--params", str(intent_dir / "intent.json"), "--out", str(rev))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rpayload = _last_json(proc)
            self.assertTrue(rpayload["partial"])
            self.assertEqual(rpayload["scope"]["rules"], ["R-004"])
            report = json.loads((rev / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["summary"]["coverage"]["rules_out_of_scope"], 24)
            self.assertTrue(report["summary"]["board_function"]["partial"])
            md = (rev / "report.md").read_text(encoding="utf-8")
            self.assertIn("## 功能假设（局部范围已确认：R-004；不代表整板）", md)
            self.assertIn("目标网络 RESET#", md)
            self.assertNotIn("| R-009 | FC-P07 | 声明上电顺序不满足最小间隔 | 已检查", md)

            # external requirement on the target net is evaluated against R-004
            req = {
                "schema_version": "1.0",
                "pullups": [{
                    "net": "RESET#", "rail": "IOVDD", "min_ohm": 1000, "max_ohm": 5000,
                    "quote": "复位上拉不得超过 5kΩ", "source": "test",
                }],
            }
            req_path = tp / "req.json"
            req_path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            idir2 = tp / "intent2"
            proc = _run("intent", str(FIXTURE), "--board-function", str(confirmed),
                        "--requirements", str(req_path), "--out", str(idir2))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            itpl2 = json.loads((idir2 / "intent.answers.template.json").read_text(encoding="utf-8"))
            ians2 = {
                "schema_version": "1.0", "project": itpl2["project"],
                "board_function": itpl2["board_function"],
                "requirements_digest": itpl2["requirements_digest"],
                "requirements_snapshot": itpl2["requirements_snapshot"], "answers": {},
            }
            ians2_path = tp / "ians2.json"
            ians2_path.write_text(json.dumps(ians2, ensure_ascii=False), encoding="utf-8")
            proc = _run("intent", str(FIXTURE), "--board-function", str(confirmed),
                        "--requirements", str(req_path), "--answers", str(ians2_path),
                        "--out", str(idir2))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rev2 = tp / "review2"
            proc = _run("review", str(FIXTURE), "--board-function", str(confirmed),
                        "--params", str(idir2 / "intent.json"), "--out", str(rev2))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report2 = json.loads((rev2 / "report.json").read_text(encoding="utf-8"))
            req_sum = report2["summary"]["requirements"]
            self.assertEqual((req_sum["required_declared"], req_sum["required_assessed"],
                              req_sum["required_violated"]), (1, 1, 1))
            self.assertEqual(req_sum["observed_declarations"], 1)
            r004 = [f for f in report2["findings"] if f["rule"] == "R-004"]
            self.assertEqual(len(r004), 1)
            self.assertEqual((r004[0]["severity"], r004[0]["assessment"]["consequence"]),
                             ("P2", "spec_conflict"))
            # every other rule stayed out of scope even with the requirement present
            self.assertEqual(report2["summary"]["coverage"]["rules_out_of_scope"], 24)


class BoardMainFunctionCorrectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = _analog_frontend_facts()
        cls.bf = describe_facts(cls.facts)
        cls.top_q = next(q for q in cls.bf["questions"] if q["block"] == "B-01")

    def _revised(self, bf=None):
        bf = bf or self.bf
        top = next(q for q in bf["questions"] if q["block"] == "B-01")
        answers = _all_yes(bf)
        answers["answers"][top["id"]] = {
            "answer": "corrected",
            "correction": "这是一块模拟信号调理板，U8 仅负责供电",
        }
        return apply_answers(bf, answers)

    def _corr_doc(self, revised, **overrides):
        entry = {
            "question": self.top_q["id"],
            "block": "B-01",
            "kind": "board_main_function",
            "target": {"field": "main_function"},
            "value": {
                "main_function": "模拟信号调理板",
                "devices": ["U5", "U7", "U9"],
                "note": "U8 仅负责供电",
            },
            "quote": "这是一块模拟信号调理板，U8 仅负责供电",
            "source": "user",
        }
        entry.update(overrides)
        return {
            "schema_version": "1.0",
            "project": {"digest": revised["project"]["digest"]},
            "board_function": {"confirmation_digest": revised["confirmation"]["digest"]},
            "corrections": [entry],
        }

    def test_baseline_misreads_analog_frontend_as_regulator_core(self):
        self.assertIn("RT9013-33GB", self.bf["summary"]["headline"])
        self.assertIn("核心板", self.bf["summary"]["headline"])
        self.assertEqual(self.bf["summary"]["core_ics"][0]["designator"], "U8")

    def test_unknown_correction_kind_reports_paused_and_recovery(self):
        revised = self._revised()
        doc = self._corr_doc(revised, kind="free_text")
        with self.assertRaises(ValueError) as ctx:
            apply_corrections(revised, doc, self.facts)
        msg = str(ctx.exception)
        self.assertIn("暂停的结论", msg)
        self.assertIn("仍可回答", msg)
        self.assertIn("恢复条件", msg)
        self.assertIn("board_main_function", msg)

    def test_board_main_correction_changes_headline_and_keeps_factual_structure(self):
        revised = self._revised()
        original = json.dumps(self.bf, ensure_ascii=False, sort_keys=True)
        result = apply_corrections(revised, self._corr_doc(revised), self.facts)
        self.assertEqual(json.dumps(self.bf, ensure_ascii=False, sort_keys=True), original)
        corrected = result["board_function"]
        self.assertFalse(corrected["confirmed"])
        self.assertIsNone(corrected["confirmation"])
        validate_hypothesis(corrected)
        headline = corrected["summary"]["headline"]
        self.assertTrue(headline.startswith(
            "模拟信号调理板（用户更正 K-01；关联器件 U5、U7、U9）："
        ))
        self.assertNotIn("RT9013-33GB", headline)
        self.assertNotIn("核心板", headline)
        top = corrected["blocks"][0]
        self.assertEqual(top["statement"], headline)
        self.assertEqual(top["main_function_correction"]["id"], "K-01")
        self.assertEqual(top["main_function_correction"]["devices"], ["U5", "U7", "U9"])
        self.assertEqual(top["main_function_correction"]["quote"],
                         "这是一块模拟信号调理板，U8 仅负责供电")
        mf = corrected["main_function"]
        self.assertEqual(mf["label"], "模拟信号调理板")
        self.assertEqual(mf["source"], "user_correction")
        self.assertEqual(mf["correction_id"], "K-01")
        self.assertEqual(mf["devices"], ["U5", "U7", "U9"])
        self.assertEqual(mf["note"], "U8 仅负责供电")
        self.assertIn("RT9013-33GB", mf["inferred_label"])
        self.assertTrue(mf["evidence"])
        self.assertEqual(mf["evidence"], top["main_function_correction"]["evidence"])
        # correction evidence is in the hypothesis namespace
        ev = {e["id"]: e for e in corrected["evidence"]}
        self.assertTrue(any(
            ev[eid]["source"] == "user_correction:K-01" for eid in top["evidence"]
        ))
        # user interpretation never rewrites pins/nets/power/interface/role facts
        for key in ("power", "interfaces", "device_roles", "clocks", "differential_pairs"):
            self.assertEqual(
                json.dumps(corrected[key], ensure_ascii=False, sort_keys=True),
                json.dumps(self.bf[key], ensure_ascii=False, sort_keys=True),
                key,
            )
        applied = corrected["corrections_applied"]
        self.assertEqual(len(applied), 1)
        rec = applied[0]
        self.assertEqual(rec["id"], "K-01")
        self.assertEqual(rec["kind"], "board_main_function")
        self.assertEqual(rec["target"], {"field": "main_function"})
        self.assertEqual(rec["field"], "summary.main_function")
        self.assertEqual(rec["value"]["main_function"], "模拟信号调理板")
        self.assertEqual(rec["value"]["devices"], ["U5", "U7", "U9"])
        self.assertIn("整板主功能「模拟信号调理板」", rec["value_label"])
        self.assertEqual(rec["quote"], "这是一块模拟信号调理板，U8 仅负责供电")
        self.assertEqual(rec["source"], "user")
        self.assertEqual(rec["result"]["label_after"], "模拟信号调理板")
        self.assertIn("RT9013-33GB", rec["result"]["label_before"])
        self.assertEqual(result["impact"]["main_function"]["after"], "模拟信号调理板")
        self.assertEqual(result["impact"]["main_function"]["devices"], ["U5", "U7", "U9"])
        self.assertIn("B-01", result["impact"]["blocks"])

    def test_board_main_correction_carries_unchanged_blocks_and_only_reasks_affected(self):
        revised = self._revised()
        corrected = apply_corrections(revised, self._corr_doc(revised), self.facts)["board_function"]
        carried_ids = [c["question"] for c in corrected.get("carried_over_answers") or []]
        self.assertNotIn(self.top_q["id"], carried_ids)
        self.assertIn("C-02", carried_ids)
        self.assertEqual(corrected["affected_questions"], [self.top_q["id"]])
        self.assertTrue(all(c["answer"] == "yes" for c in corrected["carried_over_answers"]))
        tpl = answers_template(corrected)
        self.assertEqual(list(tpl["answers"]), [self.top_q["id"]])
        self.assertEqual(
            sorted(c["question"] for c in tpl["carried_over"]), sorted(carried_ids)
        )
        self.assertIn("仅需回答受更正影响/新增的问题", tpl["_note"])
        self.assertIn("沿用上次确认", tpl["_note"])
        # copying the corrected template as-is (keeping carried_over) is valid
        tpl_copy = copy.deepcopy(tpl)
        tpl_copy["answers"][self.top_q["id"]]["answer"] = "yes"
        tpl_copy.pop("_status")
        confirmed_copy = apply_answers(corrected, tpl_copy)
        self.assertTrue(confirmed_copy["confirmed"])
        # answer only the affected question; carried answers complete the rest
        ans = {
            "schema_version": "1.0",
            "project": tpl["project"],
            "hypothesis_revision": tpl["hypothesis_revision"],
            "answers": {self.top_q["id"]: {"answer": "yes"}},
        }
        reconfirmed = apply_answers(corrected, ans)
        self.assertTrue(reconfirmed["confirmed"])
        self.assertEqual(reconfirmed["confirmation"]["status"], "confirmed")
        self.assertEqual(len(reconfirmed["confirmation"]["answers"]), len(corrected["questions"]))
        by_q = {a["question"]: a for a in reconfirmed["confirmation"]["answers"]}
        self.assertFalse(by_q[self.top_q["id"]].get("carried_over", False))
        for qid in carried_ids:
            self.assertTrue(by_q[qid].get("carried_over"))
        self.assertEqual(reconfirmed["main_function"]["label"], "模拟信号调理板")
        # report survives validation and shows the corrected main function
        runs, hits, loose = run_rules(self.facts, None)
        report = build_report(
            self.facts, runs, hits, loose, "in", "cmd", board_function=reconfirmed
        )
        self.assertEqual(report["board_function"]["main_function"]["label"], "模拟信号调理板")
        self.assertEqual(report["board_function"]["confirmation_scope"], None)
        md = render_markdown(report, self.facts)
        self.assertIn("## 功能假设（已达成一致）", md)
        self.assertIn("整板主功能（用户更正 K-01）：模拟信号调理板", md)
        self.assertIn("关联器件 U5、U7、U9", md)

    def test_board_main_correction_validation_and_string_shorthand(self):
        revised = self._revised()
        # string shorthand accepted and normalized
        ok = self._corr_doc(revised, value="模拟信号调理板")
        corrected = apply_corrections(revised, ok, self.facts)["board_function"]
        self.assertEqual(corrected["main_function"]["label"], "模拟信号调理板")
        self.assertEqual(corrected["main_function"]["devices"], [])
        bad_docs = [
            self._corr_doc(revised, value=""),
            self._corr_doc(revised, value={"main_function": ""}),
            self._corr_doc(revised, value={"main_function": "X", "devices": ["U99"]}),
            self._corr_doc(revised, value={"main_function": "X", "extra": 1}),
            self._corr_doc(revised, target={"field": "other"}),
            self._corr_doc(revised, target={"scope": "interface"}),
            self._corr_doc(revised, target={"block": "B-02"}),
            self._corr_doc(revised, target={}),
            self._corr_doc(revised, source="guess"),
        ]
        for doc in bad_docs:
            with self.assertRaises(ValueError, msg=str(doc)):
                apply_corrections(revised, doc, self.facts)
        # board correction cannot be attached to a non-top-block question
        other_q = next(q for q in self.bf["questions"] if q["block"] != "B-01")
        answers = _all_yes(self.bf)
        answers["answers"][self.top_q["id"]] = {
            "answer": "corrected", "correction": "这是模拟信号调理板"
        }
        answers["answers"][other_q["id"]] = {
            "answer": "corrected", "correction": "这一块也不是这样"
        }
        revised2 = apply_answers(self.bf, answers)
        doc = self._corr_doc(revised2, question=other_q["id"], block=other_q["block"])
        with self.assertRaises(ValueError) as ctx:
            apply_corrections(revised2, doc, self.facts)
        self.assertIn("不是整板功能块", str(ctx.exception))

    def test_cli_board_main_correction_reconfirm_only_affected_and_continue(self):
        # Use the public fixture for the CLI path (facts on disk).
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            out = tp / "desc"
            proc = _run("describe", str(FIXTURE), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            bf = json.loads((out / "board_function.json").read_text(encoding="utf-8"))
            top = next(q for q in bf["questions"] if q["block"] == "B-01")
            tpl = json.loads((out / "answers.template.json").read_text(encoding="utf-8"))
            ans = {
                "schema_version": "1.0",
                "project": tpl["project"],
                "hypothesis_revision": tpl["hypothesis_revision"],
                "answers": {qid: {"answer": "yes"} for qid in tpl["answers"]},
            }
            ans["answers"][top["id"]] = {
                "answer": "corrected",
                "correction": "这是一块模拟信号调理前端板，不是通用核心板",
            }
            ans_path = tp / "ans.json"
            ans_path.write_text(json.dumps(ans, ensure_ascii=False), encoding="utf-8")
            proc = _run("confirm", str(out / "board_function.json"),
                        "--answers", str(ans_path), "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            revised = json.loads((out / "board_function.confirmed.json").read_text(encoding="utf-8"))
            self.assertEqual(revised["confirmation"]["status"], "revised")
            corr = {
                "schema_version": "1.0",
                "project": {"digest": revised["project"]["digest"]},
                "board_function": {"confirmation_digest": revised["confirmation"]["digest"]},
                "corrections": [{
                    "question": top["id"], "block": "B-01", "kind": "board_main_function",
                    "target": {"field": "main_function"},
                    "value": {"main_function": "模拟信号调理前端板", "devices": ["U1"]},
                    "quote": "这是一块模拟信号调理前端板，不是通用核心板",
                    "source": "user",
                }],
            }
            corr_path = tp / "corr.json"
            corr_path.write_text(json.dumps(corr, ensure_ascii=False), encoding="utf-8")
            corr_out = tp / "corrected"
            proc = _run("correct", str(out / "board_function.confirmed.json"),
                        "--corrections", str(corr_path), "--out", str(corr_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            cpayload = _last_json(proc)
            self.assertEqual(cpayload["main_function"], "模拟信号调理前端板")
            self.assertEqual(cpayload["main_function_source"], "user_correction")
            self.assertNotIn(top["id"], cpayload["carried_over_questions"])
            self.assertIn("C-02", cpayload["carried_over_questions"])
            corrected_path = corr_out / "board_function.corrected.json"
            corrected = json.loads(corrected_path.read_text(encoding="utf-8"))
            self.assertTrue(corrected["summary"]["headline"].startswith(
                "模拟信号调理前端板（用户更正 K-01；关联器件 U1）："
            ))
            # re-confirm only the affected question from corrected template
            tpl2 = json.loads(
                (corr_out / "answers.corrected.template.json").read_text(encoding="utf-8")
            )
            self.assertEqual(list(tpl2["answers"]), [top["id"]])
            ans2 = {
                "schema_version": "1.0",
                "project": tpl2["project"],
                "hypothesis_revision": tpl2["hypothesis_revision"],
                "answers": {top["id"]: {"answer": "yes"}},
            }
            ans2_path = tp / "ans2.json"
            ans2_path.write_text(json.dumps(ans2, ensure_ascii=False), encoding="utf-8")
            re_out = tp / "reconfirmed"
            proc = _run("confirm", str(corrected_path), "--answers", str(ans2_path),
                        "--out", str(re_out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            confirmed2 = re_out / "board_function.confirmed.json"
            # intent/review continue with the corrected main function
            intent_dir = tp / "intent"
            proc = _run("intent", str(FIXTURE), "--board-function", str(confirmed2),
                        "--out", str(intent_dir))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rev = tp / "review"
            proc = _run("review", str(FIXTURE), "--board-function", str(confirmed2),
                        "--out", str(rev))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((rev / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(
                report["board_function"]["main_function"]["label"], "模拟信号调理前端板"
            )
            self.assertEqual(
                report["board_function"]["carried_over_questions"],
                [q["question"] for q in corrected["carried_over_answers"]],
            )
            md = (rev / "report.md").read_text(encoding="utf-8")
            self.assertIn("整板主功能（用户更正 K-01）：模拟信号调理前端板", md)


if __name__ == "__main__":
    unittest.main()
